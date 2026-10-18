"""Which engine speaks which language, and what that does to voices and caches.

Burmese is read correctly by Gemini alone; every other pack prefers OpenAI, which has no
daily cap. The rules worth pinning are the ones a regression would hide: Burmese never
leaves Gemini, a project saved with a Gemini voice keeps a voice of the same kind, and a
line spoken by one engine is never reused for the other.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lumina.config import get_settings
from lumina.execution import dubtrack, speak


@pytest.fixture
def both_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "g-test")
    monkeypatch.setattr(settings, "openai_api_key", "o-test")


def test_nothing_speaks_without_a_key() -> None:
    assert speak.engine_for("en") is None
    assert not speak.can_speak("my")
    #: Still listed — the picker shows what it would sound like — by the preferred engine.
    assert {v.id for v in speak.voices_for("en")} >= {"coral"}
    assert {v.id for v in speak.voices_for("my")} >= {"Kore"}


@pytest.mark.usefixtures("both_keys")
def test_burmese_stays_on_gemini_and_the_rest_prefer_openai() -> None:
    assert speak.engine_for("my") == "gemini"
    for code in ("en", "ja", "ko", "zh", "th"):
        assert speak.engine_for(code) == "openai", code
    assert {v.id for v in speak.voices_for("en")} >= {"coral", "ash"}
    assert {v.id for v in speak.voices_for("my")} >= {"Kore", "Puck"}


def test_gemini_alone_still_speaks_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    assert speak.engine_for("en") == "gemini"
    assert speak.speaker("en", "coral") == "Kore"  # the first female voice, carried back


@pytest.mark.usefixtures("both_keys")
def test_a_gemini_voice_is_carried_across_by_kind() -> None:
    assert speak.speaker("en", "Kore") == "openai:coral"  # first female → first female
    assert speak.speaker("en", "Aoede") == "openai:nova"  # second female → second
    assert speak.speaker("en", "Puck") == "openai:ash"  # first male → first male
    assert speak.speaker("en", "openai:onyx") == "openai:onyx"
    assert speak.speaker("my", "Kore") == "Kore"  # Burmese names stay bare: old caches hit
    assert speak.is_voice("en", "Kore") and speak.is_voice("en", "coral")
    assert not speak.is_voice("en", "nobody")


def test_a_line_is_not_reused_across_engines(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", "g-test")
    on_gemini = dubtrack.line_key("Hello there.", voice="Kore", language="en")
    monkeypatch.setattr(settings, "openai_api_key", "o-test")
    on_openai = dubtrack.line_key("Hello there.", voice="Kore", language="en")
    assert on_gemini != on_openai
    #: Burmese did not move, so nothing cached for it is lost.
    burmese = dubtrack.line_key("မင်္ဂလာပါ", voice="Kore", language="my")
    monkeypatch.setattr(settings, "openai_api_key", "")
    assert dubtrack.line_key("မင်္ဂလာပါ", voice="Kore", language="my") == burmese


@pytest.mark.usefixtures("both_keys")
async def test_openai_returns_pcm_the_pipeline_can_use(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(200, content=b"\x01\x00" * 2400)

    real = httpx.AsyncClient

    def client(**kw: Any) -> httpx.AsyncClient:
        return real(transport=httpx.MockTransport(answer), **kw)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    pcm = await speak.say("Hi.", language="en", voice="Kore")
    assert len(pcm) == 4800
    assert seen["url"].endswith("/v1/audio/speech")
    assert b'"voice":"coral"' in seen["body"].replace(b" ", b"")
    assert b'"response_format":"pcm"' in seen["body"].replace(b" ", b"")


@pytest.mark.usefixtures("both_keys")
async def test_out_of_credit_is_not_retried_as_a_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"code": "insufficient_quota"}})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    with pytest.raises(RuntimeError, match="no credit") as caught:
        await speak.say("Hi.", language="en", voice="Kore")
    assert not speak.is_quota(caught.value)


def test_openai_rate_limit_wait_is_read() -> None:
    exc = RuntimeError("OpenAI speech 429 Rate limit reached. Please try again in 1.5s.")
    assert speak.is_quota(exc)
