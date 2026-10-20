"""What a request that failed unexpectedly answers.

FastAPI's own `HTTPException`s are deliberate refusals and already say what is wrong. This is
for everything else — a provider that dropped the call, storage that blinked, a bug — which
Starlette answers from `ServerErrorMiddleware` with a plain-text "Internal Server Error".

That middleware sits *outside* CORS, so its 500 carries no `access-control-allow-origin`. The
browser blocks it, `fetch` rejects with no response at all, and the Studio told the creator to
check their connection for a server that answered. So this sits *inside* CORS and answers in
the same `{detail}` shape as every other refusal: a sentence the creator can act on, the right
status (a provider being down is a 502, not our 500), and for a real fault a short reference
that is in the log line too, so "it said ref 4f1c2a" finds the traceback.

Nothing from the exception itself reaches the creator — provider messages carry request ids,
URLs and sometimes the key's project name, and a traceback carries file paths.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

import structlog
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from lumina.platform.failures import explain

log = structlog.get_logger(__name__)

SUPPORT = "support@lumina-video.app"


class Failures:
    """Pure ASGI, not `BaseHTTPMiddleware`: that one buffers and re-wraps streaming bodies,
    and `/assets` streams byte ranges of videos that are gigabytes long."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def watch(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, watch)
        except Exception as exc:
            #: Half a response already went out — a stream that broke mid-file. A second
            #: start would be a protocol error; let the server close the connection.
            if started:
                raise
            ref = secrets.token_hex(3)
            if (refused := refusal(exc)) is not None:
                code, detail = refused
                log.info("request.refused", ref=ref, path=scope.get("path"), status=code)
                await _answer(send, code, detail, ref)
                return
            status, sentence, event = explain(exc)
            fields: dict[str, Any] = {
                "ref": ref,
                "method": scope.get("method"),
                "path": scope.get("path"),
                "error": type(exc).__name__,
            }
            if status == 500:
                log.error(event, **fields, exc_info=exc)
                sentence = f"{sentence} If it keeps happening, write to {SUPPORT} (ref {ref})."
            else:
                log.warning(event, **fields, detail=str(exc)[:300])
            await _answer(send, status, sentence, ref)


def refusal(exc: BaseException) -> tuple[int, Any] | None:
    """A failure that is really a refusal some route would have made, had it checked first.

    Raised below the routes, so no `HTTPException` was there to say it. Answered as that
    route would have: the shortfall as the same 402 every other shortfall is, so the Studio
    offers credits rather than an apology.
    """
    from sqlalchemy.exc import IntegrityError

    from lumina.domain.ledger import InsufficientCreditError
    from lumina.intelligence.languages import UnsupportedLanguageError

    if isinstance(exc, InsufficientCreditError):
        #: Two requests spending the same balance at once: both checked, one lost the race.
        needed, available = int(exc.needed), int(exc.available)
        return 402, {
            "message": "not enough credits for that",
            "needed": needed,
            "available": available,
            "short_by": max(0, needed - available),
        }
    if isinstance(exc, UnsupportedLanguageError):
        return 422, f"Lumina does not support the language {exc.code!r} yet."
    if isinstance(exc, IntegrityError):
        #: A reference to something that is not there (a file, a voice, a logo) or a second
        #: copy of something that must be unique, decided by the database rather than a check.
        return (
            409,
            "That refers to something that no longer exists, or already exists. "
            "Reload and try again.",
        )
    return None


async def _answer(send: Send, status: int, sentence: Any, ref: str) -> None:
    body = json.dumps({"detail": sentence, "ref": ref}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"x-lumina-ref", ref.encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
