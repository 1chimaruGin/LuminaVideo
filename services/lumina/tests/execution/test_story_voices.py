"""A story's characters talk in their own voices (Create → Story, 8 Nov 2026)."""

from __future__ import annotations

from typing import Any

import pytest

from lumina.execution import speak
from lumina.execution.stages import like
from lumina.intelligence import formats
from lumina.intelligence import recipe as rc
from lumina.intelligence.languages.base import Voice

POOL = (
    Voice(id="m1", character="Warm", gender="male"),
    Voice(id="f1", character="Soft", gender="female"),
    Voice(id="m2", character="Firm", gender="male"),
    Voice(id="f2", character="Bright", gender="female"),
)

FILM: dict[str, Any] = {
    "shots": [
        {"say": "Ten thousand years ago, a man had a plan.", "speaker": ""},
        {"say": "Ula. Look. I made fire.", "speaker": "grug"},
        {"say": "That's nice. I made it last week.", "speaker": "ula"},
        {"say": "Mine is bigger?", "speaker": "grug"},
        {"say": "A rock fell.", "speaker": "rock"},
    ],
    "cast": [{"id": "rock", "sex": "other", "description": "a talking rock"}],
}
PLAN: dict[str, Any] = {
    "roles": [{"id": "grug", "sex": "male"}, {"id": "ula", "sex": "female"}],
    "voices": {"ula": "f2"},
}


@pytest.fixture(autouse=True)
def pool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(speak, "voices_for", lambda language: POOL)
    monkeypatch.setattr(speak, "voices_like", lambda language, voice: list(POOL))


def test_each_speaker_has_a_voice_of_their_own() -> None:
    voices = like.voices_of(FILM, PLAN, "en", "narr")
    #: The narrator's is the episode's; a creator's pick is kept; the others are chosen by sex,
    #: never one already speaking.
    assert voices[""] == "narr" and voices["ula"] == "f2"
    assert voices["grug"] == "m1"
    assert voices["rock"] not in {"narr", "f2", "m1"}


def test_another_language_chooses_every_voice_again() -> None:
    voices = like.voices_of(FILM, PLAN, "my", "narr-my", main=False)
    assert voices["ula"] == "f1" and voices["grug"] == "m1" and voices[""] == "narr-my"


def test_a_joke_is_told_in_the_narrators_voice_alone() -> None:
    """8 Nov 2026: "I asked you to use M1 only" — a joke's characters were given other voices."""
    joke = {**PLAN, "one_voice": True}
    voices = like.voices_of(FILM, joke, "my", "house:m1")
    assert voices == {"": "house:m1", "grug": "house:m1", "ula": "f2", "rock": "house:m1"}
    plain = like.voices_of(FILM, {**joke, "voices": {}}, "my", "house:m1")
    assert set(plain.values()) == {"house:m1"}


def test_a_narrated_episode_is_one_voice() -> None:
    assert like.voices_of({"shots": [{"say": "x"}]}, {}, "en", "n") == {"": "n"}


async def test_lines_are_read_in_their_voices_and_kept_in_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads: list[tuple[str, list[str]]] = []

    async def lines(
        texts: list[str], *, language: str, voice: str, on_said: object = None
    ) -> list[bytes]:
        reads.append((voice, texts))
        return [f"{voice}:{t}".encode() for t in texts]

    monkeypatch.setattr(speak, "lines", lines)
    said = [s["say"] for s in FILM["shots"]]
    pcm = await like._voiced(said, FILM, PLAN, "en", "narr")
    #: One read a voice, not one a line.
    assert [v for v, _ in reads] == ["narr", "m1", "f2", "f1"]
    assert [p.decode().split(":")[0] for p in pcm] == ["narr", "m1", "f2", "m1", "f1"]


