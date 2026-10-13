"""The edit's arithmetic: where things in the uploads land in the finished video."""

from __future__ import annotations

import uuid

from lumina.domain.sequence import Clip, Sequence, validate

A = uuid.UUID(int=1)
B = uuid.UUID(int=2)


def seq(*clips: Clip) -> Sequence:
    return Sequence(tuple(clips))


def test_nothing_stored_is_the_whole_upload_once() -> None:
    s = Sequence.of({}, A, 10_000)
    assert s.clips == (Clip("whole", A, 0, 10_000),)
    assert s.is_whole(A, 10_000)
    assert s.total_ms == 10_000


def test_a_trim_drops_what_is_outside_it_and_shifts_the_rest() -> None:
    s = seq(Clip("c", A, 2_000, 8_000))
    assert s.place(A, 500, 1_500) == [], "said before the in-point: gone"
    assert s.place(A, 3_000, 4_000) == [(1_000, 2_000)], "shifted to the new start"
    assert s.place(A, 1_500, 2_500) == [(0, 500)], "straddling the cut keeps its kept half"
    assert not s.is_whole(A, 10_000)


def test_cutting_out_the_middle_closes_the_gap() -> None:
    s = seq(Clip("a", A, 0, 4_000), Clip("b", A, 6_000, 10_000))
    assert s.total_ms == 8_000
    assert s.place(A, 4_500, 5_500) == [], "inside the removed stretch"
    assert s.place(A, 7_000, 8_000) == [(5_000, 6_000)], "after it, two seconds earlier"
    assert s.place(A, 3_000, 7_000) == [(3_000, 4_000), (4_000, 5_000)], "both sides of a cut"


def test_combined_videos_play_one_after_another_and_keep_their_own_lines() -> None:
    s = seq(Clip("a", A, 0, 5_000), Clip("b", B, 1_000, 3_000))
    assert s.place(B, 1_500, 2_000) == [(5_500, 6_000)]
    assert s.place(A, 1_500, 2_000) == [(1_500, 2_000)], "same times, other video: not mixed up"


def test_a_moment_of_the_finished_video_names_its_clip_and_source_time() -> None:
    s = seq(Clip("a", A, 0, 5_000), Clip("b", B, 1_000, 3_000))
    hit = s.at(5_250)
    assert hit is not None
    placed, source_ms = hit
    assert (placed.clip.id, source_ms) == ("b", 1_250)
    assert s.at(7_000) is None, "past the end"


def test_reusing_a_stretch_places_its_lines_twice() -> None:
    s = seq(Clip("a", A, 0, 2_000), Clip("b", A, 0, 2_000))
    assert s.place(A, 500, 1_000) == [(500, 1_000), (2_500, 3_000)]


def test_bad_stored_clips_are_dropped_not_fatal() -> None:
    raw = {"clips": [{"id": "x"}, {"id": "y", "asset_id": str(A), "in_ms": 0, "out_ms": 50}]}
    assert Sequence.of(raw, A, 9_000).clips == (Clip("whole", A, 0, 9_000),)


def test_validation_names_what_is_wrong() -> None:
    lengths = {A: 10_000}
    assert validate([Clip("a", A, 0, 5_000)], lengths) is None
    assert validate([], lengths) == "the video cannot be empty"
    assert "past the end" in (validate([Clip("a", A, 0, 20_000)], lengths) or "")
    assert "not one of" in (validate([Clip("a", B, 0, 1_000)], lengths) or "")
    assert "too short" in (validate([Clip("a", A, 0, 40)], lengths) or "")
    assert "share an id" in (
        validate([Clip("a", A, 0, 1_000), Clip("a", A, 1_000, 2_000)], lengths) or ""
    )
