"""Buying credits by hand: KBZPay in Myanmar (#35), USDT or USDC from anywhere else.

There is no payment API to call: the creator pays our KBZPay account (its QR or phone number),
or sends a stablecoin to our wallet, then sends the receipt's picture here (and, for crypto, the
transaction's id). Card payments wait for an account outside Myanmar. The receipt goes to the team's
Telegram group with Confirm and Reject buttons; a button press comes back to `/payments/telegram`
and decides the payment. Confirmed, its credits are one ordinary grant in the ledger, so they
show in the creator's history like any other ("KBZPay · 45,000 Ks").

A receipt pays once: the same picture sent again is refused, unless the first was rejected.
Pictures are stored by their content, so the same file is the same asset. A payment is decided
once, under a row lock, however many admins press at the same moment.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from lumina.api.deps import CurrentUser, Session, owned_asset
from lumina.api.routers import training as voice_training
from lumina.config import get_settings
from lumina.db.models import Channel, Payment
from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.platform import team
from lumina.state.assets import blobs
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/payments", tags=["payments"])

#: The packs: credits, kyat as the team priced them (23 Nov 2026), and US cents for crypto —
#: one credit is a US cent, and a bigger pack saves about what it saves in kyat.
PACKS: dict[str, tuple[int, int, int]] = {
    "small": (1_000, 45_000, 1_000),
    "medium": (3_000, 130_000, 2_900),
    "large": (10_000, 420_000, 9_300),
}
#: Why a payment was rejected, as the button says it and as the creator reads it.
REASONS: dict[str, tuple[str, str]] = {
    "missing": ("Not received", "We could not find this payment in our account."),
    "amount": ("Wrong amount", "The amount paid does not match the pack."),
    "unclear": ("Receipt unclear", "The receipt could not be read. Send a clearer picture."),
}
#: Payments a creator may have waiting at once.
MOST_WAITING = 3
#: What Telegram takes as a photo.
MOST_BYTES = 10 * 1024 * 1024


class PackOut(BaseModel):
    id: str
    credits: int
    kyat: int
    #: Its price in US cents, paid in USDT or USDC.
    usd_cents: int


class KbzOut(BaseModel):
    phone: str
    name: str
    qr_url: str


class WalletOut(BaseModel):
    """Where one stablecoin is sent, on one network."""

    id: str
    coin: str
    network: str
    address: str


class PacksOut(BaseModel):
    packs: list[PackOut]
    #: Where to pay by KBZPay; none while it is not open on this server.
    kbzpay: KbzOut | None
    #: Where to send USDT or USDC; empty while crypto is not open.
    crypto: list[WalletOut] = []


#: A transaction's id as wallets and explorers show it: letters and digits, `0x` or not.
TXID = re.compile(r"^(0x)?[A-Za-z0-9]{16,100}$")


class PaymentIn(BaseModel):
    pack: Literal["small", "medium", "large"]
    receipt_asset_id: uuid.UUID
    method: Literal["kbzpay", "crypto"] = "kbzpay"
    #: Crypto: which of our wallets it was sent to, and the transaction's id if the creator has it.
    wallet: str | None = None
    txid: str | None = Field(default=None, max_length=120)


class PaymentOut(BaseModel):
    id: str
    #: Short, to quote to the team.
    code: str
    pack: str
    credits: int
    method: str
    kyat: int | None
    usd_cents: int | None
    coin: str | None
    state: str
    #: Why it was rejected, in the creator's words.
    reason: str | None
    created_at: datetime
    decided_at: datetime | None


def _code(payment: Payment) -> str:
    return payment.id.hex[:6].upper()


def _out(p: Payment) -> PaymentOut:
    return PaymentOut(
        id=str(p.id),
        code=_code(p),
        pack=p.pack,
        credits=p.credits,
        method=p.method,
        kyat=p.kyat,
        usd_cents=p.usd_cents,
        coin=p.coin,
        state=p.state,
        reason=REASONS[p.reason][1] if p.reason in REASONS else None,
        created_at=p.created_at,
        decided_at=p.decided_at,
    )


def _team() -> bool:
    s = get_settings()
    return bool(s.telegram_bot_token and s.telegram_payments_chat_id)


def _open() -> bool:
    return _team() and bool(get_settings().kbzpay_phone)


def wallets() -> list[WalletOut]:
    """Our wallets, from `CRYPTO_WALLETS`; none while the team cannot check a payment, or when
    the setting cannot be read (logged, so it is noticed)."""
    raw = get_settings().crypto_wallets.strip()
    if not raw or not _team():
        return []
    try:
        listed = json.loads(raw)
        out = []
        for w in listed:
            coin, network, address = str(w["coin"]).upper(), str(w["network"]), str(w["address"])
            if coin not in ("USDT", "USDC") or not network or not address:
                raise ValueError(f"not a USDT or USDC wallet: {coin}")
            slug = re.sub(r"[^a-z0-9]+", "-", network.lower()).strip("-")
            out.append(WalletOut(id=f"{coin.lower()}-{slug}", coin=coin, network=network,
                                 address=address))  # fmt: skip
        return out
    except (ValueError, KeyError, TypeError) as exc:
        log.error("payments.crypto_wallets.unreadable", error=str(exc))
        return []


def _kyat(n: int) -> str:
    return f"{n:,} Ks"


def _usd(cents: int) -> str:
    return f"${cents // 100}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


def _paid(p: Payment) -> str:
    """What was paid, as the ledger and the team read it: "KBZPay · 45,000 Ks", "USDT · $10"."""
    if p.method == "crypto":
        return f"{p.coin} · {_usd(p.usd_cents or 0)}"
    return f"KBZPay · {_kyat(p.kyat or 0)}"


@router.get("/packs", response_model=PacksOut)
async def packs() -> PacksOut:
    """The packs and where to pay. Public: it is part of the pricing."""
    s = get_settings()
    return PacksOut(
        packs=[PackOut(id=k, credits=c, kyat=m, usd_cents=u) for k, (c, m, u) in PACKS.items()],
        kbzpay=(
            KbzOut(phone=s.kbzpay_phone, name=s.kbzpay_name, qr_url=s.kbzpay_qr_url)
            if _open()
            else None
        ),
        crypto=wallets(),
    )


@router.get("", response_model=list[PaymentOut])
async def mine(session: Session, user: CurrentUser) -> list[PaymentOut]:
    """The creator's payments, newest first."""
    rows = await session.scalars(
        select(Payment)
        .where(Payment.user_id == user.id)
        .order_by(Payment.created_at.desc())
        .limit(20)
    )
    return [_out(p) for p in rows]


