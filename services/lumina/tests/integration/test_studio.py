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
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.execution import reading, speak
from lumina.state import owners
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


async def _first_voice(api, user_id, language="en") -> str:
    r = await api.get("/projects/voices", params={"language": language}, headers=auth(user_id))
    return next(v["id"] for v in r.json() if v["per_minute"] and not v.get("unavailable"))


async def _run_reading(maker) -> None:
    """The queued reading run as the light worker runs it."""
    from lumina.workers import light

    async with maker() as s:
        job = await s.scalar(select(Job).where(Job.stage == "read", Job.status == "queued"))
        assert job is not None
        job.status = "running"
        await s.commit()
        payload = {**job.payload, "job_id": str(job.id)}
    await light.handlers()[Stage.READ](payload)


async def test_a_script_is_held_then_read_sentence_by_sentence_and_charged_on_its_length(
    api, maker, user_id, said
):
    voice = await _first_voice(api, user_id)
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

    assert r.status_code == 202, r.text
    started = r.json()
    assert started["status"] == "reading" and started["done"] == 0
    assert [x["text"] for x in started["lines"]] == [
        "Light is fast.",
        "Sound is not!",
        "Wait for it.",
    ]
    assert before - await _available(maker, user_id) == started["held"] > 0
    assert not said, "nothing is spoken in the request"

    await _run_reading(maker)

    assert said == [["Light is fast."], ["Sound is not!"], ["Wait for it."]]
    made = (await api.get("/studio/speech", headers=auth(user_id))).json()[0]
    assert made["id"] == started["id"] and made["status"] == "ready" and made["done"] == 3
    #: Three seconds said, with the normal pause between each.
    assert made["duration_ms"] == 3000 + 2 * reading.PAUSE_MS["normal"]
    assert all(len(line["takes"]) == 1 for line in made["lines"])
    #: The hold is let go and the real length booked.
    assert before - await _available(maker, user_id) == made["credits"] > 0
    audio = await api.get(f"/assets/{made['asset_id']}", headers=auth(user_id))
    assert audio.status_code == 200 and audio.content.startswith(b"RIFF")


async def test_a_reading_stopped_is_gone_and_charges_nothing(api, maker, user_id, said):
    voice = await _first_voice(api, user_id)
    before = await _available(maker, user_id)
    started = (
        await api.post(
            "/studio/speech",
            json={"text": "One. Two.", "language": "en", "voice": voice},
            headers=auth(user_id),
        )
    ).json()

    r = await api.delete(f"/studio/speech/{started['id']}", headers=auth(user_id))
    assert r.status_code == 204
    await _run_reading(maker)

    assert (await api.get("/studio/speech", headers=auth(user_id))).json() == []
    assert await _available(maker, user_id) == before
    assert not said


async def test_one_sentence_read_again_is_charged_for_that_sentence_only(api, maker, user_id, said):
    voice = await _first_voice(api, user_id)
    started = (
        await api.post(
            "/studio/speech",
            json={"text": "Light is fast. Sound is not!", "language": "en", "voice": voice},
            headers=auth(user_id),
        )
    ).json()
    await _run_reading(maker)
    before = await _available(maker, user_id)
    was = (await api.get("/studio/speech", headers=auth(user_id))).json()[0]

    r = await api.post(
        f"/studio/speech/{started['id']}/lines/1",
        json={"text": "Sound is slow!"},
        headers=auth(user_id),
    )

    assert r.status_code == 200, r.text
    again = r.json()
    assert said[-1] == ["Sound is slow!"]
    line = again["lines"][1]
    assert line["text"] == "Sound is slow!" and len(line["takes"]) == 2 and line["take"] == 1
    assert again["text"] == "Light is fast. Sound is slow!"
    spent = before - await _available(maker, user_id)
    assert spent == int(reading.line_price(1000, voice)) == again["credits"] - was["credits"]
    assert spent < was["credits"] or was["credits"] <= 1

    #: The first take back: nothing is spoken and nothing is charged.
    r = await api.put(
        f"/studio/speech/{started['id']}/lines/1/take", json={"take": 0}, headers=auth(user_id)
    )
    assert r.status_code == 200 and r.json()["lines"][1]["take"] == 0
    assert before - await _available(maker, user_id) == spent
    assert len(said) == 3


async def test_the_voice_says_a_word_as_told_and_the_script_keeps_its_spelling(
    api, maker, user_id, said
):
    r = await api.put(
        "/studio/words",
        json=[
            {"written": "Kichi", "say": "Kee-chee", "language": "en"},
            {"written": "kichi", "say": "twice", "language": "en"},
            {"written": "Kichi", "say": "ကေချီ", "language": "my"},
        ],
        headers=auth(user_id),
    )
    assert r.status_code == 200, r.text
    words = r.json()
    assert [w["say"] for w in words["mine"]] == ["Kee-chee", "ကေချီ"]
    assert words["lumina"]["my"] == [{"written": "နာရီ", "say": "နာယီ", "language": "my"}]

    voice = await _first_voice(api, user_id)
    await api.post(
        "/studio/speech",
        json={"text": "Meet kichi today.", "language": "en", "voice": voice},
        headers=auth(user_id),
    )
    await _run_reading(maker)

    assert said == [["Meet Kee-chee today."]]
    made = (await api.get("/studio/speech", headers=auth(user_id))).json()[0]
    assert made["text"] == "Meet kichi today."


