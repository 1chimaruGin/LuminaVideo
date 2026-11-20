"""Several videos combined into one: episodes of one split joined as they are, and videos of
different shapes made alike first — then listed among what can be combined, and made into a
project like any upload.

The videos are made here with ffmpeg, so their sizes and lengths are known exactly. Nothing
reaches a paid service: combining is ffmpeg.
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
from lumina.db.models import Asset, Channel, Combine, Job, User
from lumina.domain.combine import MAX_PARTS, MIN_PART_MS, problem, span
from lumina.domain.jobs import Stage
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import Ctx
from lumina.execution.stages import combine as stage
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger
from lumina.workers.runner import Worker

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


@pytest.fixture
async def user_id(maker) -> uuid.UUID:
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


async def _video(path: Path, *, size: str = "640x360", seconds: int = 3, sound: bool = True):
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"testsrc=size={size}:rate=30:duration={seconds}",
        *(["-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}:sample_rate=44100"]
          if sound else []),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        *(["-c:a", "aac", "-shortest"] if sound else []),
        #: Bytes of its own: files are content-addressed.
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


async def _job(maker, combine_id: str) -> Job:
    async with maker() as s:
        jobs = (await s.scalars(select(Job).where(Job.stage == Stage.COMBINE.value))).all()
        return next(j for j in jobs if j.payload.get("combine_id") == combine_id)


async def _run(maker, combine_id: str) -> dict:
    """The combine's job, run as the render worker would."""
    job = await _job(maker, combine_id)
    async with maker() as s:
        result = await stage.run(_ctx(s), job.payload)
        await s.commit()
        return result


