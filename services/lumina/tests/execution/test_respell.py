"""Words the voice says another way, in every task: applied where speech is made, and part of
what a spoken line is, so a new word speaks again only the lines it is in."""

from __future__ import annotations

import pytest

from lumina.execution import dubtrack, respell, speak

WORDS = (("my", "Kichi", "ကေချီ"), ("en", "Kichi", "Kee-chee"))


def test_a_word_is_said_as_told_in_its_own_language_only():
    with respell.using(WORDS):
        assert respell.said("Meet kichi today.", "en") == "Meet Kee-chee today."
        assert respell.said("Kichi နဲ့ တွေ့မယ်။", "my") == "ကေချီ နဲ့ တွေ့မယ်။"
        assert respell.said("Kichi.", "ja") == "Kichi."
        #: A whole word: not inside another.
        assert respell.said("Kichiwa", "en") == "Kichiwa"
    assert respell.said("Meet Kichi.", "en") == "Meet Kichi.", "nothing in force outside"


def test_a_line_with_a_respelled_word_is_a_different_line_to_speak():
    plain = dubtrack.line_key("Meet Kichi.", voice="house:m1", language="en")
    other = dubtrack.line_key("Meet Ana.", voice="house:m1", language="en")
    with respell.using(WORDS):
        assert dubtrack.line_key("Meet Kichi.", voice="house:m1", language="en") != plain
        assert dubtrack.line_key("Meet Ana.", voice="house:m1", language="en") == other


@pytest.mark.asyncio
async def test_the_voice_is_given_the_respelled_words(monkeypatch):
    heard: list[str] = []

    class Engine:
        container = "pcm"
        lift = None

        async def say(self, text, *, language, voice, model=""):
            heard.append(text)
            return b"\0\0" * 240

        def pacing(self):
            from lumina.platform.ai.kinds import Pacing

            return Pacing(per_minute=600, at_once=1)

    monkeypatch.setattr(speak.ai, "voice_named", lambda v: ("fake", "v", ""))
    monkeypatch.setattr(speak.ai, "speech_engine", lambda name: Engine())
    monkeypatch.setattr(speak, "speaker", lambda language, voice: voice)
    with respell.using(WORDS):
        await speak.say("Meet Kichi.", language="en", voice="any")
    assert heard == ["Meet Kee-chee."]


def test_a_channels_words_are_read_clean():
    identity = {
        "words": [
            {"written": " Kichi ", "say": "ကေချီ", "language": "my"},
            {"written": "", "say": "x", "language": "my"},
            "nonsense",
        ]
    }
    assert respell.parse(identity) == (("my", "Kichi", "ကေချီ"),)
    assert respell.parse({}) == ()
