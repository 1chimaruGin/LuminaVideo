"""Sign in with Telegram: the browser asks, the bot asks in Telegram, Yes signs the browser in.

Telegram is stood in for; the routes, the codes and secrets, the row locks, the new account and
its joined identity are the real code path."""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import Channel, OAuthIdentity, User
from lumina.domain.money import Cents
from lumina.platform import auth, bot
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

SECRET = "from-telegram"
HOOK = {"X-Telegram-Bot-Api-Secret-Token": SECRET}


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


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
def chat(monkeypatch) -> dict[str, list]:
    """The bot stood in for: what it sent, edited and answered."""
    seen: dict[str, list] = {"sent": [], "edited": [], "answered": []}
    s = get_settings()
    monkeypatch.setattr(s, "telegram_login_bot_token", "token")
    monkeypatch.setattr(s, "telegram_login_bot_name", "LuminaTestBot")
    monkeypatch.setattr(s, "telegram_login_webhook_secret", SECRET)

    async def send(chat, text, buttons=None):
        seen["sent"].append((chat, text, buttons))
        return 900 + len(seen["sent"])

    async def edit(chat, message_id, text):
        seen["edited"].append((chat, message_id, text))

    async def answer(callback_id, text=""):
        seen["answered"].append(text)

    monkeypatch.setattr(bot, "send", send)
    monkeypatch.setattr(bot, "edit", edit)
    monkeypatch.setattr(bot, "answer", answer)
    return seen


def _person(tid: int, first: str = "Kyi") -> dict[str, Any]:
    return {"id": tid, "first_name": first, "is_bot": False}


async def _open(api, code: str, tid: int, first: str = "Kyi"):
    """The person opened the t.me link, so Telegram sent the bot `/start <code>`."""
    return await api.post(
        "/auth/telegram/updates",
        headers=HOOK,
        json={
            "update_id": 1,
            "message": {
                "message_id": 1,
                "from": _person(tid, first),
                "chat": {"id": tid, "type": "private"},
                "text": f"/start {code}",
            },
        },
    )


async def _press(api, code: str, tid: int, choice: str = "ok"):
    return await api.post(
        "/auth/telegram/updates",
        headers=HOOK,
        json={
            "update_id": 2,
            "callback_query": {
                "id": "cb1",
                "from": _person(tid),
                "data": f"{choice}:{code}",
                "message": {"message_id": 901, "chat": {"id": tid, "type": "private"}},
            },
        },
    )


async def _check(api, started: dict[str, Any]):
    return await api.post(
        "/auth/telegram/check", json={"code": started["code"], "secret": started["secret"]}
    )


def _tid() -> int:
    return int(uuid.uuid4().int % 10**9) + 10**9


async def test_signing_in_makes_an_account_and_comes_back_to_it(api, maker, chat) -> None:
    providers = (await api.get("/auth/providers")).json()
    assert {"id": "telegram", "name": "Telegram", "enabled": True} in providers

    started = (await api.post("/auth/telegram/start")).json()
    assert started["url"] == f"https://t.me/LuminaTestBot?start={started['code']}"
    assert started["qr"].startswith("data:image/svg+xml")
    assert (await _check(api, started)).json()["state"] == "waiting"

    tid = _tid()
    assert (await _open(api, started["code"], tid, "Su Su")).status_code == 200
    to, question, buttons = chat["sent"][-1]
    assert to == tid and "Sign in to Lumina Video?" in question
    assert [b["callback_data"] for b in buttons[0]] == [
        f"ok:{started['code']}",
        f"no:{started['code']}",
    ]
    assert (await _check(api, started)).json()["state"] == "asked"

    await _press(api, started["code"], tid)
    assert "signed in" in chat["edited"][-1][2]
    done = (await _check(api, started)).json()
    assert done["state"] == "done"
    assert done["session"]["email"] is None
    assert done["session"]["display_name"] == "Su Su"
    assert done["session"]["credits"] == 500
    #: Collected once.
    assert (await _check(api, started)).json()["state"] == "expired"

    # The same Telegram again: the same account, no second welcome.
    again = (await api.post("/auth/telegram/start")).json()
    await _open(api, again["code"], tid)
    await _press(api, again["code"], tid)
    back = (await _check(api, again)).json()
    assert back["session"]["user_id"] == done["session"]["user_id"]
    assert back["session"]["credits"] == 500