@router.post("", response_model=PaymentOut, status_code=status.HTTP_201_CREATED)
async def pay(body: PaymentIn, session: Session, user: CurrentUser) -> PaymentOut:
    """A receipt sent: the payment waits for the team, who are sent the receipt to check."""
    wallet = None
    txid = None
    if body.method == "crypto":
        wallet = next((w for w in wallets() if w.id == body.wallet), None)
        if wallet is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Paying by crypto is not open yet.")
        txid = (body.txid or "").strip() or None
        if txid is not None and not TXID.match(txid):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "That is not a transaction ID. Copy it from your wallet, or leave it empty.",
            )
    elif not _open():
        raise HTTPException(status.HTTP_409_CONFLICT, "Buying credits is not open yet.")
    receipt = await owned_asset(session, body.receipt_asset_id, user, "receipt")
    if receipt.kind != AssetKind.IMAGE or receipt.bytes > MOST_BYTES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Send the receipt as a picture, under 10 MB"
        )
    waiting = await session.scalar(
        select(func.count())
        .select_from(Payment)
        .where(Payment.user_id == user.id, Payment.state == "waiting")
    )
    if (waiting or 0) >= MOST_WAITING:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "You have payments waiting already. They are checked soon.",
        )
    seen = await session.scalar(
        select(Payment.id).where(
            Payment.receipt_asset_id == receipt.id, Payment.state != "rejected"
        )
    )
    if seen is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This receipt was already sent.")
    if txid is not None:
        used = await session.scalar(
            select(Payment.id).where(Payment.txid == txid, Payment.state != "rejected")
        )
        if used is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "This transaction was already sent.")
    credits, kyat, cents = PACKS[body.pack]
    payment = Payment(
        user_id=user.id,
        pack=body.pack,
        credits=credits,
        method=body.method,
        kyat=kyat if wallet is None else None,
        usd_cents=cents if wallet is not None else None,
        coin=wallet.coin if wallet else None,
        network=wallet.network if wallet else None,
        txid=txid,
        receipt_asset_id=receipt.id,
        state="waiting",
    )
    session.add(payment)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This payment was already sent.") from exc
    channel = await session.scalar(select(Channel.name).where(Channel.user_id == user.id))
    photo = await asyncio.to_thread(blobs().get, receipt.storage_key)
    try:
        payment.message_id = await team.send_receipt(
            get_settings().telegram_payments_chat_id,
            photo,
            receipt.mime,
            _caption(payment, channel or "(no channel name)"),
            _ask(payment),
        )
    except team.TeamError as exc:
        #: Nobody would see it: nothing is kept, and the creator is told to try again.
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    await session.commit()
    await session.refresh(payment)
    log.info("payment.sent", payment=str(payment.id), pack=payment.pack)
    return _out(payment)


