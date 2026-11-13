"""OpenAI's image model, against its answers as recorded — never against OpenAI.

What matters: a picture drawn from several sheets sends all of them in one request; one drawn
from words alone asks the generations endpoint; a refusal is not retried; and a job that asks
for a cast is routed here before the providers preferred for other picture work.
"""

from __future__ import annotations

import base64
import uuid
from typing import Any

import httpx
import pytest

from lumina.domain.plan import Aspect, Tier
from lumina.execution.providers import GenJob, Modality, ProviderError, ProviderStatus
from lumina.execution.providers.base import rank
from lumina.execution.providers.gemini import GeminiImageProvider
from lumina.execution.providers.openai_image import OpenAIImageProvider

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
REF = "data:image/png;base64," + base64.b64encode(PNG).decode()


def job(refs: tuple[str, ...] = (), **extra: str) -> GenJob:
    return GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_IMAGE if refs else Modality.TEXT_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt="The monkey takes a chip.",
        language="en",
        aspect=Aspect.VERTICAL,
        ref_urls=refs,
        extra=dict(extra),
    )


def provider(answer: Any) -> OpenAIImageProvider:
    return OpenAIImageProvider(api_key="k", transport=httpx.MockTransport(answer))


def picture(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})


async def test_a_picture_from_several_sheets_sends_them_all_at_once() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return picture(request)

    p = provider(answer)
    handle = await p.submit(job((REF, REF, REF)))
    result = await p.poll(handle)
    assert result.status is ProviderStatus.SUCCEEDED and result.url
    assert result.url.startswith("data:image/png;base64,")
    request = seen[0]
    assert request.url.path == "/v1/images/edits"
    body = request.content
    assert body.count(b'name="image[]"') == 3 and b"1024x1536" in body


async def test_a_picture_from_words_alone_asks_for_a_new_one() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return picture(request)

    p = provider(answer)
    await p.poll(await p.submit(job()))
    assert seen[0].url.path == "/v1/images/generations"


async def test_a_refusal_is_not_retried_and_an_outage_is() -> None:
    refused = provider(lambda r: httpx.Response(400, json={"error": {"message": "safety system"}}))
    with pytest.raises(ProviderError) as exc:
        await refused.submit(job())
    assert exc.value.retryable is False
    down = provider(lambda r: httpx.Response(503, text="busy"))
    with pytest.raises(ProviderError) as exc:
        await down.submit(job())
    assert exc.value.retryable is True


def test_a_cast_is_drawn_here_first_and_other_pictures_where_they_were() -> None:
    openai, gemini = OpenAIImageProvider(api_key="k"), GeminiImageProvider(api_key="k")
    cast = job((REF,), want="cast")
    assert rank(openai, cast) < rank(gemini, cast)
    plain = job((REF,))
    assert rank(gemini, plain) < rank(openai, plain)
