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
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.vendors import groq
from lumina.transcript.lines import cut_before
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
    assert all(not s.words for s in heard.lines)


#: One English segment where a second person starts mid-line, as Whisper returns it: the
#: segment written with punctuation, its words without.
TURN = {"text": ' All right, thank you. And we, "NASA", echo it.', "start": 383.2, "end": 387.7}
TURN_WORDS = [
    {"word": w, "start": a, "end": b}
    for w, a, b in [
        ("All", 383.44, 383.6),
        ("right", 383.6, 383.9),
        ("thank", 383.9, 384.1),
        ("you", 384.1, 384.22),
        ("And", 384.3, 384.5),
        ("we", 384.5, 384.7),
        ("NASA", 384.9, 385.4),
        ("echo", 386.1, 386.6),
        ("it", 386.6, 387.7),
    ]
]


def test_a_line_keeps_its_words_written_as_the_line_writes_them() -> None:
    line = groq._started(TURN, TURN_WORDS)
    assert [w.text for w in line.words] == [
        "All", "right,", "thank", "you.", "And", "we,", '"NASA",', "echo", "it.",
    ]  # fmt: skip
    assert (line.words[0].start_ms, line.words[-1].end_ms) == (383_440, 387_700)
    #: Joined again, they are the line.
    assert " ".join(w.text for w in line.words) == TURN["text"].strip()


def test_a_whisper_line_cut_where_a_second_speaker_starts_keeps_its_punctuation() -> None:
    line = groq._started(TURN, TURN_WORDS)
    first, second = cut_before(line, 4, get_pack("en"))
    assert (first.text, second.text) == ("All right, thank you.", 'And we, "NASA", echo it.')
    assert second.start_ms == 384_300


async def test_chinese_words_are_kept_on_their_lines(monkeypatch, wav) -> None:
    heard, _ = await _heard(monkeypatch, wav, {"segments": SEGMENTS, "words": WORDS})
    assert [[(w.text, w.start_ms) for w in s.words] for s in heard.lines] == [
        [("你", 120), ("回来了", 300)],
        [("什么", 6_980)],
    ]


@pytest.mark.parametrize(
    "words",
    [
        #: A word the line does not have.
        [("All", 383.44), ("right", 383.6), ("thanks", 383.9)],
        #: The line goes on past the last word.
        [("All", 383.44), ("right", 383.6)],
    ],
)
def test_words_that_do_not_spell_the_line_are_not_kept(words) -> None:
    seg = {"text": "All right, thank you.", "start": 383.2, "end": 384.3}
    line = groq._started(seg, [{"word": w, "start": a, "end": a + 0.1} for w, a in words])
    assert line.words == ()
    #: The start still comes from the first word.
    assert line.start_ms == 383_440