# ------------------------------------------------------------------- the team's buttons


def _caption(p: Payment, channel: str) -> str:
    on = f" on {p.network}" if p.network else ""
    tx = f"\nTransaction: {p.txid}" if p.txid else ""
    return f"{_paid(p)}{on} for {p.credits:,} credits{tx}\nFrom: {channel}\nPayment {_code(p)}"


def _ask(p: Payment) -> team.Buttons:
    return [
        [
            {"text": "Confirm", "callback_data": f"ok:{p.id}"},
            {"text": "Reject", "callback_data": f"no:{p.id}"},
        ]
    ]


def _why(p: Payment) -> team.Buttons:
    return [
        [{"text": label, "callback_data": f"why:{code}:{p.id}"}]
        for code, (label, _) in REASONS.items()
    ] + [[{"text": "Back", "callback_data": f"back:{p.id}"}]]


def _who(pressed: dict[str, Any]) -> str:
    name = " ".join(x for x in (pressed.get("first_name"), pressed.get("last_name")) if x)
    handle = pressed.get("username")
    return (f"{name} (@{handle})" if handle else name or "an admin")[:120]


def _decided(p: Payment, channel: str) -> str:
    if p.state == "confirmed":
        line = f"Confirmed by {p.decided_by}: {p.credits:,} credits added."
    else:
        label = REASONS.get(p.reason or "", ("Rejected", ""))[0]
        line = f"Rejected by {p.decided_by}: {label}."
    return f"{_caption(p, channel)}\n\n{line}"


@router.post("/telegram", include_in_schema=False)
async def pressed(
    request: Request,
    session: Session,
    secret: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
) -> dict[str, bool]:
    """A button pressed in the payments group — or under a voice waiting to be trained, in the
    team's chat (`training.pressed`): one bot, one webhook. Only Telegram knows the secret; a
    press counts only in its own group. Always answered 200, or Telegram sends it again and
    again."""
    wanted = get_settings().telegram_webhook_secret
    if not wanted or not secret or not secrets.compare_digest(secret, wanted):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not Telegram")
    update = await request.json()
    press = update.get("callback_query") or {}
    message = press.get("message") or {}
    chat = str((message.get("chat") or {}).get("id", ""))
    if str(press.get("data") or "").partition(":")[0] in voice_training.KINDS:
        if chat == get_settings().telegram_chat_id:
            await voice_training.pressed(session, press, _who(press.get("from") or {}))
        elif press.get("id"):
            await team.answer(press["id"], "Not here.")
        return {"ok": True}
    if not press or chat != get_settings().telegram_payments_chat_id:
        if press.get("id"):
            await team.answer(press["id"], "Not here.")
        return {"ok": True}
    data = str(press.get("data") or "")
    kind, _, rest = data.partition(":")
    reason = None
    if kind == "why":
        reason, _, rest = rest.partition(":")
    try:
        payment_id = uuid.UUID(rest)
    except ValueError:
        await team.answer(press["id"])
        return {"ok": True}
    payment = await session.scalar(
        select(Payment).where(Payment.id == payment_id).with_for_update()
    )
    if payment is None:
        await team.answer(press["id"], "That payment is gone.")
        return {"ok": True}
    channel = (
        await session.scalar(select(Channel.name).where(Channel.user_id == payment.user_id))
        or "(no channel name)"
    )
    group, mid = get_settings().telegram_payments_chat_id, int(message.get("message_id") or 0)
    if payment.state != "waiting":
        await team.answer(press["id"], f"Already {payment.state} by {payment.decided_by}.")
        await team.edit_receipt(group, mid, _decided(payment, channel), [])
        return {"ok": True}
    if kind == "no":
        await team.answer(press["id"], "Why is it rejected?")
        await team.edit_receipt(group, mid, _caption(payment, channel), _why(payment))
        return {"ok": True}
    if kind == "back":
        await team.answer(press["id"])
        await team.edit_receipt(group, mid, _caption(payment, channel), _ask(payment))
        return {"ok": True}
    if kind == "ok":
        await Ledger(session).grant(payment.user_id, Cents(payment.credits), reason=_paid(payment))
        payment.state = "confirmed"
    elif kind == "why" and reason in REASONS:
        payment.state, payment.reason = "rejected", reason
    else:
        await team.answer(press["id"])
        return {"ok": True}
    payment.decided_by = _who(press.get("from") or {})
    payment.decided_at = datetime.now(UTC)
    await session.commit()
    log.info("payment.decided", payment=str(payment.id), state=payment.state)
    await team.answer(press["id"], f"{payment.state.capitalize()}.")
    await team.edit_receipt(group, mid, _decided(payment, channel), [])
    return {"ok": True}
