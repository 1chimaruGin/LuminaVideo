"""Whisper's lines start when their first word is said, not when the pause before it began.

A Whisper segment starts where the one before it ended. On a Chinese drama that put subtitles
0.39 s early at the median and over a second early on one line in six, worst on a short reply
after a pause. The words, asked for in the same request, start where the speech does. The
API's reply is stood in for, in the shape it documents; nothing here touches the network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lumina.config import get_settings
from lumina.platform.ai.vendors import groq
from tests.execution.test_engine_contract import _http

#: Two segments, the second starting at the end of the first — with a pause before "什么".
SEGMENTS = [
    {"text": "你回来了", "start": 0.0, "end": 1.6, "no_speech_prob": 0.01},
    {"text": "什么", "start": 1.6, "end": 7.2, "no_speech_prob": 0.01},
]
WORDS = [
    {"word": "你", "start": 0.12, "end": 0.3},
    {"word": "回来了", "start": 0.3, "end": 1.5},
    {"word": "什么", "start": 6.98, "end": 7.2},
]


@pytest.fixture
def wav(tmp_path: Path) -> Path:
    path = tmp_path / "speech.wav"
    path.write_bytes(b"RIFF....WAVE")
    return path


async def _heard(monkeypatch: pytest.MonkeyPatch, wav: Path, reply: dict[str, Any]):
    monkeypatch.setattr(get_settings(), "groq_api_key", "gsk-test")
    seen = _http(monkeypatch, reply)
    heard = await groq.HostedWhisper().hear(wav, language="zh", duration_ms=8_000)
    return heard, seen


async def test_a_line_starts_at_its_first_word(monkeypatch, wav) -> None:
    heard, seen = await _heard(monkeypatch, wav, {"segments": SEGMENTS, "words": WORDS})
    assert [(s.text, s.start_ms, s.end_ms) for s in heard.lines] == [
        ("你回来了", 120, 1_600),
        #: Not at 1.6 s, five seconds before anyone says it.
        ("什么", 6_980, 7_200),
    ]
    assert seen["data"]["timestamp_granularities[]"] == ["segment", "word"]


async def test_without_words_a_line_keeps_its_segments_start(monkeypatch, wav) -> None:
    heard, _ = await _heard(monkeypatch, wav, {"segments": SEGMENTS})
    assert [(s.start_ms, s.end_ms) for s in heard.lines] == [(0, 1_600), (1_600, 7_200)]
