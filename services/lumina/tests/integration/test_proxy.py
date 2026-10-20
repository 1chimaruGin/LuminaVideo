"""The editor's light copy of an upload: asked for with the upload, made once, offered back."""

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
from lumina.db.models import Asset, Channel, Job, User
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.execution import stages
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.state.assets import AssetStore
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
        s.add(Channel(user_id=u.id, name="Test", language="en", identity={}))
        await Ledger(s).grant(u.id, Cents(500))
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


async def _video(path: Path, size: str) -> Path:
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"testsrc=size={size}:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=d=2:sample_rate=44100", "-c:a", "aac",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path),
    )  # fmt: skip
    return path


async def _upload(api: AsyncClient, user_id: uuid.UUID, path: Path) -> str:
    with path.open("rb") as fh:
        r = await api.post(
            "/uploads",
            headers={"X-Lumina-User": str(user_id)},
            files={"file": (path.name, fh, "video/mp4")},
        )
    assert r.status_code in (200, 201), r.text
    return str(r.json()["asset_id"])


async def test_a_large_upload_gets_a_light_copy_for_the_editor(api, user_id, maker, tmp_path):
    asset = await _upload(api, user_id, await _video(tmp_path / "big.mp4", "1920x1080"))
    async with maker() as s:
        jobs = (await s.scalars(select(Job).where(Job.stage == Stage.PROXY.value))).all()
        assert any(j.payload.get("asset_id") == asset for j in jobs), "the copy is asked for"

        ctx = stages.Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s),
            ledger=Ledger(s),
        )
        made = await stages.proxy(ctx, {"asset_id": asset})
        await s.commit()
        copy = await s.get(Asset, uuid.UUID(made["proxy"]))
        assert copy is not None
        probed = await ffmpeg.probe(await AssetStore(s).save_to(copy.id, tmp_path / "copy.mp4"))
        assert min(probed.width, probed.height) == stages.PROXY_SHORT_SIDE

        again = await stages.proxy(ctx, {"asset_id": asset})
        assert again["proxy"] == made["proxy"], "made once"


async def test_a_small_upload_plays_as_it_is(api, user_id, maker, tmp_path):
    asset = await _upload(api, user_id, await _video(tmp_path / "small.mp4", "640x360"))
    async with maker() as s:
        jobs = (await s.scalars(select(Job).where(Job.stage == Stage.PROXY.value))).all()
        assert not any(j.payload.get("asset_id") == asset for j in jobs)