async def test_videos_of_one_shape_are_joined_as_they_are(api, user_id, maker, tmp_path) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    ids = [
        await _upload(api, user_id, await _video(tmp_path / f"ep{i}.mp4", seconds=2 + i))
        for i in range(3)
    ]
    r = await api.post(
        "/combines",
        json={"asset_ids": ids, "titles": ["Ep 1", "Ep 2", ""], "title": "Week one"},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    got = r.json()
    assert got["state"] == "working"
    assert [p["title"] for p in got["parts"]] == ["Ep 1", "Ep 2", "Video 3"]
    assert got["duration_ms"] == pytest.approx(9_000, abs=300)

    done = await _run(maker, got["id"])
    assert done["copied"] is True, "one shape: joined without re-encoding"
    got = (await api.get(f"/combines/{got['id']}", headers=headers)).json()
    assert got["state"] == "done" and got["asset_id"]
    assert got["duration_ms"] == pytest.approx(9_000, abs=300)

    #: Run again, as at-least-once delivery may: nothing is written twice.
    assert await _run(maker, got["id"]) == {"state": "done"}

    #: Listed among what can be combined next, and as a video any task can start from.
    sources = (await api.get("/combines/sources", headers=headers)).json()
    assert {"asset_id": got["asset_id"], "kind": "combined", "title": "Week one"}.items() <= next(
        x for x in sources if x["asset_id"] == got["asset_id"]
    ).items()
    r = await api.post(
        "/projects",
        json={"brief": "Week one", "recipe": "subtitle_only", "source_asset_id": got["asset_id"]},
        headers=headers,
    )
    assert r.status_code == 202, r.text


async def test_a_combined_video_is_combined_again_in_a_new_order(
    api, user_id, maker, tmp_path
) -> None:
    """The same card and address, a new file in the order asked for now; a part taken out,
    and the video it had, are dropped once nothing else uses them."""
    headers = {"X-Lumina-User": str(user_id)}
    a, b, c = [
        await _upload(api, user_id, await _video(tmp_path / f"r{i}.mp4", seconds=1 + i))
        for i in range(3)
    ]
    first = (
        await api.post(
            "/combines", json={"asset_ids": [a, b, c], "title": "Draft"}, headers=headers
        )
    ).json()
    await _run(maker, first["id"])
    was = (await api.get(f"/combines/{first['id']}", headers=headers)).json()["asset_id"]

    r = await api.put(
        f"/combines/{first['id']}",
        json={"asset_ids": [b, a], "titles": ["B", "A"], "title": "Final"},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    got = r.json()
    assert got["id"] == first["id"] and got["state"] == "working" and got["asset_id"] is None
    assert [p["title"] for p in got["parts"]] == ["B", "A"] and got["title"] == "Final"
    #: Asked again while it is being made: refused, not raced.
    again = await api.put(f"/combines/{first['id']}", json={"asset_ids": [a, b]}, headers=headers)
    assert again.status_code == 409

    async with maker() as s:
        drops = (await s.scalars(select(Job).where(Job.stage == Stage.DROP_FILES.value))).all()
        dropped = {f for j in drops for f in j.payload.get("files", [])}
    assert {was, c} <= dropped, "the old video and the part taken out"
    assert a not in dropped and b not in dropped

    await _run(maker, first["id"])
    got = (await api.get(f"/combines/{first['id']}", headers=headers)).json()
    assert got["state"] == "done" and got["asset_id"] not in (None, was)
    assert got["duration_ms"] == pytest.approx(3_000, abs=300)


async def test_a_trimmed_part_keeps_only_what_was_kept(api, user_id, maker, tmp_path) -> None:
    """Trimmed on the lane as a clip is in the editor: cut exactly where it was trimmed, so
    every part is encoded rather than copied, and the new video is as long as what was kept."""
    headers = {"X-Lumina-User": str(user_id)}
    a = await _upload(api, user_id, await _video(tmp_path / "t1.mp4", seconds=4))
    b = await _upload(api, user_id, await _video(tmp_path / "t2.mp4", seconds=3))
    r = await api.post(
        "/combines",
        #: The first from 1 s to 2.5 s; the second whole — said as whole, or left out.
        json={"asset_ids": [a, b], "spans": [[1_000, 2_500], [0, 999_999]]},
        headers=headers,
    )
    assert r.status_code == 202, r.text
    parts = r.json()["parts"]
    assert [(p["start_ms"], p["end_ms"]) for p in parts] == [
        (1_000, 2_500),
        (0, parts[1]["duration_ms"]),
    ]
    assert r.json()["duration_ms"] == pytest.approx(4_500, abs=300)
    async with maker() as s:
        row = await s.get(Combine, uuid.UUID(r.json()["id"]))
        assert row is not None and "end_ms" not in row.parts[1], "whole: nothing to cut"

    done = await _run(maker, r.json()["id"])
    assert done["copied"] is False, "a cut needs an encode"
    async with maker() as s:
        made = await s.get(Asset, uuid.UUID(done["asset_id"]))
        assert made is not None and made.duration_ms == pytest.approx(4_500, abs=300)


def test_a_trim_is_held_inside_its_video_and_never_too_short() -> None:
    assert span(None, None, 10_000) is None
    assert span(0, 10_000, 10_000) is None
    assert span(-50, 20_000, 10_000) is None
    assert span(2_000, 5_000, 10_000) == (2_000, 5_000)
    assert span(9_900, 10_000, 10_000) == (10_000 - MIN_PART_MS, 10_000)
    assert span(3_000, 3_100, 10_000) == (3_000, 3_000 + MIN_PART_MS)


async def test_videos_of_different_shapes_are_made_alike_first(
    api, user_id, maker, tmp_path
) -> None:
    """An episode and a phone's upright clip with no sound: re-encoded to the first one's size,
    the upright one fitted inside it, with a silent track so the two can be joined."""
    headers = {"X-Lumina-User": str(user_id)}
    wide = await _upload(api, user_id, await _video(tmp_path / "wide.mp4", seconds=2))
    tall = await _upload(
        api, user_id, await _video(tmp_path / "tall.mp4", size="360x640", seconds=2, sound=False)
    )
    r = await api.post("/combines", json={"asset_ids": [wide, tall]}, headers=headers)
    assert r.status_code == 202, r.text
    assert r.json()["title"] == "2 videos combined"

    done = await _run(maker, r.json()["id"])
    assert done["copied"] is False
    async with maker() as s:
        made = await s.get(Asset, uuid.UUID(done["asset_id"]))
        assert made is not None
        assert (made.width, made.height) == (640, 360)
        assert made.duration_ms == pytest.approx(4_000, abs=300)


async def test_what_cannot_be_combined_is_refused(api, user_id, tmp_path) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    one = await _upload(api, user_id, await _video(tmp_path / "one.mp4", seconds=1))
    r = await api.post("/combines", json={"asset_ids": [one]}, headers=headers)
    assert r.status_code == 400 and "at least 2" in r.json()["detail"]
    r = await api.post("/combines", json={"asset_ids": [one, str(uuid.uuid4())]}, headers=headers)
    assert r.status_code == 400 and "only videos" in r.json()["detail"]
    assert problem([1] * (MAX_PARTS + 1)) is not None


async def test_a_combine_that_fails_says_so(api, user_id, maker, tmp_path) -> None:
    """Its job failing for good marks the row, so the page says why, not "Combining…"."""
    headers = {"X-Lumina-User": str(user_id)}
    ids = [await _upload(api, user_id, await _video(tmp_path / f"f{i}.mp4")) for i in range(2)]
    combine_id = (await api.post("/combines", json={"asset_ids": ids}, headers=headers)).json()[
        "id"
    ]
    job = await _job(maker, combine_id)
    async with maker() as s:
        await Worker._mark_combine(None, s, job, "The video could not be put together.")  # type: ignore[arg-type]
        await s.commit()
    got = (await api.get(f"/combines/{combine_id}", headers=headers)).json()
    assert got["state"] == "failed" and got["error"] == "The video could not be put together."


async def test_someone_elses_combine_is_not_found_and_a_working_one_is_not_deleted(
    api, user_id, maker, tmp_path
) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    ids = [await _upload(api, user_id, await _video(tmp_path / f"d{i}.mp4")) for i in range(2)]
    combine_id = (await api.post("/combines", json={"asset_ids": ids}, headers=headers)).json()[
        "id"
    ]
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Other", language="en", identity={}))
        await s.commit()
        other = {"X-Lumina-User": str(u.id)}
    assert (await api.get(f"/combines/{combine_id}", headers=other)).status_code == 404
    assert (await api.delete(f"/combines/{combine_id}", headers=headers)).status_code == 409

    await _run(maker, combine_id)
    assert (await api.delete(f"/combines/{combine_id}", headers=headers)).status_code == 204
    async with maker() as s:
        assert await s.get(Combine, uuid.UUID(combine_id)) is None
