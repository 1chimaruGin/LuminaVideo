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
    #: And the sentences: the pages below are read with few marks. Their own test sets it.
    monkeypatch.setattr(training, "LEAST_SENTENCES", 0)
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


TEAM = "-6000"
SECRET = "s3cret-from-telegram"


@pytest.fixture
def team_chat(monkeypatch) -> dict[str, list]:
    """The team's Telegram chat stood in for: what was asked, edited, answered and told."""
    from lumina.platform import team

    seen: dict[str, list] = {"asked": [], "edited": [], "answered": [], "told": []}
    s = get_settings()
    monkeypatch.setattr(s, "telegram_bot_token", "token")
    monkeypatch.setattr(s, "telegram_chat_id", TEAM)
    monkeypatch.setattr(s, "telegram_webhook_secret", SECRET)

    async def ask(chat, text, buttons):
        seen["asked"].append((chat, text, buttons))
        return 88

    async def edit(chat, message_id, text, buttons):
        seen["edited"].append((text, buttons))

    async def answer(callback_id, text=""):
        seen["answered"].append(text)

    async def tell(text: str) -> bool:
        seen["told"].append(text)
        return True

    monkeypatch.setattr(team, "ask", ask)
    monkeypatch.setattr(team, "edit", edit)
    monkeypatch.setattr(team, "answer", answer)
    monkeypatch.setattr(team, "tell", tell)
    return seen


async def _press(api, data: str, *, chat: str = TEAM, message_id: int = 88):
    update = {
        "callback_query": {
            "id": "cb1",
            "data": data,
            "from": {"first_name": "Ko Ko", "username": "koko"},
            "message": {"message_id": message_id, "chat": {"id": int(chat)}},
        }
    }
    return await api.post(
        "/payments/telegram", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": SECRET}
    )


async def _sent(api, maker, user_id) -> str:
    """Two recordings brought and sent: the channel's id."""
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
    assert r.status_code == 200, r.text
    async with maker() as s:
        from sqlalchemy import select

        return str(await s.scalar(select(Channel.id).where(Channel.user_id == user_id)))


async def _queued(api, channel_id: str) -> bool:
    waiting = (await api.get("/trainer/queue", headers=TRAINER)).json()
    return any(q["channel_id"] == channel_id for q in waiting)


async def test_a_voice_waits_for_the_team_to_approve_it(api, maker, user_id, team_chat):
    """Sent, it is asked about in the team's chat and nothing trains it; approved there, it
    waits for our training machine, and the message says who approved it."""
    me = auth(user_id)
    channel_id = await _sent(api, maker, user_id)
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["status"] == "review" and seen["news"] == ""
    [(chat, text, buttons)] = team_chat["asked"]
    assert chat == TEAM and "Mine" in text and "1 min in 2 recordings" in text
    assert "@" not in text, "no email address leaves for Telegram"
    assert [b["text"] for b in buttons[0]] == ["Approve", "Reject"]
    assert not await _queued(api, channel_id), "nothing trains it before it is approved"
    r = await api.post(
        "/voice/training/recordings",
        json={"asset_id": await _upload(maker, user_id, salt=13), "how": "recorded",
              "script": "story", "marks": []},
        headers=me,
    )  # fmt: skip
    assert r.status_code == 409, "nothing added while the team checks it"

    r = await _press(api, f"tok:{channel_id}", chat="-1")
    assert r.status_code == 200 and team_chat["answered"][-1] == "Not here."
    assert not await _queued(api, channel_id), "a press in another chat decides nothing"

    await _press(api, f"tok:{channel_id}")
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["status"] == "queued" and "waiting for our training machine" in seen["note"]
    assert await _queued(api, channel_id)
    text, buttons = team_chat["edited"][-1]
    assert "Approved by Ko Ko (@koko)" in text and buttons == []

    await _press(api, f"twhy:noise:{channel_id}")
    assert team_chat["answered"][-1].startswith("Already decided")
    assert (await api.get("/voice/training", headers=me)).json()["status"] == "queued"


async def test_a_rejected_voice_says_why_and_can_be_sent_again(api, maker, user_id, team_chat):
    me = auth(user_id)
    channel_id = await _sent(api, maker, user_id)
    await _press(api, f"tno:{channel_id}")
    _, buttons = team_chat["edited"][-1]
    labels = [row[0]["text"] for row in buttons]
    assert labels == ["Too noisy", "Not their own voice", "Scripts don't match", "Other", "Back"]
    await _press(api, f"tback:{channel_id}")
    assert [b["text"] for b in team_chat["edited"][-1][1][0]] == ["Approve", "Reject"]

    await _press(api, f"twhy:noise:{channel_id}")
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["status"] == "recording" and seen["news"] == "failed"
    assert "quiet room" in seen["rejected"]
    assert not await _queued(api, channel_id)
    assert "Rejected by Ko Ko (@koko): Too noisy." in team_chat["edited"][-1][0]

    r = await api.post("/voice/training/send", headers=me)
    assert r.json()["status"] == "review" and r.json()["rejected"] == ""
    assert len(team_chat["asked"]) == 2
    r = await _press(api, f"tok:{channel_id}", message_id=88)
    assert (await api.get("/voice/training", headers=me)).json()["status"] == "queued"


