"""KBZPay payments (#35): a receipt sent to the team's Telegram group, decided by its buttons.

Telegram is stood in for; the routes, the row lock, the ledger grant and what each leaves on the
payment are the real code path."""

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
from lumina.db.models import Channel, LedgerEntry, Payment, User
from lumina.domain.assets import AssetKind
from lumina.platform import team
from lumina.state import owners
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

GROUP = "-5000"
SECRET = "s3cret-from-telegram"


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
def told(monkeypatch) -> dict[str, list]:
    """Telegram stood in for: what was sent, edited and answered."""
    seen: dict[str, list] = {"sent": [], "edited": [], "answered": []}
    s = get_settings()
    monkeypatch.setattr(s, "kbzpay_phone", "09700000000")
    monkeypatch.setattr(s, "kbzpay_name", "Lumina")
    monkeypatch.setattr(s, "telegram_bot_token", "token")
    monkeypatch.setattr(s, "telegram_payments_chat_id", GROUP)
    monkeypatch.setattr(s, "telegram_webhook_secret", SECRET)

    async def send(chat, photo, mime, caption, buttons):
        seen["sent"].append((chat, caption, buttons))
        return 77

    async def edit(chat, message_id, caption, buttons):
        seen["edited"].append((caption, buttons))

    async def answer(callback_id, text=""):
        seen["answered"].append(text)

    monkeypatch.setattr(team, "send_receipt", send)
    monkeypatch.setattr(team, "edit_receipt", edit)
    monkeypatch.setattr(team, "answer", answer)
    return seen


async def _creator(maker) -> tuple[uuid.UUID, str]:
    """A creator with a channel and a receipt picture of their own."""
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Mingalar Kitchen", language="my", identity={}))
        pic = await AssetStore(s).put_bytes(
            b"\x89PNG\r\n\x1a\n" + uuid.uuid4().bytes, kind=AssetKind.IMAGE, mime="image/png"
        )
        await owners.claim(s, u.id, [pic.id])
        await s.commit()
        return u.id, str(pic.id)


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


async def _press(api, data: str, *, chat: str = GROUP, secret: str = SECRET, who="Ko Ko"):
    update: dict[str, Any] = {
        "callback_query": {
            "id": "cb1",
            "data": data,
            "from": {"first_name": who, "username": "koko"},
            "message": {"message_id": 77, "chat": {"id": int(chat)}},
        }
    }
    return await api.post(
        "/payments/telegram", json=update, headers={"X-Telegram-Bot-Api-Secret-Token": secret}
    )


async def _available(maker, user_id) -> int:
    async with maker() as s:
        available, _, _ = await Ledger(s).balance(user_id)
        return int(available)


async def test_buying_is_shown_as_coming_until_the_account_is_set(api, monkeypatch):
    monkeypatch.setattr(get_settings(), "kbzpay_phone", "")
    r = (await api.get("/payments/packs")).json()
    assert r["kbzpay"] is None
    assert [(p["credits"], p["kyat"]) for p in r["packs"]] == [
        (1_000, 45_000),
        (3_000, 130_000),
        (10_000, 420_000),
    ]


async def test_a_receipt_goes_to_the_group_and_a_confirm_adds_the_credits_once(api, maker, told):
    uid, pic = await _creator(maker)
    packs = (await api.get("/payments/packs")).json()
    assert packs["kbzpay"]["phone"] == "09700000000"
    r = await api.post(
        "/payments",
        json={"pack": "medium", "receipt_asset_id": pic},
        headers=auth(uid),
    )
    assert r.status_code == 201, r.text
    paid = r.json()
    assert (paid["state"], paid["credits"], paid["kyat"]) == ("waiting", 3_000, 130_000)
    chat, caption, buttons = told["sent"][0]
    assert chat == GROUP and "130,000 Ks" in caption and "Mingalar Kitchen" in caption
    assert [b["text"] for b in buttons[0]] == ["Confirm", "Reject"]
    before = await _available(maker, uid)

    assert (await _press(api, f"ok:{paid['id']}")).status_code == 200
    assert await _available(maker, uid) == before + 3_000
    #: Pressed again, by anyone: nothing more is added.
    await _press(api, f"ok:{paid['id']}", who="Ma Ma")
    assert await _available(maker, uid) == before + 3_000
    assert "Already confirmed by Ko Ko (@koko)" in told["answered"][-1]
    mine = (await api.get("/payments", headers=auth(uid))).json()
    assert mine[0]["state"] == "confirmed" and mine[0]["code"] == paid["code"]
    caption, buttons = told["edited"][0]
    assert "Confirmed by Ko Ko" in caption and buttons == []


