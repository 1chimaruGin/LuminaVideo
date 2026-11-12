"""Make one like this: a sample read as a recipe, a show made in it, and an episode made step by
step — facts, script, storyboard, clips, the video in two languages.

Claude, Gemini, speech and music are stood in; the routes, the holds, the steps, the database
and the files each leaves are the real code path. Pictures and clips come from the fake
provider. The sample is a real (tiny) video with real cuts, read by the real ffmpeg.
"""

from __future__ import annotations

import asyncio
import math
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
from lumina.db.models import Channel, Episode, Job, Show, User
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
from lumina.intelligence import recipe as rc
from lumina.intelligence import survive
from lumina.intelligence.pricing import RECIPE_BOARD, RECIPE_CAST, RECIPE_STUDY
from lumina.state import owners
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
        s.add(Channel(user_id=u.id, name="Like", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(2_000))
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


def _ctx(s, tmp_path: Path) -> Ctx:
    return Ctx(
        session=s,
        router=Router(providers=[FakeProvider()]),
        assets=AssetStore(s, LocalBlobs(tmp_path)),
        ledger=Ledger(s),
    )


async def _run(maker, tmp_path: Path, payload: dict) -> dict:
    """One Series step run as the worker runs it: its own session, committed when it returns."""
    async with maker() as s:
        out = await series_stage.series(_ctx(s, tmp_path), payload)
        await s.commit()
        return out


RECIPE = rc.Recipe(
    format="A narrated cartoon explainer: why a kind habit hurts a wild animal.",
    summary="Why a kind-looking habit really hurts a wild animal.",
    language="my",
    length_s=219,
    shots=70,
    seconds_per_shot=3.1,
    beats=[
        rc.Beat(name="The hook", share=10, does="A kind act, called harmful"),
        rc.Beat(name="What it does", share=60, does="Step by step"),
        rc.Beat(name="What to do", share=30, does="One plain ask"),
    ],
    hook="A cute picture and a dark claim.",
    narration="One calm narrator.",
    on_screen_text="Yellow subtitles.",
    motion="Short animated clips.",
    sound="Soft music under the voice.",
    claims="A few numbers, each made into a picture.",
    ending="Asks the viewer to stop.",
    look="Flat 2D chibi cartoon.",
    roles=[
        rc.Role(
            id="visitor",
            title="The visitor",
            line="Means well.",
            when="every",
            description="A young man in a yellow hat.",
        ),
        rc.Role(id="animal", title="The animal", line="Cute but wild.", when="topic"),
    ],
    ideas=["Feeding ducks bread"],
    avoid=["Their bear"],
)

SCRIPT = rc.Script(
    title="The Kind Snack",
    point="Feeding monkeys hurts them.",
    cast=[
        rc.Cast(id="animal", description="A long-tailed macaque with olive-grey fur."),
        rc.Cast(id="ranger", description="An older park ranger, grey beard, green cap."),
    ],
    shots=[
        rc.Shot(
            say="Handing a monkey a snack feels kind.",
            who=["visitor", "animal"],
            picture="A visitor offers a chip to a monkey.",
            motion="The monkey takes it.",
            size="close",
            place="The visitor on the left facing right; the monkey on a wall at the right.",
            steps=["The visitor holds out the chip", "The monkey reaches and takes it"],
            props="One chip: the visitor's hand, then the monkey's.",
            ends="The monkey eats on the wall; the visitor smiles.",
            rule="Exactly one visitor and one monkey.",
        ),
        rc.Shot(
            say="Soon it waits by the road.",
            who=["animal", "ranger"],
            picture="A monkey sits by a road; a ranger watches.",
            motion="A car passes.",
            size="wide",
            move="pan_left",
            place="The monkey at the roadside on the left; the ranger far right.",
            steps=["A car passes", "The monkey turns its head after it"],
        ),
        rc.Shot(
            say="So keep your snacks hidden.",
            who=["visitor"],
            picture="The visitor zips his bag.",
            motion="He walks away.",
            place="The visitor in the middle, facing the viewer.",
            steps=["He zips his bag", "He turns and walks away"],
        ),
    ],
)


REVIEW = dr.Review(retell="A man feeds a monkey; it learns to wait by roads.", who="He feeds it.",
                   lost=[], ok=True)  # fmt: skip


@pytest.fixture
def stood_in(monkeypatch) -> dict[str, list]:
    """Claude, Gemini, speech and music answered here; what each was asked, recorded."""
    asked: dict[str, list] = {
        "study": [],
        "research": [],
        "write": [],
        "localize": [],
        "check": [],
        "said": [],
        "music": [],
    }

    async def study(frames, shots, transcript, length_s):
        asked["study"].append((len(frames), shots, transcript, length_s))
        return RECIPE

    async def research(topic, recipe):
        asked["research"].append(topic)
        return survive.Facts(
            sheet="- Fed monkeys bite.\nNever say: all monkeys bite.", sources=["cdc.gov"]
        )

    async def write(topic, sheet, recipe, roles, seconds, language, motion="all", **_):
        asked["write"].append((topic, seconds, language, [r.id for r in roles]))
        asked.setdefault("motion", []).append(motion)
        if motion == "some":
            #: The writer marks the shots that need motion: here only the first.
            marked = [s.model_copy(update={"moves": k == 0}) for k, s in enumerate(SCRIPT.shots)]
            return SCRIPT.model_copy(update={"shots": marked}), REVIEW
        return SCRIPT, REVIEW

    async def localize(lines, language, mixed=False):
        asked["localize"].append(language)
        asked.setdefault("put_from", []).append((language, mixed, list(lines)))
        return lines if language == "en" else [f"[{language}] {x}" for x in lines]

    async def check(image, say, picture, cast, things=None, look=""):
        asked["check"].append(say)
        #: The second picture shows the wrong thing the first time it is drawn.
        wrong = say.startswith("Soon") and asked["check"].count(say) == 1
        return rc.Verdict(
            problem="wrong_moment" if wrong else "none",
            why="No road." if wrong else "",
            picture="A monkey on a roadside wall." if wrong else "",
        )

    async def lines(texts, *, language, voice):
        asked["said"].append((language, list(texts)))
        return [b"\0\0" * speak.RATE * 2 for _ in texts]  # two seconds each

    async def compose(prompt):
        asked["music"].append(prompt)
        return b"ID3" + b"\0" * 64

    def unheard(**_):
        raise RuntimeError("no speech engine in tests")

    monkeypatch.setattr(rc, "study", study)
    monkeypatch.setattr(rc, "research", research)
    monkeypatch.setattr(rc, "write", write)
    monkeypatch.setattr(rc, "localize", localize)
    monkeypatch.setattr(rc, "check", check)
    monkeypatch.setattr(speak, "lines", lines)
    monkeypatch.setattr(music_mod, "compose", compose)
    monkeypatch.setattr(like.hear, "transcriber", unheard)
    return asked


async def _sample_video(maker, tmp_path: Path, user_id=None) -> str:
    """A six-second video in three colours: three shots, cut where the colour changes."""
    out = tmp_path / "sample.mp4"
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "color=c=red:s=320x568:d=2",
        "-f", "lavfi", "-i", "color=c=blue:s=320x568:d=2",
        "-f", "lavfi", "-i", "color=c=green:s=320x568:d=2",
        "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0", "-pix_fmt", "yuv420p", str(out),
    )  # fmt: skip
    await proc.wait()
    async with maker() as s:
        asset = await AssetStore(s, LocalBlobs(tmp_path)).put_path(
            out, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=6000
        )
        if user_id is not None:
            #: Uploaded by this user, as `/uploads` records it (#27).
            await owners.claim(s, user_id, [asset.id])
        await s.commit()
        return str(asset.id)


