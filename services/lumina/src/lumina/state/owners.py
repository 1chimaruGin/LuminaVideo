"""Who may use a file (issue #27).

Any signed-in user could name another user's file by its id — clone a voice from someone's
recording, dub their video, animate their photo. A file is now someone's when they uploaded it
(`claim`, at upload) or when something of theirs points at it — their projects, channel, splits,
Series — found the way account deletion finds them (`retention.files_of`). The second kind is
found on the first question and written down, so asking again is one indexed lookup.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Asset, AssetOwner, Channel


async def claim(session: AsyncSession, user_id: uuid.UUID, asset_ids: Iterable[uuid.UUID]) -> None:
    """Record these files as this user's. Idempotent; not committed here."""
    rows = [{"user_id": user_id, "asset_id": a} for a in set(asset_ids)]
    if rows:
        await session.execute(insert(AssetOwner).values(rows).on_conflict_do_nothing())


async def owns(session: AsyncSession, user_id: uuid.UUID, asset_id: uuid.UUID) -> bool:
    """Whether this user may use this file.

    Asked in a session of its own, on what is saved: in the request's session, a project the
    request has just added — pointing at the very file being asked about — made anyone its
    owner. What is found is written down there too, so the request's own work is neither
    committed early nor needed to commit for it to be kept.
    """
    from lumina.state.retention import files_of

    async with AsyncSession(session.bind) as own:
        hit = await own.scalar(
            select(AssetOwner.asset_id).where(
                AssetOwner.user_id == user_id, AssetOwner.asset_id == asset_id
            )
        )
        if hit is not None:
            return True
        channel_ids = list(await own.scalars(select(Channel.id).where(Channel.user_id == user_id)))
        found = set(await files_of(own, user_ids=[user_id], channel_ids=channel_ids))
        #: Everything found is written down at once, so the next file asked about — the next
        #: thumbnail in a grid — is a lookup, not another walk. Only ids that are files: the
        #: walk also picks up other ids written inside JSON.
        real = list(await own.scalars(select(Asset.id).where(Asset.id.in_(found)))) if found else []
        if real:
            await claim(own, user_id, real)
            await own.commit()
        return asset_id in found
