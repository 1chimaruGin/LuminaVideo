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
from lumina.db.models import Channel, Job, Scene, User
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
