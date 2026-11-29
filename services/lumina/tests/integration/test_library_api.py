"""The library through the API: characters and places, drawn once, kept out of the video list."""

from __future__ import annotations

import os
import subprocess
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Job, LibraryItem, Scene, User
from lumina.domain.money import Cents
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def client():
    engine = create_async_engine(DB or "")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Test", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(100))
        await s.commit()
        uid = u.id

    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.headers["X-Lumina-User"] = str(uid)
        c.uid = uid  # type: ignore[attr-defined]
        c.maker = maker  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    await engine.dispose()


def _jpeg() -> bytes:
    return subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=orange:s=72x128",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "mjpeg",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout


async def _photo(client) -> str:
    r = await client.post("/uploads", files={"file": ("me.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()["asset_id"]


async def _jobs(client, item_id: str) -> list[Job]:
    async with client.maker() as s:
        item = await s.get(LibraryItem, uuid.UUID(item_id))
        return list(await s.scalars(select(Job).where(Job.project_id == item.project_id)))


async def test_a_person_from_words_draws_the_face_first_under_its_quoted_hold(client):
    quoted = (await client.get("/library/price", params={"kind": "person"})).json()["price"]
    r = await client.post(
        "/library",
        json={"kind": "person", "name": "Grandmother", "description": "white hair in a bun"},
    )
    assert r.status_code == 202, r.text
    item = r.json()
    assert item["state"] == "drawing" and item["views"] == [None, None, None]
    jobs = await _jobs(client, item["id"])
    assert len(jobs) == 1, "only the face; the views follow from it"
    async with client.maker() as s:
        held = (await Ledger(s).balance(client.uid))[1]
    assert 0 < held <= quoted, "the face is held now; the views when they are queued"

    listed = (await client.get("/library")).json()
    assert [x["name"] for x in listed] == ["Grandmother"]
    videos = (await client.get("/projects")).json()
    assert videos == [], "an item's workshop is not one of the videos"


async def test_a_person_from_a_photo_is_that_photo_and_two_views_drawn_from_it(client):
    photo = await _photo(client)
    r = await client.post(
        "/library", json={"kind": "person", "name": "Me", "photo_asset_id": photo}
    )
    assert r.status_code == 202, r.text
    assert r.json()["views"][0] == photo
    jobs = await _jobs(client, r.json()["id"])
    assert len(jobs) == 2
    async with client.maker() as s:
        item = await s.get(LibraryItem, uuid.UUID(r.json()["id"]))
        views = (
            await s.scalars(
                select(Scene)
                .join(Scene.plan)
                .where(Scene.index > 0)
                .where(Scene.plan.has(project_id=item.project_id))
            )
        ).all()
        assert all(v.ref_asset_ids == [photo] for v in views)


async def test_a_place_from_a_photo_costs_nothing_and_is_ready(client):
    photo = await _photo(client)
    assert (await client.get("/library/price", params={"kind": "place", "photo": True})).json()[
        "price"
    ] == 0
    r = await client.post(
        "/library", json={"kind": "place", "name": "My shop", "photo_asset_id": photo}
    )
    assert r.json()["state"] == "ready" and r.json()["views"] == [photo]


async def test_rename_redraw_and_delete(client):
    r = await client.post(
        "/library", json={"kind": "place", "name": "Well", "description": "an old stone well"}
    )
    iid = r.json()["id"]
    renamed = await client.patch(f"/library/{iid}", json={"name": "The well"})
    assert renamed.json()["name"] == "The well" and len(await _jobs(client, iid)) == 1
    again = await client.patch(f"/library/{iid}", json={"redraw": True})
    assert again.status_code == 200 and len(await _jobs(client, iid)) == 2
    assert (await client.delete(f"/library/{iid}")).status_code == 204
    assert (await client.get("/library")).json() == []


async def test_a_person_gets_an_at_name_and_keeps_a_voice(client):
    photo = await _photo(client)
    one = await client.post(
        "/library", json={"kind": "person", "name": "The Boss", "photo_asset_id": photo}
    )
    two = await client.post(
        "/library", json={"kind": "person", "name": "the boss", "photo_asset_id": photo}
    )
    assert one.json()["handle"] == "theboss" and two.json()["handle"] == "theboss2"
    assert one.json()["voice"] is None
    place = await client.post(
        "/library", json={"kind": "place", "name": "Shop", "photo_asset_id": photo}
    )
    assert place.json()["handle"] is None, "only people are called up by @name"

    iid = two.json()["id"]
    taken = await client.patch(f"/library/{iid}", json={"handle": "@TheBoss"})
    assert taken.status_code == 409, "no two characters share an @name, whatever the case"
    bad = await client.patch(f"/library/{iid}", json={"handle": "big boss"})
    assert bad.status_code == 400
    ok = await client.patch(f"/library/{iid}", json={"handle": "@Bigboss", "voice": "house:m1"})
    assert ok.json()["handle"] == "bigboss" and ok.json()["voice"] == "house:m1"
    same = await client.patch(f"/library/{iid}", json={"handle": "bigboss"})
    assert same.status_code == 200, "keeping your own @name is not taking someone else's"
    cleared = await client.patch(f"/library/{iid}", json={"voice": ""})
    assert cleared.json()["voice"] is None and cleared.json()["handle"] == "bigboss"
    assert len(await _jobs(client, iid)) == 2, "an @name or a voice draws nothing again"


async def test_nothing_to_draw_from_is_refused(client):
    r = await client.post("/library", json={"kind": "person", "name": "Nobody"})
    assert r.status_code == 400


async def test_a_story_draws_the_scenes_its_cast_is_in_from_their_pictures(client):
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = await _photo(client)
    person = (
        await client.post(
            "/library", json={"kind": "person", "name": "Grandmother", "photo_asset_id": photo}
        )
    ).json()
    r = await client.post(
        "/generate/story",
        json={
            "kind": "horror",
            "script": "My grandmother sang at night. The sky was dark.",
            "cast": [person["id"]],
        },
    )
    assert r.status_code == 201, r.text
    plan = (await client.get(f"/projects/{r.json()['project_id']}/plan")).json()
    first, second = plan["scenes"]
    assert plan["cast"] == [
        {
            "id": person["id"],
            "name": "Grandmother",
            "kind": "person",
            "face_asset_id": photo,
            "scene_ids": [first["id"]],
        }
    ]
    async with client.maker() as s:
        one = await s.get(Scene, uuid.UUID(first["id"]))
        two = await s.get(Scene, uuid.UUID(second["id"]))
        assert one.ref_asset_ids == [photo] and one.prompt.startswith("The pictures show")
        assert two.ref_asset_ids == []
    base = (
        await client.post(
            "/generate/script/quote",
            json={"script": "My grandmother sang at night. The sky was dark."},
        )
    ).json()["price"]
    from lumina.domain.plan import Aspect
    from lumina.execution.providers.enabled import enabled
    from lumina.intelligence.pricing import image_price, restyle_price

    each = int(restyle_price(enabled()))
    draw = int(image_price(enabled(), Aspect.VERTICAL))
    assert r.json()["price"] == base + each - draw, "her scene is a restyle in place of a drawing"
    async with client.maker() as s:
        before = (await Ledger(s).balance(client.uid))[1]
    drafted = await client.post(f"/generate/draw/{r.json()['project_id']}", json={})
    assert drafted.status_code == 202, drafted.text
    async with client.maker() as s:
        held = (await Ledger(s).balance(client.uid))[1]
    assert held - before == r.json()["price"], "the draft holds what was quoted"
    listed = (await client.get("/library")).json()
    assert next(x for x in listed if x["id"] == person["id"])["uses"] == 1


async def test_a_new_picture_redraws_their_scenes_and_a_new_place_joins_the_video(client):
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = await _photo(client)
    person = (
        await client.post(
            "/library", json={"kind": "person", "name": "Grandmother", "photo_asset_id": photo}
        )
    ).json()
    story = (
        await client.post(
            "/generate/story",
            json={
                "kind": "horror",
                "script": "My grandmother sang at night. The sky was dark.",
                "cast": [person["id"]],
            },
        )
    ).json()
    pid = story["project_id"]

    # Refreshing redraws the scenes drawn from her.
    q = {"item": person["id"], "mode": "refresh"}
    assert (await client.get(f"/generate/cast/{pid}/price", params=q)).json()["shots"] == 1

    newer = await _photo(client)
    await client.patch(f"/library/{person['id']}", json={"photo_asset_id": newer})
    quoted = (await client.get(f"/generate/cast/{pid}/price", params=q)).json()
    r = await client.post(
        f"/generate/cast/{pid}", json={"item_id": person["id"], "mode": "refresh"}
    )
    assert r.status_code == 202, r.text
    assert r.json() == quoted and quoted["shots"] == 1
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert plan["cast"][0]["face_asset_id"] == newer
    first = plan["scenes"][0]
    assert first["state"] == "previewing"
    async with client.maker() as s:
        assert (await s.get(Scene, uuid.UUID(first["id"]))).ref_asset_ids == [newer]

    place = (
        await client.post(
            "/library", json={"kind": "place", "name": "Sky", "photo_asset_id": photo}
        )
    ).json()
    added = await client.post(f"/generate/cast/{pid}", json={"item_id": place["id"], "mode": "add"})
    assert added.status_code == 202, added.text
    assert added.json()["shots"] == 1, "the line about the sky, which nobody was drawn into"
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert {c["name"] for c in plan["cast"]} == {"Grandmother", "Sky"}
    sky = next(c for c in plan["cast"] if c["name"] == "Sky")
    assert sky["scene_ids"] == [plan["scenes"][1]["id"]]


async def test_draw_it_holds_what_it_quoted_and_waits_for_the_cast_to_be_drawn(client, tmp_path):
    """The automatic cast: a member found in the story (set up here by hand, as Lumina's
    reader would) is drawn once, and the scenes they are in wait for that picture."""
    from datetime import UTC, datetime

    from lumina.db.models import Plan, Project

    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post(
        "/generate/story",
        json={"kind": "horror", "script": "My grandmother sang at night. The sky was dark."},
    )
    pid = r.json()["project_id"]
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert plan["await_draw"] is True and plan["cast_plan"] == []
    first, second = plan["scenes"]

    # Lumina's reader found a grandmother: an undrawn library item, in scene one.
    async with client.maker() as s:
        channel_id = (await s.get(Project, uuid.UUID(pid))).channel_id
        workshop = Project(
            channel_id=channel_id, title="Grandmother", recipe="explainer", language="en"
        )
        s.add(workshop)
        await s.flush()
        wplan = Plan(
            project_id=workshop.id, version=1, content={"title": "Grandmother", "tool": "library"}
        )
        s.add(wplan)
        await s.flush()
        workshop.current_plan_id = wplan.id
        face = Scene(
            plan_id=wplan.id,
            index=0,
            prompt="portrait",
            script_line="",
            duration_ms=4000,
            tier="image_motion",
            state="draft",
            ref_asset_ids=[],
        )
        s.add(face)
        item = LibraryItem(
            channel_id=channel_id,
            kind="person",
            name="Grandmother",
            description="old",
            look="dark",
            project_id=workshop.id,
        )
        s.add(item)
        await s.flush()
        story = await s.get(Plan, uuid.UUID(plan["id"]))
        story.content = {
            **story.content,
            "cast_plan": [{"item_id": str(item.id), "scene_ids": [first["id"]]}],
        }
        await s.commit()
        item_id, face_id = item.id, face.id

    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert [c["name"] for c in plan["cast_plan"]] == ["Grandmother"]
    quote = (await client.get(f"/generate/draw/{pid}/price")).json()
    assert (quote["scenes"], quote["cast"], quote["cast_scenes"]) == (1, 1, 1)
    async with client.maker() as s:
        before = (await Ledger(s).balance(client.uid))[1]
    drawn = await client.post(f"/generate/draw/{pid}", json={})
    assert drawn.status_code == 202, drawn.text
    assert drawn.json() == quote
    async with client.maker() as s:
        assert (await Ledger(s).balance(client.uid))[1] - before == quote["total"]
        waiting = (
            await s.scalars(select(Job).where(Job.payload["scene_id"].astext == first["id"]))
        ).all()
        assert len(waiting) == 1 and waiting[0].run_after > datetime(2099, 1, 1, tzinfo=UTC)
        plain = (
            await s.scalars(select(Job).where(Job.payload["scene_id"].astext == second["id"]))
        ).all()
        assert len(plain) == 1 and plain[0].run_after <= datetime.now(UTC)
        assert (await s.get(Scene, face_id)).state == "previewing"
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert plan["await_draw"] is False and plan["cast_plan"] == []
    assert plan["cast"] == [], "no face to show until the grandmother is drawn"

    # Her picture lands: her scene is pointed at it and released.
    from lumina.execution import stages
    from lumina.execution.providers.fake import FakeProvider
    from lumina.execution.router import Router
    from lumina.state.assets import AssetStore, LocalBlobs

    async with client.maker() as s:
        ctx = stages.Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s, LocalBlobs(tmp_path / "blobs")),
            ledger=Ledger(s),
        )
        await stages.generate(ctx, {"scene_id": str(face_id), "user_id": str(client.uid)})
        await s.commit()
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(first["id"]))
        face = await s.get(Scene, face_id)
        assert scene.ref_asset_ids == [str(face.preview_asset_id)]
        assert scene.prompt.startswith("The pictures show") and scene.state == "previewing"
        job = (
            await s.scalars(select(Job).where(Job.payload["scene_id"].astext == first["id"]))
        ).one()
        assert job.run_after <= datetime.now(UTC), "released"
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert plan["cast"][0]["name"] == "Grandmother" and plan["cast"][0]["scene_ids"] == [
        first["id"]
    ]
    assert str(item_id) == plan["cast"][0]["id"]


