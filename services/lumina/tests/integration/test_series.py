"""Series episodes, step by step: facts, script, then pictures, voice and music, then the render.

The research, the writer, the speech engine and the music model are stood in for; the routes,
the holds, the steps and what each leaves on the episode are the real code path. Pictures come
from the fake provider."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Episode, Job, User
from lumina.domain.errors import StepFailedError
from lumina.domain.money import Cents
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import series as series_stage
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import survive
from lumina.intelligence.pricing import (
    SERIES_MAKE,
    SERIES_MAKE_CAST,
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


FILM = survive.Film(
    title="A night on the ice",
    music="Sparse, cool ambient.",
    limit="24:00",
    wind=True,
    beats=["Could you survive a night on the ice?", "Minus thirty.", "Verdict: hours."],
    shots=[
        survive.Shot(
            bg="ice",
            clock="00:00",
            health=1,
            stick="stand",
            card=survive.Card(kicker="Could you survive", big="A night on the ice"),
            props=[survive.PropUse(name="flag", place="stand")],
        ),
        survive.Shot(bg="ice", clock="00:20", health=0.6, stick="hug", breath=True),
        survive.Shot(bg="paper", clock="03:00", health=0.1, stick="sit", verdict="Hours"),
    ],
    pictures=[
        survive.Picture(name="ice", kind="scene", prompt="A flat plain of ice."),
        survive.Picture(name="flag", kind="prop", prompt="A flag on a pole."),
    ],
)


@pytest.fixture
def stood_in(monkeypatch) -> dict[str, list]:
    """Research, writing, speech and music answered here; what each was asked, recorded."""
    asked: dict[str, list] = {"research": [], "write": [], "said": [], "music": []}

    async def research(topic):
        asked["research"].append(topic)
        return survive.Facts(
            sheet="- It is minus thirty.\nNever say: an exact time.", sources=["nasa.gov"]
        )

    async def write(topic, sheet, character=None):
        asked["write"].append(sheet)
        return survive.tidy(FILM)

    async def lines(texts, *, language, voice):
        asked["said"].append(list(texts))
        return [b"\0\0" * speak.RATE for _ in texts]

    async def compose(prompt):
        asked["music"].append(prompt)
        return b"ID3" + b"\0" * 64

    async def subtitle(beats, language):
        return [f"[{language}] {b}" for b in beats]

    monkeypatch.setattr(survive, "research", research)
    monkeypatch.setattr(survive, "write", write)
    monkeypatch.setattr(survive, "subtitle", subtitle)
    monkeypatch.setattr(speak, "lines", lines)
    monkeypatch.setattr(music_mod, "compose", compose)
    return asked


async def test_an_episode_is_made_in_checked_steps(api, maker, user_id, stood_in, tmp_path):
    before = await _available(maker, user_id)
    r = await api.post(
        "/series/episodes", json={"topic": "A night on the ice"}, headers=auth(user_id)
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    assert ep["state"] == "researching"
    assert before - await _available(maker, user_id) == int(SERIES_RESEARCH)

    #: The facts, looked up; the creator corrects them before the script is written.
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="research")
    assert (await _episode(maker, ep["id"])).state == "facts"
    r = await api.patch(
        f"/series/episodes/{ep['id']}",
        json={"facts": "- It is minus thirty-one."},
        headers=auth(user_id),
    )
    assert r.status_code == 200 and r.json()["facts"] == "- It is minus thirty-one."

    r = await api.post(f"/series/episodes/{ep['id']}/write", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "writing"
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="write")
    assert stood_in["write"] == ["- It is minus thirty-one."]
    written = await _episode(maker, ep["id"])
    assert written.state == "script" and written.title == "A night on the ice"

    #: A spoken line corrected at the script's check.
    beats = list(written.film["beats"])
    beats[1] = "Minus thirty-one."
    r = await api.patch(
        f"/series/episodes/{ep['id']}", json={"beats": beats}, headers=auth(user_id)
    )
    assert r.status_code == 200, r.text

    voice = (
        await api.get("/projects/voices", params={"language": "en"}, headers=auth(user_id))
    ).json()[0]["id"]
    held = await _available(maker, user_id)
    r = await api.post(
        f"/series/episodes/{ep['id']}/make",
        json={"language": "en", "voice": voice, "subtitles": "my"},
        headers=auth(user_id),
    )
    assert r.status_code == 200, r.text
    assert held - await _available(maker, user_id) == int(SERIES_MAKE)

    await _run(maker, tmp_path, series_stage.series, ep["id"], step="make", user_id=str(user_id))

    made = await _episode(maker, ep["id"])
    assert made.state == "rendering"
    assert stood_in["said"] == [beats]
    #: Every picture is kept; the fake provider draws dark gradients, so its scene is marked
    #: dark (the words over it go light) instead of being thrown away. Stick is drawn on top.
    assert set(made.files) == {"ice", "flag", "voice", "music"}
    assert all(s["dark"] for s in made.timing["shots"] if s["bg"] == "ice")
    assert made.timing["stick"] is True
    timing = made.timing
    #: One second a line, a short gap between.
    assert [b["start"] for b in timing["beats"]] == [0.0, 1.35, 2.7]
    assert timing["length"] == 3.7
    assert timing["beats"][1]["words"][0]["w"] == "Minus"
    assert timing["subs"]["1"] == "[my] Minus thirty-one."
    assert timing["clock"]["limit"] == "24:00" and timing["wind"] is True
    assert timing["shots"][0]["props"] == [{"name": "flag", "place": "stand"}]
    async with maker() as s:
        render = await s.scalar(
            select(Job).where(Job.stage == "episode", Job.payload["episode_id"].astext == ep["id"])
        )
        assert render is not None and render.pool == "cpu-render"


async def test_a_step_that_fails_puts_the_episode_back_with_the_reason(
    api, maker, user_id, monkeypatch, tmp_path
):
    async def refused(topic):
        return survive.Facts(sheet="", sources=[], refused="That topic is not one we cover.")

    monkeypatch.setattr(survive, "research", refused)
    ep = (
        await api.post(
            "/series/episodes", json={"topic": "Something we refuse"}, headers=auth(user_id)
        )
    ).json()
    with pytest.raises(StepFailedError):
        await _run(maker, tmp_path, series_stage.series, ep["id"], step="research")
    back = await _episode(maker, ep["id"])
    assert back.state == "failed" and back.problem == "That topic is not one we cover."
    #: And it can be asked again from there.
    r = await api.post(f"/series/episodes/{ep['id']}/research", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "researching"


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


def test_the_script_is_made_safe_to_draw():
    messy = FILM.model_copy(
        update={
            "beats": [*FILM.beats, "One more line."],
            "shots": [
                FILM.shots[0].model_copy(update={"bg": "Nowhere", "clock": "00:10"}),
                FILM.shots[1].model_copy(update={"clock": "00:05", "health": 0.9}),
            ],
            "pictures": [*FILM.pictures, survive.Picture(name="paper", kind="scene", prompt="x")],
        }
    )
    film = survive.tidy(messy)
    assert len(film.shots) == len(film.beats) == 4
    #: An unknown picture is the first scene; the clock never goes back; health never rises.
    assert film.shots[0].bg == "ice"
    assert [s.clock for s in film.shots[:2]] == ["00:10", "00:10"]
    assert film.shots[1].health <= film.shots[0].health
    assert "paper" not in [p.name for p in film.pictures]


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


def test_every_language_brings_its_own_way_of_being_said():
    #: Burmese brings its spoken-style rules; the prompt is plain text either way.
    assert isinstance(survive._style("my"), str) and survive._style("my")
    assert isinstance(survive._style("en"), str)


async def test_an_episode_is_put_into_burmese_said_and_shown(monkeypatch):
    """`localize` with a stand-in writer: the prompt is built for the language, and the words on
    screen come back one per shot, padded where the writer gave fewer."""
    asked: list = []

    class Writer:
        async def structured(self, ask, schema):
            asked.append(ask)
            from lumina.platform.ai.kinds import Answer

            return Answer(
                schema(
                    beats=["တစ်", "နှစ်", "သုံး"],
                    cards=[survive.Card(kicker="က", big="ခ")],
                    stats=[],
                    verdicts=[None, None, "နာရီပိုင်း"],
                    clock="အသက်ရှင်ချိန်",
                    last="ခံနိုင်မယ့်အချိန်",
                ),
                "stand-in",
            )

    tasks: list = []
    monkeypatch.setattr(survive.ai, "text", lambda *a, **k: tasks.append((a, k)) or Writer())
    screen = await survive.localize(FILM, "my")
    assert screen.beats == ["တစ်", "နှစ်", "သုံး"]
    assert len(screen.cards) == len(screen.stats) == len(screen.verdicts) == len(FILM.shots)
    assert screen.verdicts[2] == "နာရီပိုင်း"
    assert survive._style("my") in asked[0].system[0]
    #: Put into another language in the translation order (Gemini first for Burmese), not the
    #: writing one.
    assert tasks == [(("translate",), {"only": ("gemini",)})]


async def test_a_light_picture_is_kept_and_a_dark_one_is_not(tmp_path):
    import subprocess
    from types import SimpleNamespace

    def png(colour: str) -> bytes:
        out = tmp_path / f"{colour}.png"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={colour}:s=64x64",
                "-frames:v",
                "1",
                str(out),
            ],
            check=True,
        )
        return out.read_bytes()

    pictures = {"paper": png("0xf3eee3"), "night": png("0x101018")}

    async def read(asset_id):
        return pictures[asset_id]

    ctx = SimpleNamespace(assets=SimpleNamespace(read=read))
    assert not await series_stage._dark(ctx, "paper")
    assert await series_stage._dark(ctx, "night")


async def test_a_person_as_you_is_drawn_once_and_then_in_every_picture_with_them(
    api, maker, user_id, stood_in, tmp_path, monkeypatch
):
    r = await api.post(
        "/series/episodes",
        json={
            "topic": "A night on the ice",
            "character": {"kind": "historic"},
        },
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    ep = r.json()
    #: The look follows the character: a historical cartoon.
    assert ep["character"]["kind"] == "historic" and ep["look"] == "history"
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="research")
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="write")

    film = FILM.model_copy(
        update={
            "costume": "a 1920s polar explorer's fur parka and goggles",
            "pictures": [
                survive.Picture(name="ice", kind="scene", prompt="You on the ice.", you=True),
                survive.Picture(name="flag", kind="prop", prompt="A flag."),
            ],
        }
    )
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(ep["id"]))
        e.film = survive.tidy(film).model_dump()
        await s.commit()

    voice = (
        await api.get("/projects/voices", params={"language": "en"}, headers=auth(user_id))
    ).json()[0]["id"]
    held = await _available(maker, user_id)
    r = await api.post(
        f"/series/episodes/{ep['id']}/make",
        json={"language": "en", "voice": voice},
        headers=auth(user_id),
    )
    assert r.status_code == 200, r.text
    #: A cast costs more: every picture of them is drawn from the portrait.
    assert held - await _available(maker, user_id) == int(SERIES_MAKE_CAST)

    jobs: list = []
    real = series_stage._draw

    async def draw(ctx, picture, index, look, character, reference, design=""):
        jobs.append((picture.name, look, bool(reference) and picture.you, design))
        return await real(ctx, picture, index, look, character, reference, design)

    monkeypatch.setattr(series_stage, "_draw", draw)
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="make", user_id=str(user_id))
    made = await _episode(maker, ep["id"])
    #: The portrait first, then the scene with them in it drawn from it; the prop on its own.
    #: Every picture of them repeats the character's design, dressed for the story.
    assert jobs[0][:3] == ("you", "history", False) and "fur parka" in jobs[0][3]
    assert [j[:3] for j in jobs[1:]] in (
        [("ice", "history", True), ("flag", "history", False)],
        [("flag", "history", False), ("ice", "history", True)],
    )
    assert "you" in made.files and made.timing["stick"] is False


async def test_your_own_character_needs_saying_who_they_are(api, user_id):
    r = await api.post(
        "/series/episodes",
        json={"topic": "A night on the ice", "character": {"kind": "custom"}},
        headers=auth(user_id),
    )
    assert r.status_code == 400


async def test_a_picture_that_fails_twice_leaves_its_line_on_the_picture_before(
    api, maker, user_id, stood_in, tmp_path, monkeypatch
):
    ep = (
        await api.post(
            "/series/episodes", json={"topic": "A night on the ice"}, headers=auth(user_id)
        )
    ).json()
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="research")
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="write")
    film = FILM.model_copy(
        update={
            "pictures": [
                survive.Picture(name="p1", kind="scene", prompt="Ice."),
                survive.Picture(name="p2", kind="scene", prompt="Refused."),
            ],
            "shots": [
                FILM.shots[0].model_copy(update={"bg": "p1", "props": []}),
                FILM.shots[1].model_copy(update={"bg": "p2"}),
                FILM.shots[2].model_copy(update={"bg": "p2"}),
            ],
        }
    )
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(ep["id"]))
        e.film = survive.tidy(film).model_dump()
        await s.commit()
    voice = (
        await api.get("/projects/voices", params={"language": "en"}, headers=auth(user_id))
    ).json()[0]["id"]
    await api.post(
        f"/series/episodes/{ep['id']}/make",
        json={"language": "en", "voice": voice},
        headers=auth(user_id),
    )
    real = series_stage._draw
    tries: list = []

    async def draw(ctx, picture, index, look, character, reference, design=""):
        if picture.name == "p2":
            tries.append(index)
            raise survive.SurviveError("refused")
        return await real(ctx, picture, index, look, character, reference, design)

    monkeypatch.setattr(series_stage, "_draw", draw)
    await _run(maker, tmp_path, series_stage.series, ep["id"], step="make", user_id=str(user_id))
    made = await _episode(maker, ep["id"])
    assert len(tries) == 2 and made.state == "rendering"
    assert [s["bg"] for s in made.timing["shots"]] == ["p1", "p1", "p1"]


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
    assert ep["character"]["kind"] == "caveman"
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
    assert again["character"]["kind"] == "caveman"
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


async def test_autopilot_takes_a_could_you_survive_episode_to_its_video(
    api, maker, user_id, stood_in, tmp_path
):
    """On Autopilot, each step queues the next with its price held, as its button would."""
    voice = (
        await api.get("/projects/voices", params={"language": "en"}, headers=auth(user_id))
    ).json()[0]["id"]
    r = await api.post(
        "/series/episodes",
        json={"topic": "A night on the ice", "voice": voice, "autopilot": True},
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    ran: set[str] = set()
    for _ in range(5):
        async with maker() as s:
            jobs = (
                (await s.execute(select(Job).where(Job.stage == "series").order_by(Job.created_at)))
                .scalars()
                .all()
            )
        waiting = [
            j.payload for j in jobs
            if j.payload.get("episode_id") == eid and j.payload["asked"] not in ran
        ]  # fmt: skip
        if not waiting:
            break
        ran.add(waiting[0]["asked"])
        payload = {k: v for k, v in waiting[0].items() if k != "episode_id"}
        await _run(maker, tmp_path, series_stage.series, eid, **payload)
    made = await _episode(maker, eid)
    assert len(ran) == 3 and made.state == "rendering" and made.problem is None
