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
    line = groq._lines([TURN], TURN_WORDS)[0]
    assert [w.text for w in line.words] == [
        "All", "right,", "thank", "you.", "And", "we,", '"NASA",', "echo", "it.",
    ]  # fmt: skip
    assert (line.words[0].start_ms, line.words[-1].end_ms) == (383_440, 387_700)
    #: Joined again, they are the line.
    assert " ".join(w.text for w in line.words) == TURN["text"].strip()


def test_a_whisper_line_cut_where_a_second_speaker_starts_keeps_its_punctuation() -> None:
    line = groq._lines([TURN], TURN_WORDS)[0]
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
    line = groq._lines([seg], [{"word": w, "start": a, "end": a + 0.1} for w, a in words])[0]
    assert line.words == ()
    #: The start still comes from the first word.
    assert line.start_ms == 383_440


def test_words_go_to_the_line_that_spells_them_whatever_their_times() -> None:
    """Whisper's word and segment times disagree: "Well," is timed before its segment begins,
    and "I" before the word ahead of it. Taken by time, both lines lost their words."""
    segments = [
        {"text": " for an extra check-up.", "start": 0.0, "end": 2.0},
        {"text": " Well, to be sure, I did not say it.", "start": 2.0, "end": 4.6},
        {"text": " I said no.", "start": 4.6, "end": 6.9},
    ]
    words = [
        {"word": w, "start": a, "end": a + 0.2}
        for w, a in [
            ("for", 0.1), ("an", 0.3), ("extra", 0.6), ("check-up.", 1.0),
            ("Well,", 1.7), ("to", 2.06), ("be", 2.38), ("sure,", 2.5), ("I", 2.72),
            ("did", 2.9), ("not", 3.1), ("say", 3.4), ("it.", 4.44),
            ("I", 4.1), ("said", 4.68), ("no.", 4.96),
        ]
    ]  # fmt: skip
    lines = groq._lines(segments, words)
    assert [[w.text for w in s.words] for s in lines] == [
        ["for", "an", "extra", "check-up."],
        ["Well,", "to", "be", "sure,", "I", "did", "not", "say", "it."],
        ["I", "said", "no."],
    ]
    #: Inside its line and in order: "Well," from the segment's start, "I" from the line's.
    assert lines[1].words[0].start_ms == 2_000
    assert lines[2].words[0].start_ms == lines[2].start_ms == 4_600
    assert all(
        a.start_ms <= b.start_ms for s in lines for a, b in zip(s.words, s.words[1:], strict=False)
    )


def test_a_line_spelled_another_way_is_skipped_and_the_next_still_found() -> None:
    segments = [
        {"text": " We left on the 14th.", "start": 0.0, "end": 2.0},
        {"text": " Thank you.", "start": 2.0, "end": 3.0},
    ]
    words = [
        {"word": w, "start": a, "end": a + 0.2}
        for w, a in [("We", 0.1), ("left", 0.3), ("on", 0.6), ("the", 0.8), ("fourteenth.", 1.0),
                     ("Thank", 2.1), ("you.", 2.4)]
    ]  # fmt: skip
    first, second = groq._lines(segments, words)
    assert first.words == () and first.start_ms == 100
    assert [w.text for w in second.words] == ["Thank", "you."]


def test_after_a_long_line_spelled_another_way_the_lines_after_it_keep_their_words() -> None:
    """The search goes on from where that line's words should have ended: once it waited
    where the last line found had ended, and every line after a long mismatch lost its words."""
    said = " ".join(["today I 100 percent"] * 20)
    spoken = " ".join(["today I'm 100 percent"] * 20).split()
    segments = [
        {"text": " " + said, "start": 0.0, "end": 60.0},
        {"text": " Felt better.", "start": 60.0, "end": 61.0},
        {"text": " Thank you.", "start": 61.0, "end": 62.0},
    ]
    words = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate(spoken)]
    words += [
        {"word": w, "start": a, "end": a + 0.3}
        for w, a in [("Felt", 60.1), ("better.", 60.5), ("Thank", 61.1), ("you.", 61.5)]
    ]
    lines = groq._lines(segments, words)
    assert [[w.text for w in s.words] for s in lines] == [
        [],
        ["Felt", "better."],
        ["Thank", "you."],
    ]
