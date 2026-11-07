"""Generate's tools through the API, against a real database and the fake provider.

The shortcut each tool takes must land on the same rails the Studio already runs on: a
project with a plan and scenes, a hold for the price the creator was shown, and a queued job.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Job, Plan, Project, Scene, User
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


def _jpeg_of(tmp_path: Path, color: str) -> bytes:
    """A photo of a plain colour — another person, as far as an upload can tell."""
    path = tmp_path / f"{color}.jpg"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=72x128"]
    subprocess.run([*cmd, "-frames:v", "1", str(path)], check=True)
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
    assert r.status_code == 402 and r.json()["detail"]["needed"] == 120, "ten seconds, two fives"
    five = {"photo_asset_id": photo, "quality": "premium"}
    r = await client.post("/generate/photo-video", json=five)
    assert r.status_code == 202 and r.json()["price"] == 60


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
        assert "speak" in {j.stage for j in (await s.scalars(spoken)).all()}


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


async def test_a_talking_avatar_is_open_while_generate_is_paused(client, tmp_path, monkeypatch):
    """Create → Talking avatar: the same two calls under `/avatar`, open while Generate is
    shut, spoken in the language the creator picked rather than one read from the words."""
    from lumina.config import get_settings
    from lumina.execution import speak

    monkeypatch.setattr(get_settings(), "generate_enabled", False)
    monkeypatch.setattr(speak, "can_speak", lambda language: True)
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    face = await _photo(client, tmp_path)
    words = "Hello. New stock arrived at the shop this week."
    asked = {"portrait_asset_id": face, "words": words, "voice_id": "Kore", "language": "ja"}
    assert (await client.post("/generate/talking", json=asked)).status_code == 503
    assert (await client.post("/avatar", json=asked)).status_code == 400
    quote = (await client.post("/avatar/quote", json={"words": words, "language": "ja"})).json()
    r = await client.post("/avatar", json={**asked, "consent": True})
    assert r.status_code == 202, r.text
    assert r.json()["price"] == quote["price"]
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(r.json()["scene_id"]))
        plan = await s.get(Plan, scene.plan_id)
        project = await s.get(Project, plan.project_id)
        assert project.language == "ja" and project.voice_id == "Kore"


async def test_talking_words_past_half_a_minute_are_refused(client):
    r = await client.post("/generate/talking/quote", json={"words": "word " * 110})
    assert r.status_code == 400


async def test_a_story_from_an_idea_lands_on_the_storyboard_at_its_quoted_price(client):
    quoted = (await client.get("/generate/story/price", params={"seconds": 60})).json()
    assert quoted["price"] > 0, "an estimate, before the story is written"
    r = await client.post(
        "/generate/story",
        json={"kind": "horror", "idea": "A ghost sings in an old Mandalay house.", "look": "dark"},
    )
    assert r.status_code == 201, r.text
    out = r.json()
    plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
    assert plan["await_draw"] is True, "shown with its exact price before anything is drawn"
    async with client.maker() as s:
        plan = (await client.get(f"/projects/{out['project_id']}/plan")).json()
        scenes = (
            await s.scalars(select(Scene).where(Scene.plan_id == uuid.UUID(plan["id"])))
        ).all()
        assert scenes and all("horror" in x.prompt.lower() for x in scenes), "the look is dark"
    drafted = await client.post(f"/generate/draw/{out['project_id']}", json={})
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
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post("/generate/story", json={"kind": "horror", "idea": "x", "seconds": 60})
    assert r.status_code == 201, r.text
    plan = (await client.get(f"/projects/{r.json()['project_id']}/plan")).json()
    scenes = plan["scenes"]
    assert scenes[-1]["script_line"] == "And that is the end."
    assert sum(x["duration_ms"] for x in scenes) <= 60_000
    drafted = await client.post(f"/generate/draw/{r.json()['project_id']}", json={})
    assert drafted.status_code == 202, drafted.text
    async with client.maker() as s:
        assert (await Ledger(s).balance(client.uid))[1] == r.json()["price"], "the exact price"


async def test_an_idea_in_english_is_written_in_the_language_chosen(client, monkeypatch):
    from lumina.intelligence import makers

    asked: list[str] = []

    async def writer(idea, kind, language, max_chars):
        asked.append(language)
        return ["အိမ်အိုကြီးနောက်မှာ ရေတွင်းတစ်တွင်း ရှိတယ်။"]

    monkeypatch.setattr(makers, "write_script", writer)
    r = await client.post(
        "/generate/story",
        json={"kind": "horror", "idea": "A well behind the old house.", "language": "my"},
    )
    assert r.status_code == 201, r.text
    assert asked == ["my"]
    plan = (await client.get(f"/projects/{r.json()['project_id']}/plan")).json()
    assert plan["language"] == "my"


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


async def _drawn_story(client, tmp_path: Path) -> tuple[str, list[str], str]:
    """A two-line story whose scenes have been drawn: each scene's still is a photo."""
    r = await client.post(
        "/generate/story",
        json={
            "kind": "horror",
            "script": "The lamp went out. A woman sang.",
            "voice_id": "Kore",
            "look": "dark",
        },
    )
    assert r.status_code == 201, r.text
    project = r.json()["project_id"]
    photo = await _photo(client, tmp_path)
    plan = (await client.get(f"/projects/{project}/plan")).json()
    ids = [x["id"] for x in plan["scenes"]]
    async with client.maker() as s:
        for sid in ids:
            scene = await s.get(Scene, uuid.UUID(sid))
            scene.preview_asset_id = uuid.UUID(photo)
            scene.state = "preview_ready"
        await s.commit()
    return project, ids, photo