async def _studied(api, maker, user_id, tmp_path) -> dict:
    video = await _sample_video(maker, tmp_path, user_id)
    r = await api.post("/series/samples", json={"asset_id": video, "name": "ref.MOV"},
                       headers=auth(user_id))  # fmt: skip
    assert r.status_code == 201, r.text
    sample = r.json()
    assert sample["state"] == "studying"
    await _run(maker, tmp_path, {"step": "study", "sample_id": sample["id"]})
    return (await api.get(f"/series/samples/{sample['id']}", headers=auth(user_id))).json()


async def test_a_sample_is_read_as_a_recipe(api, maker, user_id, stood_in, tmp_path):
    before = await _available(maker, user_id)
    sample = await _studied(api, maker, user_id, tmp_path)
    assert sample["state"] == "ready" and sample["recipe"]["format"] == RECIPE.format
    frames, shots, transcript, length = stood_in["study"][0]
    #: Its three shots were found where the colour changes, a frame of each sent in one tile.
    assert shots.count("\n") == 2 and frames == 1 and length == pytest.approx(6, abs=0.2)
    assert transcript == ""  # no speech engine here: a silent sample is still a sample
    assert 1 <= len(sample["strip"]) <= 12 and all(x["asset_id"] for x in sample["strip"])
    assert before - await _available(maker, user_id) == int(RECIPE_STUDY)


async def test_a_sample_that_cannot_be_read_says_why_and_refunds(
    api, maker, user_id, stood_in, tmp_path, monkeypatch
):
    async def unreadable(*_):
        raise rc.RecipeError("Could not read that video just now. Try again.")

    monkeypatch.setattr(rc, "study", unreadable)
    video = await _sample_video(maker, tmp_path, user_id)
    sample = (await api.post("/series/samples", json={"asset_id": video},
                             headers=auth(user_id))).json()  # fmt: skip
    with pytest.raises(StepFailedError):
        await _run(maker, tmp_path, {"step": "study", "sample_id": sample["id"]})
    again = (await api.get(f"/series/samples/{sample['id']}", headers=auth(user_id))).json()
    assert again["state"] == "failed" and "Try again" in again["problem"]


async def _show(api, maker, user_id, tmp_path, **over) -> dict:
    sample = await _studied(api, maker, user_id, tmp_path)
    body = {
        "name": "The Kind Mistake", "format": "recipe", "sample_id": sample["id"],
        "look": "clay", "language": "my", "voice": "", "also": ["en"], "motion": "all",
        "seconds": 60,
        "roles": [
            {"id": "visitor", "title": "The visitor", "when": "every",
             "description": "A young man in a yellow bucket hat."},
            {"id": "animal", "title": "The animal", "when": "topic"},
        ],
        **over,
    }  # fmt: skip
    r = await api.post("/series/shows", json=body, headers=auth(user_id))
    assert r.status_code == 201, r.text
    return r.json()


async def test_a_show_made_like_a_sample_draws_its_cast(api, maker, user_id, stood_in, tmp_path):
    before = await _available(maker, user_id)
    show = await _show(api, maker, user_id, tmp_path)
    assert show["format"] == "recipe" and show["recipe"]["format"] == RECIPE.format
    assert show["also"] == ["en"] and [r["id"] for r in show["roles"]] == ["visitor", "animal"]
    await _run(maker, tmp_path, {"step": "cast", "show_id": show["id"]})
    async with maker() as s:
        roles = {r["id"]: r for r in (await s.get(Show, uuid.UUID(show["id"]))).roles}
    #: The visitor stays, so is drawn now; the animal changes with each topic, so is not.
    assert roles["visitor"]["sheet"] and not roles["animal"].get("sheet")
    assert before - await _available(maker, user_id) == int(RECIPE_STUDY) + int(RECIPE_CAST)