async def test_a_story_drawn_gets_music_made_for_it(client, tmp_path, monkeypatch):
    """With Lyria available, "Draw it" holds music too, and the music lands under the video."""
    from lumina.config import get_settings
    from lumina.db.models import Project
    from lumina.execution import music as music_mod
    from lumina.execution import stages
    from lumina.execution.providers.fake import FakeProvider
    from lumina.execution.router import Router
    from lumina.intelligence.pricing import MUSIC
    from lumina.platform.ai import registry
    from lumina.state.assets import AssetStore, LocalBlobs

    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    #: The key is for Lyria. The story's writing stays on its offline draft: this test is
    #: about the music, and a text model here would be a real request to Google.
    monkeypatch.setattr(registry, "text_engines", dict)
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post(
        "/generate/story", json={"kind": "horror", "script": "The house was dark. A door opened."}
    )
    pid = r.json()["project_id"]
    quote = (await client.get(f"/generate/draw/{pid}/price")).json()
    assert quote["music"] == int(MUSIC)
    async with client.maker() as s:
        before = (await Ledger(s).balance(client.uid))[1]
    drawn = await client.post(f"/generate/draw/{pid}", json={})
    assert drawn.status_code == 202, drawn.text
    async with client.maker() as s:
        assert (await Ledger(s).balance(client.uid))[1] - before == quote["total"]
        job = (
            await s.scalars(
                select(Job).where(Job.stage == "music", Job.project_id == uuid.UUID(pid))
            )
        ).one()
        assert "drone" in job.payload["prompt"], "a horror story gets horror music"

    tone = _TONE_MP3()

    async def fake_compose(prompt: str) -> bytes:
        return tone

    monkeypatch.setattr(music_mod, "compose", fake_compose)
    async with client.maker() as s:
        ctx = stages.Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s, LocalBlobs(tmp_path / "blobs")),
            ledger=Ledger(s),
        )
        out = await stages.music(ctx, job.payload)
        await s.commit()
        made = (await s.get(Project, uuid.UUID(pid))).dub_audio["music"]
        assert made["asset_id"] == out["asset_id"] and 1900 < made["duration_ms"] < 2200
        assert made["loop"] and made["duck"]

    # Drawn again later, a video with music is not given more.
    assert (await client.get(f"/generate/draw/{pid}/price")).json()["music"] == 0
    # "Make music" is new music in its place, held like any other job.
    again = await client.post(f"/generate/music/{pid}", json={"mood": "lofi beats"})
    assert again.status_code == 202, again.text
    async with client.maker() as s:
        jobs = (
            await s.scalars(
                select(Job).where(Job.stage == "music", Job.project_id == uuid.UUID(pid))
            )
        ).all()
        assert len(jobs) == 2 and any(j.payload.get("replace") for j in jobs)


