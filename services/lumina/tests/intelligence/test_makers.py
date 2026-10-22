"""The Generate tools' writing, without a model: what each falls back to."""

from __future__ import annotations

import pytest

from lumina.intelligence import makers


@pytest.mark.parametrize(
    ("text", "tool"),
    [
        ("make an ad for my tea shop", "ad"),
        ("ဆိုင်အတွက် ကြော်ငြာ လုပ်ချင်တယ်", "ad"),
        ("turn my manga into a video", "comic"),
        ("a poster of Bagan at sunset", "image"),
        ("a presenter to say our opening hours", "talk"),
        ("my youtube story", "script"),
        ("bring my grandmother's photo to life", "photo"),
        ("explain how a volcano erupts", "explainer"),
        ("ကမ္ဘာကြီး ဘယ်လိုဖြစ်လာလဲ ရှင်းပြပေး", "explainer"),
        ("me spinning into a gold longyi", "trend"),
    ],
)
def test_without_a_model_the_words_pick_the_tool_they_plainly_mean(text: str, tool: str) -> None:
    assert makers.guess(text).tool == tool


def test_ask_opens_only_an_explainer_or_a_trend_the_studio_has() -> None:
    """A kind the model made up opens the nearest real thing, never an empty screen."""
    asked = "explain how gold is refined"
    made_up = makers._settled(makers.ToolAsked(tool="explainer", kind="volcanoes"), asked)
    assert made_up.kind == "how_made" and made_up.prompt == asked, "the creator's words, as topic"
    space = makers.ToolAsked(tool="explainer", kind="space", prompt="How far is the Moon?")
    assert makers._settled(space, asked).prompt == "How far is the Moon?"
    assert makers._settled(makers.ToolAsked(tool="trend", kind="moonwalk"), asked).tool == "photo"
    old = makers.ToolAsked(tool="trend", kind="old_photo", note="Add the photo.](#)")
    assert makers._settled(old, asked).note == "Add the photo."


def test_an_offline_ad_is_exactly_one_line_a_shot() -> None:
    for count in (5, 8):
        assert len(makers.offline_ad("Tea", "20% off", "my", count)) == count
    assert makers.offline_ad("Tea", "20% off.", "en", 5)[2] == "20% off."


def test_offline_comic_lines_number_the_pages_in_the_channels_language() -> None:
    assert makers.offline_comic(2, "en") == ["Part 1", "Part 2"]


def test_offline_ideas_move_the_opening_let_a_person_speak_and_restyle_the_middle() -> None:
    scenes = [
        ("Dawn.", "a lake at dawn"),
        ("She sings.", "a woman singing on a boat"),
        ("Night falls.", "a temple at night"),
    ]
    ideas = makers.offline_ideas(scenes)
    assert [(i.scene, i.effect) for i in ideas] == [(0, "move"), (1, "talk")], (
        "the middle scene is the speaker, so it is not offered twice"
    )
    four = makers.offline_ideas([*scenes, ("End.", "a road")])
    assert (2, "restyle", "anime") in [(i.scene, i.effect, i.look) for i in four]
    assert makers.offline_ideas([]) == []


async def test_ideas_without_a_model_are_the_offline_ones() -> None:
    scenes = [("Dawn.", "a lake at dawn"), ("Hi.", "a man waving")]
    assert await makers.ideas(scenes, "my") == makers.offline_ideas(scenes)
