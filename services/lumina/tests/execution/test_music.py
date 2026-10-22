"""Music made by Lyria: what it is asked for, and what it answers."""

from __future__ import annotations

import base64

import httpx
import pytest

from lumina.config import get_settings
from lumina.execution import music


def test_the_kind_of_video_sets_the_mood_and_it_is_always_instrumental() -> None:
    horror = music.prompt_for("horror", "dark")
    assert "drone" in horror and "suspenseful" in horror
    assert "no vocals" in horror
    assert music.prompt_for("something new", None).startswith(music.DEFAULT_MOOD)
    assert "no vocals" in music.from_mood("lofi beats")


_REAL_CLIENT = httpx.AsyncClient


def _client_answering(response: httpx.Response, seen: list[httpx.Request]):
    real = _REAL_CLIENT

    def make(*args, **kwargs):
        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return response

        return real(transport=httpx.MockTransport(handler))

    return make


async def test_the_music_is_the_audio_part_of_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    mp3 = b"ID3fake-mp3"
    seen: list[httpx.Request] = []
    answer = httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "<instrumental>"},
                            {
                                "inlineData": {
                                    "mimeType": "audio/mpeg",
                                    "data": base64.b64encode(mp3).decode(),
                                }
                            },
                        ]
                    }
                }
            ]
        },
    )
    monkeypatch.setattr(music.httpx, "AsyncClient", _client_answering(answer, seen))
    assert await music.compose("calm piano") == mp3
    assert seen[0].url.path.endswith(f"{get_settings().music_model}:generateContent")
    assert seen[0].headers["x-goog-api-key"] == "g-test"


async def test_a_busy_lyria_is_retried_and_a_refusal_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    monkeypatch.setattr(music.httpx, "AsyncClient", _client_answering(httpx.Response(429), []))
    with pytest.raises(RuntimeError, match="429"):
        await music.compose("x")
    no_audio = httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "no"}]}}]})
    monkeypatch.setattr(music.httpx, "AsyncClient", _client_answering(no_audio, []))
    with pytest.raises(music.MusicError):
        await music.compose("x")


async def test_no_key_no_music(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    with pytest.raises(music.MusicError, match="Gemini key"):
        await music.compose("x")


def test_a_busy_or_empty_lyria_is_tried_again_and_a_refusal_is_not() -> None:
    from lumina.platform.failures import transient

    assert transient(RuntimeError("Lyria music 429 busy; try again in 10s"))
    assert transient(RuntimeError("Lyria music 503 overloaded"))
    assert transient(music.EmptyMusicError("Lyria answered without music. Try again."))
    assert not transient(music.MusicError("Lyria music 400 bad prompt"))