def _TONE_MP3() -> bytes:  # noqa: N802
    """Two seconds of a plain tone, as MP3 — music for a test."""
    return subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2",
         "-f", "mp3", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip


async def _undrawn_member(s, channel_id, name: str):
    """A library item with its one picture still to draw, as Lumina's cast reader makes."""
    from lumina.db.models import Plan, Project

    workshop = Project(channel_id=channel_id, title=name, recipe="explainer", language="en")
    s.add(workshop)
    await s.flush()
    wplan = Plan(project_id=workshop.id, version=1, content={"title": name, "tool": "library"})
    s.add(wplan)
    await s.flush()
    workshop.current_plan_id = wplan.id
    face = Scene(
        plan_id=wplan.id, index=0, prompt=f"portrait of {name}", script_line="", duration_ms=4000,
        tier="image_motion", state="draft", ref_asset_ids=[],
    )  # fmt: skip
    s.add(face)
    item = LibraryItem(
        channel_id=channel_id, kind="person", name=name, description=name, look="bright",
        project_id=workshop.id,
    )  # fmt: skip
    s.add(item)
    await s.flush()
    return item, face


async def test_a_scene_with_two_characters_waits_for_both_and_is_drawn_from_both(client, tmp_path):
    """The grandfather and the bird in one scene: drawn from both pictures, not just his — and
    if one picture fails for good, the scene is still drawn, from the other."""
    from datetime import UTC, datetime

    from lumina.db.models import Plan, Project
    from lumina.execution import stages
    from lumina.execution.providers.fake import FakeProvider
    from lumina.execution.router import Router
    from lumina.state.assets import AssetStore, LocalBlobs

    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post(
        "/generate/story",
        json={"kind": "kids", "script": "Grandpa found a bird. The bird sang. Grandpa smiled."},
    )
    pid = r.json()["project_id"]
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    one, two, three = (x["id"] for x in plan["scenes"])
    async with client.maker() as s:
        channel_id = (await s.get(Project, uuid.UUID(pid))).channel_id
        grandpa, grandpa_face = await _undrawn_member(s, channel_id, "Grandpa")
        bird, bird_face = await _undrawn_member(s, channel_id, "Bird")
        story = await s.get(Plan, uuid.UUID(plan["id"]))
        story.content = {
            **story.content,
            "cast_plan": [
                {"item_id": str(grandpa.id), "scene_ids": [one, three]},
                {"item_id": str(bird.id), "scene_ids": [one, two]},
            ],
        }
        await s.commit()
        ids = {"grandpa": grandpa_face.id, "bird": bird_face.id}

    quote = (await client.get(f"/generate/draw/{pid}/price")).json()
    assert (quote["cast"], quote["cast_scenes"], quote["scenes"]) == (2, 3, 0), quote
    assert (await client.post(f"/generate/draw/{pid}", json={})).status_code == 202

    def ctx_for(s):
        return stages.Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s, LocalBlobs(tmp_path / "blobs")),
            ledger=Ledger(s),
        )

    async def job_of(s, scene_id: str):
        return (
            await s.scalars(select(Job).where(Job.payload["scene_id"].astext == scene_id))
        ).one()

    # The grandfather is drawn: scene three (his alone) goes; scene one still waits for the bird.
    async with client.maker() as s:
        await stages.generate(
            ctx_for(s), {"scene_id": str(ids["grandpa"]), "user_id": str(client.uid)}
        )
        await s.commit()
    async with client.maker() as s:
        g = (await s.get(Scene, ids["grandpa"])).preview_asset_id
        assert (await job_of(s, three)).run_after <= datetime.now(UTC)
        assert (await job_of(s, one)).run_after > datetime(2099, 1, 1, tzinfo=UTC), (
            "waits for the bird"
        )
        assert (await s.get(Scene, uuid.UUID(one))).ref_asset_ids == [str(g)]

    # The bird is drawn too: scene one goes, drawn from both pictures.
    async with client.maker() as s:
        await stages.generate(
            ctx_for(s), {"scene_id": str(ids["bird"]), "user_id": str(client.uid)}
        )
        await s.commit()
    async with client.maker() as s:
        b = (await s.get(Scene, ids["bird"])).preview_asset_id
        first = await s.get(Scene, uuid.UUID(one))
        assert first.ref_asset_ids == [str(g), str(b)]
        assert first.prompt.startswith("The pictures show") and first.state == "previewing"
        assert (await job_of(s, one)).run_after <= datetime.now(UTC)
        story = await s.get(Plan, uuid.UUID(plan["id"]))
        assert story.content["waiting"] == {}