async def test_speech_kept_before_readings_still_lists(maker, api, user_id):
    from lumina.state.channels import keep_studio_made

    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        assert channel is not None
        await keep_studio_made(
            s,
            channel,
            "speech",
            {
                "asset_id": "a1",
                "text": "Old.",
                "voice": "v",
                "language": "en",
                "duration_ms": 900,
                "credits": 1,
                "created_at": "2026-11-01T00:00:00+00:00",
            },
        )
        await s.commit()
    listed = (await api.get("/studio/speech", headers=auth(user_id))).json()
    assert listed[0]["id"] == "a1" and listed[0]["status"] == "ready"


async def test_a_voice_that_is_not_theirs_is_refused_before_anything_is_said(
    api, user_id, said, monkeypatch
):
    monkeypatch.setattr(get_settings(), "house_voices_for", "")
    r = await api.post(
        "/studio/speech",
        json={"text": "Hello.", "language": "my", "voice": "house:m1"},
        headers=auth(user_id),
    )
    assert r.status_code == 400
    assert not said


async def test_a_recording_is_said_again_in_a_lumina_voice_where_it_was_said(
    api, maker, user_id, said, monkeypatch
):
    from lumina.db.models import Asset
    from lumina.domain.assets import AssetKind
    from lumina.execution import transcribe
    from lumina.state.assets import AssetStore

    monkeypatch.setattr(transcribe, "can_hear", lambda language: True)

    async def heard(assets, asset_id, language):
        return [
            {"text": "One.", "start_ms": 0, "end_ms": 900, "takes": [], "take": 0},
            {"text": "Two.", "start_ms": 2000, "end_ms": 2800, "takes": [], "take": 0},
        ]

    monkeypatch.setattr(reading, "heard_lines", heard)
    async with maker() as s:
        rec = await AssetStore(s).put_bytes(
            speak.wav(b"\0\0" * speak.RATE * 4), kind=AssetKind.AUDIO, mime="audio/wav"
        )
        rec.duration_ms = 4000
        #: Theirs, as the upload route records it (#27).
        await owners.claim(s, user_id, [rec.id])
        await s.commit()
        rec_id = str(rec.id)
    before = await _available(maker, user_id)

    r = await api.post(
        "/studio/change",
        json={"asset_id": rec_id, "language": "my", "voice": "house:m1", "name": "take.m4a"},
        headers=auth(user_id),
    )

    assert r.status_code == 202, r.text
    started = r.json()
    assert started["kind"] == "change" and started["status"] == "reading"
    assert before - await _available(maker, user_id) == started["held"] > 0
    await _run_reading(maker)

    assert said == [["One."], ["Two."]]
    made = (await api.get("/studio/changed", headers=auth(user_id))).json()[0]
    assert made["status"] == "ready" and made["source_name"] == "take.m4a"
    #: As long as the recording: each part put back where it was said.
    assert made["duration_ms"] == 4000
    assert [(x["start_ms"], x["text"]) for x in made["lines"]] == [(0, "One."), (2000, "Two.")]
    assert before - await _available(maker, user_id) == made["credits"]

    r = await api.post(
        f"/studio/changed/{made['id']}/lines/1", json={"text": "Three."}, headers=auth(user_id)
    )
    assert r.status_code == 200, r.text
    assert r.json()["lines"][1]["start_ms"] == 2000 and r.json()["lines"][1]["text"] == "Three."
    async with maker() as s:
        assert await s.get(Asset, uuid.UUID(r.json()["asset_id"])) is not None


async def test_only_lumina_and_own_voices_change_a_recording(
    api, maker, user_id, said, monkeypatch
):
    from lumina.domain.assets import AssetKind
    from lumina.execution import transcribe
    from lumina.state.assets import AssetStore

    monkeypatch.setattr(transcribe, "can_hear", lambda language: True)
    async with maker() as s:
        rec = await AssetStore(s).put_bytes(
            speak.wav(b"\0\1" * speak.RATE), kind=AssetKind.AUDIO, mime="audio/wav"
        )
        rec.duration_ms = 1000
        await s.commit()
    voice = await _first_voice(api, user_id)
    r = await api.post(
        "/studio/change",
        json={"asset_id": str(rec.id), "language": "en", "voice": voice},
        headers=auth(user_id),
    )
    assert r.status_code == 400


async def test_someone_elses_recording_cannot_be_changed(api, maker, user_id, said, monkeypatch):
    """#27: the recording must be the caller's own. Another's id is "no such recording", as one
    that does not exist, and nothing is held or queued."""
    from lumina.domain.assets import AssetKind
    from lumina.execution import transcribe
    from lumina.state.assets import AssetStore

    monkeypatch.setattr(transcribe, "can_hear", lambda language: True)
    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Other", language="my", identity={}))
        rec = await AssetStore(s).put_bytes(
            speak.wav(b"\0\2" * speak.RATE), kind=AssetKind.AUDIO, mime="audio/wav"
        )
        rec.duration_ms = 1000
        await owners.claim(s, other.id, [rec.id])
        await s.commit()
    before = await _available(maker, user_id)

    r = await api.post(
        "/studio/change",
        json={"asset_id": str(rec.id), "language": "my", "voice": "house:m1"},
        headers=auth(user_id),
    )

    assert r.status_code == 404, r.text
    assert await _available(maker, user_id) == before
    assert (await api.get("/studio/changed", headers=auth(user_id))).json() == []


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
