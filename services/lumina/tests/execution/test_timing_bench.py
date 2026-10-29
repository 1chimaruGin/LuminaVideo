"""Scoring where subtitles land, against a subtitle file a person timed."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from lumina.transcript.lines import Segment

_spec = importlib.util.spec_from_file_location(
    "timing_bench", Path(__file__).parents[2] / "scripts" / "timing_bench.py"
)
assert _spec and _spec.loader
bench = importlib.util.module_from_spec(_spec)
sys.modules["timing_bench"] = bench
_spec.loader.exec_module(bench)

REFERENCE = [Segment("one", 1_000, 2_000), Segment("two", 3_500, 2_000)]


def test_matching_lines_score_their_edge_error() -> None:
    s = bench.score([Segment("one", 1_100, 1_850), Segment("two", 3_450, 2_100)], REFERENCE)
    assert (s.start_median, s.end_median) == (75.0, 50.0)
    assert (s.mid_cuts, s.run_ons, s.matched) == (0, 0, 2)


def test_a_sentence_split_in_two_is_a_mid_sentence_cut() -> None:
    heard = [Segment("o", 1_000, 1_000), Segment("ne", 2_000, 1_000), Segment("two", 3_500, 2_000)]
    assert bench.score(heard, REFERENCE).mid_cuts == 1


def test_two_things_shown_as_one_is_a_run_on() -> None:
    assert bench.score([Segment("one two", 1_000, 4_500)], REFERENCE).run_ons == 1


def test_the_result_is_written_as_srt() -> None:
    assert bench.to_srt([Segment("hi", 3_723_004, 1_000)]) == (
        "1\n01:02:03,004 --> 01:02:04,004\nhi\n"
    )
