"""The tariff: per task, per minute past the included two, and the same number the page shows."""

from __future__ import annotations

from lumina.intelligence.pricing import (
    DRAFT,
    EXPORT,
    EXPORT_PER_MINUTE,
    FIND_MOMENTS,
    INCLUDED_MS,
    LISTEN_PER_MINUTE,
    RECAP_PER_MINUTE,
    SCENE_FINISH,
    TRANSLATE_PER_MINUTE,
    VOICE_PER_MINUTE,
    WRITE_SCRIPT,
    beyond_included,
    export_price,
    listen_price,
    recap_price,
    translate_price,
    voice_at_draft,
    voice_price,
)


def test_the_numbers_are_the_ones_on_the_pricing_page() -> None:
    assert INCLUDED_MS == 120_000
    assert (int(LISTEN_PER_MINUTE), int(TRANSLATE_PER_MINUTE), int(VOICE_PER_MINUTE)) == (1, 1, 12)
    assert (int(EXPORT), int(EXPORT_PER_MINUTE)) == (2, 1)
    assert (int(FIND_MOMENTS), int(WRITE_SCRIPT), int(DRAFT), int(SCENE_FINISH)) == (3, 3, 5, 15)


def test_the_first_two_minutes_are_included_then_every_started_minute_counts() -> None:
    assert [beyond_included(ms) for ms in (0, 60_000, 120_000)] == [0, 0, 0]
    assert beyond_included(120_001) == 1
    assert beyond_included(180_000) == 1
    assert beyond_included(180_001) == 2
    assert beyond_included(3_600_000) == 58


def test_a_short_costs_what_it_always_did_and_an_hour_pays_by_the_minute() -> None:
    assert int(listen_price(90_000)) == 0
    assert int(export_price(90_000)) == 2
    hour = 3_600_000
    assert int(listen_price(hour)) == 58
    assert int(translate_price(hour)) == 58
    assert int(export_price(hour)) == 2 + 58


def test_voice_is_charged_per_started_minute_and_never_nothing() -> None:
    assert int(voice_price(0)) == 12
    assert int(voice_price(59_999)) == 12
    assert int(voice_price(60_000)) == 12
    assert int(voice_price(60_001)) == 24


def test_a_recap_is_charged_from_its_first_minute() -> None:
    """A model reads every minute of it, frames and all — unlike listening, there is no
    included stretch the model does not cost on."""
    assert int(RECAP_PER_MINUTE) == 2
    assert int(recap_price(0)) == 2
    assert int(recap_price(60_000)) == 2
    assert int(recap_price(60_001)) == 4
    assert int(recap_price(120 * 60_000)) == 240


def test_a_recap_is_voiced_when_asked_so_its_draft_quotes_no_voice() -> None:
    assert int(voice_at_draft("recap", 61_000)) == 0


def test_only_lanes_that_speak_at_draft_carry_narration_in_the_quote() -> None:
    """Explainer narrates its draft; a dub is voiced only when asked, so its draft quotes none."""
    assert int(voice_at_draft("explainer", 61_000)) == 24
    assert int(voice_at_draft("dub", 61_000)) == 0
    assert int(voice_at_draft("subtitle_only", 61_000)) == 0
