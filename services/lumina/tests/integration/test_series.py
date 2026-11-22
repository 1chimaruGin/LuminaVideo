"""Series episodes, step by step: facts, script, then pictures, voice and music, then the render.

The research, the writer, the speech engine and the music model are stood in for; the routes,
the holds, the steps and what each leaves on the episode are the real code path. Pictures come
from the fake provider."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Episode, Job, User
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.money import Cents
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import like
from lumina.execution.stages import series as series_stage
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import director as dr
from lumina.intelligence import formats, survive, topics
from lumina.intelligence import recipe as rc
from lumina.intelligence.pricing import (
    RECIPE_MAKE,
    SERIES_MAKE,
    SERIES_RESEARCH,
    SERIES_WRITE,
)
from lumina.state.assets import AssetStore, LocalBlobs
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


@pytest.fixture
async def user_id(maker):
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Series", language="en", identity={}))
        await Ledger(s).grant(u.id, Cents(200))
        await s.commit()
        return u.id


@pytest.fixture
async def api(maker):
    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


async def _available(maker, user_id) -> int:
    async with maker() as s:
        available, _, _ = await Ledger(s).balance(user_id)
        return int(available)


async def _run(maker, tmp_path: Path, fn, episode_id: str, **payload) -> dict:
    """One step run as the worker runs it: its own session, committed when it returns."""
    async with maker() as s:
        ctx = Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s, LocalBlobs(tmp_path)),
            ledger=Ledger(s),
        )
        out = await fn(ctx, {"episode_id": episode_id, **payload})
        await s.commit()
        return out


async def _episode(maker, episode_id: str) -> Episode:
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(episode_id))
        assert e is not None
        return e


SCRIPT = rc.Script(
    title="A night on the ice",
    point="Cold takes your hands first.",
    limit="24:00",
    shots=[
        rc.Shot(say="Could you survive a night on the ice?", who=["you"], picture="You on ice.",
                motion="Wind blows.", size="medium", place="You in the middle.",
                steps=["Wind blows", "You hug yourself"], clock="00:00", health=1,
                card=rc.Card(kicker="Could you survive", big="A night on the ice")),
        rc.Shot(say="Minus thirty, and your hands go first.", who=["you"], moves=False,
                picture="Your hands, white with cold.", motion="", size="close",
                clock="00:20", health=0.6, stat=rc.Stat(big="-30°C", small="still air")),
        rc.Shot(say="Verdict: hours, not a night.", who=["you"], moves=False,
                picture="You sitting in the snow.", motion="", size="wide", clock="03:00",
                health=0.1, verdict="Hours, not a night"),
    ],
)  # fmt: skip


@pytest.fixture
def stood_in(monkeypatch) -> dict[str, list]:
    """Research, writing, speech and music answered here; what each was asked, recorded."""
    asked: dict[str, list] = {"research": [], "write": [], "said": [], "music": []}

    async def compose(prompt):
        asked["music"].append(prompt)
        return b"ID3" + b"\0" * 64

    async def rc_research(topic, recipe):
        asked["research"].append(topic)
        return survive.Facts(
            sheet="- It is minus thirty.\nNever say: an exact time.", sources=["nasa.gov"]
        )

    async def rc_write(topic, sheet, recipe, roles, seconds, language, motion="all", **k):
        asked["write"].append((sheet, recipe.summary, k.get("rules", ""), k.get("extras")))
        return SCRIPT, dr.Review(retell="You freeze on the ice.", who="You.", ok=True)

    async def localize(lines_, language, mixed=False):
        return lines_ if language == "en" else [f"[{language}] {x}" for x in lines_]

    async def check(image, say, picture, cast, things=None, look=""):
        return rc.Verdict()

    async def rc_lines(texts, *, language, voice):
        asked["said"].append(list(texts))
        return [b"\0\0" * speak.RATE * 2 for _ in texts]

    monkeypatch.setattr(rc, "research", rc_research)
    monkeypatch.setattr(rc, "write", rc_write)
    monkeypatch.setattr(rc, "localize", localize)
    monkeypatch.setattr(rc, "check", check)
    monkeypatch.setattr(speak, "lines", rc_lines)
    monkeypatch.setattr(music_mod, "compose", compose)
    return asked


async def test_steps_are_asked_in_order_and_only_by_their_owner(api, maker, user_id):
    ep = (
        await api.post(
            "/series/episodes", json={"topic": "A night on the ice"}, headers=auth(user_id)
        )
    ).json()
    #: No script before the facts.
    r = await api.post(f"/series/episodes/{ep['id']}/write", headers=auth(user_id))
    assert r.status_code == 409
    other = uuid.uuid4()
    async with maker() as s:
        u = User(id=other, email=f"{other}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=other, name="Other", language="en", identity={}))
        await s.commit()
    r = await api.get(f"/series/episodes/{ep['id']}", headers=auth(other))
    assert r.status_code == 404


async def test_a_step_is_refused_without_the_credits_for_it(api, maker, user_id):
    async with maker() as s:
        available, _, _ = await Ledger(s).balance(user_id)
        await Ledger(s).charge(user_id, Cents(int(available) - 2), reason="test")
        await s.commit()
    r = await api.post(
        "/series/episodes", json={"topic": "A night on the ice"}, headers=auth(user_id)
    )
    assert r.status_code == 402


def test_prices_are_held_before_each_step():
    assert int(SERIES_RESEARCH) > 0 and int(SERIES_WRITE) > 0 and int(SERIES_MAKE) > 0


def test_only_the_pages_used_and_really_searched_are_sources():
    sheet = (
        "- It is hot (Mayo Clinic).\nNever say: an exact time.\nSources:\n"
        "- https://www.mayoclinic.org/heat-stroke\n- https://made.up/page\n"
    )
    searched = ["https://www.quora.com/x", "https://www.mayoclinic.org/heat-stroke"]
    text, used = survive._sources_of(sheet, searched)
    assert used == ["https://www.mayoclinic.org/heat-stroke"]
    assert "Sources:" not in text and text.endswith("Never say: an exact time.")


async def test_your_own_character_needs_saying_who_they_are(api, user_id):
    r = await api.post(
        "/series/episodes",
        json={"topic": "A night on the ice", "character": {"kind": "custom"}},
        headers=auth(user_id),
    )
    assert r.status_code == 400


async def test_a_show_is_set_up_once_and_its_episodes_start_from_it(api, maker, user_id):
    show = await api.post(
        "/series/shows",
        json={
            "name": "Could I Live Through It?",
            "character": {"kind": "caveman"},
            "language": "en",
            "subtitles": "my",
        },
        headers=auth(user_id),
    )
    assert show.status_code == 201, show.text
    sid = show.json()["id"]
    assert show.json()["look"] == survive.Character(kind="caveman").look
    assert show.json()["episodes"] == 0
    #: What is sent for "you" is not used: the show's is.
    ep = (
        await api.post(
            "/series/episodes",
            json={"topic": "A night on the ice", "show_id": sid, "character": {"kind": "stick"}},
            headers=auth(user_id),
        )
    ).json()
    assert ep["show_id"] == sid
    assert ep["character"]["you"]["kind"] == "caveman" and ep["character"]["look"] == "cave"
    assert (ep["language"], ep["subtitles"]) == ("en", "my")
    listed = (await api.get("/series/shows", headers=auth(user_id))).json()
    assert [(x["id"], x["episodes"], x["latest"]) for x in listed] == [
        (sid, 1, "A night on the ice")
    ]
    #: A change is for its next episodes; the one made keeps what it was made with.
    r = await api.patch(
        f"/series/shows/{sid}",
        json={"character": {"kind": "stick"}, "no_subtitles": True},
        headers=auth(user_id),
    )
    assert r.json()["character"]["kind"] == "stick" and r.json()["subtitles"] is None
    again = (await api.get(f"/series/episodes/{ep['id']}", headers=auth(user_id))).json()
    assert again["character"]["you"]["kind"] == "caveman"
    #: The show goes; its episode stays, on its own.
    assert (await api.delete(f"/series/shows/{sid}", headers=auth(user_id))).status_code == 204
    after = (await api.get(f"/series/episodes/{ep['id']}", headers=auth(user_id))).json()
    assert after["show_id"] is None


async def test_a_show_needs_a_name_a_voice_it_speaks_and_an_owner(api, maker, user_id):
    r = await api.post("/series/shows", json={"name": ""}, headers=auth(user_id))
    assert r.status_code == 422
    r = await api.post(
        "/series/shows",
        json={"name": "Mine", "language": "en", "voice": "nobody-speaks-this"},
        headers=auth(user_id),
    )
    assert r.status_code == 400
    sid = (await api.post("/series/shows", json={"name": "Mine"}, headers=auth(user_id))).json()[
        "id"
    ]
    other = uuid.uuid4()
    async with maker() as s:
        u = User(id=other, email=f"{other}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=other, name="Other", language="en", identity={}))
        await s.commit()
    r = await api.post(
        "/series/episodes",
        json={"topic": "A night on the ice", "show_id": sid},
        headers=auth(other),
    )
    assert r.status_code == 404


async def test_an_episode_on_its_own_keeps_the_voice_it_was_made_like(api, user_id):
    """Made like another: its languages start as that one's; a voice that is not offered is
    left to be chosen at the script."""
    ep = (
        await api.post(
            "/series/episodes",
            json={
                "topic": "A night on the ice",
                "language": "en",
                "subtitles": "my",
                "voice": "nobody-speaks-this",
            },
            headers=auth(user_id),
        )
    ).json()
    assert (ep["language"], ep["subtitles"], ep["voice"], ep["show_id"]) == ("en", "my", "", None)


@pytest.mark.parametrize(
    ("fmt", "topic", "look", "role", "extras", "clock"),
    [
        ("origins", "Why do jeans have a tiny pocket?", "collage", "maker", ["card", "stat"], None),
        (
            "one_day",
            "A Roman legionary, AD 79",
            "painted",
            "you",
            ["clock", "card", "stat"],
            "YOUR DAY",
        ),
    ],
)
async def test_origins_and_one_day_are_drawn_in_their_own_look_whoever_is_picked(
    api, user_id, fmt, topic, look, role, extras, clock
):
    """Their characters change with each topic and are drawn in the format's own look: the
    "Who is 'you'?" pick does not change it, and the role waits for the script to say who."""
    r = await api.post(
        "/series/episodes",
        json={"format": fmt, "topic": topic, "character": {"kind": "caveman"}},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    plan = ep["character"]
    assert (ep["format"], ep["look"], plan["look"]) == (fmt, look, look)
    assert plan["extras"] == extras
    assert [(x["id"], x["when"], x["description"]) for x in plan["roles"]] == [(role, "topic", "")]
    assert like._words(plan)["clock"] == (clock or like.SCREEN_WORDS["clock"])
    listed = {f["id"]: f for f in (await api.get("/series/formats", headers=auth(user_id))).json()}
    assert listed[fmt]["ready"] and not listed[fmt]["who"] and listed[fmt]["ideas"]
    assert listed["survive"]["who"]


async def test_a_long_con_episode_is_its_own_cast_s_and_takes_no_script(api, user_id):
    """The Long Con is written from its facts by its own writer, in its own cast and look;
    nothing in it moves."""
    r = await api.post(
        "/series/episodes",
        json={"format": "long_con", "topic": "Breakfast is the most important meal"},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    assert (ep["format"], ep["look"], ep["character"]["kind"]) == ("long_con", "longcon", "longcon")
    assert ep["character"]["motion"] == "stills"
    own = await api.post(
        "/series/episodes",
        json={"format": "long_con", "script": "One line here. And another line there."},
        headers=auth(user_id),
    )
    assert own.status_code == 400
    listed = {f["id"]: f for f in (await api.get("/series/formats", headers=auth(user_id))).json()}
    assert listed["long_con"]["ready"] and not listed["long_con"]["who"]
    prices = (await api.get("/series/prices", headers=auth(user_id))).json()
    assert prices["long_con_board"] > prices["board"] and prices["long_con_make"] > 0


async def test_a_story_starts_with_its_characters_and_their_voices(api, user_id):
    """Create → Story: the creator's characters become the roles drawn once and kept, each with
    their voice (one this language does not speak is left to be chosen), in a drawn look."""
    r = await api.post(
        "/series/episodes",
        json={
            "format": "story",
            "topic": "A caveman tries to impress the girl he likes with fire",
            "kind": "funny",
            "narrator": True,
            "look": "caveman",
            "seconds": 45,
            "characters": [
                {"name": "Grug", "description": "proud caveman", "sex": "male",
                 "voice": "no-such-voice"},
                {"name": "Ula", "description": "clever, bored", "sex": "female"},
            ],
        },
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    ep = r.json()
    plan = ep["character"]
    assert (ep["format"], ep["look"]) == ("story", "cave")
    assert [x["id"] for x in plan["roles"]] == ["grug", "ula"]
    assert plan["voices"] == {} and plan["story"] == {"kind": "funny", "narrator": True}
    assert plan["seconds"] == 45 and plan["motion"] == "stills"
    #: One voice tells it all by default (8 Nov 2026: "One voice is default").
    assert plan["one_voice"] is True


async def test_a_story_can_mix_stills_and_moving_shots_and_give_each_character_a_voice(
    api, user_id
):
    """Create → Story: "Mix" moves the moments that matter, the rest stay stills; and a creator
    who asks for it gets each character in their own voice. Every shot moving is not offered."""
    story = {
        "format": "story",
        "topic": "A genie grants three wishes",
        "kind": "funny",
        "look": "anime",
        "characters": [{"name": "Genie", "description": "blue, tired"}],
    }
    r = await api.post("/series/episodes", json={**story, "motion": "some", "own_voices": True},
                       headers=auth(user_id))  # fmt: skip
    assert r.status_code == 201, r.text
    plan = r.json()["character"]
    assert (plan["motion"], plan["one_voice"], plan["look"]) == ("some", False, "anime")
    r = await api.post("/series/episodes", json={**story, "motion": "all"}, headers=auth(user_id))
    assert r.json()["character"]["motion"] == "stills"
    r = await api.post(
        "/series/shows",
        json={"name": "Wishes", "format": "story", "kind": "funny", "story_look": "anime",
              "motion": "some", "language": "en", "voice": "",
              "characters": story["characters"]},
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    show = r.json()
    assert show["motion"] == "some" and show["character"]["one_voice"] is True


async def test_a_story_series_keeps_its_characters_and_voices_in_every_episode(api, user_id):
    r = await api.post(
        "/series/shows",
        json={
            "name": "Grug and Ula",
            "format": "story",
            "kind": "funny",
            "narrator": False,
            "story_look": "caveman",
            "language": "en",
            "voice": "",
            "characters": [
                {"name": "Grug", "description": "proud caveman", "sex": "male"},
                {"name": "Ula", "description": "clever", "sex": "female"},
            ],
        },
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    show = r.json()
    assert show["look"] == "cave"
    r = await api.post(
        "/series/episodes",
        json={"format": "story", "show_id": show["id"], "topic": "Grug finds a wheel"},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    assert [x["id"] for x in ep["character"]["roles"]] == ["grug", "ula"]
    assert ep["character"]["story"] == {"kind": "funny", "narrator": False}
    assert ep["look"] == "cave" and ep["state"] == "writing"


async def test_a_story_s_voices_are_changed_before_they_are_recorded(api, maker, user_id):
    r = await api.post(
        "/series/episodes",
        json={"format": "story", "topic": "Grug finds a wheel", "language": "en",
              "characters": [{"name": "Grug", "description": "proud caveman", "sex": "male"}]},
        headers=auth(user_id),
    )  # fmt: skip
    ep = r.json()
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(ep["id"]))
        e.state = "script"
        await s.commit()
    wrong = await api.patch(f"/series/episodes/{ep['id']}", json={"voices": {"grug": "nobody"}},
                            headers=auth(user_id))  # fmt: skip
    assert wrong.status_code == 400
    voice = speak.voices_for("en")[0].id
    r = await api.patch(f"/series/episodes/{ep['id']}", json={"voices": {"grug": voice}},
                        headers=auth(user_id))  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["character"]["voices"] == {"grug": voice}
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(ep["id"]))
        e.state = "rendering"
        await s.commit()
    late = await api.patch(f"/series/episodes/{ep['id']}", json={"voices": {"grug": voice}},
                           headers=auth(user_id))  # fmt: skip
    assert late.status_code == 409


async def test_a_joke_is_told_as_the_creator_pasted_it_with_no_cast_set_up(api, user_id):
    joke = "A man asks a genie for three wishes. The genie says: the first two are free."
    r = await api.post(
        "/series/episodes",
        json={"format": "story", "kind": "joke", "topic": "The genie", "joke": joke,
              "look": "cozy", "language": "en"},
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    ep = r.json()
    plan = ep["character"]
    assert plan["story"]["kind"] == "joke" and plan["roles"] == [] and ep["state"] == "writing"
    assert plan["rules"].endswith(f"THE JOKE:\n{joke}") and "never explained" in plan["rules"]


async def test_a_story_with_no_characters_is_cast_by_lumina(api, user_id):
    """Create → Story, "Let Lumina cast it": a kind and an idea are enough, for an episode and
    for a series; the writer brings its own cast."""
    r = await api.post(
        "/series/episodes",
        json={"format": "story", "kind": "horror", "topic": "The neighbour knocks at 3 a.m.",
              "look": "water", "language": "en"},
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    plan = r.json()["character"]
    assert plan["story"]["kind"] == "horror" and plan["roles"] == [] and plan["one_voice"]
    r = await api.post(
        "/series/shows",
        json={"name": "Night Knocks", "format": "story", "kind": "horror", "story_look": "water",
              "language": "en", "voice": ""},
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["character"]["story"]["kind"] == "horror"


async def test_an_explainer_is_told_its_way_in_its_look_from_the_creators_notes(api, user_id):
    """Create → Explainer: an angle, a look, a narrator alone, the creator's notes — the facts
    are looked up first; a series keeps the angle and look, and the angles are listed."""
    r = await api.post(
        "/series/episodes",
        json={"format": "explainer", "angle": "myth", "look": "water", "seconds": 60,
              "topic": "Do we only use 10% of our brain?", "material": "My notes on it.",
              "detail": True, "titles": False, "language": "en"},
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    ep = r.json()
    plan = ep["character"]
    assert (ep["format"], ep["look"], ep["state"]) == ("explainer", "water", "researching")
    assert plan["explainer"]["angle"] == "myth" and plan["material"] == "My notes on it."
    assert plan["extras"] == [] and plan["roles"] == []
    r = await api.post(
        "/series/shows",
        json={"name": "Brain Myths", "format": "explainer", "angle": "origins",
              "story_look": "anime", "host": True, "character": {"kind": "stick"},
              "language": "en", "voice": ""},
        headers=auth(user_id),
    )  # fmt: skip
    assert r.status_code == 201, r.text
    show = r.json()
    assert show["look"] == "anime" and show["character"]["roles"][0]["id"] == "you"
    r = await api.post("/series/episodes", json={"format": "explainer", "show_id": show["id"],
                       "topic": "Why do we yawn?"}, headers=auth(user_id))  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["character"]["explainer"]["angle"] == "origins"
    listed = (await api.get("/series/angles", headers=auth(user_id))).json()
    assert [a["id"] for a in listed][:3] == ["picks", "simple", "survive"]
    assert all(a["ideas"] for a in listed)


async def test_an_explainer_can_be_drawn_like_the_dog_shogun_or_the_stone_club(api, user_id):
    """Home's "Make one like this": Could you survive? in the historical cartoon or caveman look."""
    for look in ("history", "cave"):
        r = await api.post(
            "/series/episodes",
            json={"format": "explainer", "angle": "survive", "look": look, "host": True,
                  "character": {"kind": "stick"}, "topic": "A week in the Ice Age",
                  "language": "en"},
            headers=auth(user_id),
        )  # fmt: skip
        assert r.status_code == 201, r.text
        assert r.json()["look"] == look