async def test_only_the_person_asked_can_say_yes(api, chat) -> None:
    started = (await api.post("/auth/telegram/start")).json()
    tid = _tid()
    await _open(api, started["code"], tid)
    #: Someone else pressing a forwarded question changes nothing.
    await _press(api, started["code"], tid + 1)
    assert chat["answered"][-1] == "This sign-in has expired."
    assert (await _check(api, started)).json()["state"] == "asked"
    #: A second opening of the same link does not re-ask (or move the question to them).
    await _open(api, started["code"], tid + 1)
    assert "expired" in chat["sent"][-1][1]

    await _press(api, started["code"], tid, "no")
    assert (await _check(api, started)).json()["state"] == "denied"
    assert "Nobody was signed in" in chat["edited"][-1][2]


async def test_the_secret_and_the_webhook_are_checked(api, chat) -> None:
    started = (await api.post("/auth/telegram/start")).json()
    wrong = await api.post(
        "/auth/telegram/check", json={"code": started["code"], "secret": "x" * 40}
    )
    assert wrong.status_code == 404
    forged = await api.post(
        "/auth/telegram/updates",
        headers={"X-Telegram-Bot-Api-Secret-Token": "guess"},
        json={"update_id": 1},
    )
    assert forged.status_code == 403
    # /start with no code, or anything else said to the bot: the welcome.
    tid = _tid()
    await api.post(
        "/auth/telegram/updates",
        headers=HOOK,
        json={
            "update_id": 3,
            "message": {
                "message_id": 3,
                "from": _person(tid),
                "chat": {"id": tid, "type": "private"},
                "text": "/start",
            },
        },
    )
    assert "This is Lumina Video" in chat["sent"][-1][1]


async def _user(maker) -> User:
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com", password_hash=None, display_name="Ko Ko")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Ko Ko", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(500), reason="welcome")
        s.add(OAuthIdentity(user_id=u.id, provider="google", subject=str(uuid.uuid4())))
        await s.commit()
        return u


async def test_profile_joins_telegram_to_the_account(api, maker, chat) -> None:
    user = await _user(maker)
    headers = {"Authorization": f"Bearer {auth.issue(user.id)}"}
    account = (await api.get("/account", headers=headers)).json()
    assert "telegram" in [p["id"] for p in account["linkable"]]

    started = (await api.post("/auth/telegram/link", headers=headers)).json()
    tid = _tid()
    await _open(api, started["code"], tid)
    assert "Connect this Telegram to your Lumina account (Ko Ko)?" in chat["sent"][-1][1]
    await _press(api, started["code"], tid)
    assert (await _check(api, started)).json() == {"state": "done", "session": None}

    account = (await api.get("/account", headers=headers)).json()
    assert {"provider": "telegram", "email": None} in account["linked"]
    assert "telegram" not in [p["id"] for p in account["linkable"]]

    # That Telegram cannot then be joined to someone else.
    other = await _user(maker)
    started = (
        await api.post(
            "/auth/telegram/link", headers={"Authorization": f"Bearer {auth.issue(other.id)}"}
        )
    ).json()
    await _open(api, started["code"], tid)
    await _press(api, started["code"], tid)
    assert (await _check(api, started)).json()["state"] == "elsewhere"

    # Signing in with it opens the account it was joined to.
    signin = (await api.post("/auth/telegram/start")).json()
    await _open(api, signin["code"], tid)
    await _press(api, signin["code"], tid)
    assert (await _check(api, signin)).json()["session"]["user_id"] == str(user.id)


async def test_an_account_without_an_email(api, maker, chat) -> None:
    started = (await api.post("/auth/telegram/start")).json()
    tid = _tid()
    await _open(api, started["code"], tid)
    await _press(api, started["code"], tid)
    session = (await _check(api, started)).json()["session"]
    headers = {"Authorization": f"Bearer {session['token']}"}

    account = (await api.get("/account", headers=headers)).json()
    assert account["email"] is None and account["is_admin"] is False
    #: A password signs in with an email, which this account does not have yet.
    pw = await api.post("/account/password", headers=headers, json={"new": "long enough pw"})
    assert pw.status_code == 409
    #: Deleting it asks for the word instead of an address.
    wrong = await api.request("DELETE", "/account", headers=headers, json={"email": "nope"})
    assert wrong.status_code == 422 and "Type delete" in wrong.text
    gone = await api.request("DELETE", "/account", headers=headers, json={"email": "Delete"})
    assert gone.status_code == 204
    async with maker() as s:
        assert await s.scalar(select(User).where(User.id == uuid.UUID(session["user_id"]))) is None
