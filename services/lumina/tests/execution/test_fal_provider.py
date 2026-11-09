"""The fal adapter, against fal's queue protocol as recorded — never against fal.

Every request is answered by a `MockTransport`, so the suite can run anywhere and spends
nothing. What matters here is the translation: our job into fal's input, fal's answers into
the statuses the generate stage and the ledger act on — above all, that a content refusal is
REJECTED (refunded, never retried) and a bad key is not retried either.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from typing import Any

import httpx
import pytest

from lumina.domain.assets import AssetKind
from lumina.domain.plan import Aspect, Tier
from lumina.execution.providers import GenJob, Modality, ProviderError, ProviderStatus
from lumina.execution.providers.fal import FalProvider

STATUS = "https://queue.fal.run/fal-ai/flux/requests/r1/status"
RESULT = "https://queue.fal.run/fal-ai/flux/requests/r1"


def job(
    modality: Modality = Modality.TEXT_TO_IMAGE, tier: Tier = Tier.IMAGE_MOTION, **kw: Any
) -> GenJob:
    return GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=modality,
        tier=tier,
        prompt="a tea shop at dawn",
        language="my",
        **kw,
    )


def video(tier: Tier = Tier.BUDGET_VIDEO, ms: int = 5000) -> GenJob:
    return job(
        Modality.IMAGE_TO_VIDEO, tier, duration_ms=ms, ref_urls=("data:image/jpeg;base64,AAAA",)
    )


def edit() -> GenJob:
    return job(Modality.IMAGE_TO_IMAGE, ref_urls=("data:image/jpeg;base64,AAAA",))


def fal(answer: Any) -> FalProvider:
    return FalProvider(api_key="test-key", transport=httpx.MockTransport(answer))


def queued(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={"request_id": "r1", "status_url": STATUS, "response_url": RESULT, "cancel_url": None},
    )


# -- pricing and capability ----------------------------------------------------------------


def test_prices_follow_fals_own_units() -> None:
    p = FalProvider(api_key="k")
    assert p.estimate(job()) == 4  # FLUX 1.1 [pro]: four cents an image, whatever its size
    assert p.estimate(video(Tier.BUDGET_VIDEO)) == 10  # LTX: 2¢ a second, five seconds
    assert p.estimate(video(Tier.MID_VIDEO)) == 10  # the standard finish is LTX too
    assert p.estimate(video(Tier.PREMIUM_VIDEO)) == 40  # H3: 8¢ a second
    assert p.estimate(video(Tier.PREMIUM_VIDEO, ms=9000)) == 80  # H3 bills 5 or 10 seconds
    premium = replace(video(Tier.PREMIUM_VIDEO), extra={"quality": "premium"})
    assert p.estimate(premium) == 50  # Wan 3.0: 10¢ a second
    assert p.estimate(edit()) == 4  # Kontext: 4¢ an image, whatever its size


def test_fal_is_not_offered_a_still_at_a_video_tier() -> None:
    caps = FalProvider(api_key="k").capabilities
    assert caps.serves(job(Modality.TEXT_TO_IMAGE, Tier.IMAGE_MOTION))
    assert caps.serves(video())
    assert not caps.serves(job(Modality.TEXT_TO_IMAGE, Tier.BUDGET_VIDEO))
    assert not caps.serves(job(Modality.TEXT_TO_VIDEO, Tier.MID_VIDEO))


# -- request shapes -------------------------------------------------------------------------


def test_a_still_is_asked_for_in_the_plans_shape() -> None:
    body = FalProvider(api_key="k").body(job(aspect=Aspect.WIDE))
    assert body["image_size"] == {"width": 1280, "height": 720}
    assert body["enable_safety_checker"] is True


def test_an_edit_redraws_the_creators_own_picture_in_the_plans_shape() -> None:
    p = FalProvider(api_key="k")
    assert p.capabilities.serves(edit())
    assert not p.capabilities.serves(job(Modality.IMAGE_TO_IMAGE, Tier.MID_VIDEO))
    body = p.body(edit())
    assert body["image_url"].startswith("data:image/jpeg") and body["aspect_ratio"] == "9:16"
    with pytest.raises(ProviderError, match="picture to edit"):
        p.body(job(Modality.IMAGE_TO_IMAGE))


def test_video_moves_the_scenes_own_still() -> None:
    p = FalProvider(api_key="k")
    ltx = p.body(video(Tier.BUDGET_VIDEO, ms=9000))
    assert ltx["image_url"].startswith("data:image/jpeg")
    assert ltx["num_frames"] == 121  # LTX holds at five seconds rather than degrade
    h3 = p.body(video(Tier.PREMIUM_VIDEO, ms=4000))
    assert h3["duration"] == 5 and h3["image_url"].startswith("data:image/jpeg")
    assert h3["resolution"] == "768P"
    wan = p.body(replace(video(Tier.PREMIUM_VIDEO), extra={"quality": "premium"}))
    assert wan["start_image_url"].startswith("data:image/jpeg") and "image_url" not in wan
    assert wan["resolution"] == "720p" and wan["audio"] is False

    with pytest.raises(ProviderError, match="still"):
        p.body(job(Modality.IMAGE_TO_VIDEO, Tier.BUDGET_VIDEO))


# -- the queue ------------------------------------------------------------------------------


async def test_submit_poll_and_read_a_finished_still() -> None:
    sent: dict[str, Any] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            sent["url"] = str(request.url)
            sent["auth"] = request.headers["authorization"]
            sent["body"] = json.loads(request.content)
            return queued(request)
        if str(request.url) == STATUS:
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(
            200,
            json={"images": [{"url": "https://v3.fal.media/x.jpg"}], "has_nsfw_concepts": [False]},
        )

    p = fal(answer)
    handle = await p.submit(job())
    assert sent["url"] == "https://queue.fal.run/fal-ai/flux-pro/v1.1"
    assert sent["auth"] == "Key test-key"
    assert sent["body"]["prompt"] == "a tea shop at dawn"

    result = await p.poll(handle)
    assert result.status is ProviderStatus.SUCCEEDED
    assert result.url == "https://v3.fal.media/x.jpg"
    assert result.kind is AssetKind.IMAGE
    assert result.actual_cost == 4


@pytest.mark.parametrize(
    ("state", "expected"), [("IN_QUEUE", "pending"), ("IN_PROGRESS", "running")]
)
async def test_a_request_still_in_flight_is_not_finished(state: str, expected: str) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return queued(request)
        return httpx.Response(200, json={"status": state})

    p = fal(answer)
    result = await p.poll(await p.submit(job()))
    assert result.status.value == expected


async def test_a_finished_video_is_a_clip() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return queued(request)
        if str(request.url) == STATUS:
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(200, json={"video": {"url": "https://v3.fal.media/x.mp4"}})

    p = fal(answer)
    result = await p.poll(await p.submit(video()))
    assert result.status is ProviderStatus.SUCCEEDED
    assert result.kind is AssetKind.CLIP
    assert result.actual_cost == 10


@pytest.mark.parametrize(
    "answer_result",
    [
        httpx.Response(200, json={"images": [{"url": "https://x"}], "has_nsfw_concepts": [True]}),
        httpx.Response(422, json={"detail": "Content policy violation detected"}),
    ],
)
async def test_a_content_refusal_is_rejected_not_failed(answer_result: httpx.Response) -> None:
    """REJECTED is refunded and never retried; FAILED would be retried and charged again."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return queued(request)
        if str(request.url) == STATUS:
            return httpx.Response(200, json={"status": "COMPLETED"})
        return answer_result

    p = fal(answer)
    result = await p.poll(await p.submit(job()))
    assert result.status is ProviderStatus.REJECTED