async def test_a_rejection_says_why_and_lets_the_receipt_be_sent_again(api, maker, told):
    uid, pic = await _creator(maker)
    body = {"pack": "small", "receipt_asset_id": pic}
    paid = (await api.post("/payments", json=body, headers=auth(uid))).json()
    again = await api.post("/payments", json=body, headers=auth(uid))
    assert again.status_code == 409 and "already sent" in again.text
    await _press(api, f"no:{paid['id']}")
    reasons = told["edited"][-1][1]
    assert [row[0]["text"] for row in reasons] == [
        "Not received",
        "Wrong amount",
        "Receipt unclear",
        "Back",
    ]
    before = await _available(maker, uid)
    await _press(api, f"why:unclear:{paid['id']}")
    assert await _available(maker, uid) == before
    mine = (await api.get("/payments", headers=auth(uid))).json()
    assert mine[0]["state"] == "rejected" and "clearer picture" in mine[0]["reason"]
    #: Rejected, the same receipt can be sent again.
    r = await api.post("/payments", json=body, headers=auth(uid))
    assert r.status_code == 201


async def test_only_telegram_in_the_payments_group_can_decide(api, maker, told):
    uid, pic = await _creator(maker)
    paid = (
        await api.post(
            "/payments",
            json={"pack": "large", "receipt_asset_id": pic},
            headers=auth(uid),
        )
    ).json()
    before = await _available(maker, uid)
    assert (await _press(api, f"ok:{paid['id']}", secret="guess")).status_code == 403
    assert (await _press(api, f"ok:{paid['id']}", chat="-123")).status_code == 200
    assert await _available(maker, uid) == before
    async with maker() as s:
        p = await s.get(Payment, uuid.UUID(paid["id"]))
        assert p is not None and p.state == "waiting"


async def test_a_receipt_must_be_the_creators_own_picture(api, maker, told):
    uid, _ = await _creator(maker)
    _, someone_elses = await _creator(maker)
    r = await api.post(
        "/payments",
        json={"pack": "small", "receipt_asset_id": someone_elses},
        headers=auth(uid),
    )
    assert r.status_code == 404
    assert told["sent"] == []


async def test_nothing_is_kept_when_the_team_cannot_be_told(api, maker, told, monkeypatch):
    uid, pic = await _creator(maker)

    async def down(*a, **k):
        raise team.TeamError("The team cannot be reached just now. Try again.")

    monkeypatch.setattr(team, "send_receipt", down)
    r = await api.post(
        "/payments",
        json={"pack": "small", "receipt_asset_id": pic},
        headers=auth(uid),
    )
    assert r.status_code == 503
    assert (await api.get("/payments", headers=auth(uid))).json() == []


WALLETS = (
    '[{"coin": "USDT", "network": "TRON (TRC-20)", "address": "TXyz1234567890abcdefghijk"},'
    ' {"coin": "usdc", "network": "Ethereum (ERC-20)", "address": "0xabc123"}]'
)


async def test_crypto_is_offered_only_once_wallets_are_set(api, told, monkeypatch):
    r = (await api.get("/payments/packs")).json()
    assert r["crypto"] == []
    assert [p["usd_cents"] for p in r["packs"]] == [1_000, 2_900, 9_300]
    monkeypatch.setattr(get_settings(), "crypto_wallets", WALLETS)
    r = (await api.get("/payments/packs")).json()
    assert [(w["id"], w["coin"]) for w in r["crypto"]] == [
        ("usdt-tron-trc-20", "USDT"),
        ("usdc-ethereum-erc-20", "USDC"),
    ]
    monkeypatch.setattr(get_settings(), "crypto_wallets", "not json")
    assert (await api.get("/payments/packs")).json()["crypto"] == []


async def test_a_crypto_payment_is_checked_like_a_receipt_and_paid_once(
    api, maker, told, monkeypatch
):
    monkeypatch.setattr(get_settings(), "crypto_wallets", WALLETS)
    uid, pic = await _creator(maker)
    tx = uuid.uuid4().hex * 2
    body = {
        "pack": "small",
        "receipt_asset_id": pic,
        "method": "crypto",
        "wallet": "usdt-tron-trc-20",
        "txid": tx,
    }
    bad = await api.post("/payments", json={**body, "txid": "not a tx"}, headers=auth(uid))
    assert bad.status_code == 400
    gone = await api.post("/payments", json={**body, "wallet": "btc"}, headers=auth(uid))
    assert gone.status_code == 409
    r = await api.post("/payments", json=body, headers=auth(uid))
    assert r.status_code == 201, r.text
    paid = r.json()
    assert (paid["method"], paid["coin"], paid["usd_cents"], paid["kyat"]) == (
        "crypto", "USDT", 1_000, None,
    )  # fmt: skip
    _, caption, _ = told["sent"][-1]
    assert "USDT · $10 on TRON (TRC-20)" in caption and tx in caption

    async with maker() as s:
        other = await AssetStore(s).put_bytes(
            b"\x89PNG\r\n\x1a\n" + uuid.uuid4().bytes, kind=AssetKind.IMAGE, mime="image/png"
        )
        await owners.claim(s, uid, [other.id])
        await s.commit()
    again = await api.post(
        "/payments", json={**body, "receipt_asset_id": str(other.id)}, headers=auth(uid)
    )
    assert again.status_code == 409, "a transaction pays once, whatever picture comes with it"

    before = await _available(maker, uid)
    await _press(api, f"ok:{paid['id']}")
    assert await _available(maker, uid) == before + 1_000
    async with maker() as s:
        reasons = await s.scalars(select(LedgerEntry.reason).where(LedgerEntry.user_id == uid))
        assert "USDT · $10" in list(reasons)
