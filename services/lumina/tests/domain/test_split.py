"""Where a long video is cut into episodes: in a pause, on a keyframe, near where it was aimed.

The screen keeps a copy of these rules (`apps/web/src/app/split.ts`); its tests pin the same
answers as these, case for case.
"""

from __future__ import annotations

import pytest

from lumina.domain.split import (
    MIN_EPISODE_MS,
    Span,
    default_name,
    episodes,
    pauses_between,
    place,
    snap,
    started_early,
    suggest,
)

#: A keyframe every two seconds, for ten minutes.
EVERY_2S = list(range(0, 600_000, 2_000))


def test_snap_is_the_nearest_keyframe_and_the_earlier_one_on_a_tie() -> None:
    assert snap(4_900, [0, 2_000, 4_000, 6_000]) == 4_000
    assert snap(5_100, [0, 2_000, 4_000, 6_000]) == 6_000
    assert snap(5_000, [0, 2_000, 4_000, 6_000]) == 4_000
    assert snap(99_000, [0, 2_000]) == 2_000
    assert snap(1_234, []) == 1_234


def test_pauses_are_the_quiet_around_and_between_speech_long_enough_to_count() -> None:
    speech = [(1_000, 5_000), (5_200, 9_000), (10_000, 14_000)]
    assert pauses_between(speech, 15_000, least_ms=400) == [
        [0, 1_000],
        [9_000, 10_000],
        [14_000, 15_000],
    ]


def test_no_speech_means_no_pauses_not_one_pause_the_length_of_the_video() -> None:
    assert pauses_between([], 600_000, least_ms=400) == []


def test_a_cut_goes_on_a_keyframe_inside_the_pause_near_its_target() -> None:
    #: Aimed at 5:00; a 3 s pause from 4:50 to 4:53 is the only quiet within a minute.
    assert place(300_000, [[290_000, 293_000]], EVERY_2S) == 292_000


def test_a_longer_pause_wins_over_a_nearer_short_one() -> None:
    #: A breath at 5:01 and a real pause at 5:30 — the cut takes the real pause, on the
    #: keyframe clear of the speech either side of it, not the one on its edge at 5:30.
    pauses = [[300_900, 301_500], [330_000, 334_000]]
    assert place(300_000, pauses, EVERY_2S) == 332_000


def test_pauses_past_good_length_are_equal_so_the_nearer_wins() -> None:
    pauses = [[250_000, 262_000], [296_000, 299_000]]
    assert place(300_000, pauses, EVERY_2S) == 298_000


def test_inside_a_long_pause_the_cut_stays_near_the_target_and_clear_of_speech() -> None:
    #: Ninety seconds of music with nobody speaking, the target in the middle of it.
    assert place(300_000, [[250_000, 340_000]], EVERY_2S) == 300_000
    #: The target past the end of the pause: as near as it can, half a second inside it.
    assert place(345_000, [[250_000, 340_000]], EVERY_2S) == 338_000


def test_a_pause_with_no_keyframe_in_it_still_pulls_the_cut_to_the_nearest_keyframe() -> None:
    sparse = list(range(0, 600_000, 10_000))
    assert place(300_000, [[312_000, 313_000]], sparse) == 310_000


def test_with_no_pause_within_reach_the_cut_is_the_keyframe_nearest_the_target() -> None:
    assert place(300_500, [[10_000, 12_000]], EVERY_2S) == 300_000


def test_about_ten_minutes_shares_the_video_evenly() -> None:
    #: 24 minutes in "about ten-minute" episodes: two of 12, not 10, 10 and 4.
    cuts = suggest(1_440_000, [], list(range(0, 1_440_000, 1_000)), every_ms=600_000)
    assert cuts == [720_000]


def test_halfway_rounds_up_as_the_screen_does() -> None:
    #: 25 minutes is two and a half ten-minute episodes: three, as `Math.round` makes it.
    cuts = suggest(1_500_000, [], list(range(0, 1_500_000, 1_000)), every_ms=600_000)
    assert cuts == [500_000, 1_000_000]


def test_parts_asks_for_that_many_episodes() -> None:
    cuts = suggest(900_000, [], list(range(0, 900_000, 1_000)), parts=3)
    assert cuts == [300_000, 600_000]


def test_suggest_never_makes_an_episode_shorter_than_the_least() -> None:
    cuts = suggest(35_000, [], [0, 5_000, 30_000], parts=3)
    spans = episodes(cuts, 35_000)
    assert all(s.ms >= MIN_EPISODE_MS for s in spans)


def test_a_cut_moves_at_most_a_quarter_of_an_episode_to_find_a_pause() -> None:
    #: Forty seconds in three parts, one pause from 18 to 22 s: both cuts were pulled to it,
    #: and the second dropped. Each now stays near its own third.
    cuts = suggest(40_000, [[18_000, 22_000]], list(range(0, 40_000, 1_000)), parts=3)
    assert cuts == [13_000, 27_000]


def test_suggest_needs_a_length_or_a_count() -> None:
    with pytest.raises(ValueError):
        suggest(600_000, [], EVERY_2S)


def test_episodes_run_from_start_to_end_between_the_cuts() -> None:
    assert episodes([300_000, 120_000, 300_000, -5, 900_000], 600_000) == [
        Span(0, 120_000),
        Span(120_000, 300_000),
        Span(300_000, 600_000),
    ]


def test_an_episode_too_short_is_refused_not_merged() -> None:
    with pytest.raises(ValueError, match="at least 10 s"):
        episodes([100_000, 105_000], 600_000)


def test_episodes_are_named_from_one() -> None:
    assert default_name(0) == "Episode 1"
    assert default_name(11) == "Episode 12"


def test_an_episode_is_early_only_when_more_than_a_second_too_long() -> None:
    assert not started_early(600_000, 600_040), "a copy ends a frame or so late"
    assert not started_early(600_000, 601_000)
    assert started_early(600_000, 602_600), "2.6 s early, as on an open-GOP file"