async def test_a_show_needs_a_studied_sample_and_its_cast(api, maker, user_id, stood_in, tmp_path):
    sample = await _studied(api, maker, user_id, tmp_path)
    base = {"name": "X", "format": "recipe", "sample_id": sample["id"], "look": "clay"}
    r = await api.post("/series/shows", json={**base, "roles": []}, headers=auth(user_id))
    assert r.status_code == 400
    nobody = [{"id": "host", "title": "The host", "when": "every"}]
    r = await api.post("/series/shows", json={**base, "roles": nobody}, headers=auth(user_id))
    assert r.status_code == 400 and "host" in r.json()["detail"].lower()
    r = await api.post("/series/shows", json={**base, "sample_id": str(uuid.uuid4()),
                       "roles": nobody}, headers=auth(user_id))  # fmt: skip
    assert r.status_code == 400


async def test_an_episode_is_made_like_the_sample_step_by_step(
    api, maker, user_id, stood_in, tmp_path
):
    show = await _show(api, maker, user_id, tmp_path)
    await _run(maker, tmp_path, {"step": "cast", "show_id": show["id"]})
    #: The page sends the show's format along; on its own, that format is refused.
    ep = (await api.post("/series/episodes", json={"topic": "Feeding monkeys at temples",
          "show_id": show["id"], "format": "recipe"}, headers=auth(user_id))).json()  # fmt: skip
    #: On its own, it needs its sample.
    alone = await api.post("/series/episodes", json={"topic": "Feeding monkeys at temples",
                           "format": "recipe"}, headers=auth(user_id))  # fmt: skip
    assert alone.status_code == 400
    eid = ep["id"]
    assert ep["format"] == "recipe" and ep["state"] == "researching"
    run = lambda step, **x: _run(maker, tmp_path, {"step": step, "episode_id": eid, **x})  # noqa: E731

    #: Nothing is drawn before the script, nothing moves before the storyboard.
    post = lambda step: api.post(f"/series/episodes/{eid}/{step}", headers=auth(user_id))  # noqa: E731
    assert (await post("board")).status_code == 409
    await run("research")
    assert (await post("write")).status_code == 200
    await run("write")
    e = await _episode(maker, eid)
    assert e.state == "script" and e.film["spoken"][0].startswith("[my]")
    #: What the director made of it is kept with the script, to read before anything is drawn.
    assert e.film["director"]["ok"] and e.film["director"]["retell"].startswith("A man")
    assert stood_in["write"][0] == ("Feeding monkeys at temples", 60, "my", ["visitor", "animal"])
    #: The creator changes a line in the show's language before anything is drawn.
    lines = list(e.film["spoken"])
    wrong = await api.patch(f"/series/episodes/{eid}", json={"lines": lines[:2]},
                            headers=auth(user_id))  # fmt: skip
    assert wrong.status_code == 400
    lines[1] = "[my] My own words."
    r = await api.patch(f"/series/episodes/{eid}", json={"lines": lines}, headers=auth(user_id))
    assert r.status_code == 200, r.text
    e = await _episode(maker, eid)
    assert e.film["spoken"][1] == "[my] My own words." and e.film["edited"] == [1]
    assert e.film["shots"][1]["say"] == "Soon it waits by the road."  # the English stays
    assert (await post("animate")).status_code == 409

    before = await _available(maker, user_id)
    r = await api.post(f"/series/episodes/{eid}/board", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "drawing"
    assert before - await _available(maker, user_id) == int(RECIPE_BOARD)
    await run("board")
    out = (await api.get(f"/series/episodes/{eid}", headers=auth(user_id))).json()
    assert out["state"] == "board"
    #: Every line has its picture; the topic's animal got its own sheet; the wrong one was
    #: drawn again and says why.
    assert all(f"pic_{k}" in out["files"] for k in range(3)), (out["files"], out["problem"])
    assert {"sheet_visitor", "sheet_animal"} <= set(out["files"])
    #: The ranger is no role, only someone the script needed: drawn once all the same.
    assert "sheet_ranger" in out["files"]
    assert out["board"][1] == {"ok": False, "why": "No road."} and out["board"][0]["ok"]

    r = await api.post(f"/series/episodes/{eid}/pictures/2", json={"change": "make him smile"},
                       headers=auth(user_id))  # fmt: skip
    assert r.status_code == 200
    await run("redraw", shot=2, change="make him smile")
    assert (await _episode(maker, eid)).state == "board"

    r = await api.post(f"/series/episodes/{eid}/animate", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "animating"
    await run("animate")
    e = await _episode(maker, eid)
    assert e.state == "clips" and all(f"clip_{k}" in e.files for k in range(3))
    assert "voice_my" in e.files and "music" in e.files
    assert e.timing["lengths"] == [2.0, 2.0, 2.0]

    r = await api.post(f"/series/episodes/{eid}/make", json={"voice": "m1"}, headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "rendering"
    await run("make")
    e = await _episode(maker, eid)
    #: The same clips, voiced again in English, and a render queued for each language.
    assert "voice_en" in e.files and set(e.timing["voices"]) == {"my", "en"}
    #: English is put from the creator's own words where they changed a line.
    assert ("en", True, ["Handing a monkey a snack feels kind.", "[my] My own words.",
            "So keep your snacks hidden."]) in stood_in["put_from"]  # fmt: skip
    assert ("en", ["Handing a monkey a snack feels kind.", "[my] My own words.",
                   "So keep your snacks hidden."]) in stood_in["said"]  # fmt: skip
    async with maker() as s:
        renders = (await s.execute(select(Job).where(Job.stage == "episode"))).scalars().all()
    queued = {j.payload.get("language") for j in renders if j.payload.get("episode_id") == eid}
    assert queued == {"my", "en"}
    props = like.props(e, "my")
    assert props["composition"] == "Recipe" and len(props["shots"]) == 3
    assert props["shots"][0]["clip"] == "clip_0.mp4" and props["voice"] == "voice_my.wav"
    assert props["shots"][1]["move"] == "pan_left"  # the director's move, for the renderer
    assert props["subs"][1]["text"].startswith("[my]")
    assert set(like.file_names(e, "en")) >= {"pic_0.png", "clip_2.mp4", "voice_en.wav", "music.mp3"}


async def test_one_video_is_made_like_a_sample_without_a_series(
    api, maker, user_id, stood_in, tmp_path
):
    """Make one like this (9 Nov 2026): one video by default, a series only if asked. Lumina
    casts it — every role described by the writer for the topic — in a look of ours."""
    sample = await _studied(api, maker, user_id, tmp_path)
    roles = [{"id": "visitor", "title": "The visitor", "when": "topic"},
             {"id": "animal", "title": "The animal", "when": "topic"}]  # fmt: skip
    body = {"topic": "Feeding monkeys at temples", "format": "recipe", "sample_id": sample["id"],
            "roles": roles, "look": "anime", "motion": "stills", "seconds": 60, "language": "my",
            "also": ["en", "my"]}  # fmt: skip
    r = await api.post("/series/episodes", json=body, headers=auth(user_id))
    assert r.status_code == 201, r.text
    ep = r.json()
    assert ep["format"] == "recipe" and ep["show_id"] is None and ep["state"] == "researching"
    e = await _episode(maker, ep["id"])
    plan = e.character
    assert plan["kind"] == "recipe" and plan["look"] == "anime" and e.look == "anime"
    assert plan["recipe"]["format"] == RECIPE.format and plan["also"] == ["en"]
    assert [x["when"] for x in plan["roles"]] == ["topic", "topic"] and plan["motion"] == "stills"
    #: A look that is not offered, or a role that stays with nobody in it, is refused.
    bad = await api.post("/series/episodes", json={**body, "look": "neon"}, headers=auth(user_id))
    assert bad.status_code == 400
    empty = [{"id": "host", "title": "The host", "when": "every"}]
    bad = await api.post("/series/episodes", json={**body, "roles": empty}, headers=auth(user_id))
    assert bad.status_code == 400 and "host" in bad.json()["detail"].lower()
    await _run(maker, tmp_path, {"step": "research", "episode_id": ep["id"]})
    assert (await _episode(maker, ep["id"])).state == "facts"


async def test_animated_and_still_moves_only_the_shots_the_writer_marked(
    api, maker, user_id, stood_in, tmp_path
):
    show = await _show(api, maker, user_id, tmp_path, motion="some")
    ep = (await api.post("/series/episodes", json={"topic": "Feeding ducks bread",
          "show_id": show["id"]}, headers=auth(user_id))).json()  # fmt: skip
    for step in ("research", "write", "board", "animate"):
        await _run(maker, tmp_path, {"step": step, "episode_id": ep["id"]})
    e = await _episode(maker, ep["id"])
    assert stood_in["motion"][-1] == "some"
    #: The writer marked only the opening: it moves, the other two are stills.
    assert sorted(k for k in e.files if k.startswith("clip_")) == ["clip_0"]
    assert all(f"pic_{k}" in e.files for k in range(3)) and e.state == "clips"
    props = like.props(e, "my")
    assert [s["clip"] for s in props["shots"]] == ["clip_0.mp4", None, None]

    stills = await _show(api, maker, user_id, tmp_path, motion="stills")
    ep2 = (await api.post("/series/episodes", json={"topic": "Feeding ducks bread",
           "show_id": stills["id"]}, headers=auth(user_id))).json()  # fmt: skip
    for step in ("research", "write", "board", "animate"):
        await _run(maker, tmp_path, {"step": step, "episode_id": ep2["id"]})
    e2 = await _episode(maker, ep2["id"])
    assert not [k for k in e2.files if k.startswith("clip_")] and e2.state == "clips"


async def test_a_music_service_that_fails_keeps_the_clips(
    api, maker, user_id, stood_in, tmp_path, monkeypatch
):
    """8 Nov 2026: Lyria's prepaid credits ran out after eleven HeyGen clips were made, and the
    whole step failed with them. The clips are kept and the video is made without music."""

    async def broke(prompt):
        raise RuntimeError("Lyria music 402: prepayment credits are depleted")

    monkeypatch.setattr(music_mod, "compose", broke)
    show = await _show(api, maker, user_id, tmp_path, motion="some")
    ep = (await api.post("/series/episodes", json={"topic": "Feeding ducks bread",
          "show_id": show["id"]}, headers=auth(user_id))).json()  # fmt: skip
    for step in ("research", "write", "board", "animate"):
        await _run(maker, tmp_path, {"step": step, "episode_id": ep["id"]})
    e = await _episode(maker, ep["id"])
    assert e.state == "clips" and "clip_0" in e.files and "music" not in e.files
    assert like.props(e, "my")["music"] is None


def test_some_shots_move_is_capped_and_never_empty():
    plan = {"motion": "some"}
    shots = [{"moves": True} for _ in range(10)]
    assert len(like._moving(plan, shots)) == 5  # at most 45% of ten, rounded up
    assert like._moving(plan, [{"moves": False}] * 9) == {0, 4, 8}  # none marked
    assert 0 in like._moving(plan, [{"moves": False}, {"moves": True}, {"moves": False}])
    assert like._moving({"motion": "all"}, shots) == set(range(10))


async def _episode(maker, episode_id: str) -> Episode:
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(episode_id))
        assert e is not None
        return e


def test_the_writer_is_held_to_short_plain_lines():
    roles = RECIPE.roles
    long = SCRIPT.model_copy(update={"shots": [
        rc.Shot(say="One two three four five six seven eight nine ten eleven twelve thirteen.",
                who=["ghost"], picture="x", motion="y"),
        *SCRIPT.shots,
    ], "cast": []})  # fmt: skip
    wrong = rc.problems(long, 4, roles)
    assert any("13 words" in w for w in wrong)
    assert any("ghost" in w for w in wrong)
    assert any("animal" in w for w in wrong)  # the topic's animal was not described
    assert rc.problems(SCRIPT, 3, roles) == []
    #: A shot that moves says where everyone is and what happens, step by step.
    vague = SCRIPT.model_copy(update={"shots": [SCRIPT.shots[0].model_copy(
        update={"place": "", "steps": []}), *SCRIPT.shots[1:]]})  # fmt: skip
    assert any("Shot 1 moves" in w for w in rc.problems(vague, 3, roles))
    still = vague.model_copy(update={"shots": [vague.shots[0].model_copy(update={"moves": False}),
                                               *vague.shots[1:]]})  # fmt: skip
    assert rc.problems(still, 3, roles) == []
    assert rc.shots_for(60, "en") == 13 and rc.shots_for(60, "my") == 12


def test_a_sample_look_is_the_samples_own_and_the_others_are_ours():
    assert rc.look_prompt("sample", RECIPE) == "Flat 2D chibi cartoon."
    assert "clay" in rc.look_prompt("clay", RECIPE)
    assert "watercolour" in rc.look_prompt("water")
    cave = rc.look_prompt("cave")
    assert "white filled round heads" in cave and "stick arms" in cave


def test_a_clip_is_told_who_is_where_and_what_happens_second_by_second():
    """The clip's prompt, whole and in order: never "the same characters" and one action, which
    let two people merge into one."""
    shot = SCRIPT.shots[0].model_dump()
    cast = {"visitor": "A young man in a yellow hat.", "animal": "A long-tailed macaque."}
    prompt = like._clip_prompt(shot, cast, "cave", RECIPE, 4.8)
    order = ["about 5 seconds", "white filled round heads", "VISITOR: A young man in a yellow hat",
             "ANIMAL: A long-tailed macaque", "Where they are: The visitor on the left",
             "Objects: One chip", "[0-2s] The visitor holds out the chip.",
             "[2-5s] The monkey reaches and takes it.", "It ends with: The monkey eats",
             "Rule: Exactly one visitor", "never merge"]  # fmt: skip
    at = [prompt.find(x) for x in order]
    assert -1 not in at and at == sorted(at), (prompt, at)
    assert "same characters" not in prompt
    #: An old script with only its one line of motion still makes a prompt.
    old = like._clip_prompt({"motion": "A car passes.", "who": ["animal"]}, cast, "clay", RECIPE,
                            2.4)  # fmt: skip
    assert "[0-2s] A car passes." in old and "ANIMAL:" in old


async def test_a_clip_already_paid_for_is_waited_out_through_a_dropped_connection(
    maker, tmp_path, monkeypatch
):
    """A dropped connection while waiting for a clip waits on the same job again: the clip was
    paid for when it was asked for, so it is never asked for twice."""
    import httpx

    tries = {"n": 0}
    real = like._await

    async def flaky(ctx, handle):
        tries["n"] += 1
        if tries["n"] == 1:
            raise httpx.ConnectTimeout("dropped")
        return await real(ctx, handle)

    monkeypatch.setattr(like, "_await", flaky)
    nap = asyncio.sleep
    monkeypatch.setattr(like.asyncio, "sleep", lambda *_: nap(0))
    async with maker() as s:
        ctx = _ctx(s, tmp_path)
        pic = await ctx.assets.put_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 32, kind=AssetKind.IMAGE,
                                         mime="image/png")  # fmt: skip
        result = await like._clip(ctx, await like._inline(ctx, str(pic.id)),
                                  {"motion": "The duck waddles."}, {}, "clay", RECIPE, 3.0,
                                  1)  # fmt: skip
        submitted = ctx.router.providers[0]._submissions
    assert result is not None and tries["n"] == 2 and submitted == 1


# ------------------------------------------------------------------------- the director


def test_the_director_catches_a_line_copied_from_the_sample():
    """The caveman episode said "Why work so hard, he asked, when others can work for you?",
    the sample's own line, quoted in its recipe's hook without quote marks."""
    sample = (
        "A cheerful worker meets a grinning recruiter holding glittering stones, and the first "
        "line is a tempting question: why work when others can work for you?"
    )
    lines = ["Grub hunted deer every morning.",
             "Why work so hard, he asked, when others can work for you?",
             "He was in the cave and then he was out."]  # fmt: skip
    found = dr.copied(lines, sample)
    assert len(found) == 1 and found[0].startswith("Shot 2 copies")
    #: Small words alone ("and then he was") are nobody's own.
    assert dr.copied(["And then he was in the cave."], "and then he was in the river") == []


def test_the_director_keeps_the_cut_varied_and_the_camera_calm_when_things_move():
    assert dr.rhythm(["close", "wide", "medium", "close"]) == []
    flat = dr.rhythm(["wide", "medium", "medium", "medium"])
    assert any("Shot 1" in x for x in flat) and any("Shots 2-4" in x for x in flat)
    assert dr.settle("pan_left", moves=True) == "push_in"  # the characters carry the motion
    assert dr.settle("pan_left", moves=False) == "pan_left"  # a still may travel
    assert dr.settle("zoom", moves=False) == "push_in"


async def test_the_writer_writes_again_until_the_director_follows_it(monkeypatch):
    """A draft that keeps every rule but loses a viewer is written again with the director's
    notes; the notes the director gave last are kept."""
    drafts: list[str] = []

    class Writer:
        async def structured(self, ask, cls):
            drafts.append(ask.parts[0])
            return SimpleNamespace(value=SCRIPT.model_copy(update={"cast": SCRIPT.cast}))

    heard = iter([
        dr.Review(retell="Someone feeds something.", who="?", ok=False,
                  lost=[dr.Note(shot=2, what="Who is the ranger? He is never introduced.")]),
        REVIEW,
    ])  # fmt: skip

    async def listen(lines, point, sample=""):
        return next(heard)

    monkeypatch.setattr(rc.ai, "text", lambda *a, **k: Writer())
    monkeypatch.setattr(rc, "shots_for", lambda *_: 3)
    monkeypatch.setattr(dr, "listen", listen)
    script, review = await rc.write("Feeding monkeys", "- facts", RECIPE, RECIPE.roles, 14, "en")
    assert len(drafts) == 2 and review is REVIEW
    assert "Shot 2: Who is the ranger?" in drafts[1] and "A viewer retold it as" in drafts[1]
    assert script.shots[0].move == "push_in"


async def test_a_joke_that_loses_a_step_is_written_again_and_keeps_its_numbers(monkeypatch):
    """8 Nov 2026: the genie joke lost "when they finally finished", so the genie seemed to ask
    their ages before anything happened. A joke is as long as it needs, keeps its numbers, and
    a draft that drops a step of it goes back with that step named."""
    assert rc.joke_shots("word " * 270) == 30 and rc.joke_shots("short joke") == 6
    drafts: list[str] = []

    class Writer:
        async def structured(self, ask, cls):
            drafts.append(ask.parts[0])
            return SimpleNamespace(value=SCRIPT)

    kept = iter([['Shot 3: "when they finally finished" is missing; tell it.'], []])

    checked: list[list[str]] = []
    ears: list[bool] = []

    async def faithful(lines, joke):
        checked.append(lines)
        return next(kept)

    async def listen(lines, point, sample="", *, joke=False):
        ears.append(joke)
        return REVIEW

    monkeypatch.setattr(rc.ai, "text", lambda *a, **k: Writer())
    monkeypatch.setattr(rc, "joke_shots", lambda *_: 3)
    monkeypatch.setattr(rc, "shots_for", lambda *_: 3)
    monkeypatch.setattr(dr, "faithful", faithful)
    monkeypatch.setattr(dr, "listen", listen)
    joke = "A genie grants three wishes. When they finally finished, he laughed."
    await rc.write("The Genie", "", RECIPE, RECIPE.roles, 14, "en", joke=joke)
    assert len(drafts) == 2 and "when they finally finished" in drafts[1]
    #: Its pictures are checked with its lines, and it is heard as a joke, never explained.
    assert "[picture: " in checked[0][0] and ears == [True]
    numbers = SCRIPT.model_copy(update={"shots": [
        s.model_copy(update={"say": "1000 years, 100 million, 35 and 35."}) for s in SCRIPT.shots
    ]})  # fmt: skip
    assert any("numbers" in w for w in rc.problems(numbers, 3, RECIPE.roles))
    assert not any("numbers" in w for w in rc.problems(numbers, 3, RECIPE.roles, joke=True))


async def test_a_rewrite_that_fails_keeps_the_draft_before_it(monkeypatch):
    """The third draft of the first Stone Age episode was cut off mid-answer and the whole step
    failed, losing two good drafts. Now the last draft that kept the rules is kept, with the
    director's notes on it, and the rewrite is given the draft it is fixing."""
    asked: list[str] = []

    class Writer:
        async def structured(self, ask, cls):
            asked.append(ask.parts[0])
            if len(asked) == 2:
                raise ValueError("Invalid JSON: EOF while parsing a string")
            return SimpleNamespace(value=SCRIPT)

    unsure = dr.Review(retell="Someone feeds a monkey.", who="?", ok=False,
                       lost=[dr.Note(shot=1, what="Who is he?")])  # fmt: skip

    async def listen(lines, point, sample=""):
        return unsure

    monkeypatch.setattr(rc.ai, "text", lambda *a, **k: Writer())
    monkeypatch.setattr(rc, "shots_for", lambda *_: 3)
    monkeypatch.setattr(dr, "listen", listen)
    script, review = await rc.write("Feeding monkeys", "- facts", RECIPE, RECIPE.roles, 14, "en")
    assert script.title == SCRIPT.title and review is unsure
    assert "Your last draft:" in asked[1] and '"title":"The Kind Snack"' in asked[1]


def test_a_short_episode_keeps_few_people_and_few_steps():
    """Thirteen lines of twelve words cannot introduce six people or tell seven steps: the Balm
    Club's drafts tried, and the director lost track of all of them."""
    crowd = rc.Script.model_validate(
        {
            **SCRIPT.model_dump(),
            "outline": {
                "people": [{"id": x, "name": x.title(), "job": "x"}
                           for x in ("tonk", "zarg", "pebba", "gorp", "pip")],
                "thing": "Zarg sells Tonk a place in the Balm Club.",
                "chain": [f"step {k}" for k in range(7)],
                "ending": "Tonk recruits Pip.",
                "retell": "Tonk joins and loses.",
            },
        }
    )  # fmt: skip
    wrong = rc.problems(crowd, 13, RECIPE.roles)
    #: Both roles, the one that changes with the topic too, and one more.
    assert any("5 people" in w and "3 at most" in w for w in wrong)
    assert any("7 steps" in w and "4 at most" in w for w in wrong)
    assert rc.chain_most(13) == 4 and rc.chain_most(40) == 7 and rc.chain_most(6) == 4


async def test_polish_notes_are_shown_but_do_not_send_the_script_back(monkeypatch):
    """Only a place where a viewer loses the thread sends the script back: a director that
    lists every polish note as 'lost' never passes anything and burns every draft."""
    asked: list[str] = []

    class Writer:
        async def structured(self, ask, cls):
            asked.append(ask.parts[0])
            return SimpleNamespace(value=SCRIPT)

    polish = dr.Review(retell="A man feeds a monkey; it waits by roads.", who="He feeds it.",
                       lost=[], better=[dr.Note(shot=3, what="Say where he hides them.")],
                       ok=False)  # fmt: skip

    async def listen(lines, point, sample=""):
        return polish

    monkeypatch.setattr(rc.ai, "text", lambda *a, **k: Writer())
    monkeypatch.setattr(rc, "shots_for", lambda *_: 3)
    monkeypatch.setattr(dr, "listen", listen)
    _, review = await rc.write("Feeding monkeys", "- facts", RECIPE, RECIPE.roles, 14, "en")
    assert len(asked) == 1 and review is polish and review.better


async def test_the_creator_picks_the_engine_on_the_storyboard(
    api, maker, user_id, stood_in, tmp_path, monkeypatch
):
    """Standard (HeyGen) unless another is picked; the pick sets the price per second, moves
    every clip, and makes any clip again."""
    show = await _show(api, maker, user_id, tmp_path, motion="some", language="en", also=[])
    ep = (await api.post("/series/episodes", json={"topic": "Feeding ducks bread",
          "show_id": show["id"]}, headers=auth(user_id))).json()  # fmt: skip
    for step in ("research", "write", "board"):
        await _run(maker, tmp_path, {"step": step, "episode_id": ep["id"]})
    prices = (await api.get("/series/prices", headers=auth(user_id))).json()
    models = [(x["id"], x["model"]) for x in prices["engines"]]
    assert models == [
        ("standard", "HeyGen"),
        ("premium", "MiniMax H3 Turbo"),
        ("ultra", "MiniMax H3 Max"),
    ]
    per_s = {x["id"]: x["per_s"] for x in prices["engines"]}
    assert per_s["standard"] == prices["animate_per_s"] < per_s["premium"] < per_s["ultra"]

    asked: list[str] = []
    real = like._clip

    async def clip(*a, **k):
        asked.append(a[8] if len(a) > 8 else k.get("engine"))
        return await real(*a, **k)

    monkeypatch.setattr(like, "_clip", clip)
    before = await _available(maker, user_id)
    r = await api.post(f"/series/episodes/{ep['id']}/animate", json={"engine": "premium"},
                       headers=auth(user_id))  # fmt: skip
    assert r.status_code == 200, r.text
    held = before - await _available(maker, user_id)
    assert held == per_s["premium"] * math.ceil(60 * rc.SOME_MOVE)
    await _run(maker, tmp_path, {"step": "animate", "episode_id": ep["id"], "engine": "premium"})
    e = await _episode(maker, ep["id"])
    assert e.character["engine"] == "premium" and asked == ["premium"]
    #: Made again by the same engine, at its price.
    before = await _available(maker, user_id)
    r = await api.post(f"/series/episodes/{ep['id']}/clips/0", headers=auth(user_id))
    assert r.status_code == 200, r.text
    assert before - await _available(maker, user_id) == per_s["premium"] * math.ceil(2.0 + 0.4)
    bad = await api.post(f"/series/episodes/{ep['id']}/animate", json={"engine": "sora"},
                         headers=auth(user_id))  # fmt: skip
    assert bad.status_code in (409, 422)


async def test_a_picture_is_drawn_again_only_for_a_real_problem(monkeypatch):
    """The check names one problem from a short list or none; anything smaller passes. An
    answer cut off mid-way (the model thinks first) is asked for once more, not passed blind."""
    answers: list = [
        ValueError("Invalid JSON: EOF while parsing a string"),
        rc.Verdict(problem="none", why="He is not quite stocky."),
    ]
    asked: list = []
    types: list = []

    class Checker:
        async def structured(self, ask, cls):
            asked.append(ask.max_tokens)
            types.append(ask.parts[0].mime_type)
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            return SimpleNamespace(value=got)

    monkeypatch.setattr(rc.ai, "text", lambda *a, **k: Checker())
    jpeg = b"\xff\xd8\xff\xe0" + b"\0" * 16
    verdict = await rc.check(jpeg, "Dok agreed.", "Dok nods.", {"hero": "a caveman"})
    assert verdict.ok and len(asked) == 2 and asked[0] >= 4_000
    #: Claude is told what the picture really is: a JPEG labelled PNG is refused.
    assert types == ["image/jpeg", "image/jpeg"]
    assert not rc.Verdict(problem="extra_people", why="Two Doks.").ok
    #: Nothing to look at (the fake provider's pictures): passed without asking.
    assert (await rc.check(b"", "x", "y", {})).ok and len(asked) == 2
    assert rc.image_type(b"\x89PNG\r\n\x1a\n" + b"\0" * 8) == "image/png"
    assert rc.image_type(b"RIFF\0\0\0\0WEBPVP8 ") == "image/webp"


async def test_who_is_you_picks_the_look_and_the_main_character(
    api, maker, user_id, stood_in, tmp_path
):
    """The same "Who is 'you'?" pick as the regular Series: it sets the look, and "you" is the
    show's main role (its first that stays); the others are drawn in that look."""
    show = await _show(api, maker, user_id, tmp_path, look="who", character={"kind": "caveman"})
    assert show["look"] == "cave"
    roles = {r["id"]: r for r in show["roles"]}
    assert "spiky black hair" in roles["visitor"]["description"]  # "you", the caveman
    assert roles["animal"]["description"] == ""  # drawn for each topic, in the same look
    assert "flat colour" in rc.look_prompt("cave") and "desert" not in rc.look_prompt("cave")
    stick = await _show(api, maker, user_id, tmp_path, look="who", character={"kind": "beanie"})
    assert stick["look"] == "pop" and "red beanie" in stick["roles"][0]["description"]
    assert rc.look_prompt("pop").startswith("Full-colour 2D cartoon")
    own = await _show(api, maker, user_id, tmp_path, look="sample")
    assert own["look"] == "sample" and own["roles"][0]["description"].startswith("A young man")


# --------------------------------------------------------------------------- autopilot


async def _queued(maker, eid: str) -> list[dict]:
    """The Series steps queued for an episode, in the order they were queued."""
    async with maker() as s:
        jobs = (
            (await s.execute(select(Job).where(Job.stage == "series").order_by(Job.created_at)))
            .scalars()
            .all()
        )
    return [j.payload for j in jobs if j.payload.get("episode_id") == eid]


async def _follow(maker, tmp_path, eid: str) -> list[str]:
    """Run every step the episode queues, as the worker would, until it queues no more."""
    ran: set[str] = set()
    for _ in range(10):
        waiting = [p for p in await _queued(maker, eid) if p["asked"] not in ran]
        if not waiting:
            break
        ran.add(waiting[0]["asked"])
        await _run(maker, tmp_path, waiting[0])
    return [p["step"] for p in await _queued(maker, eid)]


async def test_autopilot_makes_an_episode_from_its_topic_to_its_video(
    api, maker, user_id, stood_in, tmp_path
):
    show = await _show(api, maker, user_id, tmp_path, motion="some", language="en", also=[])
    ep = (await api.post("/series/episodes", json={"topic": "Feeding ducks bread",
          "show_id": show["id"], "autopilot": True, "engine": "premium"},
          headers=auth(user_id))).json()  # fmt: skip
    #: The show remembers how its last episode was started.
    shows = (await api.get("/series/shows", headers=auth(user_id))).json()
    mine = next(x for x in shows if x["id"] == show["id"])
    assert mine["character"]["autopilot"] == {"on": True, "engine": "premium"}
    steps = await _follow(maker, tmp_path, ep["id"])
    assert steps == ["research", "write", "board", "animate", "make"]
    e = await _episode(maker, ep["id"])
    assert e.state == "rendering" and e.problem is None and e.character["engine"] == "premium"
    animate = next(p for p in await _queued(maker, ep["id"]) if p["step"] == "animate")
    assert animate["engine"] == "premium"
    async with maker() as s:
        renders = (await s.execute(select(Job).where(Job.stage == "episode"))).scalars().all()
    assert any(j.payload.get("episode_id") == ep["id"] for j in renders)


async def test_autopilot_stops_where_the_creator_is_needed(
    api, maker, user_id, stood_in, tmp_path, monkeypatch
):
    """The director still lost: it waits at the script, says why, and turning it off clears
    that; the creator then goes on by hand."""
    lost = dr.Review(retell="?", who="?", ok=False, lost=[dr.Note(shot=2, what="Who is he?")])

    async def write(topic, sheet, recipe, roles, seconds, language, motion="all", **_):
        return SCRIPT, lost

    monkeypatch.setattr(rc, "write", write)
    show = await _show(api, maker, user_id, tmp_path, language="en", also=[])
    ep = (await api.post("/series/episodes", json={"topic": "Feeding ducks bread",
          "show_id": show["id"], "autopilot": True}, headers=auth(user_id))).json()  # fmt: skip
    assert await _follow(maker, tmp_path, ep["id"]) == ["research", "write"]
    e = await _episode(maker, ep["id"])
    assert e.state == "script" and e.problem.startswith("Autopilot stopped: the director")
    r = await api.patch(f"/series/episodes/{ep['id']}", json={"autopilot": False},
                        headers=auth(user_id))  # fmt: skip
    assert r.status_code == 200 and r.json()["problem"] is None
    assert "autopilot" not in r.json()["character"]


async def test_saving_a_sample_show_s_settings_keeps_its_look_and_cast(
    api, maker, user_id, stood_in, tmp_path
):
    """Who "you" is was set with the recipe: a "you" sent with the settings is not used."""
    show = await _show(api, maker, user_id, tmp_path, look="who", character={"kind": "caveman"})
    r = await api.patch(
        f"/series/shows/{show['id']}",
        json={"name": "Renamed", "character": {"kind": "stick"}},
        headers=auth(user_id),
    )
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["name"] == "Renamed" and saved["look"] == "cave"
    assert saved["character"] == show["character"]
