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
        assert one.ref_asset_ids == [photo] and one.prompt.startswith("Keep this person")
        assert two.ref_asset_ids == []
    base = (
        await client.post(
            "/generate/script/quote",
            json={"script": "My grandmother sang at night. The sky was dark."},
        )
    ).json()["price"]
    from lumina.execution.providers.enabled import enabled
    from lumina.intelligence.pricing import restyle_price

    each = int(restyle_price(enabled()))
    assert r.json()["price"] == base + each, "one scene drawn from her, priced as a restyle"
    async with client.maker() as s:
        before = (await Ledger(s).balance(client.uid))[1]
    drafted = await client.post(f"/projects/{r.json()['project_id']}/draft")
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
