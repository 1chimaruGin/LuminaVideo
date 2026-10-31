"""What every transcription engine shares: a long recording heard a piece at a time, and a
request tried again only when trying again can help."""

from __future__ import annotations

import wave
from pathlib import Path
from typing import ClassVar

import httpx
import numpy as np
import pytest

from lumina.platform.ai import hearing
from lumina.transcript.lines import Heard, Segment
from lumina.transcript.speech import SAMPLE_RATE


def _speech_wav(path: Path, seconds: int) -> Path:
    """A second of tone, then a second of silence, over and over: a recording with a pause
    every other second for the cuts to land on."""
    t = np.arange(SAMPLE_RATE) / SAMPLE_RATE
    said = (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype(np.int16)
    quiet = np.zeros(SAMPLE_RATE, dtype=np.int16)
    samples = np.concatenate([said if i % 2 == 0 else quiet for i in range(seconds)])
    with wave.open(str(path), "wb") as sink:
        sink.setnchannels(1)
        sink.setsampwidth(2)
        sink.setframerate(SAMPLE_RATE)
        sink.writeframes(samples.tobytes())
    return path


class _Limited:
    """An engine that takes four seconds a request, and hears one line at the start of each."""

    name = "limited"
    hears: ClassVar[hearing.Hears] = hearing.Hears(
        timing="lines", detects=False, runs="hosted", longest_s=4
    )

    def __init__(self) -> None:
        self.sent: list[int] = []

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        with wave.open(str(audio), "rb") as handle:
            self.sent.append(handle.getnframes() * 1000 // handle.getframerate())
        return Heard(lines=(Segment(f"piece {len(self.sent)}", 100, 500),))


async def test_a_recording_longer_than_an_engine_takes_is_heard_a_piece_at_a_time(tmp_path):
    """Each piece fits the engine's limit, and what it heard is put back where in the video
    the piece was cut from — not stacked at the start."""
    engine = _Limited()
    audio = _speech_wav(tmp_path / "long.wav", seconds=11)

    heard = await hearing.heard(engine, audio, language="en", duration_ms=11_000)

    assert len(engine.sent) >= 3 and all(ms <= 4_000 for ms in engine.sent)
    starts = [s.start_ms for s in heard.lines]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)
    assert starts[0] == 100 and starts[-1] > 4_000, "later pieces are moved later"
    assert sum(engine.sent) == 11_000, "every moment of the recording is heard once"


async def test_a_recording_an_engine_takes_whole_is_sent_whole(tmp_path):
    engine = _Limited()
    audio = _speech_wav(tmp_path / "short.wav", seconds=3)
    heard = await hearing.heard(engine, audio, language="en", duration_ms=3_000)
    assert engine.sent == [3_000]
    assert [s.start_ms for s in heard.lines] == [100]


# ------------------------------------------------------------------ trying a request again


@pytest.fixture
def waits(monkeypatch) -> list[float]:
    """The pauses `sent` takes, recorded instead of slept."""
    taken: list[float] = []

    async def sleep(seconds: float) -> None:
        taken.append(seconds)

    monkeypatch.setattr(hearing.asyncio, "sleep", sleep)
    return taken


def _replies(*answers: httpx.Response | Exception):
    """A `send` that answers with each of these in turn, and counts how often it was asked."""
    asked = {"times": 0}

    async def send() -> httpx.Response:
        answer = answers[asked["times"]]
        asked["times"] += 1
        if isinstance(answer, Exception):
            raise answer
        return answer

    return send, asked


def _reply(status: int, text: str = "", headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(
        status,
        text=text,
        headers=headers,
        request=httpx.Request("POST", "https://engine.example/v1/listen"),
    )


async def test_a_server_failure_is_tried_again_after_a_pause(waits):
    send, asked = _replies(_reply(503), httpx.ConnectError("dropped"), _reply(200, "{}"))
    reply = await hearing.sent(send, engine="test")
    assert reply.status_code == 200 and asked["times"] == 3
    assert waits == list(hearing.BACKOFF_S)


async def test_too_many_requests_waits_as_long_as_the_service_says(waits):
    send, _ = _replies(_reply(429, headers={"retry-after": "7"}), _reply(200, "{}"))
    await hearing.sent(send, engine="test")
    assert waits == [7.0]


async def test_a_wait_longer_than_a_moment_is_not_waited_out_here(waits):
    """An hour's wait is an allowance used up, not a crowd: the job's own retry has it."""
    send, asked = _replies(_reply(429, headers={"retry-after": "3600"}))
    with pytest.raises(httpx.HTTPStatusError):
        await hearing.sent(send, engine="test")
    assert asked["times"] == 1 and waits == []


async def test_a_spent_allowance_is_never_tried_again(waits):
    """It answers the same way every time — and says so, for the failure's wording."""
    from lumina.platform import failures

    send, asked = _replies(_reply(429, "Your project has exceeded its monthly spending cap."))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        await hearing.sent(send, engine="test")
    assert asked["times"] == 1 and waits == []
    assert not failures.transient(caught.value), "the job is not retried either"


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413])
async def test_a_rejected_request_is_never_tried_again(waits, status):
    send, asked = _replies(_reply(status, "no"))
    with pytest.raises(httpx.HTTPStatusError):
        await hearing.sent(send, engine="test")
    assert asked["times"] == 1 and waits == []


async def test_a_server_that_keeps_failing_says_so_after_the_last_try(waits):
    send, asked = _replies(*[_reply(502, "bad gateway")] * hearing.TRIES)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        await hearing.sent(send, engine="test")
    assert asked["times"] == hearing.TRIES
    assert "bad gateway" in str(caught.value), "the provider's words, for the log"
