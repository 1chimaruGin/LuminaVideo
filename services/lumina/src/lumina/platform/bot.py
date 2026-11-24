"""The public Telegram bot: sign in with Telegram, and later news of new features.

Not the team's bot (`team.py`), which only the team's chats ever see. This one is the bot a
creator opens from "Continue with Telegram", presses Start in and answers Yes or No; and
because they started it, it may write to them afterwards.
"""

from __future__ import annotations

import contextlib
from typing import Any

import httpx
import structlog

from lumina.config import get_settings

log = structlog.get_logger(__name__)

API = "https://api.telegram.org"

Buttons = list[list[dict[str, str]]]


class BotError(Exception):
    """Telegram could not be reached, or refused."""


def configured() -> bool:
    s = get_settings()
    return bool(
        s.telegram_login_bot_token and s.telegram_login_bot_name and s.telegram_login_webhook_secret
    )


def link(code: str) -> str:
    """The link that opens the bot in Telegram with `code` already sent as /start's argument."""
    return f"https://t.me/{get_settings().telegram_login_bot_name.lstrip('@')}?start={code}"


async def _call(method: str, **fields: Any) -> dict[str, Any]:
    token = get_settings().telegram_login_bot_token
    if not token:
        raise BotError("no bot token")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(f"{API}/bot{token}/{method}", json=fields)
        body = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("bot.call_failed", method=method, error=type(exc).__name__)
        raise BotError(type(exc).__name__) from exc
    if not body.get("ok"):
        log.warning("bot.call_refused", method=method, why=body.get("description"))
        raise BotError(str(body.get("description")))
    result = body.get("result")
    return result if isinstance(result, dict) else {}


async def send(chat: int, text: str, buttons: Buttons | None = None) -> int:
    """A message to one chat: its id, or 0 when it could not be sent (never raises)."""
    fields: dict[str, Any] = {"chat_id": chat, "text": text, "disable_web_page_preview": True}
    if buttons:
        fields["reply_markup"] = {"inline_keyboard": buttons}
    try:
        result = await _call("sendMessage", **fields)
    except BotError:
        return 0
    message_id = result.get("message_id")
    return message_id if isinstance(message_id, int) else 0


async def edit(chat: int, message_id: int, text: str) -> None:
    """A question answered: its words replaced, its buttons gone."""
    with contextlib.suppress(BotError):
        await _call(
            "editMessageText",
            chat_id=chat,
            message_id=message_id,
            text=text,
            reply_markup={"inline_keyboard": []},
        )


async def answer(callback_id: str, text: str = "") -> None:
    """A button press answered, so Telegram stops its spinner."""
    with contextlib.suppress(BotError):
        await _call("answerCallbackQuery", callback_query_id=callback_id, text=text)


async def set_webhook(url: str, secret: str) -> None:
    """Messages and button presses sent to `url`, each carrying `secret`."""
    await _call(
        "setWebhook",
        url=url,
        secret_token=secret,
        allowed_updates=["message", "callback_query"],
    )


if __name__ == "__main__":
    #: `python -m lumina.platform.bot webhook`: once per server, after the settings are set.
    import asyncio
    import sys

    if sys.argv[1:] != ["webhook"]:
        raise SystemExit("usage: python -m lumina.platform.bot webhook")
    s = get_settings()
    if not configured():
        raise SystemExit("set TELEGRAM_LOGIN_BOT_TOKEN, _BOT_NAME and _WEBHOOK_SECRET first")
    asyncio.run(
        set_webhook(f"{s.public_base_url}/auth/telegram/updates", s.telegram_login_webhook_secret)
    )
