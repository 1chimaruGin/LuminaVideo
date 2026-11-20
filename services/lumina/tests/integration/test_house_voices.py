"""Our trained voices: offered, chosen and heard only by the accounts `HOUSE_VOICES_FOR` lists.

Each is a real person's voice, so the rule that matters is who gets them. The voice server is
not involved: the list, the choosing and the try are the real code path, and speaking is
stood in for where a test hears one."""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.api.routers import voice as voice_router
from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import Channel, Project, User
from lumina.execution import speak

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


async def _account(maker, email: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A user with a channel and one Burmese dub: (user id, project id)."""
    async with maker() as s:
        u = User(email=email)
        s.add(u)
        await s.flush()
        channel = Channel(user_id=u.id, name="Studio", language="my", identity={})
        s.add(channel)
        await s.flush()
        project = Project(channel_id=channel.id, title="Night market", recipe="dub", language="my")
        s.add(project)
        await s.commit()
        return u.id, project.id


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
def allowed(monkeypatch: pytest.MonkeyPatch) -> str:
    """One account on the list, and the voice server set up."""
    email = f"{uuid.uuid4()}@example.com"
    monkeypatch.setattr(get_settings(), "house_voices_for", f"someone@else.test, {email.upper()}")
    monkeypatch.setattr(get_settings(), "house_voice_url", "http://voices.test")
    return email


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


async def _listed(api: AsyncClient, user_id: uuid.UUID, language: str = "my") -> list[dict]:
    r = await api.get("/projects/voices", params={"language": language}, headers=auth(user_id))
    assert r.status_code == 200, r.text
    return [v for v in r.json() if v["id"].startswith("house:")]


async def test_a_listed_account_is_offered_them_as_its_own(api, maker, allowed) -> None:
    user, _ = await _account(maker, allowed)

    trained = await _listed(api, user)

    assert [v["id"] for v in trained] == ["house:m1", "house:m2", "house:f1", "house:f2"]
    assert all(v["house"] and not v["mine"] and v["quality"] == "premium" for v in trained)
    assert all(v["unavailable"] is None for v in trained)
    assert not await _listed(api, user, "en"), "only in the languages they were trained on"


async def test_an_account_not_listed_never_sees_sets_or_hears_them(api, maker, allowed) -> None:
    user, project = await _account(maker, f"{uuid.uuid4()}@example.com")

    assert not await _listed(api, user)
    r = await api.put(f"/projects/{project}/voice/house:m1", headers=auth(user))
    assert r.status_code == 400
    r = await api.get(
        "/channel/voice/try", params={"language": "my", "voice": "house:m1"}, headers=auth(user)
    )
    assert r.status_code == 404


async def test_nobody_is_listed_until_someone_is(api, maker, monkeypatch) -> None:
    email = f"{uuid.uuid4()}@example.com"
    monkeypatch.setattr(get_settings(), "house_voices_for", "")
    user, _ = await _account(maker, email)
    assert not await _listed(api, user)


async def test_a_listed_account_can_choose_one_and_hear_it(
    api, maker, allowed, monkeypatch
) -> None:
    user, project = await _account(maker, allowed)
    heard: list[str] = []

    async def spoken(text, *, language, voice):
        heard.append(voice)
        return b"\0\0" * 2400

    monkeypatch.setattr(speak, "say", spoken)
    monkeypatch.setattr(voice_router, "_TRAINED_SAMPLES", {})

    r = await api.put(f"/projects/{project}/voice/house:f1", headers=auth(user))
    assert r.status_code == 200, r.text
    assert r.json()["voice_id"] == "house:f1"

    for _ in range(2):
        r = await api.get(
            "/channel/voice/try", params={"language": "my", "voice": "house:f1"}, headers=auth(user)
        )
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert heard == ["house:f1"], "the sample sentence is spoken once, then kept"


async def test_while_the_server_is_not_set_up_they_say_why(api, maker, allowed, monkeypatch):
    monkeypatch.setattr(get_settings(), "house_voice_url", "")
    user, _ = await _account(maker, allowed)
    trained = await _listed(api, user)
    assert trained and all(v["unavailable"] for v in trained)


async def test_naming_one_when_creating_a_video_is_checked_too(api, maker, allowed) -> None:
    """Not only the picker: a video created with `voice_id` set must be refused a trained voice
    the account is not allowed, or anyone could narrate in a real person's voice by asking."""
    body = {"brief": "One. Two.", "recipe": "explainer", "language": "my", "voice_id": "house:m1"}

    stranger, _ = await _account(maker, f"{uuid.uuid4()}@example.com")
    r = await api.post("/projects", json=body, headers=auth(stranger))
    assert r.status_code == 400, r.text

    listed, _ = await _account(maker, allowed)
    r = await api.post("/projects", json=body, headers=auth(listed))
    assert r.status_code in (201, 202), r.text
    assert r.json()["voice_id"] == "house:m1"