async def test_a_bad_key_is_not_retried_and_an_outage_is() -> None:
    p = fal(lambda r: httpx.Response(401, json={"detail": "Unauthorized"}))
    with pytest.raises(ProviderError) as bad:
        await p.submit(job())
    assert not bad.value.retryable

    p = fal(lambda r: httpx.Response(503, text="upstream down"))
    with pytest.raises(ProviderError) as down:
        await p.submit(job())
    assert down.value.retryable


async def test_nothing_is_sent_without_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []
    p = FalProvider(transport=httpx.MockTransport(lambda r: called.append("x") or queued(r)))
    p.api_key = ""
    with pytest.raises(ProviderError, match="FAL_API_KEY"):
        await p.submit(job())
    assert not called


def test_a_talking_head_sends_the_portrait_and_its_speech_and_bills_by_the_second() -> None:
    p = FalProvider(api_key="k")
    talk = job(
        Modality.TALKING_HEAD,
        Tier.MID_VIDEO,
        duration_ms=12_300,
        ref_urls=("data:image/jpeg;base64,AAAA", "data:audio/wav;base64,BBBB"),
    )
    assert p.capabilities.serves(talk)
    assert p.estimate(talk) == 74  # 5.62¢ a second, thirteen seconds: 73.06, rounded up
    body = p.body(talk)
    assert body["image_url"].startswith("data:image") and body["audio_url"].startswith("data:audio")
    with pytest.raises(ProviderError, match="portrait and its speech"):
        p.body(job(Modality.TALKING_HEAD, Tier.MID_VIDEO, ref_urls=("data:image/jpeg;base64,A",)))