async def test_a_character_whose_picture_fails_does_not_strand_their_scenes(client):
    from datetime import UTC, datetime

    from lumina.db.models import Plan, Project
    from lumina.execution.stages import cast_settled

    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post("/generate/story", json={"kind": "kids", "script": "A bird. A song."})
    pid = r.json()["project_id"]
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    one = plan["scenes"][0]["id"]
    async with client.maker() as s:
        channel_id = (await s.get(Project, uuid.UUID(pid))).channel_id
        bird, face = await _undrawn_member(s, channel_id, "Bird")
        story = await s.get(Plan, uuid.UUID(plan["id"]))
        story.content = {
            **story.content,
            "cast_plan": [{"item_id": str(bird.id), "scene_ids": [one]}],
        }
        await s.commit()
        face_id = face.id
    assert (await client.post(f"/generate/draw/{pid}", json={})).status_code == 202

    async with client.maker() as s:
        await cast_settled(s, await s.get(Scene, face_id), None)
        await s.commit()
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(one))
        job = (await s.scalars(select(Job).where(Job.payload["scene_id"].astext == one))).one()
        assert job.run_after <= datetime.now(UTC), "released, to be drawn from its words"
        assert scene.state == "previewing" and scene.ref_asset_ids == []
        assert not scene.prompt.startswith("The pictures show")


