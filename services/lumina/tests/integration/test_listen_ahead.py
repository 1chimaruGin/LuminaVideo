"""A Subtitle or a Dub started from the video's sound, taken out in the browser, while the video
is still uploading — then the video attached when it arrives.

The sound is 16 kHz mono WAV, what listening decodes a video to; given, it is heard instead of
the video's, and the video is never fetched or decoded for it. Nothing that shows or renders
the picture runs before the video is there. A project whose video never came is thrown away
after a day. Made with ffmpeg here; heard by a stand-in engine, so nothing reaches a paid
service.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Project, User
from lumina.execution.compose import ffmpeg
from lumina.state import projects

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


@pytest.fixture
def heard(monkeypatch) -> list[str]:
    """A stand-in engine that runs here, as Paraformer does, and keeps the name of the file it
    was given to hear: `given.wav` is the browser's sound, `speech.wav` the video decoded."""
    from lumina.execution import transcribe as tr

    files: list[str] = []

    class Engine:
        name = "test-engine"
        hears = tr.Hears(timing="lines", detects=False, runs="here")

        async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Any:
            files.append(audio.name)
            half = max(1, duration_ms // 2)
            return tr.Heard(
                lines=(tr.Segment("Every raindrop", 0, half), tr.Segment("is a prism.", half, half))
            )

    monkeypatch.setattr(tr, "transcriber", lambda known_text="", language="en": Engine())
    return files


async def _sound(path: Path, seconds: int) -> Path:
    """The video's sound as the browser sends it: 16 kHz mono 16-bit WAV."""
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}:sample_rate=16000",
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        "-metadata", f"comment={uuid.uuid4()}", str(path),
    )  # fmt: skip
    return path


async def _video(path: Path, seconds: int) -> Path:
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"testsrc=size=320x180:rate=30:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}:sample_rate=44100",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        "-metadata", f"comment={uuid.uuid4()}", str(path),
    )  # fmt: skip
    return path


async def _upload(api: AsyncClient, user: uuid.UUID, path: Path, mime: str) -> str:
    with path.open("rb") as fh:
        r = await api.post(
            "/uploads", headers={"X-Lumina-User": str(user)}, files={"file": (path.name, fh, mime)}
        )
    assert r.status_code in (200, 201), r.text
    return str(r.json()["asset_id"])


def _new(recipe: str = "subtitle_only", **ids: str | None) -> dict[str, Any]:
    return {"brief": "rain", "recipe": recipe, "language": "en", **ids}


async def test_a_subtitle_is_made_from_its_sound_before_the_video_arrives(
    api, user_id, heard, drained, tmp_path
) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    sound = await _upload(api, user_id, await _sound(tmp_path / "s.wav", 6), "audio/wav")

    r = await api.post("/projects", json=_new(listen_asset_id=sound), headers=headers)
    assert r.status_code == 202, r.text
    project = r.json()
    assert project["source_asset_id"] is None

    record = await drained(uuid.UUID(project["id"]))
    assert record is not None and record["status"] == "ready", record
    assert heard == ["given.wav"], "the browser's sound, never a video decoded"

    #: Nothing that shows or renders the picture before it is there.
    r = await api.post(f"/renders/project/{project['id']}", json={}, headers=headers)
    assert r.status_code == 409 and "still uploading" in r.json()["detail"]

    attach = f"/projects/{project['id']}/source"
    video = await _upload(api, user_id, await _video(tmp_path / "v.mp4", 6), "video/mp4")
    r = await api.put(attach, json={"asset_id": video}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["source_asset_id"] == video
    #: Asked again, as a retry would: nothing changes.
    assert (await api.put(attach, json={"asset_id": video}, headers=headers)).status_code == 200
    other = await _upload(api, user_id, await _video(tmp_path / "o.mp4", 6), "video/mp4")
    r = await api.put(attach, json={"asset_id": other}, headers=headers)
    assert r.status_code == 409, "it has its video"


async def test_a_video_of_another_length_is_not_attached(api, user_id, heard, tmp_path) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    sound = await _upload(api, user_id, await _sound(tmp_path / "s.wav", 6), "audio/wav")
    made = (await api.post("/projects", json=_new(listen_asset_id=sound), headers=headers)).json()
    longer = await _upload(api, user_id, await _video(tmp_path / "v.mp4", 10), "video/mp4")
    r = await api.put(f"/projects/{made['id']}/source", json={"asset_id": longer}, headers=headers)
    assert r.status_code == 400 and "not the same video" in r.json()["detail"]
    r = await api.put(f"/projects/{made['id']}/source", json={"asset_id": sound}, headers=headers)
    assert r.status_code == 400 and "not a video" in r.json()["detail"]


async def test_with_the_video_too_its_sound_is_heard_unless_it_is_not_its_own(
    api, user_id, heard, drained, tmp_path
) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    video = await _upload(api, user_id, await _video(tmp_path / "v.mp4", 6), "video/mp4")
    own = await _upload(api, user_id, await _sound(tmp_path / "own.wav", 6), "audio/wav")
    made = await api.post(
        "/projects", json=_new(source_asset_id=video, listen_asset_id=own), headers=headers
    )
    await drained(uuid.UUID(made.json()["id"]))
    #: Another file's sound, a different length: the video is decoded instead.
    wrong = await _upload(api, user_id, await _sound(tmp_path / "wrong.wav", 3), "audio/wav")
    made = await api.post(
        "/projects", json=_new(source_asset_id=video, listen_asset_id=wrong), headers=headers
    )
    await drained(uuid.UUID(made.json()["id"]))
    assert heard == ["given.wav", "speech.wav"]


@pytest.mark.parametrize("recipe", ["clip_long_video", "recap"])
async def test_a_task_that_needs_the_picture_does_not_start_without_it(
    api, user_id, recipe, tmp_path
) -> None:
    """A clip's first cut is made on the video, and a recap looks at it to write."""
    headers = {"X-Lumina-User": str(user_id)}
    sound = await _upload(api, user_id, await _sound(tmp_path / "s.wav", 6), "audio/wav")
    r = await api.post("/projects", json=_new(recipe, listen_asset_id=sound), headers=headers)
    assert r.status_code == 400, r.text


async def test_a_project_whose_video_never_came_is_thrown_away_after_a_day(
    api, user_id, maker, tmp_path
) -> None:
    headers = {"X-Lumina-User": str(user_id)}
    sound = await _upload(api, user_id, await _sound(tmp_path / "s.wav", 6), "audio/wav")
    made = (await api.post("/projects", json=_new(listen_asset_id=sound), headers=headers)).json()
    pid = uuid.UUID(made["id"])
    async with maker() as s:
        assert pid not in {p.id for p in await projects.never_got_video(s)}, "a day to come"
        later = datetime.now(UTC) + projects.VIDEO_WAIT + timedelta(minutes=1)
        stranded = [p for p in await projects.never_got_video(s, now=later) if p.id == pid]
        assert len(stranded) == 1
        await projects.remove(s, stranded[0])
        await s.commit()
        assert await s.get(Project, pid) is None