async def test_a_restyle_keeps_the_picture_before_it_until_kept_or_put_back(client, tmp_path):
    _, ids, photo = await _drawn_story(client, tmp_path)
    sid = ids[0]
    quoted = (
        await client.get(f"/generate/magic/{sid}/price", params={"effect": "restyle"})
    ).json()["price"]
    async with client.maker() as s:
        held_before = (await Ledger(s).balance(client.uid))[1]

    r = await client.post(f"/generate/magic/{sid}", json={"effect": "restyle", "look": "anime"})
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "previewing", "the scene shows as working at once"
    assert r.json()["before_asset_id"] == photo and r.json()["magic"] == "restyle:anime"
    async with client.maker() as s:
        assert (await Ledger(s).balance(client.uid))[1] == held_before + quoted
        job = (await s.scalars(select(Job).where(Job.payload["scene_id"].astext == sid))).all()[-1]
        assert job.payload["magic"]["effect"] == "restyle"
        assert job.payload["magic"]["refs"] == [photo]
        assert "anime" in job.payload["magic"]["prompt"]

    again = await client.post(f"/generate/magic/{sid}", json={"effect": "restyle", "look": "manga"})
    assert again.status_code == 409, "not while it is being made"

    # The restyle lands: a new still, the old one still kept.
    other = await _photo(client, tmp_path)
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(sid))
        scene.preview_asset_id, scene.state = uuid.UUID(other), "preview_ready"
        await s.commit()
    retry = await client.post(f"/generate/magic/{sid}", json={"effect": "restyle", "look": "manga"})
    assert retry.status_code == 202 and retry.json()["before_asset_id"] == photo, (
        "a second try starts from the picture before the first, not from the first try"
    )
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(sid))
        scene.preview_asset_id, scene.state = uuid.UUID(other), "preview_ready"
        await s.commit()

    undone = await client.post(f"/generate/magic/{sid}/undo")
    assert undone.status_code == 200, undone.text
    body = undone.json()
    assert body["preview_asset_id"] == photo and body["before_asset_id"] is None
    assert (await client.post(f"/generate/magic/{sid}/undo")).status_code == 409

    kept = await client.post(f"/generate/magic/{ids[1]}/keep")
    assert kept.status_code == 200 and kept.json()["magic"] is None


