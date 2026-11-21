"""Training a creator's own voice, end to end without the GPU: agreed, recorded and checked,
sent, taken by the training machine with its key, handed back a version at a time, chosen —
and then theirs in every task — and deleted."""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import Channel, User
from lumina.domain.assets import AssetKind
from lumina.execution import speak, training
from lumina.state import owners
from lumina.state.assets import AssetStore

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")
KEY = "trainer-test-key"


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
        s.add(Channel(user_id=u.id, name="Mine", language="my", identity={}))
        await s.commit()
        return u.id


@pytest.fixture
async def api(maker, monkeypatch):
    async def override():
        async with maker() as s:
            yield s

    monkeypatch.setattr(get_settings(), "trainer_key", KEY)
    monkeypatch.setattr(training, "MIN_TAKES", 2)

    async def checked(path):
        return 2500, []

    monkeypatch.setattr(training, "check", checked)
    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


TRAINER = {"Authorization": f"Bearer {KEY}"}


async def _take(maker, salt: int, owner: uuid.UUID) -> str:
    """A recording uploaded by `owner`, as the upload route records it."""
    async with maker() as s:
        a = await AssetStore(s).put_bytes(
            speak.wav(b"\0\0" * 1000 + bytes([salt, 0])), kind=AssetKind.AUDIO, mime="audio/wav"
        )
        await owners.claim(s, owner, [a.id])
        await s.commit()
        return str(a.id)


async def test_a_creators_own_voice_from_agreement_to_their_voice(api, maker, user_id):
    me = auth(user_id)
    first, second = training.lines()[0]["id"], training.lines()[1]["id"]

    r = await api.put(
        f"/voice/training/takes/{first}",
        json={"asset_id": await _take(maker, 1, user_id)},
        headers=me,
    )
    assert r.status_code == 409, "nothing is kept before the agreement"
    r = await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    assert r.status_code == 200 and r.json()["status"] == "recording"

    for n, line in enumerate((first, second)):
        r = await api.put(
            f"/voice/training/takes/{line}",
            json={"asset_id": await _take(maker, n + 2, user_id)},
            headers=me,
        )
        assert r.status_code == 200, r.text
        assert r.json()["ms"] == 2500 and r.json()["flags"] == []

    assert (await api.get("/trainer/queue")).status_code == 401, "only with the key"
    assert (await api.get("/trainer/queue", headers=TRAINER)).json() == []
    r = await api.post("/voice/training/send", headers=me)
    assert r.status_code == 200 and r.json()["status"] == "queued"

    waiting = [q for q in (await api.get("/trainer/queue", headers=TRAINER)).json()]
    mine = next(q for q in waiting if q["lines"] and q["lines"][0]["id"] == first)
    channel_id = mine["channel_id"]
    assert [x["id"] for x in mine["lines"]] == [first, second]
    got = await api.get(f"/trainer/{channel_id}/takes/{first}", headers=TRAINER)
    assert got.status_code == 200 and got.content.startswith(b"RIFF")

    await api.post(f"/trainer/{channel_id}/start", headers=TRAINER)
    await api.post(
        f"/trainer/{channel_id}/progress",
        json={"progress": 0.3, "note": "Training"},
        headers=TRAINER,
    )
    r = await api.post(
        f"/trainer/{channel_id}/versions", json={"version": 1, "hours": 1}, headers=TRAINER
    )
    assert r.status_code == 200
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["status"] == "training" and seen["progress"] == 0.3
    voice = seen["versions"][0]["voice"]
    assert voice == f"house:{training.voice_id(channel_id, 1)}"

    #: Theirs to hear before choosing, and nobody else's.
    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Other", language="my", identity={}))
        await s.commit()
    listed = (
        await api.get("/projects/voices", params={"language": "my"}, headers=auth(other.id))
    ).json()
    assert voice not in {v["id"] for v in listed}

    r = await api.put("/voice/training/choose", json={"voice": voice}, headers=me)
    assert r.status_code == 200 and r.json()["chosen"] == voice
    listed = (await api.get("/projects/voices", params={"language": "my"}, headers=me)).json()
    assert listed[0]["id"] == voice and listed[0]["mine"]
    english = (await api.get("/projects/voices", params={"language": "en"}, headers=me)).json()
    assert voice not in {v["id"] for v in english}, "trained in Burmese only"

    for k in range(2, training.VERSIONS + 1):
        await api.post(
            f"/trainer/{channel_id}/versions", json={"version": k, "hours": k}, headers=TRAINER
        )
    done = (await api.get("/voice/training", headers=me)).json()
    assert done["status"] == "ready" and len(done["versions"]) == training.VERSIONS

    r = await api.delete("/voice/training", headers=me)
    assert r.status_code == 204
    assert (await api.get("/voice/training", headers=me)).json()["status"] == "new"
    gone = (await api.get("/trainer/forgotten", headers=TRAINER)).json()
    assert voice in gone
    await api.delete(f"/trainer/forgotten/{training.voice_id(channel_id, 1)}", headers=TRAINER)


async def test_too_few_takes_are_not_sent(api, maker, user_id):
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    r = await api.post("/voice/training/send", headers=me)
    assert r.status_code == 422


async def test_someone_elses_recording_is_not_a_take(api, maker, user_id):
    """#27: a take must be the caller's own upload. Another's id is "no such recording", as one
    that does not exist, so ids cannot be tried for whose voice they hold."""
    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Other", language="my", identity={}))
        await s.commit()
    theirs = await _take(maker, 9, other.id)
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    line = training.lines()[0]["id"]

    r = await api.put(f"/voice/training/takes/{line}", json={"asset_id": theirs}, headers=me)

    assert r.status_code == 404, r.text
    assert not (await api.get("/voice/training", headers=me)).json().get("takes")
