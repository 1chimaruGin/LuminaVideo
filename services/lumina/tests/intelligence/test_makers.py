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
    ],
)
def test_without_a_model_the_words_pick_the_tool_they_plainly_mean(text: str, tool: str) -> None:
    assert makers.guess(text).tool == tool


def test_an_offline_ad_is_exactly_one_line_a_shot() -> None:
    for count in (5, 8):
        assert len(makers.offline_ad("Tea", "20% off", "my", count)) == count
    assert makers.offline_ad("Tea", "20% off.", "en", 5)[2] == "20% off."


def test_offline_comic_lines_number_the_pages_in_the_channels_language() -> None:
    assert makers.offline_comic(2, "en") == ["Part 1", "Part 2"]
