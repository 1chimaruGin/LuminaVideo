"""Sign in with Telegram, and join Telegram to an account.

No OAuth: Telegram has no consent page to send a browser to. Instead the bot asks.

  1. The browser asks for a sign-in (`/start`, or `/link` from Profile) and gets a t.me link
     carrying a code, plus a secret only it holds.
  2. The link opens our bot in Telegram, which receives `/start <code>` and asks "Sign in to
     Lumina?" with Yes and No buttons.
  3. Yes comes back to `/updates` (the webhook), from the same Telegram account the question
     went to, and approves the sign-in.
  4. The browser, asking `/check` every two seconds with its code and secret, collects the
     session — or, joining from Profile, the account gains Telegram.

The code in the link is not a credential: whoever sees it can only make the bot ask. The secret
never leaves the browser that asked; only a hash of it is stored. A Telegram account identifies
a Lumina account by its Telegram id, never by its name, which anyone can change.

Pressing Start also lets the bot write to that person later, which is what announcements
will use.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import structlog
from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from lumina.api import limits
from lumina.api.deps import CurrentUser, Session
from lumina.api.routers.auth import _channel, _session_for, _with_cookie, new_account
from lumina.api.schemas import SessionOut
from lumina.config import get_settings
from lumina.db.models import OAuthIdentity, TelegramLogin, User
from lumina.platform import bot

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/auth/telegram", tags=["auth"])

#: How long a sign-in may take, from the button to Yes.
TTL = timedelta(minutes=10)
#: How often the browser asks whether Yes was pressed (said to the browser, kept here).
EVERY_MS = 2000
#: Sign-ins started per address, like making an account.
PER_ADDRESS = (20, 900)

PROVIDER = "telegram"


class StartOut(BaseModel):
    """Open `url` in Telegram; ask `/check` with `code` and `secret` until it is done."""

    code: str
    secret: str
    url: str
    #: The same link as a QR code (an SVG data URI), for a phone to scan from a computer.
    qr: str
    expires_in: int
    every_ms: int


class CheckIn(BaseModel):
    code: str = Field(min_length=8, max_length=48)
    secret: str = Field(min_length=8, max_length=64)


class CheckOut(BaseModel):
    """`waiting`: not opened in Telegram yet. `asked`: the bot asked; Yes not pressed yet.
    `denied`: No was pressed. `expired`: too late, start again. `done`: signed in (`session`)
    or, joining, Telegram is on the account. `elsewhere`: that Telegram already belongs to a
    different Lumina account."""

    state: Literal["waiting", "asked", "denied", "expired", "done", "elsewhere"]
    session: SessionOut | None = None


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _qr(url: str) -> str:
    import segno

    return str(segno.make(url, error="m").svg_data_uri(scale=6, border=2))


async def _begin(session: Session, link_user: User | None) -> StartOut:
    if not bot.configured():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Telegram sign-in is not set up on this server"
        )
    #: Sign-ins nobody finished are of no use to anyone after a day.
    await session.execute(
        delete(TelegramLogin).where(
            TelegramLogin.created_at < datetime.now(UTC) - timedelta(days=1)
        )
    )
    #: Telegram allows A-Z, a-z, 0-9, _ and - in a start argument, up to 64.
    code = secrets.token_urlsafe(24)
    secret = secrets.token_urlsafe(32)
    session.add(
        TelegramLogin(
            code=code,
            secret_hash=_hash(secret),
            link_user_id=link_user.id if link_user else None,
            state="waiting",
        )
    )
    await session.commit()
    url = bot.link(code)
    return StartOut(
        code=code,
        secret=secret,
        url=url,
        qr=_qr(url),
        expires_in=int(TTL.total_seconds()),
        every_ms=EVERY_MS,
    )


@router.post("/start", response_model=StartOut)
async def telegram_start(session: Session, request: Request) -> StartOut:
    """Begin signing in with Telegram."""
    limits.check("telegram", limits.address(request), PER_ADDRESS)
    return await _begin(session, None)


@router.post("/link", response_model=StartOut)
async def telegram_link(session: Session, user: CurrentUser, request: Request) -> StartOut:
    """Begin joining Telegram to the signed-in account (Profile → Connected accounts → Telegram)."""
    limits.check("telegram", limits.address(request), PER_ADDRESS)
    return await _begin(session, user)


def _expired(login: TelegramLogin) -> bool:
    return login.created_at < datetime.now(UTC) - TTL


@router.post("/check", response_model=CheckOut)
async def telegram_check(body: CheckIn, session: Session, response: Response) -> CheckOut:
    """Whether Yes was pressed in Telegram; once it was, the session (or the joined account)."""
    login = await session.scalar(
        select(TelegramLogin).where(TelegramLogin.code == body.code).with_for_update()
    )
    if login is None or not secrets.compare_digest(login.secret_hash, _hash(body.secret)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such sign-in")
    if login.state == "used" or _expired(login):
        return CheckOut(state="expired")
    if login.state in ("waiting", "asked", "denied"):
        return CheckOut(state=login.state)

    # Approved: collected once, by this request, under the row lock.
    login.state = "used"
    subject = str(login.telegram_id)
    name = (login.telegram_name or "").strip() or "Telegram"
    existing = await session.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == PROVIDER, OAuthIdentity.subject == subject
        )
    )

    if login.link_user_id is not None:
        if existing is not None and existing.user_id != login.link_user_id:
            await session.commit()
            return CheckOut(state="elsewhere")
        if existing is None:
            session.add(
                OAuthIdentity(user_id=login.link_user_id, provider=PROVIDER, subject=subject)
            )
        await session.commit()
        log.info("auth.telegram.joined", user=str(login.link_user_id))
        return CheckOut(state="done")

    user = await session.get(User, existing.user_id) if existing is not None else None
    if user is None:
        user = await new_account(session, email=None, display_name=name[:60])
        session.add(OAuthIdentity(user_id=user.id, provider=PROVIDER, subject=subject))
        await session.flush()
        log.info("auth.telegram.signup", user=str(user.id))
    channel = await _channel(session, user)
    await session.commit()
    log.info("auth.telegram", user=str(user.id))
    return CheckOut(
        state="done", session=_with_cookie(response, await _session_for(session, user, channel))
    )


# ------------------------------------------------------------------------ the bot


_WELCOME = (
    "Hi! This is Lumina Video — short videos in every language your viewers speak.\n\n"
    "To sign in, press “Continue with Telegram” at app.lumina-video.app. "
    "News of new features will come here too."
)
_LATE = "That sign-in link has expired. Go back to Lumina and press “Continue with Telegram” again."


def _name_of(person: dict[str, Any]) -> str:
    first = str(person.get("first_name") or "").strip()
    last = str(person.get("last_name") or "").strip()
    return " ".join(p for p in (first, last) if p) or str(person.get("username") or "")


@router.post("/updates", include_in_schema=False)
async def updates(
    request: Request,
    session: Session,
    secret: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
) -> dict[str, bool]:
    """Every message and button press sent to the bot. Only Telegram knows the secret."""
    wanted = get_settings().telegram_login_webhook_secret
    if not wanted or not secret or not secrets.compare_digest(secret, wanted):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not Telegram")
    update: dict[str, Any] = await request.json()

    if message := update.get("message"):
        chat = message.get("chat") or {}
        person = message.get("from") or {}
        #: The bot is for one-to-one chats; anything said in a group it was added to is ignored.
        if chat.get("type") != "private" or not person.get("id"):
            return {"ok": True}
        text = str(message.get("text") or "")
        parts = text.split(maxsplit=1)
        if parts[:1] == ["/start"] and len(parts) == 2:
            await _ask(session, parts[1].strip(), person)
        else:
            await bot.send(int(chat["id"]), _WELCOME)
        return {"ok": True}

    if press := update.get("callback_query"):
        await _answered(session, press)
    return {"ok": True}


async def _ask(session: Session, code: str, person: dict[str, Any]) -> None:
    """The link was opened in Telegram: ask the person whether it was them."""
    chat = int(person["id"])
    login = await session.scalar(
        select(TelegramLogin).where(TelegramLogin.code == code).with_for_update()
    )
    if login is None or login.state != "waiting" or _expired(login):
        await bot.send(chat, _LATE)
        return
    login.state = "asked"
    login.telegram_id = chat
    login.telegram_name = _name_of(person)[:160]
    if login.link_user_id is not None:
        owner = await session.get(User, login.link_user_id)
        who = (owner.display_name or owner.email or "") if owner else ""
        question = (
            f"Connect this Telegram to your Lumina account{f' ({who})' if who else ''}?\n\n"
            "Only press Yes if you just pressed “Connect” beside Telegram in Lumina yourself."
        )
        yes = "Yes, connect"
    else:
        question = (
            "Sign in to Lumina Video?\n\n"
            "Only press Yes if you just pressed “Continue with Telegram” on "
            "app.lumina-video.app yourself."
        )
        yes = "Yes, sign me in"
    buttons = [
        [
            {"text": yes, "callback_data": f"ok:{code}"},
            {"text": "No", "callback_data": f"no:{code}"},
        ]
    ]
    login.message_id = await bot.send(chat, question, buttons) or None
    await session.commit()


async def _answered(session: Session, press: dict[str, Any]) -> None:
    """Yes or No, pressed under the bot's question."""
    data = str(press.get("data") or "")
    who = int((press.get("from") or {}).get("id") or 0)
    choice, _, code = data.partition(":")
    login = await session.scalar(
        select(TelegramLogin).where(TelegramLogin.code == code).with_for_update()
    )
    message = press.get("message") or {}
    chat, message_id = int((message.get("chat") or {}).get("id") or who), message.get("message_id")
    #: Only the Telegram account the question went to may answer it.
    if (
        login is None
        or login.telegram_id != who
        or login.state != "asked"
        or _expired(login)
        or choice not in ("ok", "no")
    ):
        await bot.answer(str(press.get("id")), "This sign-in has expired.")
        if isinstance(message_id, int):
            await bot.edit(chat, message_id, _LATE)
        return
    joining = login.link_user_id is not None
    if choice == "ok":
        login.state = "approved"
        said = (
            "Telegram is connected. Go back to Lumina."
            if joining
            else "You're signed in. Go back to Lumina."
        )
    else:
        login.state = "denied"
        said = "Cancelled. Nothing was changed." if joining else "Cancelled. Nobody was signed in."
    await session.commit()
    await bot.answer(str(press.get("id")))
    if isinstance(message_id, int):
        await bot.edit(chat, message_id, said)