async def test_a_scene_that_moves_is_not_redrawn_and_faces_need_consent(
    client, tmp_path, monkeypatch
):
    from lumina.execution import speak

    monkeypatch.setattr(speak, "can_speak", lambda language: True)
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    _, ids, photo = await _drawn_story(client, tmp_path)
    face = await _photo(client, tmp_path)

    swap = {"effect": "face_swap", "face_asset_id": face}
    assert (await client.post(f"/generate/magic/{ids[0]}", json=swap)).status_code == 400
    talk = await client.post(f"/generate/magic/{ids[1]}", json={"effect": "talk", "consent": True})
    assert talk.status_code == 202, talk.text
    assert talk.json()["tier"] == "mid_video" and talk.json()["state"] == "upgrading"

    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(ids[0]))
        scene.final_asset_id, scene.state = uuid.UUID(photo), "final"
        await s.commit()
    moved = await client.post(f"/generate/magic/{ids[0]}", json={**swap, "consent": True})
    assert moved.status_code == 409 and "picture" in moved.text

    # The talking clip lands, then is put back: the still is the picture again.
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(ids[1]))
        scene.final_asset_id, scene.state = uuid.UUID(face), "final"
        await s.commit()
    undone = (await client.post(f"/generate/magic/{ids[1]}/undo")).json()
    assert undone["final_asset_id"] is None and undone["preview_asset_id"] == photo
    assert undone["state"] == "preview_ready"


async def test_a_photo_put_between_two_scenes_is_ready_as_it_is(client, tmp_path):
    project, _, _ = await _drawn_story(client, tmp_path)
    photo = await _photo(client, tmp_path)
    plan = (await client.get(f"/projects/{project}/plan")).json()
    r = await client.post(
        f"/scenes/plan/{plan['id']}",
        json={"index": 1, "script_line": "Then she smiled.", "picture_asset_id": photo},
    )
    assert r.status_code == 201, r.text
    assert r.json()["index"] == 1 and r.json()["preview_asset_id"] == photo
    assert r.json()["state"] == "preview_ready"

    drawn = await client.post(
        f"/scenes/plan/{plan['id']}", json={"index": 2, "script_line": "The door opened."}
    )
    assert drawn.status_code == 201, drawn.text
    assert "horror" in drawn.json()["prompt"].lower(), "drawn in the look the video was made in"
    assert plan["aspect"] == "9:16"


async def test_ideas_are_changes_to_pictures_priced_as_they_would_be_made(client, tmp_path):
    project, ids, _ = await _drawn_story(client, tmp_path)
    ideas = (await client.get(f"/generate/ideas/{project}")).json()
    assert ideas and ideas[0]["effect"] == "move" and ideas[0]["scene_id"] == ids[0]
    for idea in ideas:
        quoted = (
            await client.get(
                f"/generate/magic/{idea['scene_id']}/price", params={"effect": idea["effect"]}
            )
        ).json()
        assert idea["price"] == quoted["price"]
    assert (await client.get(f"/generate/ideas/{project}")).json() == ideas, "kept, not re-asked"


async def test_animating_every_still_holds_what_it_quoted(client, tmp_path):
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    project, ids, _ = await _drawn_story(client, tmp_path)
    quoted = (await client.get(f"/generate/animate/{project}/price")).json()
    assert quoted["shots"] == len(ids)
    async with client.maker() as s:
        held = (await Ledger(s).balance(client.uid))[1]
    r = await client.post(f"/generate/animate/{project}")
    assert r.status_code == 202, r.text
    assert r.json() == quoted
    async with client.maker() as s:
        assert (await Ledger(s).balance(client.uid))[1] == held + quoted["price"]
        tiers = {(await s.get(Scene, uuid.UUID(i))).tier for i in ids}
        assert tiers == {"mid_video"}
    again = (await client.get(f"/generate/animate/{project}/price")).json()
    assert again["shots"] == 0, "scenes already moving are not offered twice"


def _page_png(color: str) -> bytes:
    out = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=60x90",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-c:v",
            "png",
            "-",
        ],
        check=True,
        capture_output=True,
    )
    return out.stdout


