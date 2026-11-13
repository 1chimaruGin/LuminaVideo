"""The Long Con's plan, its dialogue in the order it is heard, and what its render is given."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from lumina.execution.stages import longcon as stage
from lumina.intelligence import longcon as lc

VIDEO: dict[str, Any] = {
    "title": "The Clock Is Counting You",
    "hook": [
        {
            "who": "koala",
            "say": "One minute left, I have to buy.",
            "pose": "ask",
            "shot": "close",
            "still": "cart",
        },
        {"who": "boss", "say": "Who told you that?", "pose": "smirk", "shot": "all"},
    ],
    "story": [
        {"say": "The clock hits zero.", "pic": "zero", "stamp": "RESET"},
        {"say": "Then it starts again.", "pic": "again", "label": "11,000 SHOPS CHECKED"},
        {"who": "panda", "say": "But it said only two were left!", "pose": "shock"},
        {"say": "That number counts down too.", "pic": "count"},
    ],
    "outro": [
        {"who": "boss", "say": "And that, kid, is a long con.", "pose": "talk", "shot": "all"}
    ],
    "pictures": {
        "cart": "a phone",
        "zero": "a clock at zero",
        "again": "a clock",
        "count": "a tag",
    },
}


def test_a_plan_has_the_boss_first_and_a_device_its_room_has() -> None:
    plan = lc.tidy_plan(
        {"room": "kitchen", "device": "board", "cast": ["koala", "boss", "koala", "nobody"]}
    )
    assert plan["cast"][0] == "boss" and plan["cast"].count("koala") == 1
    assert "nobody" not in plan["cast"] and len(plan["cast"]) >= 3
    assert plan["device"] == "cards"
    assert lc.tidy_plan({"room": "moon"})["room"] == "office"
    #: The diner's napkins need cut-out pictures the providers here do not draw yet.
    assert "diner" not in lc.ROOM_DEVICES


def test_the_dialogue_is_read_in_the_order_it_is_heard() -> None:
    parts = lc.spoken(VIDEO)
    assert [(p["id"], p["who"]) for p in parts] == [
        ("hook0", "koala"),
        ("hook1", "boss"),
        ("n0", "boss"),
        ("i2", "panda"),
        ("n1", "boss"),
        ("outro0", "boss"),
    ]
    #: The Boss's narration between interjections is one read, its shots counted through the story.
    assert parts[2]["say"] == "The clock hits zero. Then it starts again."
    assert parts[2]["shots"] == [0, 1] and parts[4]["shots"] == [2]
    #: A stamped phrase's last word gets a longer pause after it.
    assert stage._stamped(VIDEO, parts[2]) == [3]


def test_the_script_keeps_the_research_episodes_shape() -> None:
    v = lc.as_video(
        lc.Video(
            title="t",
            hook=[lc.Line(who="koala", say="a b", pose="ask")],
            story=[
                lc.Item(say="one two", pic="p1", stamp="X"),
                lc.Item(say="wait what", who="panda", pose="shock"),
            ],
            outro=[],
            pictures=[lc.Picture(id="p1", prompt="a thing")],
        )
    )
    assert v["story"] == [
        {"say": "one two", "pic": "p1", "stamp": "X"},
        {"who": "panda", "say": "wait what", "pose": "shock"},
    ]
    assert v["pictures"] == {"p1": "a thing"}


def test_the_writer_s_rules_are_checked_as_the_research_pipeline_checked_them() -> None:
    show = {"cast": ["boss", "koala", "panda"]}
    issues = lc.problems(VIDEO, show)
    #: Far too short for an episode: every count is named, so the writer can fix it.
    assert any("story has 3 shots" in x for x in issues)
    assert not any("Who told you that" in x for x in issues)
    assert not any("long con" in x.lower() and "outro" in x for x in issues)


def test_the_render_is_given_the_files_the_con_composition_reads() -> None:
    episode = SimpleNamespace(
        files={"pic_zero": "a", "baked_zero": "b", "voice_n0": "c", "music1": "d"},
        film={"video": VIDEO, "subs": {"my": {"hook0": "..."}}},
        timing={"voices": {"n0": {"words": [], "end": 1.0}}},
        character={"show": {"room": "office", "device": "tv", "cast": ["boss", "koala"]}},
        subtitles="my",
    )
    assert stage.file_names(episode) == {  # type: ignore[arg-type]
        "baked/zero.jpg": "b",
        "voice/n0.mp3": "c",
        "music1.mp3": "d",
    }
    written = stage.written(episode)  # type: ignore[arg-type]
    assert set(written) == {"video.json", "timing.json", "show.json", "subs.my.json"}
    assert written["show.json"]["device"] == "tv"
    assert stage.props(episode) == {  # type: ignore[arg-type]
        "composition": "Con",
        "episode": "",
        "dir": "ep",
        "subs": "my",
    }
