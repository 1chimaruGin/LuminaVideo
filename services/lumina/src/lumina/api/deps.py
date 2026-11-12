"""Request-scoped dependencies."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import Asset, Channel, Plan, Project, Scene, User
from lumina.platform import auth
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

Session = Annotated[AsyncSession, Depends(get_session)]


#: The session token again, as a cookie scoped to `/assets`. A `<video src>` cannot carry an
#: `Authorization` header, and putting the token in the URL writes it into every log between
#: the browser and the server; a cookie the browser attaches on its own is how media gets
#: authenticated without either. `HttpOnly`, so a script cannot read it; path-limited, so it
#: never reaches an endpoint that changes anything.
MEDIA_COOKIE = "lumina_media"


async def current_user(
    session: Session,
    authorization: Annotated[str | None, Header()] = None,
    x_lumina_user: Annotated[str | None, Header()] = None,
    lumina_media: Annotated[str | None, Cookie()] = None,
) -> User:
    """The signed-in user.

    Three ways in, and two of them ship.

    `Authorization: Bearer <token>` is the real path: the token is signed, scoped and expiring,
    and it is what `POST /auth/session` hands back.

    The `lumina_media` cookie carries the same signed token for requests a browser makes on
    its own — media elements loading `/assets` — and is accepted only where the cookie's path
    sends it.

    `X-Lumina-User: <uuid>` is a development convenience for curl and the test suite. It is
    refused outright in production, because possession of a user id would otherwise be
    possession of the account — and the id turns up in logs, tickets and error reports.
    """
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "expected a bearer token")
        user_id = auth.read(token)
        if user_id is None:
            # Expired, tampered with, or signed by a different secret — the client is told
            # only that it must sign in again. Which of those it was is not its business.
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session expired; sign in again")
        return await _load(session, user_id)

    if lumina_media:
        user_id = auth.read(lumina_media)
        if user_id is not None:
            return await _load(session, user_id)

    if x_lumina_user is not None:
        if get_settings().is_production:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
        try:
            return await _load(session, uuid.UUID(x_lumina_user))
        except ValueError:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad user id") from None

    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")


async def _load(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        # A valid token for a deleted account. Same answer as no token at all.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def current_channel(session: Session, user: CurrentUser) -> Channel:
    channel = await session.scalar(select(Channel).where(Channel.user_id == user.id).limit(1))
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no channel")
    return channel


CurrentChannel = Annotated[Channel, Depends(current_channel)]


#: Whose a project is: the user who owns the channel it was made on. Every route that takes a
#: project, plan or scene id goes through one of these three, and answers someone else's
#: exactly as it answers an id that does not exist — 404, not 403, so a guessed or leaked id
#: does not even confirm that the thing is there.
def _mine(user: User):  # type: ignore[no-untyped-def]
    return select(Channel.id).where(Channel.user_id == user.id)


async def usable_voice(
    session: AsyncSession, channel: Channel, language: str, voice: str | None
) -> None:
    """400 unless `voice` is one of the library's for `language` or this channel's own.

    Without it, any account could narrate in a trained voice (`house:m1`, a real person's,
    allowed only to the accounts `HOUSE_VOICES_FOR` lists) or in another channel's made voice,
    by naming it in a request. Empty means "not chosen", which is left to the route.
    """
    from lumina.execution import speak
    from lumina.state import channels

    if voice and not speak.is_voice(
        language, voice, own=await channels.own_voices(session, channel, language)
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {voice!r} for {language}")


async def my_asset(
    session: AsyncSession, asset_id: uuid.UUID | None, who: User | Channel
) -> Asset | None:
    """The file, if this user uploaded it or something of theirs uses it; None otherwise —
    the same as for a file that does not exist, so ids cannot be probed (issue #27). For a
    file id sent in a request: `session.get(Asset, id)` would take anyone's."""
    from lumina.state import owners

    user_id = who.user_id if isinstance(who, Channel) else who.id
    asset = await session.get(Asset, asset_id) if asset_id else None
    if asset is None or not await owners.owns(session, user_id, asset.id):
        return None
    return asset


async def owned_asset(
    session: AsyncSession, asset_id: uuid.UUID | None, who: User | Channel, what: str = "file"
) -> Asset:
    """`my_asset`, or 404."""
    asset = await my_asset(session, asset_id, who)
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no such {what}")
    return asset


async def owned_project(session: AsyncSession, project_id: uuid.UUID, user: User) -> Project:
    project = await session.scalar(
        select(Project).where(Project.id == project_id, Project.channel_id.in_(_mine(user)))
    )
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    return project


async def owned_plan(session: AsyncSession, plan_id: uuid.UUID, user: User) -> Plan:
    plan = await session.scalar(
        select(Plan)
        .join(Project, Project.id == Plan.project_id)
        .where(Plan.id == plan_id, Project.channel_id.in_(_mine(user)))
    )
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such plan")
    return plan


async def owned_scene(session: AsyncSession, scene_id: uuid.UUID, user: User) -> Scene:
    scene = await session.scalar(
        select(Scene)
        .join(Plan, Plan.id == Scene.plan_id)
        .join(Project, Project.id == Plan.project_id)
        .where(Scene.id == scene_id, Project.channel_id.in_(_mine(user)))
    )
    if scene is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such scene")
    return scene


async def ledger(session: Session) -> AsyncIterator[Ledger]:
    yield Ledger(session)


async def assets(session: Session) -> AsyncIterator[AssetStore]:
    yield AssetStore(session)


LedgerDep = Annotated[Ledger, Depends(ledger)]
AssetsDep = Annotated[AssetStore, Depends(assets)]
