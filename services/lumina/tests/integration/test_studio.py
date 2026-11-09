"""The Voice studio's own tools: a script spoken and kept, music asked for and held for.

Speech engines and the music model are stood in for; the routes, the charges and what the
channel keeps are the real code path."""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import Channel, Job, User
from lumina.domain.money import Cents
from lumina.execution import speak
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
        s.add(Channel(user_id=u.id, name="Studio", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(100))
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


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


async def _available(maker, user_id) -> int:
    async with maker() as s:
        available, _, _ = await Ledger(s).balance(user_id)
        return int(available)


@pytest.fixture
def said(monkeypatch) -> list[list[str]]:
    """Every line spoken as one second of silence; what was asked for, recorded."""
    asked: list[list[str]] = []

    async def lines(texts, *, language, voice):
        asked.append(list(texts))
        return [b"\0\0" * speak.RATE for _ in texts]

    monkeypatch.setattr(speak, "lines", lines)
    return asked


async def test_a_script_is_spoken_line_by_line_charged_and_kept(api, maker, user_id, said):
    voice = (
        await api.get("/projects/voices", params={"language": "en"}, headers=auth(user_id))
    ).json()[0]["id"]
    before = await _available(maker, user_id)

    r = await api.post(
        "/studio/speech",
        json={
            "text": "Light is fast. Sound is not!\nWait for it.",
            "language": "en",
            "voice": voice,
        },
        headers=auth(user_id),
    )

    assert r.status_code == 201, r.text
    made = r.json()
    assert said == [["Light is fast.", "Sound is not!", "Wait for it."]]
    #: Three seconds said, with a quarter second between each.
    assert made["duration_ms"] == 3500
    assert before - await _available(maker, user_id) == made["credits"] > 0
    audio = await api.get(f"/assets/{made['asset_id']}", headers=auth(user_id))
    assert audio.status_code == 200 and audio.content.startswith(b"RIFF")

    listed = (await api.get("/studio/speech", headers=auth(user_id))).json()
    assert [x["asset_id"] for x in listed] == [made["asset_id"]]


async def test_a_voice_that_is_not_theirs_is_refused_before_anything_is_said(api, user_id, said):
    r = await api.post(
        "/studio/speech",
        json={"text": "Hello.", "language": "my", "voice": "house:m1"},
        headers=auth(user_id),
    )
    assert r.status_code == 400
    assert not said


async def test_music_is_a_job_that_holds_its_price(api, maker, user_id, monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g-test")
    before = await _available(maker, user_id)

    r = await api.post(
        "/studio/music",
        json={"prompt": "Warm lo-fi for a cooking video", "mood": ["Calm"]},
        headers=auth(user_id),
    )

    assert r.status_code == 202, r.text
    started = r.json()
    assert before - await _available(maker, user_id) == started["price"]
    async with maker() as s:
        job = await s.scalar(select(Job).where(Job.id == uuid.UUID(started["job_id"])))
        assert job is not None and job.stage == "music"
        assert "Warm lo-fi for a cooking video, Calm" in job.payload["prompt"]
        assert job.payload["asked"] == "Warm lo-fi for a cooking video"

    #: Followed by whoever asked for it, and by nobody else.
    seen = await api.get(f"/jobs/{started['job_id']}", headers=auth(user_id))
    assert seen.status_code == 200 and seen.json()["stage"] == "music"
    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Other", language="en", identity={}))
        await s.commit()
    assert (await api.get(f"/jobs/{started['job_id']}", headers=auth(other.id))).status_code == 404


async def test_what_is_kept_meanwhile_is_never_written_over(maker, user_id):
    """Music takes a while to make: a line spoken while it was being made stays in the list
    when the music is kept, rather than being written over by the copy read before."""
    from lumina.state.channels import keep_studio_made, studio_made

    async with maker() as slow, maker() as quick:
        channel = await slow.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        _ = channel.identity  # the music job's copy, read before composing
        other = await quick.scalar(select(Channel).where(Channel.user_id == user_id))
        assert other is not None
        await keep_studio_made(quick, other, "speech", {"text": "said meanwhile"})
        await quick.commit()
        await keep_studio_made(slow, channel, "music", {"prompt": "rain"})
        await slow.commit()
    async with maker() as s:
        kept = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert kept is not None
        assert studio_made(kept, "speech")[0]["text"] == "said meanwhile"
        assert studio_made(kept, "music")[0]["prompt"] == "rain"
