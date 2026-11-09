"""One Explainer, told any way, in any look (Create → Explainer, 9 Nov 2026)."""

from __future__ import annotations

from lumina.intelligence import formats, survive
from lumina.intelligence import recipe as rc


def test_any_angle_goes_with_any_look() -> None:
    plan = formats.explainer_plan("origins", look="anime")
    assert plan["look"] == "anime" and plan["explainer"] == {"angle": "origins", "name": "Origins"}
    assert plan["recipe"]["summary"] == formats.ORIGINS.summary
    #: With no look picked, each angle starts in its own; an unknown angle is Lumina's pick.
    assert formats.explainer_plan("survive")["look"] == "sketch"
    assert formats.explainer_plan("nonsense")["explainer"]["angle"] == "picks"


def test_someone_on_screen_or_a_narrator_alone() -> None:
    stick = survive.Character(kind="stick")
    shown = formats.explainer_plan("simple", host=stick)
    assert shown["roles"][0]["id"] == "you" and shown["roles"][0]["when"] == "every"
    assert shown["roles"][0]["description"] == rc.who_design(stick)
    #: Could You Survive? with a narrator alone: "you" is whoever the topic needs.
    alone = formats.explainer_plan("survive")
    assert alone["you"] is None and alone["roles"][0]["when"] == "topic"
    assert formats.explainer_plan("myth")["roles"] == []


def test_titles_detail_and_the_creators_material() -> None:
    plain = formats.explainer_plan("top5", titles=False)
    assert plain["extras"] == [] and formats.PLAIN in plain["rules"]
    more = formats.explainer_plan("top5", detail=True, material="  my notes  ")
    assert formats.DETAIL in more["rules"] and more["material"] == "my notes"
    assert "main source" in rc._given("https://example.org/a") and rc._given("  ") == ""
    assert set(formats.ANGLES) == {
        "picks",
        "simple",
        "survive",
        "origins",
        "one_day",
        "myth",
        "top5",
        "howto",
        "versus",
    }
