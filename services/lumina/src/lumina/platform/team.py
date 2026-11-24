"""Telling the team: a message to our Telegram chat when something needs a person.

Today that is a creator's own voice (#65): it is trained on our own machine, not the moment it is
sent, so we are told it is waiting, and told again if it fails or when it is done. Best effort:
a message that cannot be sent is logged and never fails what the creator was doing. Nothing a
creator wrote goes in it beyond their channel's name — no email address, no recording.
"""

from __future__ import annotations

import contextlib
import json

import httpx
import structlog

from lumina.config import get_settings

log = structlog.get_logger(__name__)

API = "https://api.telegram.org"


async def tell(text: str) -> bool:
    """Send `text` to the team's chat. Whether it went."""
    settings = get_settings()
    token, chat = settings.telegram_bot_token, settings.telegram_chat_id
    if not token or not chat:
        log.info("team.untold", text=text)
        return False
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                f"{API}/bot{token}/sendMessage",
                json={"chat_id": chat, "text": text, "disable_web_page_preview": True},
            )
        if r.status_code != 200:
            log.warning("team.not_told", status=r.status_code)
            return False
        return True
    except httpx.HTTPError as exc:
        log.warning("team.not_told", error=type(exc).__name__)
        return False


# ------------------------------------------------------------------ the payments group


class TeamError(Exception):
    """A message the team needed could not be sent; said to the creator as it is."""


async def _call(method: str, **fields: object) -> dict[str, object]:
    """One Bot API call; its `result`, or TeamError."""
    token = get_settings().telegram_bot_token
    if not token:
        raise TeamError("The team cannot be reached from this server.")
    files = fields.pop("files", None)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            if files:
                r = await client.post(
                    f"{API}/bot{token}/{method}",
                    data={k: _form(v) for k, v in fields.items()},
                    files=files,  # type: ignore[arg-type]
                )
            else:
                r = await client.post(f"{API}/bot{token}/{method}", json=fields)
        body = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("team.call_failed", method=method, error=type(exc).__name__)
        raise TeamError("The team cannot be reached just now. Try again.") from exc
    if not body.get("ok"):
        moved = (body.get("parameters") or {}).get("migrate_to_chat_id")
        if moved:
            #: The group became a supergroup and has a new id: the setting must follow it.
            log.error("team.group_moved", new_chat_id=moved)
            await tell(f"The payments group moved: set TELEGRAM_PAYMENTS_CHAT_ID={moved}")
        log.warning("team.call_refused", method=method, why=body.get("description"))
        raise TeamError("The team cannot be reached just now. Try again.")
    result = body.get("result")
    return result if isinstance(result, dict) else {}


def _form(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value)


Buttons = list[list[dict[str, str]]]


async def send_receipt(chat: str, photo: bytes, mime: str, caption: str, buttons: Buttons) -> int:
    """The receipt's picture, with its caption and buttons, to the payments group: the message's
    id, to edit it once the payment is decided."""
    result = await _call(
        "sendPhoto",
        chat_id=chat,
        caption=caption,
        reply_markup={"inline_keyboard": buttons},
        files={"photo": ("receipt", photo, mime)},
    )
    message_id = result.get("message_id")
    return message_id if isinstance(message_id, int) else 0


async def edit_receipt(chat: str, message_id: int, caption: str, buttons: Buttons) -> None:
    """The group's message changed: its caption, and its buttons (none once it is decided)."""
    #: The decision stands even when only its message could not be changed.
    with contextlib.suppress(TeamError):
        await _call(
            "editMessageCaption",
            chat_id=chat,
            message_id=message_id,
            caption=caption,
            reply_markup={"inline_keyboard": buttons},
        )


async def ask(chat: str, text: str, buttons: Buttons) -> int:
    """A message with buttons for the team to decide on: its id, to edit it once decided."""
    result = await _call(
        "sendMessage",
        chat_id=chat,
        text=text,
        disable_web_page_preview=True,
        reply_markup={"inline_keyboard": buttons},
    )
    message_id = result.get("message_id")
    return message_id if isinstance(message_id, int) else 0


async def edit(chat: str, message_id: int, text: str, buttons: Buttons) -> None:
    """A message from `ask` changed: its text, and its buttons (none once it is decided)."""
    with contextlib.suppress(TeamError):
        await _call(
            "editMessageText",
            chat_id=chat,
            message_id=message_id,
            text=text,
            disable_web_page_preview=True,
            reply_markup={"inline_keyboard": buttons},
        )


async def answer(callback_id: str, text: str = "") -> None:
    """A button press answered: the little note Telegram shows the admin who pressed it."""
    with contextlib.suppress(TeamError):
        await _call("answerCallbackQuery", callback_query_id=callback_id, text=text)


async def set_webhook(url: str, secret: str) -> None:
    """Button presses sent to `url`, each carrying `secret`."""
    await _call("setWebhook", url=url, secret_token=secret, allowed_updates=["callback_query"])


if __name__ == "__main__":
    #: `python -m lumina.platform.team webhook`: once per server, after the settings are set.
    import asyncio
    import sys

    if sys.argv[1:] != ["webhook"]:
        raise SystemExit("usage: python -m lumina.platform.team webhook")
    s = get_settings()
    if not s.telegram_webhook_secret:
        raise SystemExit("set TELEGRAM_WEBHOOK_SECRET first")
    asyncio.run(set_webhook(f"{s.public_base_url}/payments/telegram", s.telegram_webhook_secret))
    print("webhook set:", f"{s.public_base_url}/payments/telegram")
