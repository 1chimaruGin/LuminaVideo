"""Gemini's translation is streamed, retried once, and fails with a reason.

Asked for whole, a batch whose answer took more than about forty seconds of silent thinking
never came back: 52 Chinese lines with one saved name stalled until the five-minute deadline,
every time, and the creator saw "Failed to fetch". The same request streamed finished in under
a minute.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from lumina.intelligence.translate import ModelTranslator, TranslationUnavailableError
from lumina.platform.ai.vendors import google

#: `google.client` as written, before `conftest` swaps it for one that refuses.
_REAL_CLIENT = google.client


def _gemini(monkeypatch, answers: list[list[str] | Exception]) -> list[int]:
    """A Gemini that streams each answer in turn — the pieces of its text, or an error."""
    calls: list[int] = []

    async def generate_content_stream(**_):
        calls.append(1)
        answer = answers[len(calls) - 1]
        if isinstance(answer, Exception):
            raise answer

        async def pieces():
            for text in answer:
                yield SimpleNamespace(text=text, model_version="gemini-test")

        return pieces()

    fake = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate_content_stream))
    )
    monkeypatch.setattr(google, "client", lambda timeout_s=0: fake)
    return calls


async def _ask() -> list[str]:
    return await ModelTranslator(google.Gemini())._ask(
        ["你好。", "再见。"], source="zh", target="en", keep=(), insist=None
    )


def test_gemini_is_asked_through_httpx_even_with_aiohttp_installed(monkeypatch) -> None:
    """edge-tts installs aiohttp, and the SDK then talks through it unless given a transport.
    A stall through aiohttp is not an `httpx.TransportError` — so it was not asked again — and
    its timeout covers the whole answer, which cut long ones off at two minutes."""
    import aiohttp  # noqa: F401 — installed, which is what made the SDK switch

    from lumina.config import get_settings

    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    #: The real builder, kept before the suite's guard replaced it. Building asks nobody.
    made = _REAL_CLIENT()
    api = made.aio._api_client
    assert api._use_aiohttp() is False
    assert type(api._async_httpx_client).__name__ == "AsyncHttpxClient"


async def test_the_answer_is_put_together_from_its_pieces(monkeypatch) -> None:
    _gemini(monkeypatch, [['{"lines": ["Hel', 'lo.", "Good', 'bye."]}']])
    assert await _ask() == ["Hello.", "Goodbye."]


async def test_a_stall_is_asked_again_once(monkeypatch) -> None:
    calls = _gemini(
        monkeypatch, [httpx.ReadTimeout("stalled"), ['{"lines": ["Hello.", "Goodbye."]}']]
    )
    assert await _ask() == ["Hello.", "Goodbye."]
    assert len(calls) == 2


async def test_two_stalls_say_so_rather_than_failing_to_fetch(monkeypatch) -> None:
    calls = _gemini(monkeypatch, [httpx.ReadTimeout("stalled"), httpx.ReadTimeout("stalled")])
    with pytest.raises(TranslationUnavailableError, match="taking too long"):
        await _ask()
    assert len(calls) == 2


@pytest.mark.parametrize("answer", [[], [""], ['{"lines": ']])
async def test_an_empty_or_broken_answer_is_explained(monkeypatch, answer: list[str]) -> None:
    """A blocked answer streams nothing; a cut-off one is not JSON. Neither is a translation."""
    _gemini(monkeypatch, [answer])
    with pytest.raises(TranslationUnavailableError, match="returned nothing"):
        await _ask()
