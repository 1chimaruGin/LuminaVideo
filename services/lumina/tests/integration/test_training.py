"""Training a creator's own voice, end to end without the GPU: agreed, minutes of them brought
and each checked as it comes in, sent, taken by the training machine with its key, handed back
a version at a time, chosen — and then theirs in every task — and deleted."""

from __future__ import annotations

import os
import uuid

import numpy as np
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
    #: A minute is enough here: the recordings below are half a minute each.
    monkeypatch.setattr(training, "NEED_MS", 60_000)
    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


TRAINER = {"Authorization": f"Bearer {KEY}"}


def _speech(seconds: float, noise: float = 0.0, salt: int = 0) -> bytes:
    """Syllables — a tone that comes and goes — as a WAV, with a little noise when asked."""
    rate = speak.RATE
    t = np.arange(int(seconds * rate)) / rate
    x = 0.3 * np.sin(2 * np.pi * (170 + salt) * t) * (np.sin(2 * np.pi * 3 * t) > 0)
    x = x + noise * np.random.default_rng(salt).standard_normal(len(x))
    return speak.wav((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


async def _upload(maker, owner: uuid.UUID, seconds: float = 30, **kw) -> str:
    """A recording uploaded by `owner`, as the upload route records it."""
    async with maker() as s:
        a = await AssetStore(s).put_bytes(
            _speech(seconds, **kw), kind=AssetKind.AUDIO, mime="audio/wav"
        )
        await owners.claim(s, owner, [a.id])
        await s.commit()
        return str(a.id)


async def test_a_creators_own_voice_from_agreement_to_their_voice(api, maker, user_id):
    me = auth(user_id)
    page = training.scripts()[0]
    read = {
        "asset_id": await _upload(maker, user_id, salt=1),
        "how": "recorded",
        "script": page["key"],
        "marks": [
            {"at_ms": 0, "text": page["paragraphs"][0]},
            {"at_ms": 14_000, "text": page["paragraphs"][1]},
        ],
    }

    r = await api.post("/voice/training/recordings", json=read, headers=me)
    assert r.status_code == 409, "nothing is kept before the agreement"
    r = await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    assert r.status_code == 200 and r.json()["status"] == "recording"
    assert [x["key"] for x in r.json()["scripts"]] == ["story", "explain", "talk", "viewers"]

    r = await api.post("/voice/training/recordings", json=read, headers=me)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["check"] == "clean" and 29_900 <= first["ms"] <= 30_000
    assert first["how"] == "recorded" and not first["denoise"] and "marks" not in first

    noisy = {"asset_id": await _upload(maker, user_id, salt=2, noise=0.05), "how": "uploaded",
             "name": "podcast_ep3.m4a", "text": "ဒီနေ့ ပင်လယ်အကြောင်း ပြောမယ်။"}  # fmt: skip
    r = await api.post("/voice/training/recordings", json=noisy, headers=me)
    second = r.json()
    assert second["check"] == "noise" and second["denoise"], "noise is taken out unless kept"
    r = await api.patch(
        f"/voice/training/recordings/{second['id']}", json={"denoise": False}, headers=me
    )
    assert r.status_code == 200 and not r.json()["denoise"]

    short = {"asset_id": await _upload(maker, user_id, seconds=5, salt=3), "how": "uploaded"}
    r = await api.post("/voice/training/recordings", json=short, headers=me)
    assert r.json()["check"] == "short"
    seen = (await api.get("/voice/training", headers=me)).json()
    assert len(seen["recordings"]) == 3 and seen["recordings"][0]["check"] == "short"
    assert seen["ms"] == first["ms"] + second["ms"], "a recording too short to use is not counted"

    assert (await api.get("/trainer/queue")).status_code == 401, "only with the key"
    r = await api.post("/voice/training/send", headers=me)
    assert r.status_code == 200 and r.json()["status"] == "queued"
    r = await api.post("/voice/training/recordings", json=noisy, headers=me)
    assert r.status_code == 409, "nothing added while it waits or trains"

    waiting = (await api.get("/trainer/queue", headers=TRAINER)).json()
    mine = next(q for q in waiting if any(x["id"] == first["id"] for x in q["recordings"]))
    channel_id = mine["channel_id"]
    assert [x["id"] for x in mine["recordings"]] == [second["id"], first["id"]]
    told = next(x for x in mine["recordings"] if x["id"] == first["id"])
    assert told["marks"] == read["marks"] and told["script"] == page["key"]
    got = await api.get(f"/trainer/{channel_id}/recordings/{first['id']}", headers=TRAINER)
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
    assert seen["status"] == "training" and seen["progress"] == 0.3 and seen["made"] == 1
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

    #: More of them, and trained again: the voice they chose stays theirs meanwhile.
    await api.delete(f"/voice/training/recordings/{seen['recordings'][0]['id']}", headers=me)
    r = await api.post("/voice/training/send", headers=me)
    again = r.json()
    assert again["status"] == "queued" and again["made"] == 0 and again["chosen"] == voice
    assert len(again["recordings"]) == 2
    queued = (await api.get("/trainer/queue", headers=TRAINER)).json()
    assert next(q for q in queued if q["channel_id"] == channel_id)["versions"] == 0
    listed = (await api.get("/projects/voices", params={"language": "my"}, headers=me)).json()
    assert listed[0]["id"] == voice

    r = await api.delete("/voice/training", headers=me)
    assert r.status_code == 204
    assert (await api.get("/voice/training", headers=me)).json()["status"] == "new"
    gone = (await api.get("/trainer/forgotten", headers=TRAINER)).json()
    assert voice in gone
    for k in range(1, training.VERSIONS + 1):
        await api.delete(f"/trainer/forgotten/{training.voice_id(channel_id, k)}", headers=TRAINER)


async def test_too_few_minutes_are_not_sent(api, maker, user_id):
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    await api.post(
        "/voice/training/recordings",
        json={"asset_id": await _upload(maker, user_id, salt=4), "how": "uploaded"},
        headers=me,
    )
    r = await api.post("/voice/training/send", headers=me)
    assert r.status_code == 422


async def test_a_script_page_must_be_one_of_ours(api, maker, user_id):
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    r = await api.post(
        "/voice/training/recordings",
        json={
            "asset_id": await _upload(maker, user_id, salt=5),
            "how": "recorded",
            "script": "nope",
        },
        headers=me,
    )
    assert r.status_code == 422


async def test_someone_elses_recording_is_not_brought(api, maker, user_id):
    """#27: a recording must be the caller's own upload. Another's id is "no such recording", as
    one that does not exist, so ids cannot be tried for whose voice they hold."""
    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Other", language="my", identity={}))
        await s.commit()
    theirs = await _upload(maker, other.id, salt=9)
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)

    r = await api.post(
        "/voice/training/recordings", json={"asset_id": theirs, "how": "uploaded"}, headers=me
    )

    assert r.status_code == 404, r.text
    assert (await api.get("/voice/training", headers=me)).json()["recordings"] == []


async def test_an_upload_counts_once_its_script_is_given(api, maker, user_id):
    """No engine we run hears Burmese well enough to train on: an upload is trained on only with
    what was said in it, given with it or later."""
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    r = await api.post(
        "/voice/training/recordings",
        json={"asset_id": await _upload(maker, user_id, salt=6), "how": "uploaded"},
        headers=me,
    )
    rec = r.json()
    assert rec["check"] == "clean" and not rec["counts"] and rec["script_chars"] == 0
    assert (await api.get("/voice/training", headers=me)).json()["ms"] == 0

    said = "ဒီနေ့ ကျွန်တော်တို့ ပင်လယ်အကြောင်း ပြောမယ်။"
    r = await api.patch(f"/voice/training/recordings/{rec['id']}", json={"text": said}, headers=me)
    assert r.status_code == 200 and r.json()["counts"] and r.json()["script_chars"] == len(said)
    assert (await api.get("/voice/training", headers=me)).json()["ms"] == rec["ms"]

    page = training.scripts()[0]["paragraphs"][0]
    read = {"asset_id": await _upload(maker, user_id, salt=7), "how": "recorded",
            "script": "story", "marks": [{"at_ms": 0, "text": page}]}  # fmt: skip
    r = await api.post("/voice/training/recordings", json=read, headers=me)
    r = await api.patch(
        f"/voice/training/recordings/{r.json()['id']}", json={"text": said}, headers=me
    )
    assert r.status_code == 422, "a page read here has its words already"
    assert (await api.post("/voice/training/send", headers=me)).status_code == 200
    queued = (await api.get("/trainer/queue", headers=TRAINER)).json()
    told = next(x for q in queued for x in q["recordings"] if x["id"] == rec["id"])
    assert told["text"] == said


async def test_the_team_is_told_and_the_creator_hears_back(api, maker, user_id, monkeypatch):
    """Training is not instant here: the team is told a voice waits for our machine, and told
    again when it is done or stops; the creator finds the news in the app, once."""
    from lumina.platform import team

    told: list[str] = []

    async def tell(text: str) -> bool:
        told.append(text)
        return True

    monkeypatch.setattr(team, "tell", tell)
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    for salt in (11, 12):
        await api.post(
            "/voice/training/recordings",
            json={
                "asset_id": await _upload(maker, user_id, salt=salt),
                "how": "recorded",
                "script": "story",
                "marks": [],
            },
            headers=me,
        )
    r = await api.post("/voice/training/send", headers=me)
    assert r.json()["news"] == ""
    assert len(told) == 1 and "Mine" in told[0] and "1 min in 2 recordings" in told[0]
    assert "@" not in told[0], "no email address leaves for Telegram"

    async with maker() as s:
        from sqlalchemy import select

        channel_id = str(await s.scalar(select(Channel.id).where(Channel.user_id == user_id)))
    for k in range(1, training.VERSIONS + 1):
        await api.post(
            f"/trainer/{channel_id}/versions", json={"version": k, "hours": k}, headers=TRAINER
        )
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["status"] == "ready" and seen["news"] == "ready"
    assert len(told) == 2 and "ready" in told[1]
    r = await api.post("/voice/training/seen", headers=me)
    assert r.json()["news"] == ""
    assert (await api.get("/voice/training", headers=me)).json()["news"] == ""

    await api.post("/voice/training/send", headers=me)
    await api.post(f"/trainer/{channel_id}/failed", json={"why": "GPU ran out"}, headers=TRAINER)
    gone = (await api.get("/voice/training", headers=me)).json()
    assert gone["news"] == "failed" and "GPU ran out" in told[-1]
    for k in range(1, training.VERSIONS + 1):
        await api.delete(f"/trainer/forgotten/{training.voice_id(channel_id, k)}", headers=TRAINER)
    await api.delete("/voice/training", headers=me)
