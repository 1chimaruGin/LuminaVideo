"""Gemini Omni Flash: a photo made into five seconds of real footage, and two photos drawn
together first — and preferred for premium clips over a cheaper fal model."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

import httpx
import pytest

from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, Tier
from lumina.execution.providers import GenJob, Modality, ProviderError, ProviderStatus, data_uri
from lumina.execution.providers import omni as omni_mod
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.providers.omni import OmniVideoProvider
from lumina.execution.router import Router

_REAL = httpx.AsyncClient
MP4 = b"\x00\x00\x00\x18ftypmp42fake-video"
MP4_B64 = base64.b64encode(MP4).decode()
PNG = b"\x89PNG-frame"


def _job(refs: int, ms: int = 5_000, frame: str = "") -> GenJob:
    return GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_VIDEO,
        tier=Tier.PREMIUM_VIDEO,
        prompt="they spin into a longyi",
        language="my",
        aspect=Aspect.VERTICAL,
        duration_ms=ms,
        ref_urls=tuple(data_uri(f"photo{i}".encode(), "image/jpeg") for i in range(refs)),
        extra={"frame": frame} if frame else {},
    )


def _gemini(seen: list[httpx.Request]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/interactions"):
            return httpx.Response(200, json={"status": "completed", "steps": [
                {"type": "model_output", "content": [
                    {"type": "video", "mime_type": "video/mp4", "data": MP4_B64}
                ]}
            ]})  # fmt: skip
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(PNG).decode()}}
        ]}}]})  # fmt: skip

    return lambda *_, **__: _REAL(transport=httpx.MockTransport(handler))


async def test_a_photo_becomes_a_five_second_clip(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []
    monkeypatch.setattr(omni_mod.httpx, "AsyncClient", _gemini(seen))
    provider = OmniVideoProvider(api_key="g")
    result = await provider.poll(await provider.submit(_job(1)))
    assert result.status is ProviderStatus.SUCCEEDED and result.kind is AssetKind.CLIP
    assert result.url == data_uri(MP4, "video/mp4")
    body = json.loads(seen[0].content)
    assert body["input"][0] == {
        "type": "image",
        "data": base64.b64encode(b"photo0").decode(),
        "mime_type": "image/jpeg",
    }
    assert body["input"][1]["text"].startswith("A 5-second clip. they spin")
    assert body["response_format"] == {
        "type": "video",
        "aspect_ratio": "9:16",
        "resolution": "720p",
    }


async def test_two_photos_are_drawn_together_before_they_move(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    monkeypatch.setattr(omni_mod.httpx, "AsyncClient", _gemini(seen))
    provider = OmniVideoProvider(api_key="g")
    await provider.poll(await provider.submit(_job(2, frame="they stand together")))
    picture, video = seen
    parts = json.loads(picture.content)["contents"][0]["parts"]
    assert len(parts) == 3 and parts[2]["text"] == "they stand together"
    moved = json.loads(video.content)["input"][0]
    assert moved["data"] == base64.b64encode(PNG).decode(), "the drawn picture is what moves"


def test_priced_by_the_second_and_chosen_for_myanmar() -> None:
    provider = OmniVideoProvider(api_key="g")
    assert provider.estimate(_job(1)) == Cents(51)
    assert provider.estimate(_job(1, ms=9_000)) == Cents(102), "ten seconds for a longer scene"
    assert provider.estimate(_job(2)) == Cents(55), "plus the picture drawn from two photos"
    cheaper = FakeProvider(name="h3-like")
    router = Router(providers=[cheaper, provider])
    assert router.candidates(_job(1))[0][0] is cheaper, "only the price decides an ordinary clip"
    longyi = _job(1)
    longyi.extra["local"] = "my"
    assert router.candidates(longyi)[0][0] is provider, "a longyi goes to the model that knows it"


async def test_a_refusal_lets_the_router_try_another(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = lambda *_, **__: _REAL(  # noqa: E731
        transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "blocked"}))
    )
    monkeypatch.setattr(omni_mod.httpx, "AsyncClient", refused)
    with pytest.raises(ProviderError) as raised:
        await OmniVideoProvider(api_key="g").submit(_job(1))
    assert raised.value.retryable


def test_a_shot_from_words_goes_to_fal_unless_it_shows_myanmar() -> None:
    from dataclasses import replace

    from lumina.execution.providers.fal import FalProvider

    omni, fal = OmniVideoProvider(api_key="g"), FalProvider(api_key="k")
    router = Router(providers=[omni, fal])
    steel = replace(_job(0), modality=Modality.TEXT_TO_VIDEO)
    assert router.candidates(steel)[0][0] is fal, "H3 (or Wan, for Premium) for a steel mill"
    longyi = replace(steel, extra={"local": "my"})
    assert router.candidates(longyi)[0][0] is omni, "only Gemini dresses people as Burmese"
