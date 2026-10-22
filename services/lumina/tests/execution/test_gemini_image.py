"""Gemini's image model: several references in, one picture out — and the router prefers it
for that work, falling back to fal with fewer references when it cannot."""

from __future__ import annotations

import base64
import uuid
from typing import Any

import httpx
import pytest

from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, Tier
from lumina.execution.providers import GenJob, Modality, ProviderError, ProviderStatus, data_uri
from lumina.execution.providers import gemini as gemini_mod
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.providers.gemini import GeminiImageProvider
from lumina.execution.router import Router
from lumina.intelligence.estimator import cheapest

_REAL = httpx.AsyncClient


def _answering(response: httpx.Response, seen: list[httpx.Request]) -> Any:
    def make(*_: Any, **__: Any) -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return response

        return _REAL(transport=httpx.MockTransport(handler))

    return make


def _job(refs: int) -> GenJob:
    return GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt="The pictures show who is in this scene. The scene: a bird sings",
        language="en",
        aspect=Aspect.VERTICAL,
        ref_urls=tuple(data_uri(f"img{i}".encode(), "image/png") for i in range(refs)),
    )


async def test_every_reference_is_sent_and_the_picture_comes_back_inline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    png = b"\x89PNG-fake"
    seen: list[httpx.Request] = []
    answer = httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "inlineData": {
                                    "mimeType": "image/png",
                                    "data": base64.b64encode(png).decode(),
                                }
                            }
                        ]
                    }
                }
            ]
        },
    )
    monkeypatch.setattr(gemini_mod.httpx, "AsyncClient", _answering(answer, seen))
    provider = GeminiImageProvider(api_key="g-test")
    handle = await provider.submit(_job(2))
    result = await provider.poll(handle)
    assert result.status is ProviderStatus.SUCCEEDED
    assert result.url == data_uri(png, "image/png")
    import json

    sent = json.loads(seen[0].content)
    parts = sent["contents"][0]["parts"]
    assert [p["inlineData"]["data"] for p in parts[:2]] == [
        base64.b64encode(b"img0").decode(),
        base64.b64encode(b"img1").decode(),
    ]
    assert parts[2]["text"].startswith("The pictures show")
    assert sent["generationConfig"]["imageConfig"]["aspectRatio"] == "9:16"


async def test_a_refusal_or_a_busy_gemini_lets_the_router_try_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked = httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
    monkeypatch.setattr(gemini_mod.httpx, "AsyncClient", _answering(blocked, []))
    with pytest.raises(ProviderError, match="SAFETY"):
        await GeminiImageProvider(api_key="g").submit(_job(1))
    monkeypatch.setattr(gemini_mod.httpx, "AsyncClient", _answering(httpx.Response(429), []))
    with pytest.raises(ProviderError, match="429"):
        await GeminiImageProvider(api_key="g").submit(_job(1))


class _OneRef(FakeProvider):
    """A cheaper provider that takes one reference, as fal's Kontext does."""

    def __init__(self) -> None:
        super().__init__(name="fal-like")
        object.__setattr__(self, "capabilities", type(self.capabilities)(
            modalities=frozenset({Modality.IMAGE_TO_IMAGE}), tiers=frozenset(Tier),
            aspects=frozenset(Aspect), languages=frozenset(), max_duration_ms=60_000, max_refs=1,
        ))  # fmt: skip

    def estimate(self, job: GenJob) -> Cents:
        return Cents(2)


def test_gemini_is_preferred_for_drawing_from_pictures_at_any_price() -> None:
    gemini = GeminiImageProvider(api_key="g")
    router = Router(providers=[_OneRef(), gemini])
    assert router.candidates(_job(1))[0][0] is gemini
    assert cheapest([_OneRef(), gemini], _job(1))[0] is gemini, "priced as it is routed"


async def test_when_gemini_fails_two_pictures_become_one_for_the_provider_that_takes_one() -> None:
    class Down(GeminiImageProvider):
        async def submit(self, job: GenJob) -> Any:
            raise ProviderError(self.name, "503 down")

    fallback = _OneRef()
    router = Router(providers=[Down(api_key="g"), fallback])
    handle, cost = await router.submit(_job(2))
    assert handle.provider == "fal-like" and cost == Cents(2)
    assert len(fallback._handles[handle.provider_ref].ref_urls) == 1, "the lead's picture only"