async def test_nothing_is_sent_when_the_team_cannot_be_asked(api, maker, user_id, team_chat,
                                                              monkeypatch):  # fmt: skip
    from lumina.platform import team

    async def down(chat, text, buttons):
        raise team.TeamError("The team cannot be reached from this server.")

    monkeypatch.setattr(team, "ask", down)
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    await api.post(
        "/voice/training/recordings",
        json={"asset_id": await _upload(maker, user_id, seconds=65, salt=14),
              "how": "recorded", "script": "story", "marks": []},
        headers=me,
    )  # fmt: skip
    r = await api.post("/voice/training/send", headers=me)
    assert r.status_code == 503
    assert (await api.get("/voice/training", headers=me)).json()["status"] == "recording"


async def test_the_team_is_told_and_the_creator_hears_back(api, maker, user_id, team_chat):
    """Training is not instant here: the team approves it, is told when it is done or stops;
    the creator finds the news in the app, once."""
    me = auth(user_id)
    channel_id = await _sent(api, maker, user_id)
    await _press(api, f"tok:{channel_id}")
    told = team_chat["told"]
    r = await api.get("/voice/training", headers=me)
    assert r.json()["news"] == ""

    for k in range(1, training.VERSIONS + 1):
        await api.post(
            f"/trainer/{channel_id}/versions", json={"version": k, "hours": k}, headers=TRAINER
        )
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["status"] == "ready" and seen["news"] == "ready"
    assert len(told) == 1 and "ready" in told[0]
    r = await api.post("/voice/training/seen", headers=me)
    assert r.json()["news"] == ""
    assert (await api.get("/voice/training", headers=me)).json()["news"] == ""

    await api.post("/voice/training/send", headers=me)
    await _press(api, f"tok:{channel_id}")
    await api.post(f"/trainer/{channel_id}/failed", json={"why": "GPU ran out"}, headers=TRAINER)
    gone = (await api.get("/voice/training", headers=me)).json()
    assert gone["news"] == "failed" and "GPU ran out" in told[-1]
    for k in range(1, training.VERSIONS + 1):
        await api.delete(f"/trainer/forgotten/{training.voice_id(channel_id, k)}", headers=TRAINER)
    await api.delete("/voice/training", headers=me)


async def test_too_few_sentences_are_not_sent_and_each_recording_shows_its_own(
    api, maker, user_id, monkeypatch
):
    """The training machine needs clear sentences, not only minutes: checked before sending, so
    a voice is not approved and then stopped for too few."""
    monkeypatch.setattr(training, "LEAST_SENTENCES", 10)
    me = auth(user_id)
    await api.post("/voice/training/consent", json={"agree": True}, headers=me)
    script = " ".join(f"ဒါ စာကြောင်း {k} ပါ။" for k in range(8))
    r = await api.post(
        "/voice/training/recordings",
        json={"asset_id": await _upload(maker, user_id, seconds=70, salt=21),
              "how": "uploaded", "name": "talk.wav", "text": script},
        headers=me,
    )  # fmt: skip
    assert r.json()["sentences"] == 6, "three in four of its eight sentences"
    seen = (await api.get("/voice/training", headers=me)).json()
    assert seen["sentences"] == 6 and seen["need_sentences"] == 10
    r = await api.post("/voice/training/send", headers=me)
    assert r.status_code == 422 and "About 6 clear sentences" in r.json()["detail"]

    more = " ".join(f"နောက်ထပ် စာကြောင်း {k} ပါ။" for k in range(8))
    await api.post(
        "/voice/training/recordings",
        json={"asset_id": await _upload(maker, user_id, seconds=30, salt=22),
              "how": "uploaded", "name": "more.wav", "text": more},
        headers=me,
    )  # fmt: skip
    assert (await api.get("/voice/training", headers=me)).json()["sentences"] == 12
    assert (await api.post("/voice/training/send", headers=me)).status_code == 200


def test_a_sentence_estimate_is_what_the_recording_can_hold():
    marks = [{"at_ms": 0, "text": "တစ်။ နှစ်။"}, {"at_ms": 9_000, "text": "သုံး။ လေး။"}]
    page = {"how": "recorded", "check": "clean", "ms": 60_000, "marks": marks}
    assert training.sentences(page) == 3
    long_script = {"how": "uploaded", "check": "clean", "ms": 10_000, "text": "စာ။ " * 40}
    assert training.sentences(long_script) == 5, "a 10 s recording holds five clips at most"
    assert training.sentences({**long_script, "text": ""}) == 0, "no script, no sentences"
