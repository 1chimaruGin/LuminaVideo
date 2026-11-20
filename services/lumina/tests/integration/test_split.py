"""A long upload split into episodes: measured, cut where it is quiet, and each a video of its own.

The video is made here with ffmpeg — a tone with six seconds of silence in the middle and a
keyframe every second — so the pause and the keyframes are known exactly. Nothing reaches a
paid service: measuring and cutting are ffmpeg and numpy.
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
from lumina.db.models import Asset, Channel, Job, Project, Split, User
from lumina.domain.jobs import Stage
from lumina.domain.split import started_early
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import Ctx
from lumina.execution.stages import split as stage
from lumina.execution.stages.drop import drop_files
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

#: Thirty seconds; silent from 12 s to 18 s; a keyframe every second.
LENGTH_S = 30
QUIET = (12_000, 18_000)


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


async def _person(maker) -> uuid.UUID:
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Test", language="en", identity={}))
        await s.commit()
        return u.id


@pytest.fixture
async def user_id(maker):
    return await _person(maker)


@pytest.fixture
async def api(maker):
    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def _video(path: Path) -> Path:
    a, b = (q / 1000 for q in QUIET)
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"testsrc=size=640x360:rate=30:duration={LENGTH_S}",
        "-f", "lavfi", "-i", f"sine=frequency=300:duration={LENGTH_S}:sample_rate=44100",
        "-af", f"volume='if(between(t,{a},{b}),0,1)':eval=frame",
        "-c:v", "libx264", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        #: Bytes of its own: files are content-addressed, so the same video made twice would
        #: be one upload shared by every test's split — and rightly never deleted.
        "-metadata", f"comment={uuid.uuid4()}", str(path),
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


def _ctx(s) -> Ctx:
    return Ctx(
        session=s, router=Router(providers=[FakeProvider()]), assets=AssetStore(s), ledger=Ledger(s)
    )


async def _run(maker, stage_name: Stage, split_id: str) -> dict:
    """The newest job of that stage for this split, run as the render worker would."""
    async with maker() as s:
        jobs = (
            await s.scalars(
                select(Job).where(Job.stage == stage_name.value).order_by(Job.created_at.desc())
            )
        ).all()
        job = next(j for j in jobs if j.payload.get("split_id") == split_id)
        handler = stage.scan if stage_name is Stage.SPLIT_SCAN else stage.cut
        result = await handler(_ctx(s), job.payload)
        await s.commit()
        return result


async def test_a_long_video_is_measured_suggested_and_cut_into_episodes(
    api, user_id, maker, tmp_path
):
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))

    r = await api.post("/splits", json={"asset_id": asset, "title": "Drama"}, headers=headers)
    assert r.status_code == 202, r.text
    split_id = r.json()["id"]
    assert r.json()["state"] == "scanning"

    await _run(maker, Stage.SPLIT_SCAN, split_id)
    got = (await api.get(f"/splits/{split_id}", headers=headers)).json()
    assert got["state"] == "ready"
    #: The silence is found, give or take the analysis window.
    assert any(abs(a - QUIET[0]) <= 100 and abs(b - QUIET[1]) <= 100 for a, b in got["pauses"])
    assert got["keyframes"][:3] == [0, 1000, 2000]
    #: The sound's outline: loud where the tone plays, near nothing in the quiet.
    outline = got["loudness"]
    assert outline and max(outline) == 100

    def at(ms: int) -> int:
        return outline[min(len(outline) - 1, ms * len(outline) // got["duration_ms"])]

    assert at(15_000) <= 5 < 50 <= at(5_000)
    #: Thirty seconds is one ten-minute episode until the creator asks for more.
    assert [(e["start_ms"], e["end_ms"]) for e in got["episodes"]] == [(0, got["duration_ms"])]

    #: Two parts, the cut asked for at 15.3 s: it lands on the keyframe at 15 s, in the quiet.
    r = await api.put(
        f"/splits/{split_id}/episodes",
        json={"cuts": [15_300], "names": ["The arrival", ""]},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    eps = r.json()["episodes"]
    assert [(e["name"], e["start_ms"], e["end_ms"]) for e in eps] == [
        ("The arrival", 0, 15_000),
        ("Episode 2", 15_000, got["duration_ms"]),
    ]

    r = await api.post(f"/splits/{split_id}/cut", headers=headers)
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "cutting"
    #: A second press while it is cutting is turned away, not queued again.
    assert (await api.post(f"/splits/{split_id}/cut", headers=headers)).status_code == 409

    done = await _run(maker, Stage.SPLIT_CUT, split_id)
    assert done == {"written": 2, "episodes": 2}
    got = (await api.get(f"/splits/{split_id}", headers=headers)).json()
    assert got["state"] == "done"
    async with maker() as s:
        for e in got["episodes"]:
            path = await AssetStore(s).save_to(uuid.UUID(e["asset_id"]), tmp_path / e["asset_id"])
            probed = await ffmpeg.probe(path)
            assert abs(probed.duration_ms - (e["end_ms"] - e["start_ms"])) <= 100, e
            assert probed.has_audio

    #: Run again — a redelivered job — and nothing is written twice.
    again = await _run(maker, Stage.SPLIT_CUT, split_id)
    assert again["written"] == 0

    #: Renaming keeps the files; moving a cut loses only the files whose span moved.
    first = got["episodes"][0]["asset_id"]
    r = await api.put(
        f"/splits/{split_id}/episodes",
        json={"cuts": [15_000], "names": ["Arrival", "Departure"]},
        headers=headers,
    )
    assert r.json()["state"] == "done"
    assert r.json()["episodes"][0]["asset_id"] == first
    r = await api.put(f"/splits/{split_id}/episodes", json={"cuts": [17_000]}, headers=headers)
    assert r.json()["state"] == "ready"
    assert all(e["asset_id"] is None for e in r.json()["episodes"])

    listed = (await api.get("/splits", headers=headers)).json()
    assert [(x["id"], x["title"], x["episodes"]) for x in listed] == [(split_id, "Drama", 2)]


async def test_deleting_a_split_frees_its_files_but_keeps_an_episode_a_project_uses(
    api, user_id, maker, tmp_path
):
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))
    split_id = (await api.post("/splits", json={"asset_id": asset}, headers=headers)).json()["id"]
    await _run(maker, Stage.SPLIT_SCAN, split_id)
    await api.put(f"/splits/{split_id}/episodes", json={"cuts": [15_000]}, headers=headers)
    await api.post(f"/splits/{split_id}/cut", headers=headers)
    await _run(maker, Stage.SPLIT_CUT, split_id)
    got = (await api.get(f"/splits/{split_id}", headers=headers)).json()
    kept, freed = (uuid.UUID(e["asset_id"]) for e in got["episodes"])

    #: The first episode became a project of its own.
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        s.add(
            Project(
                channel_id=channel.id,
                title="The first episode",
                recipe="subtitle_only",
                language="en",
                source_asset_id=kept,
            )
        )
        await s.commit()

    r = await api.delete(f"/splits/{split_id}", headers=headers)
    assert r.status_code == 204, r.text
    #: Freed by the job the delete queued, as the light worker would run it.
    async with maker() as s:
        job = await s.scalar(
            select(Job)
            .where(Job.stage == Stage.DROP_FILES.value)
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        assert job is not None
        await drop_files(_ctx(s), job.payload)
        await s.commit()
    async with maker() as s:
        assert await s.get(Asset, kept) is not None, "a project still uses it"
        assert await s.get(Asset, freed) is None, "nothing uses it"
        assert await s.get(Asset, uuid.UUID(asset)) is None, "the long upload goes too"


async def test_a_split_being_cut_cannot_be_deleted(api, user_id, maker, tmp_path):
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))
    split_id = (await api.post("/splits", json={"asset_id": asset}, headers=headers)).json()["id"]
    await _run(maker, Stage.SPLIT_SCAN, split_id)
    await api.put(f"/splits/{split_id}/episodes", json={"cuts": [15_000]}, headers=headers)
    await api.post(f"/splits/{split_id}/cut", headers=headers)
    assert (await api.delete(f"/splits/{split_id}", headers=headers)).status_code == 409


async def test_a_cut_asked_for_before_the_cuts_moved_writes_nothing(api, user_id, maker, tmp_path):
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))
    split_id = (await api.post("/splits", json={"asset_id": asset}, headers=headers)).json()["id"]
    await _run(maker, Stage.SPLIT_SCAN, split_id)
    async with maker() as s:
        result = await stage.cut(
            _ctx(s), {"split_id": split_id, "spans": [[0, 15_000], [15_000, 30_000]]}
        )
    assert result == {"skipped": "superseded"}


async def test_too_short_cuts_are_refused_in_words(api, user_id, maker, tmp_path):
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))
    split_id = (await api.post("/splits", json={"asset_id": asset}, headers=headers)).json()["id"]
    await _run(maker, Stage.SPLIT_SCAN, split_id)
    r = await api.put(f"/splits/{split_id}/episodes", json={"cuts": [5_000]}, headers=headers)
    assert r.status_code == 422
    assert "at least 10 s" in r.json()["detail"]


async def test_only_a_video_long_enough_can_be_split(api, user_id, tmp_path):
    headers = {"X-Lumina-User": str(user_id)}
    short = tmp_path / "short.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(short),
    )  # fmt: skip
    asset = await _upload(api, user_id, short)
    r = await api.post("/splits", json={"asset_id": asset}, headers=headers)
    assert r.status_code == 400
    assert "too short" in r.json()["detail"]


async def test_someone_elses_split_is_not_there(api, user_id, maker, tmp_path):
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))
    mine = {"X-Lumina-User": str(user_id)}
    split_id = (await api.post("/splits", json={"asset_id": asset}, headers=mine)).json()["id"]
    theirs = {"X-Lumina-User": str(await _person(maker))}
    assert (await api.get(f"/splits/{split_id}", headers=theirs)).status_code == 404
    assert (await api.post(f"/splits/{split_id}/cut", headers=theirs)).status_code == 404
    assert (await api.delete(f"/splits/{split_id}", headers=theirs)).status_code == 404
    assert (await api.get("/splits", headers=theirs)).json() == []


async def test_a_measurement_that_failed_can_be_asked_for_again(api, user_id, maker, tmp_path):
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "long.mp4"))
    split_id = (await api.post("/splits", json={"asset_id": asset}, headers=headers)).json()["id"]
    async with maker() as s:
        row = await s.get(Split, uuid.UUID(split_id))
        assert row is not None
        row.state = "failed"
        row.error = "That did not work."
        await s.commit()
    r = await api.post(f"/splits/{split_id}/scan", headers=headers)
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "scanning"
    await _run(maker, Stage.SPLIT_SCAN, split_id)
    got = (await api.get(f"/splits/{split_id}", headers=headers)).json()
    assert got["state"] == "ready"
    assert got["error"] is None


async def test_an_episode_a_copy_started_early_is_cut_again_exactly(
    api, user_id, maker, tmp_path, monkeypatch
):
    """Some files flag frames as keyframes that a copy cannot begin on, and the copy then
    starts on the one before, repeating seconds of the episode before. Such an episode comes
    out longer than asked, and is cut again by re-encoding, from exactly its cut."""
    headers = {"X-Lumina-User": str(user_id)}
    asset = await _upload(api, user_id, await _video(tmp_path / "early.mp4"))
    split_id = (
        await api.post("/splits", json={"asset_id": asset, "title": "Early"}, headers=headers)
    ).json()["id"]
    await _run(maker, Stage.SPLIT_SCAN, split_id)
    await api.put(f"/splits/{split_id}/episodes", json={"cuts": [15_000]}, headers=headers)

    real = ffmpeg.copy_span
    exact: list[int] = []
    original_exact = ffmpeg.exact_span

    async def early_copy(source, out, *, start_ms, end_ms):
        #: The second episode starts three seconds early, as on such a file.
        return await real(source, out, start_ms=max(0, start_ms - 3_000), end_ms=end_ms)

    async def counted_exact(source, out, *, start_ms, end_ms):
        exact.append(start_ms)
        return await original_exact(source, out, start_ms=start_ms, end_ms=end_ms)

    monkeypatch.setattr(stage.ffmpeg, "copy_span", early_copy)
    monkeypatch.setattr(stage.ffmpeg, "exact_span", counted_exact)
    await api.post(f"/splits/{split_id}/cut", headers=headers)
    await _run(maker, Stage.SPLIT_CUT, split_id)

    assert exact == [15_000], "only the episode that started early is cut again"
    got = (await api.get(f"/splits/{split_id}", headers=headers)).json()
    async with maker() as s:
        for e in got["episodes"]:
            path = await AssetStore(s).save_to(uuid.UUID(e["asset_id"]), tmp_path / e["asset_id"])
            probed = await ffmpeg.probe(path)
            assert abs(probed.duration_ms - (e["end_ms"] - e["start_ms"])) <= 150, e


async def test_a_copy_starts_on_its_keyframe_when_the_stored_time_is_rounded_down(tmp_path):
    """Keyframes are kept in whole milliseconds: one at frame 121 of a 30 fps video, 4.033333 s,
    is stored as 4 033, a third of a millisecond before it really is. A copy asked to start
    there began on the keyframe before — at zero, four seconds early — and every such episode
    was re-encoded (15 November: three cuts in five, minutes each)."""
    path = tmp_path / "thirds.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=10",
        "-c:v", "libx264", "-g", "300", "-sc_threshold", "0",
        "-force_key_frames", "4.033333", "-pix_fmt", "yuv420p", str(path),
    )  # fmt: skip
    frames = await ffmpeg.keyframes(path)
    assert 4_033 in frames, frames

    out = await ffmpeg.copy_span(path, tmp_path / "out.mp4", start_ms=4_033, end_ms=8_000)
    got = (await ffmpeg.probe(out)).duration_ms
    assert not started_early(8_000 - 4_033, got), got
