"""Deleting a project frees its files — the upload, the subtitle file — by a job queued with the
delete, and keeps any file another project still uses. Files are content-addressed, so the same
upload behind two projects is one file, and deleting one project must not take it from the
other.
"""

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
from lumina.db.models import Asset, Channel, Job, Project, User
from lumina.domain.jobs import Stage
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import Ctx
from lumina.execution.stages.drop import drop_files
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


async def _upload(api: AsyncClient, user_id: uuid.UUID, path: Path, mime: str) -> uuid.UUID:
    with path.open("rb") as fh:
        r = await api.post(
            "/uploads",
            headers={"X-Lumina-User": str(user_id)},
            files={"file": (path.name, fh, mime)},
        )
    assert r.status_code in (200, 201), r.text
    return uuid.UUID(str(r.json()["asset_id"]))


async def _video(path: Path) -> Path:
    #: Bytes of its own, so no other test's upload is the same file.
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-metadata", f"comment={uuid.uuid4()}", str(path),
    )  # fmt: skip
    return path


async def _project(maker, user_id: uuid.UUID, source: uuid.UUID, **more) -> uuid.UUID:
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        p = Project(
            channel_id=channel.id,
            title="A market in Yangon",
            recipe="subtitle_only",
            language="my",
            source_asset_id=source,
            **more,
        )
        s.add(p)
        await s.commit()
        return p.id


async def _drop(maker) -> dict:
    """The newest file-dropping job, run as the light worker would."""
    async with maker() as s:
        job = await s.scalar(
            select(Job)
            .where(Job.stage == Stage.DROP_FILES.value)
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        assert job is not None, "the delete queued the files to be freed"
        ctx = Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s),
            ledger=Ledger(s),
        )
        result = await drop_files(ctx, job.payload)
        await s.commit()
        return result


async def test_deleting_a_project_frees_its_upload_and_subtitle_file(api, user_id, maker, tmp_path):
    video = await _upload(api, user_id, await _video(tmp_path / "market.mp4"), "video/mp4")
    words = tmp_path / "market.srt"
    words.write_text(f"1\n00:00:00,000 --> 00:00:01,500\nမင်္ဂလာပါ {uuid.uuid4()}\n")
    srt = await _upload(api, user_id, words, "text/plain")
    project = await _project(maker, user_id, video, transcript_asset_id=srt)

    r = await api.delete(f"/projects/{project}", headers={"X-Lumina-User": str(user_id)})
    assert r.status_code == 204, r.text
    #: Nothing is freed in the request itself: a job does it.
    async with maker() as s:
        assert await s.get(Asset, video) is not None

    assert (await _drop(maker))["dropped"] == 2
    async with maker() as s:
        assert await s.get(Asset, video) is None
        assert await s.get(Asset, srt) is None


async def test_an_upload_another_project_uses_is_kept(api, user_id, maker, tmp_path):
    video = await _upload(api, user_id, await _video(tmp_path / "shared.mp4"), "video/mp4")
    first = await _project(maker, user_id, video)
    await _project(maker, user_id, video)

    r = await api.delete(f"/projects/{first}", headers={"X-Lumina-User": str(user_id)})
    assert r.status_code == 204, r.text
    assert (await _drop(maker))["dropped"] == 0
    async with maker() as s:
        assert await s.get(Asset, video) is not None, "the other project still uses it"


async def test_an_upload_that_is_an_episode_of_a_split_is_kept(api, user_id, maker, tmp_path):
    """An episode a project was started from stays while its split lists it."""
    from lumina.db.models import Split

    video = await _upload(api, user_id, await _video(tmp_path / "episode.mp4"), "video/mp4")
    long = await _upload(api, user_id, await _video(tmp_path / "long.mp4"), "video/mp4")
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        s.add(
            Split(
                channel_id=channel.id,
                source_asset_id=long,
                title="ဈေးများ",
                state="done",
                episodes=[
                    {"name": "Episode 1", "start_ms": 0, "end_ms": 2000, "asset_id": str(video)}
                ],
            )
        )
        await s.commit()
    project = await _project(maker, user_id, video)

    await api.delete(f"/projects/{project}", headers={"X-Lumina-User": str(user_id)})
    await _drop(maker)
    async with maker() as s:
        assert await s.get(Asset, video) is not None, "the split still lists it"


async def test_the_sweep_finds_old_unnamed_videos_and_nothing_else(api, user_id, maker, tmp_path):
    """Left behind before deleting freed files: an old video no row names is an orphan; one a
    project uses, one only named in a project's JSON, and a fresh upload not yet in a project
    are not."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from lumina.state.retention import orphan_videos

    lost = await _upload(api, user_id, await _video(tmp_path / "lost.mp4"), "video/mp4")
    used = await _upload(api, user_id, await _video(tmp_path / "used.mp4"), "video/mp4")
    joined = await _upload(api, user_id, await _video(tmp_path / "joined.mp4"), "video/mp4")
    fresh = await _upload(api, user_id, await _video(tmp_path / "fresh.mp4"), "video/mp4")
    await _project(maker, user_id, used, sequence={"clips": [{"asset_id": str(joined)}]})
    async with maker() as s:
        old = datetime.now(UTC) - timedelta(days=3)
        await s.execute(
            update(Asset).where(Asset.id.in_([lost, used, joined])).values(created_at=old)
        )
        await s.commit()
        found = {a.id for a in await orphan_videos(s)}
    assert lost in found
    assert not {used, joined, fresh} & found


async def test_a_file_a_series_episode_uses_is_kept(api, user_id, maker, tmp_path):
    """A project's upload that a Series episode also names — inside its JSON, where the
    database cannot see it — stays when the project goes."""
    from lumina.db.models import Episode

    video = await _upload(api, user_id, await _video(tmp_path / "plateau.mp4"), "video/mp4")
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        s.add(Episode(channel_id=channel.id, format="survive", topic="t", files={"0": str(video)}))
        await s.commit()
    project = await _project(maker, user_id, video)

    r = await api.delete(f"/projects/{project}", headers={"X-Lumina-User": str(user_id)})
    assert r.status_code == 204, r.text
    assert (await _drop(maker))["dropped"] == 0
    async with maker() as s:
        assert await s.get(Asset, video) is not None, "the episode still uses it"


async def test_the_sweep_leaves_series_videos_and_samples_alone(api, user_id, maker, tmp_path):
    """Every column that names a file counts, the Series' own included: an old episode's
    finished video and a sample a show was made from are not orphans."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from lumina.db.models import Episode, Sample
    from lumina.state.retention import orphan_videos

    finished = await _upload(api, user_id, await _video(tmp_path / "finished.mp4"), "video/mp4")
    sample = await _upload(api, user_id, await _video(tmp_path / "sample.mp4"), "video/mp4")
    clip = await _upload(api, user_id, await _video(tmp_path / "clip.mp4"), "video/mp4")
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        s.add(
            Episode(
                channel_id=channel.id,
                format="survive",
                topic="t",
                video_asset_id=finished,
                film={"shots": [{"clip": str(clip)}]},
            )
        )
        s.add(Sample(channel_id=channel.id, video_asset_id=sample, name="sample.mp4"))
        old = datetime.now(UTC) - timedelta(days=3)
        await s.execute(
            update(Asset).where(Asset.id.in_([finished, sample, clip])).values(created_at=old)
        )
        await s.commit()
        found = {a.id for a in await orphan_videos(s)}
    assert not {finished, sample, clip} & found
