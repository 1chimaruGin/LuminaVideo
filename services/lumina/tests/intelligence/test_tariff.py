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
    RECAP_WATCH_PER_MINUTE,
    SCENE_FINISH,
    TRANSLATE_PER_MINUTE,
    VOICE_PER_MINUTE,
    WRITE_SCRIPT,
    beyond_included,
    export_price,
    listen_price,
    recap_price,
    recap_watch_price,
    translate_price,
    voice_at_draft,
    voice_price,
)


def test_the_numbers_are_the_ones_on_the_pricing_page() -> None:
    assert INCLUDED_MS == 120_000
    assert (int(LISTEN_PER_MINUTE), int(TRANSLATE_PER_MINUTE)) == (1, 1)
    assert {q.value: int(c) for q, c in VOICE_PER_MINUTE.items()} == {
        #: Not on the page: offered only where a server turns Edge on (`EDGE_TTS_ENABLED`).
        #: The page's "from 5 credits a minute" is wrong on a server that does.
        "free": 0,
        "basic": 5,
        "standard": 10,
        "premium": 20,
    }
    assert (int(EXPORT), int(EXPORT_PER_MINUTE)) == (2, 1)
    assert (int(FIND_MOMENTS), int(WRITE_SCRIPT), int(DRAFT), int(SCENE_FINISH)) == (3, 3, 6, 15)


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
    assert int(voice_price(0)) == 5
    assert int(voice_price(59_999)) == 5
    assert int(voice_price(60_000)) == 5
    assert int(voice_price(60_001)) == 10


def test_the_voice_s_quality_sets_its_price() -> None:
    """Basic is any Gemini or OpenAI voice; ElevenLabs's are Standard on v4 Turbo and
    Premium on v4, named by prefix so the price needs nothing but the voice."""
    minute_and_a_bit = 61_000
    assert int(voice_price(minute_and_a_bit, "Kore")) == 10
    assert int(voice_price(minute_and_a_bit, "openai:coral")) == 10
    assert int(voice_price(minute_and_a_bit, "eleven-turbo:M9ZxXsceMdJnjsiiIWd0")) == 20
    assert int(voice_price(minute_and_a_bit, "eleven:M9ZxXsceMdJnjsiiIWd0")) == 40


def test_a_voice_name_says_which_engine_and_model_speak_it() -> None:
    from lumina.domain.voice import Quality, named
    from lumina.platform.ai import voice_named, voice_quality

    quality = voice_quality
    assert quality(None) is quality("Kore") is quality("openai:ash") is Quality.BASIC
    assert voice_named("eleven:abc") == ("eleven", "abc", "eleven_v4")
    assert voice_named("eleven-turbo:abc") == ("eleven", "abc", "eleven_v4_turbo")
    assert voice_named("Kore")[0] == "gemini" and voice_named("openai:ash")[0] == "openai"
    assert named("abc", Quality.PREMIUM) == "eleven:abc"
    assert quality(named("abc", Quality.STANDARD)) is Quality.STANDARD


def test_a_recap_is_charged_from_its_first_minute() -> None:
    """A model reads every minute of it, frames and all — unlike listening, there is no
    included stretch the model does not cost on."""
    assert int(RECAP_PER_MINUTE) == 6
    assert int(recap_price(0)) == 6
    assert int(recap_price(60_000)) == 6
    assert int(recap_price(60_001)) == 12
    assert int(recap_price(120 * 60_000)) == 720


def test_a_recap_is_voiced_when_asked_so_its_draft_quotes_no_voice() -> None:
    assert int(voice_at_draft("recap", 61_000)) == 0


def test_only_lanes_that_speak_at_draft_carry_narration_in_the_quote() -> None:
    """Explainer narrates its draft; a dub is voiced only when asked, so its draft quotes none."""
    assert int(voice_at_draft("explainer", 61_000)) == 10
    assert int(voice_at_draft("dub", 61_000)) == 0
    assert int(voice_at_draft("subtitle_only", 61_000)) == 0


def test_watching_a_recap_is_charged_on_top_from_its_first_minute() -> None:
    assert int(RECAP_WATCH_PER_MINUTE) == 2
    assert int(recap_watch_price(0)) == 2
    assert int(recap_watch_price(60_001)) == 4