async def test_a_show_of_origins_is_drawn_in_collage(api, user_id):
    r = await api.post(
        "/series/shows",
        json={"name": "Why Though", "format": "origins", "character": {"kind": "stick"}},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    assert r.json()["look"] == "collage"


async def test_a_could_you_survive_episode_is_made_like_every_other(
    api, maker, user_id, stood_in, tmp_path
):
    """The format is a built-in recipe now: facts, a script heard by the director, a storyboard
    with "you" drawn into it, some shots moving, then the video with its clock, health bar,
    cards and verdict."""
    before = await _available(maker, user_id)
    r = await api.post(
        "/series/episodes", json={"topic": "A night on the ice"}, headers=auth(user_id)
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    assert before - await _available(maker, user_id) == int(SERIES_RESEARCH)
    plan = ep["character"]
    assert plan["kind"] == "recipe" and plan["you"]["kind"] == "stick"
    assert plan["recipe"]["summary"] == formats.SURVIVE.summary
    assert plan["extras"] == ["clock", "health", "card", "stat", "verdict"]
    assert plan["look"] == "sketch" and "stick figure" in plan["roles"][0]["description"]
    eid = ep["id"]

    async def run(step: str) -> None:
        await _run(maker, tmp_path, series_stage.series, eid, step=step, user_id=str(user_id))

    await run("research")
    assert (await _episode(maker, eid)).state == "facts"
    r = await api.post(f"/series/episodes/{eid}/write", headers=auth(user_id))
    assert r.status_code == 200, r.text
    await run("write")
    _, _, rules, extras = stood_in["write"][0]
    assert "Verdict" in rules and extras == ["clock", "health", "card", "stat", "verdict"]
    e = await _episode(maker, eid)
    assert e.state == "script" and e.film["shots"][0]["clock"] == "00:00"
    assert e.film["director"]["ok"]

    for step in ("board", "animate"):
        r = await api.post(f"/series/episodes/{eid}/{step}", headers=auth(user_id))
        assert r.status_code == 200, r.text
        await run(step)
    e = await _episode(maker, eid)
    assert "sheet_you" in e.files and all(f"pic_{k}" in e.files for k in range(3))
    #: Some moving, by default: here only the opening was marked to move.
    assert sorted(k for k in e.files if k.startswith("clip_")) == ["clip_0"]

    r = await api.post(f"/series/episodes/{eid}/make", json={"voice": "x"}, headers=auth(user_id))
    assert r.status_code == 200, r.text
    async with maker() as s:
        asked = await s.scalar(
            select(Job).where(
                Job.stage == "series",
                Job.payload["episode_id"].astext == eid,
                Job.payload["step"].astext == "make",
            )
        )
        assert asked is not None
    await _run(maker, tmp_path, series_stage.series, eid, step="make", user_id=str(user_id),
               job_id=str(asked.id))  # fmt: skip
    e = await _episode(maker, eid)
    props = like.props(e, "en")
    assert props["extras"] == ["clock", "health", "card", "stat", "verdict"]
    assert props["limit"] == "24:00"
    assert props["shots"][0]["card"]["big"] == "A night on the ice"
    assert props["shots"][1]["stat"]["big"] == "-30°C" and props["shots"][2]["health"] == 0.1
    async with maker() as s:
        render = await s.scalar(
            select(Job).where(Job.stage == "episode", Job.payload["episode_id"].astext == eid)
        )
        assert render is not None
        #: The make step's hold moved to the render: booked when the video is drawn, handed
        #: back if it cannot be.
        ledger = Ledger(s)
        assert await ledger.held_for(asked.id) == []
        assert [int(x.amount) for x in await ledger.held_for(render.id)] == [int(RECIPE_MAKE)]


async def test_a_step_that_fails_puts_the_episode_back_with_the_reason(
    api, maker, user_id, stood_in, monkeypatch, tmp_path
):
    async def refused(topic, recipe):
        return survive.Facts(sheet="", sources=[], refused="That topic is not one we cover.")

    monkeypatch.setattr(rc, "research", refused)
    ep = (
        await api.post(
            "/series/episodes", json={"topic": "Something we refuse"}, headers=auth(user_id)
        )
    ).json()
    with pytest.raises(StepFailedError):
        await _run(maker, tmp_path, series_stage.series, ep["id"], step="research")
    back = await _episode(maker, ep["id"])
    assert back.state == "failed" and back.problem == "That topic is not one we cover."
    r = await api.post(f"/series/episodes/{ep['id']}/research", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "researching"


async def test_a_person_as_you_is_drawn_once_and_then_in_every_picture_with_them(
    api, maker, user_id, stood_in, tmp_path
):
    """Your own character: drawn once as a sheet, in the Cozy grammar, and every picture with
    them is drawn from it."""
    ep = (
        await api.post(
            "/series/episodes",
            json={
                "topic": "A night on the ice",
                "character": {"kind": "custom", "description": "a girl in a green raincoat"},
            },
            headers=auth(user_id),
        )
    ).json()
    assert "green raincoat" in ep["character"]["roles"][0]["description"]
    assert ep["character"]["look"] == "cozy"
    for step in ("research", "write", "board"):
        await _run(maker, tmp_path, series_stage.series, ep["id"], step=step)
    e = await _episode(maker, ep["id"])
    assert "sheet_you" in e.files and "pic_0" in e.files


async def test_autopilot_takes_a_could_you_survive_episode_to_its_video(
    api, maker, user_id, stood_in, tmp_path
):
    """On Autopilot, each step queues the next with its price held, as its button would."""
    r = await api.post(
        "/series/episodes",
        json={"topic": "A night on the ice", "voice": "x", "autopilot": True},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    ran: list[str] = []
    for _ in range(8):
        async with maker() as s:
            jobs = (
                (await s.execute(select(Job).where(Job.stage == "series").order_by(Job.created_at)))
                .scalars()
                .all()
            )
        waiting = [
            j.payload
            for j in jobs
            if j.payload.get("episode_id") == eid and j.payload["asked"] not in ran
        ]
        if not waiting:
            break
        ran.append(waiting[0]["asked"])
        payload = {k: v for k, v in waiting[0].items() if k != "episode_id"}
        await _run(maker, tmp_path, series_stage.series, eid, **payload)
    made = await _episode(maker, eid)
    assert len(ran) == 5 and made.state == "rendering" and made.problem is None


async def test_the_screen_words_are_put_into_the_episode_s_language(stood_in):
    """A Burmese episode shows Burmese cards and verdict; a big number stays as written."""
    film = SCRIPT.model_dump()
    screen = await like._screen(film, "my")
    assert screen["clock"] == "[my] SURVIVAL CLOCK" and screen["last"] == "[my] YOU'D LAST"
    assert screen["shots"][0]["card"]["big"] == "[my] A night on the ice"
    assert screen["shots"][1]["stat"] == {"big": "-30°C", "small": "[my] still air"}
    assert screen["shots"][2]["verdict"] == "[my] Hours, not a night"
    assert (await like._screen(film, "en"))["shots"][0]["card"]["big"] == "A night on the ice"


async def test_one_day_s_clock_says_your_day(stood_in):
    screen = await like._screen(
        SCRIPT.model_dump(), "my", like._words({"labels": {"clock": "YOUR DAY"}})
    )
    assert screen["clock"] == "[my] YOUR DAY" and screen["last"] == "[my] YOU'D LAST"


STORY = """# What If There Is No Next Life

*You die.*

*And then… nothing.*

---

Ko sits up in bed with his heart pounding, because the dream felt real.

He types: *"What if there is no next life?"*
"""


def test_your_own_script_is_split_into_lines_and_never_changed():
    """A sentence a line; a very short one joins the next, and a very long one is cut at a
    pause. Markdown's marks come off; the words stay as written."""
    title, lines = rc.own_lines(STORY)
    assert title == "What If There Is No Next Life"
    assert lines == [
        "You die. And then… nothing.",
        "Ko sits up in bed with his heart pounding, because the dream felt real.",
        'He types: "What if there is no next life?"',
    ]
    long = (
        "He had read the articles and watched the scientists talk for weeks on end, "
        "and he had found no proof either way about any of it at all."
    )
    assert rc.own_lines(long)[1] == [
        "He had read the articles and watched the scientists talk for weeks on end,",
        "and he had found no proof either way about any of it at all.",
    ]
    #: A short sentence stays in its own paragraph, never runs into the next one.
    assert rc.own_lines("No heaven. No next life. No you.\n\nKo wakes at three, heart pounding.")[
        1
    ] == ["No heaven. No next life. No you.", "Ko wakes at three, heart pounding."]
    assert rc.in_latin(STORY) and not rc.in_latin("မင်္ဂလာပါ ခင်ဗျာ")


async def test_the_director_plans_shots_but_the_lines_stay_word_for_word(monkeypatch):
    """However the plan words a line, it is said as the creator wrote it; a plan with the
    wrong number of shots goes back."""
    _, lines = rc.own_lines(STORY)
    asks: list[str] = []

    def plan(n: int) -> rc.Script:
        return rc.Script(
            title="t", point="p",
            shots=[rc.Shot(say="REWORDED", who=["you"], picture=f"Shot {k}", motion="",
                           moves=False, size=("close", "medium", "wide")[k % 3])
                   for k in range(n)],
        )  # fmt: skip

    plans = iter([plan(2), plan(len(lines))])

    class Director:
        async def structured(self, ask, cls):
            asks.append(ask.parts[0])
            return SimpleNamespace(value=next(plans))

    monkeypatch.setattr(rc.ai, "text", lambda *a, **k: Director())
    script = await rc.stage(lines, formats.STORY, formats.STORY.roles)
    assert [s.say for s in script.shots] == lines
    assert len(asks) == 2 and "there must be exactly 3" in asks[1]
    assert "1. You die. And then… nothing." in asks[0]


async def test_your_own_story_in_burmese_with_english_subtitles(
    api, maker, user_id, stood_in, monkeypatch, tmp_path
):
    """No facts are looked up and nothing is written: the director plans a shot for each of
    the creator's lines, they are put into Burmese and said, and the English lines are shown
    under the Burmese voice. Drawn in watercolour, as picked."""
    planned: list[list[str]] = []

    async def stage(lines, recipe, roles, motion="all", **k):
        planned.append(list(lines))
        return rc.Script(
            title="The director's title", point="Live this one.",
            shots=[rc.Shot(say=x, who=["you"], picture=f"Ko, shot {i}", motion="",
                           moves=False, size=("close", "medium", "wide")[i % 3])
                   for i, x in enumerate(lines)],
        )  # fmt: skip

    monkeypatch.setattr(rc, "stage", stage)
    before = await _available(maker, user_id)
    r = await api.post(
        "/series/episodes",
        json={
            "format": "story",
            "script": STORY,
            "language": "my",
            "subtitles": "en",
            "character": {"kind": "custom", "description": "a man of thirty-one", "style": "water"},
        },
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    assert ep["state"] == "writing" and ep["topic"] == "What If There Is No Next Life"
    assert before - await _available(maker, user_id) == int(SERIES_WRITE)
    assert ep["look"] == "water" and ep["character"]["roles"][0]["description"] == (
        "a man of thirty-one"
    )
    eid = ep["id"]
    for step in ("write", "board", "animate"):
        await _run(maker, tmp_path, series_stage.series, eid, step=step, user_id=str(user_id))
    e = await _episode(maker, eid)
    _, lines = rc.own_lines(STORY)
    assert planned == [lines] and stood_in["research"] == [] and stood_in["write"] == []
    assert e.title == "What If There Is No Next Life" and e.film["own"]
    assert e.film["spoken"] == [f"[my] {x}" for x in lines]
    #: The creator corrects a Burmese line: the voice says it, the English stays theirs.
    fixed = [f"[my] {x}" for x in lines]
    fixed[0] = "ပြင်ထားတဲ့ စာကြောင်း"
    async with maker() as s:
        row = await s.get(Episode, uuid.UUID(eid))
        assert row is not None
        film = dict(row.film)
        film.update(spoken=fixed, edited=[0])
        row.film = film
        await s.commit()
    await _run(maker, tmp_path, series_stage.series, eid, step="make", user_id=str(user_id))
    props = like.props(await _episode(maker, eid), "my")
    assert [s["text"] for s in props["subs"]] == lines and props["subs_language"] == "en"


async def test_a_script_too_long_or_empty_is_refused(api, user_id):
    long = " ".join(f"Line number {k} is here." for k in range(rc.OWN_LINES + 1))
    for script, says in ((long, "keep it to 40"), ("---\n# Only a title", "has no lines")):
        r = await api.post(
            "/series/episodes", json={"format": "story", "script": script}, headers=auth(user_id)
        )
        assert r.status_code == 400 and says in r.text, r.text
    r = await api.post("/series/episodes", json={"format": "story"}, headers=auth(user_id))
    assert r.status_code == 400 and "topic" in r.text


async def test_a_show_of_your_own_story_is_drawn_in_the_style_picked(api, user_id):
    r = await api.post(
        "/series/shows",
        json={
            "name": "Stories",
            "format": "story",
            "character": {"kind": "custom", "description": "a man", "style": "water"},
        },
        headers=auth(user_id),
    )
    assert r.status_code == 201 and r.json()["look"] == "water", r.text


def test_claude_is_asked_for_every_field_and_only_the_format_s_extras():
    """The API refuses a script schema with many optional fields as too complex: every field
    is required, and a format without extras is not asked for them."""
    for extras, has in (([], set()), (formats.SURVIVE_EXTRAS, set(formats.SURVIVE_EXTRAS))):
        schema = rc._asked(extras).model_json_schema()
        shot = schema["$defs"]["Shot"]
        assert set(shot["required"]) == set(shot["properties"])
        assert set(schema["required"]) == set(schema["properties"])
        assert {"clock", "health", "card", "stat", "verdict"} & set(shot["properties"]) == has
    answer = rc._asked(formats.SURVIVE_EXTRAS).model_validate(
        {**SCRIPT.model_dump(), "outline": None, "shots": [
            {**s.model_dump(), "card": {"kicker": "", "big": "", "small": ""},
             "stat": {"big": "", "small": ""}, "health": 1.4}
            for s in SCRIPT.shots]}
    )  # fmt: skip
    script = rc._as_script(answer)
    assert script.shots[0].card is None and script.shots[0].health == 1.0


async def test_a_script_written_again_with_more_shots_draws_a_whole_new_board(
    api, maker, user_id, stood_in, monkeypatch, tmp_path
):
    """The old board's checks, voices and lengths were the old script's: a longer script is
    drawn whole, never against the shorter board's checks."""
    ep = (
        await api.post("/series/episodes", json={"topic": "A night on the ice"},
                       headers=auth(user_id))
    ).json()  # fmt: skip
    for step in ("research", "write", "board"):
        await _run(maker, tmp_path, series_stage.series, ep["id"], step=step)
    assert len((await _episode(maker, ep["id"])).timing["board"]) == 3
    longer = SCRIPT.model_copy(update={"shots": [*SCRIPT.shots, *SCRIPT.shots[1:]]})

    async def write_longer(*a, **k):
        return longer, dr.Review(retell="You freeze.", who="You.", ok=True)

    monkeypatch.setattr(rc, "write", write_longer)
    for step in ("write", "board"):
        await _run(maker, tmp_path, series_stage.series, ep["id"], step=step)
    e = await _episode(maker, ep["id"])
    assert e.state == "board" and len(e.timing["board"]) == 5
    assert all(f"pic_{k}" in e.files for k in range(5))


async def test_a_series_step_is_tried_again_from_its_episode_only(api, maker, user_id):
    """The jobs list's "try again" would run a step beside one already asked for again."""
    ep = (
        await api.post("/series/episodes", json={"topic": "A night on the ice"},
                       headers=auth(user_id))
    ).json()  # fmt: skip
    async with maker() as s:
        job = await s.scalar(
            select(Job).where(Job.stage == "series", Job.payload["episode_id"].astext == ep["id"])
        )
        assert job is not None
        job.status = "failed"
        await s.commit()
    r = await api.post(f"/jobs/{job.id}/retry", headers=auth(user_id))
    assert r.status_code == 409 and "from its episode" in r.text


async def _show(api, user_id) -> str:
    show = await api.post(
        "/series/shows",
        json={"name": "Could I Live Through It?", "character": {"kind": "stick"}},
        headers=auth(user_id),
    )
    assert show.status_code == 201, show.text
    return show.json()["id"]


async def _series_jobs(maker, eps: list[dict]) -> list[str]:
    """Which of these episodes have had a step queued, in order."""
    ids = {e["id"] for e in eps}
    async with maker() as s:
        jobs = (
            (await s.execute(select(Job).where(Job.stage == "series").order_by(Job.created_at)))
            .scalars()
            .all()
        )
        return [j.payload["episode_id"] for j in jobs if j.payload.get("episode_id") in ids]


async def test_several_episodes_are_made_one_after_another(
    api, maker, user_id, tmp_path, monkeypatch
):
    """The first starts now, the others wait their turn; each starts when the one before it is
    ready, with only its own first step held."""
    sid = await _show(api, user_id)
    before = await _available(maker, user_id)
    r = await api.post(
        f"/series/shows/{sid}/episodes",
        json={"topics": ["A night on the ice", "Lost in the Sahara", "Trapped in a lift"]},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    eps = r.json()
    assert [e["state"] for e in eps] == ["researching", "waiting", "waiting"]
    assert all(e["character"]["autopilot"] for e in eps)
    assert before - await _available(maker, user_id) == int(SERIES_RESEARCH)
    assert await _series_jobs(maker, eps) == [eps[0]["id"]]
    #: The show's latest is the one being made, not one still waiting.
    listed = (await api.get("/series/shows", headers=auth(user_id))).json()
    assert (listed[0]["episodes"], listed[0]["latest"]) == (3, "A night on the ice")

    async def drawn(ctx, episode, language=""):
        return await ctx.assets.put_bytes(b"\0" * 16, kind=AssetKind.VIDEO, mime="video/mp4")

    monkeypatch.setattr(series_stage, "_render", drawn)
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(eps[0]["id"]))
        assert e is not None
        e.state = "rendering"
        await s.commit()
    await _run(maker, tmp_path, series_stage.render, eps[0]["id"], user_id=str(user_id))
    assert (await _episode(maker, eps[0]["id"])).state == "ready"
    assert (await _episode(maker, eps[1]["id"])).state == "researching"
    assert (await _episode(maker, eps[2]["id"])).state == "waiting"
    assert await _series_jobs(maker, eps) == [eps[0]["id"], eps[1]["id"]]


async def test_a_waiting_episode_can_start_now_and_the_line_moves_when_one_goes(
    api, maker, user_id
):
    sid = await _show(api, user_id)
    eps = (
        await api.post(
            f"/series/shows/{sid}/episodes",
            json={"topics": ["A night on the ice", "Lost in the Sahara", "Trapped in a lift"]},
            headers=auth(user_id),
        )
    ).json()
    #: Started now, beside the one before it.
    r = await api.post(f"/series/episodes/{eps[2]['id']}/begin", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "researching"
    again = await api.post(f"/series/episodes/{eps[2]['id']}/begin", headers=auth(user_id))
    assert again.status_code == 409
    #: The first stopped at its facts and deleted: the second, still waiting, starts.
    async with maker() as s:
        for k in (0, 2):
            e = await s.get(Episode, uuid.UUID(eps[k]["id"]))
            assert e is not None
            e.state = "facts"
        await s.commit()
    gone = await api.delete(f"/series/episodes/{eps[0]['id']}", headers=auth(user_id))
    assert gone.status_code == 204
    #: The third is still on Autopilot at its facts: its turn, so the second waits.
    assert (await _episode(maker, eps[1]["id"])).state == "waiting"
    gone = await api.delete(f"/series/episodes/{eps[2]['id']}", headers=auth(user_id))
    assert (await _episode(maker, eps[1]["id"])).state == "researching"


async def test_several_need_topics_each_their_own_and_the_credits_for_the_first(
    api, maker, user_id
):
    sid = await _show(api, user_id)
    url = f"/series/shows/{sid}/episodes"
    same = await api.post(
        url, json={"topics": ["Lost in the Sahara", "lost in the  sahara!"]}, headers=auth(user_id)
    )
    assert same.status_code == 400
    one = await api.post(url, json={"topics": ["Lost in the Sahara"]}, headers=auth(user_id))
    assert one.status_code == 422
    async with maker() as s:
        available, _, _ = await Ledger(s).balance(user_id)
        await Ledger(s).charge(user_id, Cents(int(available) - 2), reason="test")
        await s.commit()
    short = await api.post(
        url, json={"topics": ["Lost in the Sahara", "Trapped in a lift"]}, headers=auth(user_id)
    )
    assert short.status_code == 402
    listed = (await api.get("/series/shows", headers=auth(user_id))).json()
    assert listed[0]["episodes"] == 0


async def test_a_show_is_offered_new_ideas_none_it_has_made(api, user_id, monkeypatch):
    asked: list[dict] = []

    async def ideas(**k):
        asked.append(k)
        return topics.fresh(["Lost in the Sahara", "A night in a cave"], k["made"])

    monkeypatch.setattr(topics, "ideas", ideas)
    sid = await _show(api, user_id)
    await api.post(
        "/series/episodes",
        json={"topic": "Lost in the Sahara", "show_id": sid},
        headers=auth(user_id),
    )
    r = await api.post(f"/series/shows/{sid}/ideas", headers=auth(user_id))
    assert r.status_code == 200, r.text
    assert r.json()["character"]["ideas"] == ["A night in a cave"]
    assert "Lost in the Sahara" in asked[0]["made"]
    assert "Could You Survive?" in asked[0]["what"]
    assert formats.SURVIVE_IDEAS[0] in asked[0]["examples"]
    #: Asked again, what it was offered is not offered again.
    await api.post(f"/series/shows/{sid}/ideas", headers=auth(user_id))
    assert "A night in a cave" in asked[1]["examples"]


def test_topics_written_a_little_differently_are_the_same_one():
    assert topics.fresh(
        ["Lost in the Sahara!", "lost in the  sahara", "A week on an island", "ok"],
        ["A WEEK ON AN ISLAND"],
    ) == ["Lost in the Sahara!"]