def _two_page_pdf() -> bytes:
    """The smallest honest PDF with two blank pages."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 300] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 300] >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out


async def test_a_comic_archive_becomes_its_pages_in_reading_order(client):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ch1/page10.png", _page_png("blue"))
        z.writestr("ch1/page2.png", _page_png("red"))
        z.writestr("ch1/page1.png", _page_png("green"))
        z.writestr("ch1/notes.txt", "not a page")
    r = await client.post(
        "/generate/comic/pages", files={"file": ("ch1.cbz", buf.getvalue(), "application/zip")}
    )
    assert r.status_code == 201, r.text
    ids = r.json()["page_asset_ids"]
    assert len(ids) == 3 and r.json()["left_out"] == 0
    async with client.maker() as s:
        from lumina.db.models import Asset

        sizes = [(await s.get(Asset, uuid.UUID(i))).bytes for i in ids]
    assert sizes == [len(_page_png(c)) for c in ("green", "red", "blue")], "page1, page2, page10"


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="poppler is not installed")
async def test_a_pdf_becomes_one_picture_a_page(client):
    r = await client.post(
        "/generate/comic/pages", files={"file": ("book.pdf", _two_page_pdf(), "application/pdf")}
    )
    assert r.status_code == 201, r.text
    assert len(r.json()["page_asset_ids"]) == 2


async def test_anything_else_is_not_a_book(client):
    r = await client.post(
        "/generate/comic/pages", files={"file": ("a.txt", b"hello", "text/plain")}
    )
    assert r.status_code == 415


async def test_how_scenes_move_and_meet_is_kept_on_the_plan(client):
    r = await client.post("/generate/story", json={"kind": "horror", "script": "One. Two."})
    pid = r.json()["project_id"]
    assert (await client.get(f"/projects/{pid}/plan")).json()["motion"] == {
        "camera": "push",
        "transition": "cut",
    }
    put = await client.put(
        f"/generate/motion/{pid}", json={"camera": "still", "transition": "fade"}
    )
    assert put.status_code == 200
    assert (await client.get(f"/projects/{pid}/plan")).json()["motion"] == {
        "camera": "still",
        "transition": "fade",
    }


async def test_a_story_can_be_voiced_again_from_the_editor(client):
    """Choosing a voice for a generated story speaks it again: a new voice job, held."""
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    r = await client.post("/generate/story", json={"kind": "kids", "script": "One. Two. Three."})
    pid = r.json()["project_id"]
    assert (await client.put(f"/projects/{pid}/voice/Kore")).status_code == 200
    #: Accepted: the voice is the draft's own job, queued, not spoken in the request.
    first = await client.post(f"/projects/{pid}/voice")
    assert first.status_code == 202, first.text
    again = await client.post(f"/projects/{pid}/voice")
    assert again.status_code == 202, again.text
    async with client.maker() as s:
        jobs = (
            await s.scalars(
                select(Job).where(Job.stage == "speak", Job.project_id == uuid.UUID(pid))
            )
        ).all()
        assert len(jobs) == 2, "each press is a new narration, not the finished draft's"
        held = (await Ledger(s).balance(client.uid))[1]
        assert held > 0


async def test_subtitles_can_be_turned_off_and_back_on(client):
    r = await client.post("/generate/story", json={"kind": "kids", "script": "One. Two."})
    pid = r.json()["project_id"]
    assert (await client.get(f"/projects/{pid}/plan")).json()["captions_shown"] is True
    off = await client.put(f"/projects/{pid}/captions", json={"shown": False})
    assert off.status_code == 200 and off.json()["captions_shown"] is False
    assert [x["caption"] or x["script_line"] for x in off.json()["scenes"]], "the lines are kept"
    on = await client.put(f"/projects/{pid}/captions", json={"shown": True})
    assert on.json()["captions_shown"] is True
    assert on.json()["caption_cover"] == "off", "nothing covered until asked"
    covered = await client.put(f"/projects/{pid}/caption-cover", json={"cover": "medium"})
    assert covered.status_code == 200 and covered.json()["caption_cover"] == "medium"
    bad = await client.put(f"/projects/{pid}/caption-cover", json={"cover": "extreme"})
    assert bad.status_code == 422


async def test_a_trend_is_one_photo_and_one_premium_clip(client, tmp_path):
    """Wings glow-up: a photo, the creator's word that the face is theirs, and one job for five
    seconds of premium video, from the photo as its first picture."""
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = {"asset_id": await _photo(client, tmp_path)}
    refused = await client.post(
        "/generate/effect", json={"effect": "wings", "picture_asset_id": photo["asset_id"]}
    )
    assert refused.status_code == 400, "faces need the creator's word"
    price = (await client.get("/generate/effect/price", params={"effect": "wings"})).json()
    r = await client.post(
        "/generate/effect",
        json={"effect": "wings", "picture_asset_id": photo["asset_id"], "consent": True},
    )
    assert r.status_code == 202, r.text
    assert r.json()["price"] == price["price"] >= 30
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(r.json()["scene_id"]))
        assert scene.tier == "premium_video" and scene.state == "preview_ready"
        assert str(scene.preview_asset_id) == photo["asset_id"]
        assert "butterfly wings" in scene.prompt and "No dialogue" in scene.prompt


async def test_an_outfit_reveal_wears_the_look_the_creator_names(client, tmp_path):
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = await _photo(client, tmp_path)
    r = await client.post(
        "/generate/effect",
        json={"effect": "outfit", "picture_asset_id": photo, "consent": True,
              "words": "a red  qipao   with gold embroidery"},
    )  # fmt: skip
    assert r.status_code == 202, r.text
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(r.json()["scene_id"]))
        assert "now wearing a red qipao with gold embroidery," in scene.prompt
    from lumina.intelligence.trends import TRENDS

    assert "a sharp, stylish evening outfit" in TRENDS["outfit"].prompt


async def test_trends_are_open_while_generate_is_paused(client, tmp_path, monkeypatch):
    """Create → Trends: the trends of the week, one photo each, made while the rest of
    Generate stays shut."""
    from lumina.config import get_settings

    monkeypatch.setattr(get_settings(), "generate_enabled", False)
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = await _photo(client, tmp_path)
    listed = (await client.get("/trends")).json()
    assert [t["id"] for t in listed] == ["wings", "pet_shake", "outfit"]
    assert all(t["price"] >= 30 for t in listed) and listed[2]["asks"]
    assert (await client.post("/generate/effect", json={"effect": "wings"})).status_code == 503
    refused = await client.post("/trends/wings", json={"picture_asset_id": photo})
    assert refused.status_code == 400
    r = await client.post("/trends/outfit", json={"picture_asset_id": photo, "consent": True,
                                                  "words": "a yellow raincoat"})  # fmt: skip
    assert r.status_code == 202, r.text
    assert r.json()["price"] == listed[2]["price"]
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(r.json()["scene_id"]))
        assert "now wearing a yellow raincoat" in scene.prompt
        assert scene.tier == "premium_video" and str(scene.preview_asset_id) == photo
    gone = await client.post("/trends/glam", json={"picture_asset_id": photo, "consent": True})
    assert gone.status_code == 404


async def test_a_trend_clip_is_listed_by_its_tool_and_finished_with_its_scene(client, tmp_path):
    """Projects and Home tell a trend from an explainer, and show it done once its one clip has
    landed — there is no export to wait for."""
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = await _photo(client, tmp_path)
    r = await client.post("/trends/wings", json={"picture_asset_id": photo, "consent": True})
    made = r.json()
    listed = {p["id"]: p for p in (await client.get("/projects")).json()}[made["project_id"]]
    assert listed["tool"] == "wings" and listed["clip"] == "trend"
    assert listed["clip_asset_id"] is None
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(made["scene_id"]))
        scene.final_asset_id = uuid.UUID(photo)
        await s.commit()
    listed = {p["id"]: p for p in (await client.get("/projects")).json()}[made["project_id"]]
    assert listed["clip_asset_id"] == photo


async def test_a_trend_made_at_premium_carries_it_to_its_job(client, tmp_path):
    """Premium is the creator's pick, kept on the plan, and what the job is made at."""
    from lumina.execution.stages.scenes import _extra

    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    photo = await _photo(client, tmp_path)
    r = await client.post(
        "/generate/effect",
        json={
            "effect": "pet_shake",
            "picture_asset_id": photo,
            "consent": True,
            "quality": "premium",
        },
    )
    assert r.status_code == 202, r.text
    async with client.maker() as s:
        scene = await s.get(Scene, uuid.UUID(r.json()["scene_id"]))
        ctx = SimpleNamespace(session=s)
        assert await _extra(ctx, scene, None) == {"quality": "premium"}  # type: ignore[arg-type]


