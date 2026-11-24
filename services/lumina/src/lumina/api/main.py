"""FastAPI application.

The Experience plane talks only to this. Keep it thin: routers validate, delegate to a
service in state/ or execution/, and return. No business logic in a route handler.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lumina.api.failures import Failures
from lumina.api.routers import (
    account,
    assets,
    auth,
    avatar,
    channels,
    credits,
    events,
    fonts,
    generate,
    health,
    jobs,
    library,
    payments,
    projects,
    renders,
    scenes,
    script,
    series,
    splits,
    studio,
    telegram,
    training,
    uploads,
    voice,
)
from lumina.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield


log = structlog.get_logger(__name__)


#: Headers the app's own scripts may read on a cross-origin response. Content-Range is how a
#: download learns the file's full size from its first part, so it can fetch the rest in
#: parallel pieces — several connections over a long route are several times faster than one.
EXPOSED = ["Content-Range", "Content-Disposition", "Accept-Ranges", "X-Lumina-Tries-Left"]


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

    # Added before CORS, so it runs inside it: a failure nobody raised on purpose is answered
    # with CORS headers and a sentence, not a bare 500 the browser blocks. See failures.py.
    app.add_middleware(Failures)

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
        voice,
        account,
        generate,
        library,
        series,
        splits,
        studio,
        training,
        avatar,
        payments,
        telegram,
    ):
        app.include_router(router.router)
    app.include_router(account.admin)

    return app


app = create_app()
