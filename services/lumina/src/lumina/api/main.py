"""FastAPI application.

The Experience plane talks only to this. Keep it thin: routers validate, delegate to a
service in state/ or execution/, and return. No business logic in a route handler.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from anthropic import APIConnectionError, APIStatusError
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from lumina.api.routers import (
    assets,
    auth,
    channels,
    credits,
    events,
    fonts,
    health,
    jobs,
    projects,
    renders,
    scenes,
    script,
    uploads,
)
from lumina.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield


log = structlog.get_logger(__name__)


def _writing_service_failed(request: Request, exc: Exception) -> JSONResponse:
    """A provider refusing or dropping a request is the provider's state, not a server fault.

    Left unhandled it became a bare 500 from the outermost middleware — outside CORS, so the
    browser saw no `access-control-allow-origin` and reported it as a cross-origin block. The
    creator then read "check your connection" for a server that answered fine and a key that
    had simply expired, which sends them to the wrong fix. Answered from inside the stack,
    the response carries its headers and its reason.
    """
    if isinstance(exc, APIStatusError):
        refused = exc.status_code in (401, 403)
        log.warning("writing.refused" if refused else "writing.failed", status=exc.status_code)
        if refused:
            detail = "The writing service rejected this server's key. Check ANTHROPIC_API_KEY."
            return JSONResponse({"detail": detail}, status_code=503)
        detail = f"The writing service is unavailable right now ({exc.status_code}). Try again."
        return JSONResponse({"detail": detail}, status_code=502)
    log.warning("writing.unreachable", error=str(exc)[:200])
    detail = "The writing service could not be reached. Try again shortly."
    return JSONResponse({"detail": detail}, status_code=502)


#: Headers the app's own scripts may read on a cross-origin response. Content-Range is how a
#: download learns the file's full size from its first part, so it can fetch the rest in
#: parallel pieces — several connections over a long route are several times faster than one.
EXPOSED = ["Content-Range", "Content-Disposition", "Accept-Ranges"]


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Lumina API",
        version="0.1.0",
        lifespan=lifespan,
        # Stable operation ids keep the generated TS client's method names stable.
        generate_unique_id_function=lambda route: (
            f"{route.tags[0]}_{route.name}" if route.tags else route.name
        ),
    )

    # Development accepts any origin; production accepts an explicit allowlist and nothing
    # else.
    #
    # "Any origin" and not a loopback pattern. The pattern was `localhost|127.0.0.1`, which is
    # wrong the moment the browser is not on the same machine as the server — under WSL, from
    # a phone on the same wifi, or through any tunnel. The preflight then 400s with no
    # `access-control-allow-origin`, the browser blocks the request, and `fetch` rejects with
    # no response body at all: the app cannot tell a refused origin from an unplugged cable,
    # and shows "check your connection" for a server that answered fine.
    #
    # This is safe *because* it is gated on the environment. `allow_credentials` is off in
    # development for the same reason it must be: a wildcard origin with credentials is the
    # combination browsers refuse, and the app carries a bearer token rather than a cookie.
    if settings.is_production:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=EXPOSED,
        )
    else:
        # Credentials on: the media cookie set at sign-in has to be stored from a fetch the
        # app makes, and the browser only does that when the response allows it. Safe with a
        # regex because Starlette echoes the one requesting origin, never `*`.
        app.add_middleware(
            CORSMiddleware,
            allow_origin_regex=".*",
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=EXPOSED,
        )

    app.add_exception_handler(APIStatusError, _writing_service_failed)
    app.add_exception_handler(APIConnectionError, _writing_service_failed)

    for router in (
        health,
        auth,
        channels,
        uploads,
        assets,
        projects,
        scenes,
        script,
        renders,
        jobs,
        credits,
        events,
        fonts,
    ):
        app.include_router(router.router)

    return app


app = create_app()