def test_the_two_input_tools_send_both_inputs_in_fals_own_names() -> None:
    p = FalProvider(api_key="k")
    two = ("data:image/jpeg;base64,AAAA", "https://media.test/b")
    swap = p.body(job(Modality.FACE_SWAP, Tier.IMAGE_MOTION, ref_urls=two))
    assert swap["base_image_url"] == two[0] and swap["swap_image_url"] == two[1]
    dance = p.body(job(Modality.MOTION_TRANSFER, Tier.MID_VIDEO, ref_urls=two, duration_ms=5000))
    assert dance["image_url"] == two[0] and dance["video_url"] == two[1]
    lips = p.body(job(Modality.LIP_SYNC, Tier.MID_VIDEO, ref_urls=two, duration_ms=8000))
    assert lips["video_url"] == two[0] and lips["audio_url"] == two[1]
    assert (
        p.estimate(job(Modality.MOTION_TRANSFER, Tier.MID_VIDEO, ref_urls=two, duration_ms=5000))
        == 35
    )
    with pytest.raises(ProviderError, match="both of its inputs"):
        p.body(job(Modality.FACE_SWAP, Tier.IMAGE_MOTION, ref_urls=two[:1]))


async def test_a_face_swap_answers_with_one_image() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return queued(request)
        if str(request.url) == STATUS:
            return httpx.Response(200, json={"status": "COMPLETED"})
        return httpx.Response(200, json={"image": {"url": "https://v3.fal.media/f.jpg"}})

    p = fal(answer)
    two = ("data:image/jpeg;base64,AAAA", "data:image/jpeg;base64,BBBB")
    result = await p.poll(await p.submit(job(Modality.FACE_SWAP, Tier.IMAGE_MOTION, ref_urls=two)))
    assert result.status is ProviderStatus.SUCCEEDED and result.kind is AssetKind.IMAGE


def test_turbo_moves_a_still_for_exactly_as_long_as_its_line() -> None:
    """A series made like a sample moves each picture for its line's length, to a tenth of a
    second, and pays by the second — not H3 Max's five or ten."""
    p = FalProvider(api_key="k")
    turbo = replace(video(Tier.PREMIUM_VIDEO, ms=4300), extra={"quality": "turbo"})
    assert p.model(turbo).endpoint == "minimax/h3-max-turbo/image-to-video"
    body = p.body(turbo)
    assert body["duration"] == 4.3 and body["resolution"] == "768P"
    assert body["image_url"].startswith("data:image/jpeg")
    assert int(p.estimate(turbo)) == 20  # 5 s billed x 4c at 768P
    long = replace(video(Tier.PREMIUM_VIDEO, ms=9_600), extra={"quality": "turbo"})
    assert p.body(long)["duration"] == 9.6
    #: H3 rewrites a short prompt first, but takes one written out in full as it is.
    assert body["prompt_expansion_mode"] == "balanced"
    whole = replace(turbo, extra={"quality": "turbo", "expand": "off"})
    assert p.body(whole)["prompt_expansion_mode"] == "disabled"


def test_standard_moves_a_still_with_heygen_for_whole_seconds_five_at_least() -> None:
    """Standard, the default engine of a series: HeyGen from the picture as its first frame,
    in whole seconds from 5 to 15, a full prompt taken as it is."""
    p = FalProvider(api_key="k")
    job = replace(
        video(Tier.PREMIUM_VIDEO, ms=3_400), extra={"quality": "standard", "expand": "off"}
    )
    assert p.model(job).endpoint == "heygen/heygen-video/image-to-video"
    body = p.body(job)
    assert body["duration"] == 5 and body["resolution"] == "768p"
    assert body["prompt_enhancement"] == "disabled" and body["image_url"].startswith("data:")
    assert int(p.estimate(job)) == 10  # 5 s at 2c
    long = replace(job, duration_ms=17_200)
    assert p.body(long)["duration"] == 15
    #: Ultra is H3 Max, at its own price.
    ultra = replace(job, extra={"quality": "max"})
    assert p.model(ultra).endpoint == "minimax/h3-max/image-to-video"
