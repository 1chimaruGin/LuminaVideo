"""Generate's tools through the API, against a real database and the fake provider.

The shortcut each tool takes must land on the same rails the Studio already runs on: a
project with a plan and scenes, a hold for the price the creator was shown, and a queued job.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Job, Project, Scene, User
from lumina.domain.money import Cents
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def engine():
    eng = create_async_engine(DB or "")
    yield eng
    await eng.dispose()


@pytest.fixture
async def client(engine):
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


def _jpeg(tmp_path: Path) -> bytes:
    path = tmp_path / "tea.jpg"
    color = "color=c=orange:s=72x128"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", color, "-frames:v", "1", str(path)]
    subprocess.run(
        cmd,
        check=True,
    )
    return path.read_bytes()


async def _photo(client, tmp_path: Path) -> str:
    r = await client.post("/uploads", files={"file": ("tea.jpg", _jpeg(tmp_path), "image/jpeg")})
    assert r.status_code == 201, r.text
    return r.json()["asset_id"]


async def test_photo_to_video_starts_one_finished_scene_and_holds_its_price(client, tmp_path):
    photo = await _photo(client, tmp_path)
    r = await client.post(
        "/generate/photo-video",
        json={"photo_asset_id": photo, "move": "rise", "prompt": "steam drifts", "seconds": 5},
    )
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["price"] == 15

    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(out["scene_id"]))
        assert scene is not None
        assert str(scene.preview_asset_id) == photo, "the photo is the scene's picture"
        assert scene.tier == "mid_video" and scene.state == "preview_ready"
        assert scene.prompt.startswith("The camera rises") and "steam drifts" in scene.prompt
        job = await s.scalar(select(Job).where(Job.id == uuid.UUID(out["job_id"])))
        assert job is not None and job.stage == "generate"
        assert await Ledger(s).balance(client.uid) == (85, 15, 0)

    plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
    assert plan["title"] == "Photo to video" and len(plan["scenes"]) == 1


async def test_photo_to_video_refuses_a_non_photo_and_a_short_balance(client, tmp_path):
    r = await client.post(
        "/uploads",
        files={
            "file": ("t.srt", b"1\n00:00:00,000 --> 00:00:01,000\nHi\n", "application/x-subrip")
        },
    )
    srt = r.json()["asset_id"]
    bad = await client.post("/generate/photo-video", json={"photo_asset_id": srt})
    assert bad.status_code == 400

    photo = await _photo(client, tmp_path)
    for _ in range(6):  # 100 credits covers six at 15; the seventh is refused before it runs
        assert (
            await client.post("/generate/photo-video", json={"photo_asset_id": photo})
        ).status_code == 202
    short = await client.post("/generate/photo-video", json={"photo_asset_id": photo})
    assert short.status_code == 402


async def test_premium_is_priced_as_premium_and_only_premium_runs_ten_seconds(client, tmp_path):
    photo = await _photo(client, tmp_path)
    ten = {"photo_asset_id": photo, "seconds": 10}
    assert (await client.post("/generate/photo-video", json=ten)).status_code == 400
    r = await client.post("/generate/photo-video", json={**ten, "quality": "premium"})
    assert r.status_code == 202 and r.json()["price"] == 45


async def test_a_script_becomes_one_scene_a_line_with_its_words_untouched(client):
    script = "Before the sun, the lake belongs to the fishermen. They row standing up! Why?"
    quote = (await client.post("/generate/script/quote", json={"script": script})).json()
    assert quote["lines"] == 3 and quote["seconds"] > 0
    r = await client.post("/generate/script", json={"script": script, "look": "anime"})
    assert r.status_code == 201, r.text
    out = r.json()
    # The storyboard and the narration it speaks — not the storyboard alone.
    assert out["price"] == quote["price"] > 5 and out["scene_id"] is None

    plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
    lines = [s["script_line"] for s in plan["scenes"]]
    assert lines == [
        "Before the sun, the lake belongs to the fishermen.",
        "They row standing up!",
        "Why?",
    ]
    async with client.maker() as s:
        scenes = (
            await s.scalars(select(Scene).where(Scene.plan_id == uuid.UUID(plan["id"])))
        ).all()
        assert all(x.state == "draft" and x.tier == "image_motion" for x in scenes)
        assert all("anime" in x.prompt.lower() for x in scenes), "the look reaches every picture"
        # Nothing is held until the creator drafts the storyboard.
        assert await Ledger(s).balance(client.uid) == (100, 0, 0)

    drafted = await client.post(f"/projects/{out['project_id']}/draft")
    assert drafted.status_code == 202, drafted.text
    async with client.maker() as s:
        # What the Studio said before the click is what the draft holds.
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)

    # The storyboard drafts again on opening while the first draft is still drawing: the same
    # jobs come back, and nothing is held a second time.
    again = await client.post(f"/projects/{out['project_id']}/draft")
    assert again.status_code == 202 and again.json()["job_ids"] == drafted.json()["job_ids"]
    async with client.maker() as s:
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)


async def test_an_empty_script_is_refused(client):
    r = await client.post("/generate/script", json={"script": "   ...  "})
    assert r.status_code == 400
    r = await client.post("/generate/script/quote", json={"script": "   ...  "})
    assert r.status_code == 400


async def test_a_script_the_balance_cannot_cover_makes_nothing(client):
    async with client.maker() as s:
        await Ledger(s).reserve(client.uid, Cents(98))
        await s.commit()
    r = await client.post("/generate/script", json={"script": "One line. And another."})
    assert r.status_code == 402 and r.json()["detail"]["short_by"] > 0
    async with client.maker() as s:
        mine = select(Project).join(Channel).where(Channel.user_id == client.uid)
        assert not (await s.scalars(mine)).first(), "no project was left behind"


async def test_a_shop_ad_is_one_shot_a_line_each_drawn_from_the_shops_own_photos(client, tmp_path):
    price = (await client.get("/generate/ad/price", params={"seconds": 15})).json()
    assert price["shots"] == 5
    photos = [await _photo(client, tmp_path) for _ in range(2)]
    r = await client.post(
        "/generate/ad",
        json={
            "photo_asset_ids": photos,
            "product": "Shwe Lahpet",
            "offer": "20% off",
            "style": "food",
        },
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["price"] == price["price"]

    async with client.maker() as s:
        plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
        scenes = (
            await s.scalars(
                select(Scene).where(Scene.plan_id == uuid.UUID(plan["id"])).order_by(Scene.index)
            )
        ).all()
        assert len(scenes) == 5 and all(x.caption for x in scenes)
        # Every shot is redrawn from one of the shop's own photos, kept as it is.
        assert {x.ref_asset_ids[0] for x in scenes} == set(photos)
        assert all("Keep the product" in x.prompt for x in scenes)
        assert await Ledger(s).balance(client.uid) == (100, 0, 0)

    drafted = await client.post(f"/projects/{out['project_id']}/draft")
    assert drafted.status_code == 202, drafted.text
    async with client.maker() as s:
        # The price on the page is the price the draft holds.
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)


async def test_an_ad_the_balance_cannot_cover_is_refused_before_anything_is_written(
    client, tmp_path
):
    photo = await _photo(client, tmp_path)
    async with client.maker() as s:
        await Ledger(s).reserve(client.uid, Cents(95))
        await s.commit()
    r = await client.post("/generate/ad", json={"photo_asset_ids": [photo], "product": "Tea"})
    assert r.status_code == 402
    async with client.maker() as s:
        mine = select(Project).join(Channel).where(Channel.user_id == client.uid)
        assert not (await s.scalars(mine)).first()


@pytest.mark.parametrize(("style", "drawn"), [("keep", False), ("anime", True)])
async def test_comic_pages_become_narrated_scenes_kept_as_drawn_or_redrawn(
    client, tmp_path, style, drawn
):
    pages = [await _photo(client, tmp_path) for _ in range(3)]
    quoted = (
        await client.get("/generate/comic/price", params={"pages": 3, "style": style})
    ).json()["price"]
    r = await client.post("/generate/comic", json={"page_asset_ids": pages, "style": style})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["price"] == quoted

    async with client.maker() as s:
        plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
        scenes = (
            await s.scalars(
                select(Scene).where(Scene.plan_id == uuid.UUID(plan["id"])).order_by(Scene.index)
            )
        ).all()
        assert [x.ref_asset_ids[0] for x in scenes] == pages, "reading order is kept"
        assert all(x.script_line for x in scenes), "every page has a line to narrate"
        if drawn:
            assert all(x.state == "draft" and "Redraw" in x.prompt for x in scenes)
        else:
            # Kept as drawn, the page is the picture: nothing to draw, only to say.
            assert [str(x.preview_asset_id) for x in scenes] == pages

    # Kept as drawn, the narration is already queued and held; drafting adds nothing to it.
    drafted = await client.post(f"/projects/{out['project_id']}/draft")
    assert drafted.status_code == 202, drafted.text
    async with client.maker() as s:
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)
        spoken = select(Job).where(Job.project_id == uuid.UUID(out["project_id"]))
        assert "voice" in {j.stage for j in (await s.scalars(spoken)).all()}


async def test_narration_is_quoted_at_the_chosen_voices_own_rate(client):
    script = "One line. And another."
    basic = (await client.post("/generate/script/quote", json={"script": script})).json()
    premium = (
        await client.post(
            "/generate/script/quote", json={"script": script, "voice_id": "eleven:abc"}
        )
    ).json()
    assert premium["price"] > basic["price"]


async def test_ai_images_are_one_held_job_each_and_priced_as_quoted(client):
    quoted = (await client.get("/generate/image/price", params={"count": 4})).json()
    r = await client.post(
        "/generate/image", json={"prompt": "a tea shop at dawn", "style": "anime", "count": 4}
    )
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["price"] == quoted["price"] >= 4 * 2 and out["scene_id"]
    async with client.maker() as s:
        jobs = (
            await s.scalars(select(Job).where(Job.project_id == uuid.UUID(out["project_id"])))
        ).all()
        assert len(jobs) == 4 and len({j.payload["seed"] for j in jobs}) == 4
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)


async def test_a_talking_avatar_needs_consent_and_holds_what_it_quoted(
    client, tmp_path, monkeypatch
):
    from lumina.execution import speak

    monkeypatch.setattr(speak, "can_speak", lambda language: True)
    face = await _photo(client, tmp_path)
    words = "Hello. New stock arrived at the shop this week."
    asked = {"portrait_asset_id": face, "words": words, "voice_id": "Kore"}

    refused = await client.post("/generate/talking", json=asked)
    assert refused.status_code == 400 and "permission" in refused.text

    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    quote = (await client.post("/generate/talking/quote", json={"words": words})).json()
    r = await client.post("/generate/talking", json={**asked, "consent": True})
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["price"] == quote["price"] and out["scene_id"]
    async with client.maker() as s:
        assert await Ledger(s).balance(client.uid) == (1000 - out["price"], out["price"], 0)


async def test_talking_words_past_half_a_minute_are_refused(client):
    r = await client.post("/generate/talking/quote", json={"words": "word " * 110})
    assert r.status_code == 400


async def test_a_story_from_an_idea_lands_on_the_storyboard_at_its_quoted_price(client):
    quoted = (await client.get("/generate/story/price", params={"seconds": 60})).json()
    r = await client.post(
        "/generate/story",
        json={"kind": "horror", "idea": "A ghost sings in an old Mandalay house.", "look": "dark"},
    )
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["price"] == quoted["price"]
    async with client.maker() as s:
        plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
        scenes = (
            await s.scalars(select(Scene).where(Scene.plan_id == uuid.UUID(plan["id"])))
        ).all()
        assert scenes and all("horror" in x.prompt.lower() for x in scenes), "the look is dark"
    drafted = await client.post(f"/projects/{out['project_id']}/draft")
    assert drafted.status_code == 202, drafted.text
    async with client.maker() as s:
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)


async def test_a_story_in_the_creators_own_words_keeps_them(client):
    words = "One night the lamp went out. Then the singing began."
    r = await client.post("/generate/story", json={"kind": "horror", "script": words})
    assert r.status_code == 201, r.text
    plan = (await client.get(f"/projects/{r.json()['project_id']}/plan")).json()
    assert [x["script_line"] for x in plan["scenes"]] == [
        "One night the lamp went out.",
        "Then the singing began.",
    ]


async def test_a_writer_that_runs_long_is_trimmed_to_the_priced_minute_keeping_its_end(
    client, monkeypatch
):
    from lumina.intelligence import makers

    long_lines = [f"This is a long sentence number {i} about the old house." for i in range(40)]

    async def writer(idea, kind, language, max_chars):
        return [*long_lines, "And that is the end."]

    monkeypatch.setattr(makers, "write_script", writer)
    r = await client.post("/generate/story", json={"kind": "horror", "idea": "x", "seconds": 60})
    assert r.status_code == 201, r.text
    plan = (await client.get(f"/projects/{r.json()['project_id']}/plan")).json()
    scenes = plan["scenes"]
    assert scenes[-1]["script_line"] == "And that is the end."
    assert sum(x["duration_ms"] for x in scenes) <= 60_000
    quoted = (await client.get("/generate/story/price", params={"seconds": 60})).json()
    assert r.json()["price"] == quoted["price"]


async def test_a_story_needs_an_idea_or_words(client):
    r = await client.post("/generate/story", json={"kind": "news"})
    assert r.status_code == 400


def _mp4(tmp_path: Path, seconds: int = 3) -> bytes:
    path = tmp_path / "moves.mp4"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=blue:s=72x128:d={seconds}",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
        str(path),
    ]
    subprocess.run(cmd, check=True)
    return path.read_bytes()


async def _video(client, tmp_path: Path) -> str:
    r = await client.post("/uploads", files={"file": ("moves.mp4", _mp4(tmp_path), "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["asset_id"]


async def test_a_picture_effect_redraws_the_photo_under_one_hold(client, tmp_path):
    photo = await _photo(client, tmp_path)
    quoted = (await client.get("/generate/effect/price", params={"effect": "figure"})).json()
    r = await client.post("/generate/effect", json={"effect": "figure", "picture_asset_id": photo})
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["price"] == quoted["price"] and out["scene_id"]
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(out["scene_id"]))
        assert scene.ref_asset_ids == [photo] and "action figure" in scene.prompt
        assert await Ledger(s).balance(client.uid) == (100 - out["price"], out["price"], 0)


async def test_faces_need_consent_and_both_pictures(client, tmp_path):
    scene_pic = await _photo(client, tmp_path)
    face = await _photo(client, tmp_path)
    asked = {"effect": "face_swap", "picture_asset_id": scene_pic, "face_asset_id": face}
    refused = await client.post("/generate/effect", json=asked)
    assert refused.status_code == 400 and "permission" in refused.text
    missing = await client.post(
        "/generate/effect", json={**asked, "face_asset_id": None, "consent": True}
    )
    assert missing.status_code == 400
    r = await client.post("/generate/effect", json={**asked, "consent": True})
    assert r.status_code == 202, r.text


async def test_a_dance_copies_the_moves_for_as_long_as_the_video_runs(client, tmp_path):
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    who = await _photo(client, tmp_path)
    moves = await _video(client, tmp_path)
    quoted = (
        await client.get("/generate/effect/price", params={"effect": "dance", "video": moves})
    ).json()
    r = await client.post(
        "/generate/effect",
        json={"effect": "dance", "picture_asset_id": who, "video_asset_id": moves, "consent": True},
    )
    assert r.status_code == 202, r.text
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(r.json()["scene_id"]))
        assert scene.tier == "mid_video" and scene.ref_asset_ids == [who, moves]
        assert 2_500 <= scene.duration_ms <= 3_500
    assert r.json()["price"] == quoted["price"] >= 30
