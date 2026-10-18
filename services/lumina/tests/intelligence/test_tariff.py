"""The tariff: flat, promised, and the same number the page shows."""

from __future__ import annotations

from lumina.intelligence.pricing import (
    DRAFT,
    EXPORT,
    SCENE_FINISH,
    VOICE_PER_MINUTE,
    voice_at_draft,
    voice_price,
)


def test_the_numbers_are_the_ones_on_the_pricing_page() -> None:
    assert (int(DRAFT), int(SCENE_FINISH), int(EXPORT), int(VOICE_PER_MINUTE)) == (4, 15, 2, 10)


def test_voice_is_charged_per_started_minute_and_never_nothing() -> None:
    assert int(voice_price(0)) == 10
    assert int(voice_price(59_999)) == 10
    assert int(voice_price(60_000)) == 10
    assert int(voice_price(60_001)) == 20
    assert int(voice_price(61_000)) == 20


def test_only_lanes_that_speak_at_draft_carry_narration_in_the_quote() -> None:
    """Explainer narrates its draft; a dub is voiced only when asked, so its draft quotes none."""
    assert int(voice_at_draft("explainer", 61_000)) == 20
    assert int(voice_at_draft("dub", 61_000)) == 0
    assert int(voice_at_draft("subtitle_only", 61_000)) == 0
