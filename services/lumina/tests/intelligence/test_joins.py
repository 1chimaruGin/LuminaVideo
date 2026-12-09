"""Pieces of one sentence joined as they are translated: what the translator is shown, and
which joins are held to (`intelligence.joins`, `transcript.lines.at_sentences`)."""

from __future__ import annotations

from lumina.intelligence import joins, translate
from lumina.intelligence.languages import get_pack
from lumina.transcript.lines import at_sentences


def test_a_join_into_a_new_speakers_line_is_refused() -> None:
    windows = [(588_480, 590_640), (590_720, 591_300)]
    out = ["ဒုတိယတစ်ထည် မမြင်ချင်ဘူး၊ စိတ်ချပါ။", ""]

    runs, refused = joins.runs(out, windows, "my", turns=[False, True])
    assert runs == [] and refused == [0, 1], "asked again line by line"

    runs, refused = joins.runs(out, windows, "my")
    assert runs == [[0, 1]] and refused == [], "the same join, with no turn marked, stands"


def test_a_join_past_a_sentences_end_is_refused() -> None:
    """A remark about a couple ran on into the attendant's directions to their room — "两口 /
    子倒是挺登 / 对。/ 三楼…" joined as one (27 November). A run is one sentence: joined up
    to its full stop, never past it. No pause between them, so that is all that refuses it."""
    windows = [(0, 500), (550, 1_200), (1_250, 1_500), (1_550, 3_000)]
    said = ["两口", "子倒是挺登", "对。", "三楼三零二水房在走廊尽头"]

    whole = ["လင်မယား နှစ်ယောက်ကတော့ လိုက်ဖက်တာပဲ။ သုံးထပ်…", "", "", ""]
    runs, refused = joins.runs(whole, windows, "my", said=said, source="zh")
    assert runs == [] and refused == [0, 1, 2, 3], "past 对。 — asked again line by line"

    to_the_stop = ["လင်မယား နှစ်ယောက်ကတော့ လိုက်ဖက်တာပဲ။", "", "", "သုံးထပ်…"]
    runs, refused = joins.runs(to_the_stop, windows, "my", said=said, source="zh")
    assert runs == [[0, 1, 2], [3]] and refused == [], "up to the full stop, it stands"


def test_a_heard_line_is_cut_after_a_sentence_end_inside_it() -> None:
    """The engine heard "对。三楼…" as one piece: the end of one sentence and the start of the
    next. Cut there by the words' timing, so the joining puts each part with its own sentence.
    A full stop at the very end, or alone after the words, cuts nothing."""
    piece = {
        "text": "对。三楼跑。",
        "start_ms": 1000,
        "duration_ms": 900,
        "turn": True,
        "words": [
            ["对。", 1000, 1200],
            ["三", 1210, 1300],
            ["楼", 1450, 1500],
            ["跑。", 1600, 1800],
        ],
    }
    first, second = at_sentences([piece], get_pack("zh"))
    assert (first["text"], first["start_ms"], first["duration_ms"]) == ("对。", 1000, 200)
    assert (second["text"], second["start_ms"], second["duration_ms"]) == ("三楼跑。", 1210, 690)
    assert first["turn"] is True and "turn" not in second, "a new speaker's mark stays on the first"

    ending = {
        "text": "好。",
        "start_ms": 0,
        "duration_ms": 110,
        "words": [["好", 0, 100], ["。", 100, 110]],
    }
    no_words = {"text": "对。三楼。", "start_ms": 0, "duration_ms": 500}
    assert at_sentences([ending, no_words], get_pack("zh")) == [ending, no_words]


def test_a_new_speakers_line_is_shown_as_one() -> None:
    asked = translate._ask_text(
        ["我不希望在大院里看见第二件重样的", "放心。"],
        source="zh",
        target="my",
        keep=(),
        insist=None,
        whole=False,
        windows=[(588_480, 590_640), (590_720, 591_300)],
        turns=[False, True],
    )
    assert f"2. [590.7 to 591.3 s] {joins.NEW_SPEAKER} 放心。" in asked
    assert "1. [588.5 to 590.6 s] 我不希望" in asked
    assert translate._TIMED.sub("", f"[590.7 to 591.3 s] {joins.NEW_SPEAKER} စိတ်ချပါ") == ("စိတ်ချပါ")