def test_a_story_plan_keeps_its_characters_and_their_voices() -> None:
    plan = formats.story_plan(
        "funny",
        [
            {"name": "Grug", "description": "proud caveman", "sex": "male", "voice": "m2"},
            {"name": "Ula", "description": "clever", "sex": "female"},
        ],
        narrator=False,
        look="caveman",
    )
    assert [(r["id"], r["when"], r["sex"]) for r in plan["roles"]] == [
        ("grug", "every", "male"),
        ("ula", "every", "female"),
    ]
    assert plan["voices"] == {"grug": "m2"} and plan["look"] == "cave"
    assert "every line is said by a character" in plan["rules"]
    assert "Funny" in plan["rules"] and plan["motion"] == "stills"
    #: A look that is not offered falls back to a drawn one, never a real-looking one.
    assert formats.story_plan("drama", [], narrator=True, look="real")["look"] == "cozy"
    #: A joke is kept to be checked against, and its narrator tells as much as it needs.
    joke = formats.story_plan("joke", [], narrator=True, look="cozy", joke=" A genie… ")
    assert joke["joke"] == "A genie…" and "as many lines as it needs" in joke["rules"]
    assert joke["one_voice"] is True
    #: Every story is told in one voice unless the creator asks for each character's own.
    assert plan["one_voice"] is True
    own = formats.story_plan("drama", [], narrator=True, look="anime", own_voices=True)
    assert own["one_voice"] is False and own["look"] == "anime"
    assert formats.story_plan("funny", [], narrator=True, look="cozy", joke="x")["joke"] == ""


def test_a_line_said_by_someone_not_in_the_story_is_the_narrator_s() -> None:
    script = rc.Script(
        title="t",
        point="p",
        cast=[],
        shots=[
            rc.Shot(say="Hi.", speaker="grug", picture="x", motion="y"),
            rc.Shot(say="Bye.", speaker="ghost", picture="x", motion="y"),
        ],
    )
    tidy = rc._tidy(script, [rc.Role(id="grug", title="Grug", line="", when="every")], [])
    assert [s.speaker for s in tidy.shots] == ["grug", ""]


def test_a_story_s_own_script_says_who_says_each_line() -> None:
    roles = [{"id": "grug", "title": "Grug"}, {"id": "ula", "title": "Ula"}]
    said, who = formats.speakers_of(
        ["Long ago, a man had a plan.", "Grug: Ula. Look. I made fire.", "ULA\uff1a Nice.",
         "Time: midnight."],
        roles,
    )  # fmt: skip
    assert who == ["", "grug", "ula", ""]
    assert said == ["Long ago, a man had a plan.", "Ula. Look. I made fire.", "Nice.",
                    "Time: midnight."]  # fmt: skip


def test_a_named_object_is_drawn_from_its_one_description() -> None:
    """Everything stays the same: a lighter is described once and every picture of it uses
    those words (8 Nov 2026: a lighter came out as a stone torch)."""
    film = {
        "things": [{"id": "lighter", "kind": "object", "description": "a small brass lighter"}],
        "shots": [{"say": "Click!", "picture": "Grug holds it up", "things": ["lighter"]}],
    }
    things = like._things_of(film)
    prompt = like._shot_prompt(film["shots"][0], {}, "cave", rc.Recipe.model_validate(
        formats.STORY.model_dump()), with_refs=True, things=things)  # fmt: skip
    assert "lighter: a small brass lighter." in prompt
    assert "object(s) in the reference image(s)" in prompt
    assert like._things_in({"things": ["lighter", "ghost"]}, things) == {
        "lighter": "a small brass lighter"
    }


def test_things_no_one_named_are_dropped_from_a_shot() -> None:
    script = rc.Script(
        title="t",
        point="p",
        things=[rc.Thing(id="lighter", kind="object", description="a brass lighter")],
        shots=[rc.Shot(say="Hi.", picture="x", motion="y", things=["lighter", "torch"])],
    )
    assert rc._tidy(script, [], []).shots[0].things == ["lighter"]
