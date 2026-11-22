"""Telling the team: a message to our Telegram chat when something needs a person.

Today that is a creator's own voice (#65): it is trained on our own machine, not the moment it is
sent, so we are told it is waiting, and told again if it fails or when it is done. Best effort:
a message that cannot be sent is logged and never fails what the creator was doing. Nothing a
creator wrote goes in it beyond their channel's name — no email address, no recording.
"""

from __future__ import annotations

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
