"""Captions on one row: a line longer than a row shown in pieces, one after another.

A line is cut for two rows when it is heard, and the translator breaks a long one with a
newline. A creator who wants one row on screen gets the same line in pieces instead, each
while its own words are said — so these hold the pieces to one row, to the line's own time,
to the places a reader pauses, and to a space wherever two rows become one.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

from lumina.execution.compose import captions as c
from lumina.intelligence.languages import get_pack
from lumina.transcript.lines import seen

#: A Burmese translation as the translator breaks it: two rows, at a pause between phrases.
TWO_ROWS_MY = "ဒါကမတူဘူးလေ၊ ဓားနဲ့သေနတ်က သက်မဲ့ပစ္စည်း၊\nရှင်က လူသားပဲ။ သေနတ်ကောင်းဖို့က ကိုင်တဲ့သူပေါ်မူတည်တာပေါ့။"
LONG_ZH = "如果你今天不去的话，我们明天就要一起去城里买东西了。好吗？"  # noqa: RUF001
LONG_EN = (
    "I told you yesterday that we would go into town together, and you said you were "
    "too tired to come along."
)


def _rows(text: str, code: str, start: int = 1000, end: int = 7000) -> list[tuple[str, int, int]]:
    return c.row_text(text, start, end, get_pack(code))


def test_every_piece_fits_on_one_row() -> None:
    for code, text in (("my", TWO_ROWS_MY), ("zh", LONG_ZH), ("en", LONG_EN)):
        budget = get_pack(code).typography.line_chars
        pieces = _rows(text, code)
        assert len(pieces) > 1, code
        for piece, _, _ in pieces:
            assert seen(piece) <= budget, (code, piece)


def test_the_pieces_fill_the_line_s_window_in_order_with_no_gap() -> None:
    for code, text in (("my", TWO_ROWS_MY), ("zh", LONG_ZH), ("en", LONG_EN)):
        pieces = _rows(text, code)
        assert pieces[0][1] == 1000 and pieces[-1][2] == 7000
        for (_, _, end), (_, start, _) in pairwise(pieces):
            assert end == start


def test_a_line_already_in_two_rows_is_cut_where_its_rows_break() -> None:
    first, second = (text for text, _, _ in _rows(TWO_ROWS_MY, "my"))
    assert first == "ဒါကမတူဘူးလေ၊ ဓားနဲ့သေနတ်က သက်မဲ့ပစ္စည်း၊"
    assert second == "ရှင်က လူသားပဲ။ သေနတ်ကောင်းဖို့က ကိုင်တဲ့သူပေါ်မူတည်တာပေါ့။"


def test_a_long_line_is_cut_where_a_reader_pauses() -> None:
    pieces = [text for text, _, _ in _rows(LONG_ZH, "zh")]
    assert pieces[0] == "如果你今天不去的话，"  # noqa: RUF001
    assert "".join(pieces) == LONG_ZH


def test_rows_that_fit_together_become_one_row_with_a_space_where_they_broke() -> None:
    """The break was the writer's pause: on one row it is a space, never nothing."""
    assert _rows("ဘာကျန်သေးလဲ၊\nမြန်မြန်သွား။", "my") == [("ဘာကျန်သေးလဲ၊ မြန်မြန်သွား။", 1000, 7000)]


def test_a_short_line_is_left_whole() -> None:
    assert _rows("See you tomorrow.", "en") == [("See you tomorrow.", 1000, 7000)]


def test_each_piece_is_timed_by_the_words_in_it() -> None:
    """Each piece is on screen while its own words are said — the units keep the times
    `word_timings` gave them, measured from the piece's start."""
    line = c.word_timings(LONG_EN, 0, 6000, get_pack("en"))
    pieces = c.one_row(line, get_pack("en"))
    assert [w for p in pieces for w, _ in p.words] == [w for w, _ in line.words]
    #: Every unit lands at the moment it had in the whole line.
    placed = [p.start_ms + offset for p in pieces for _, offset in p.words]
    assert placed == [offset for _, offset in line.words]


def test_a_row_is_as_wide_as_the_caption_box_holds_at_its_size() -> None:
    """Measured from the box and the script's width per character, not the reading norm: a
    Burmese row of 30 characters is twice what a 9:16 caption box holds at the default size,
    so a "one row" piece wrapped onto two."""
    burmese = c.row_chars(1080, 1920, language="my")
    assert burmese < get_pack("my").typography.line_chars
    assert c.row_chars(1080, 1920, language="my", scale=2.0) < burmese, "bigger, fewer"
    assert c.row_chars(1080, 1920, language="my", box=0.96) > burmese, "wider, more"
    assert c.row_chars(1920, 1080, language="en") > c.row_chars(1080, 1920, language="en")


def test_a_piece_never_opens_on_punctuation() -> None:
    """The full stop stays with the words it ends."""
    zh = get_pack("zh")
    row = c.row_chars(1080, 1920, language="zh")
    pieces = c.one_row(c.word_timings(LONG_ZH, 0, 6000, zh), zh, row=row)
    assert len(pieces) > 1
    for p in pieces:
        assert p.text[0] not in "，。？！、", p.text  # noqa: RUF001


def test_pieces_are_as_full_as_their_row_allows() -> None:
    """Full rather than even: pieces cut to equal shares came out at a third of a row and on
    screen too briefly to read. The first Burmese piece takes both phrases that fit."""
    my = get_pack("my")
    row = c.row_chars(1080, 1920, language="my")
    first = c.one_row(c.word_timings(TWO_ROWS_MY, 0, 6000, my), my, row=row)[0]
    assert first.text == "ဒါကမတူဘူးလေ၊ ဓားနဲ့သေနတ်က"
    en = get_pack("en")
    row = c.row_chars(1080, 1920, language="en")
    pieces = c.one_row(c.word_timings(LONG_EN, 0, 6000, en), en, row=row)
    assert all(seen(p.text) * 2 >= row for p in pieces[:-1])


def test_a_secondary_track_is_shared_out_under_the_pieces() -> None:
    line = replace(c.word_timings(LONG_ZH, 0, 6000, get_pack("zh")), also=[("my", TWO_ROWS_MY)])
    pieces = c.one_row(line, get_pack("zh"))
    under = [p.also[0][1] for p in pieces]
    assert all(code == "my" for p in pieces for code, _ in p.also)
    assert " ".join(u for u in under if u) == TWO_ROWS_MY.replace("\n", " ")