async def test_an_explainer_is_written_shown_then_made_as_moving_shots(
    client, monkeypatch, tmp_path
):
    """Topic in; lines, shots and sources shown; "Make it" holds the shots, the voice and the
    music; each shot is then made from its words as a moving clip."""
    from lumina.execution import stages
    from lumina.execution.providers.fake import FakeProvider
    from lumina.execution.router import Router
    from lumina.intelligence import explainers
    from lumina.state.assets import AssetStore, LocalBlobs

    async def written(topic, pack, language):
        return explainers.Explainer(
            title="Steel",
            lines=[
                explainers.Line(say="Steel starts as iron ore.", shot="A blast furnace."),
                explainers.Line(say="Oxygen burns out the carbon.", shot="A converter."),
                explainers.Line(say="Then it is rolled flat.", shot="A rolling mill."),
            ],
            sources=["britannica.com", "wikipedia.org"],
        )

    monkeypatch.setattr(explainers, "write", written)
    async with client.maker() as s:
        await Ledger(s).grant(client.uid, Cents(900))
        await s.commit()
    estimate = (await client.get("/generate/explainer/price")).json()
    assert estimate["shots"] == 4 and estimate["price"] > 0
    r = await client.post(
        "/generate/explainer", json={"topic": "How is steel made?", "pack": "how_made"}
    )
    assert r.status_code == 201, r.text
    pid = r.json()["project_id"]
    plan = (await client.get(f"/projects/{pid}/plan")).json()
    assert plan["await_draw"] and plan["sources"] == ["britannica.com", "wikipedia.org"]
    assert plan["scenes"][0]["script_line"] == "Steel starts as iron ore."
    assert {x["duration_ms"] for x in plan["scenes"]} == {5_000}, "made at five seconds, not ten"
    assert (await client.post(f"/projects/{pid}/draft")).status_code == 409, "made by Make it"

    quote = (await client.get(f"/generate/draw/{pid}/price")).json()
    assert quote["shots"] == 3 and quote["scenes"] == 0
    async with client.maker() as s:
        before = (await Ledger(s).balance(client.uid))[1]
    assert (await client.post(f"/generate/draw/{pid}", json={})).status_code == 202
    async with client.maker() as s:
        assert (await Ledger(s).balance(client.uid))[1] - before == quote["total"]
        first = await s.get(Scene, uuid.UUID(plan["scenes"][0]["id"]))
        ctx = stages.Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s, LocalBlobs(tmp_path / "blobs")),
            ledger=Ledger(s),
        )
        await stages.generate(ctx, {"scene_id": str(first.id), "user_id": str(client.uid)})
        await s.commit()
    async with client.maker() as s:
        from lumina.db.models import Asset

        first = await s.get(Scene, uuid.UUID(plan["scenes"][0]["id"]))
        made = await s.get(Asset, first.preview_asset_id)
        assert first.state == "preview_ready" and made.kind == "clip", "a moving shot, not a still"


async def test_an_explainer_on_a_present_day_figure_is_refused(client, monkeypatch):
    from lumina.intelligence import explainers

    async def refused(topic, pack, language):
        return explainers.Explainer(title=topic, lines=[], refused="A living person.")

    monkeypatch.setattr(explainers, "write", refused)
    r = await client.post("/generate/explainer", json={"topic": "someone", "pack": "generals"})
    assert r.status_code == 400 and "before 1950" in r.text


async def test_generate_is_refused_while_paused(client):
    """Off unless `GENERATE_ENABLED` is set: every Generate request is refused before any work."""
    from lumina.config import get_settings

    get_settings().generate_enabled = False
    try:
        r = await client.get("/generate/explainer/packs")
        assert r.status_code == 503 and "paused" in r.text
    finally:
        get_settings().generate_enabled = True
