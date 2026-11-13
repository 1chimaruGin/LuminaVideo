"""The creator's own voice: made only with consent, usable like any Premium voice, deleted for
real. ElevenLabs is faked at the HTTP edge; everything above it is the real code path."""

from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.api.routers import voice as voice_router
from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import Channel, User
from lumina.domain.money import Cents
from lumina.execution import speak
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

_REAL = httpx.AsyncClient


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
        s.add(Channel(user_id=u.id, name="Kyi's Kitchen", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(2000))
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
def eleven(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """ElevenLabs as the account sees it: one voice made per add, deletes accepted."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/voices/add":
            return httpx.Response(200, json={"voice_id": "clonedVoice123"})
        if request.method == "DELETE":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404)

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: _REAL(transport=httpx.MockTransport(answer), **kw)
    )
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "test-key", raising=False)
    return seen


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


def recording(tmp_path: Path, seconds: int) -> Path:
    out = tmp_path / f"me-{seconds}.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=180:duration={seconds}",
            str(out),
        ],
        check=True,
    )
    return out


async def upload(api: AsyncClient, user_id: uuid.UUID, path: Path) -> str:
    with path.open("rb") as fh:
        r = await api.post(
            "/uploads", headers=auth(user_id), files={"file": (path.name, fh, "audio/wav")}
        )
    assert r.status_code in (200, 201), r.text
    return str(r.json()["asset_id"])


async def test_a_voice_is_only_made_with_both_promises(api, user_id, tmp_path, eleven):
    asset = await upload(api, user_id, recording(tmp_path, 40))
    r = await api.post(
        "/channel/voice",
        headers=auth(user_id),
        json={"asset_id": asset, "own": True, "honest": False},
    )
    assert r.status_code == 422
    assert not eleven, "nothing is sent to the engine before both boxes are ticked"


async def test_a_recording_too_short_is_refused_in_words(api, user_id, tmp_path, eleven):
    asset = await upload(api, user_id, recording(tmp_path, 5))
    r = await api.post(
        "/channel/voice",
        headers=auth(user_id),
        json={"asset_id": asset, "own": True, "honest": True},
    )
    assert r.status_code == 422
    assert "seconds" in r.json()["detail"]


async def test_a_made_voice_is_offered_first_and_can_be_chosen(api, user_id, tmp_path, eleven):
    asset = await upload(api, user_id, recording(tmp_path, 40))
    r = await api.post(
        "/channel/voice",
        headers=auth(user_id),
        json={"asset_id": asset, "own": True, "honest": True, "name": "Kyi"},
    )
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["voice"] == "eleven:clonedVoice123"
    assert made["per_minute"] == 20, "your own voice is priced as Premium"

    listed = await api.get("/projects/voices", params={"language": "my"}, headers=auth(user_id))
    voices = listed.json()
    assert voices[0]["mine"] and voices[0]["id"] == "eleven:clonedVoice123"
    assert voices[0]["unavailable"] is None

    assert speak.is_voice("my", "eleven:clonedVoice123", own=[made["voice"]])
    assert not speak.is_voice("my", "eleven:clonedVoice123"), "only the channel's own"


async def test_deleting_a_voice_deletes_it_at_the_engine_too(api, user_id, tmp_path, eleven):
    asset = await upload(api, user_id, recording(tmp_path, 40))
    await api.post(
        "/channel/voice",
        headers=auth(user_id),
        json={"asset_id": asset, "own": True, "honest": True},
    )
    r = await api.delete("/channel/voice", headers=auth(user_id))
    assert r.status_code == 204
    assert any(q.method == "DELETE" and q.url.path.endswith("/clonedVoice123") for q in eleven)
    gone = await api.get("/channel/voice", headers=auth(user_id))
    assert gone.status_code == 200 and gone.json() is None


async def test_trying_the_voice_is_capped_per_day(api, user_id, tmp_path, eleven, monkeypatch):
    asset = await upload(api, user_id, recording(tmp_path, 40))
    await api.post(
        "/channel/voice",
        headers=auth(user_id),
        json={"asset_id": asset, "own": True, "honest": True},
    )

    async def spoken(text, *, language, voice):
        assert voice == "eleven:clonedVoice123"
        return b"\0\0" * 2400

    monkeypatch.setattr(speak, "say", spoken)
    monkeypatch.setattr(voice_router, "TRIES_PER_DAY", 2)
    for _ in range(2):
        r = await api.get("/channel/voice/try", params={"language": "my"}, headers=auth(user_id))
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    r = await api.get("/channel/voice/try", params={"language": "my"}, headers=auth(user_id))
    assert r.status_code == 429