async def test_a_story_is_not_drafted_from_its_words_before_or_around_draw_it(client):
    """The editor drafting a story — before "Draw it", or as it opens after — must not draw
    the scenes that wait for their cast from their words. That is how the grandmother came
    out different in every scene."""
    from datetime import UTC, datetime

    from lumina.db.models import Plan, Project

    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post(
        "/generate/story", json={"kind": "folk", "script": "Grandma wove. Grandma sold."}
    )
    pid = r.json()["project_id"]
    assert (await client.post(f"/projects/{pid}/draft")).status_code == 409, "Draw it draws a story"
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    async with client.maker() as s:
        project = await s.get(Project, uuid.UUID(pid))
        assert project.voice_id, "a story has a narrator even when none was picked in time"
        grandma, _ = await _undrawn_member(s, project.channel_id, "Grandma")
        story = await s.get(Plan, uuid.UUID(plan["id"]))
        story.content = {
            **story.content,
            "cast_plan": [
                {"item_id": str(grandma.id), "scene_ids": [x["id"] for x in plan["scenes"]]}
            ],
        }
        await s.commit()
    assert (await client.post(f"/generate/draw/{pid}", json={})).status_code == 202
    await client.post(f"/projects/{pid}/draft")  # the editor, opening
    async with client.maker() as s:
        for x in plan["scenes"]:
            job = (
                await s.scalars(select(Job).where(Job.payload["scene_id"].astext == x["id"]))
            ).one()
            assert job.run_after > datetime(2099, 1, 1, tzinfo=UTC), "still waiting for Grandma"
            assert (await s.get(Scene, uuid.UUID(x["id"]))).state == "previewing", (
                "shown as drawing"
            )
