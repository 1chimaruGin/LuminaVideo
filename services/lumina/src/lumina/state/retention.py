"""Deleting the footage creators uploaded, once nobody has used it for a while.

    python -m lumina.state.retention              # report what would go — changes nothing
    python -m lumina.state.retention --apply      # delete it

Uploaded originals are most of what is stored — a phone video is hundreds of megabytes, the
short made from it a few dozen — and almost none is opened again once its video is exported.
So an original goes once **every** project that uses it has been untouched for
`ORIGINALS_KEEP_DAYS` (off when 0). Untouched means no edit, no new plan, no export: the
latest of the project's own update, its plans, its lines and its renders.

What it never deletes: a finished export, a subtitle file, a picture, a voice, music — only
videos that were uploaded as the source of something. The row stays, marked in its
provenance, so the project can say what happened instead of failing to load.

Not a bucket lifecycle rule, deliberately. Originals and exports share one content-addressed
namespace, so a rule on the prefix would delete finished videos too, and a rule counts from
the upload rather than from the last time anyone worked on it.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.config import get_settings
from lumina.db.models import Asset, Plan, Project, Render, Scene
from lumina.domain.assets import AssetKind
from lumina.state.assets import CACHE_DIR, LocalBlobs, S3Blobs, blobs

log = structlog.get_logger(__name__)


#: What a creator is told when they reach for one. Said the same way everywhere.
ORIGINAL_GONE = (
    "The original video was removed after a long time without use. Your finished videos are "
    "still here to download; to edit or export this one again, upload the video again."
)


def purged(asset: Asset | None) -> bool:
    """Whether this asset's bytes were deleted for disuse."""
    return bool(asset is not None and (asset.provenance or {}).get("purged_at"))


async def footage_gone(session: AsyncSession, project: Project) -> bool:
    """Whether any footage this project is made from has been deleted for disuse: its upload,
    a joined upload in its edit, or a clip or picture under one of its lines."""
    wanted: set[uuid.UUID] = set()
    if project.source_asset_id:
        wanted.add(project.source_asset_id)
    for clip in (project.sequence or {}).get("clips") or []:
        with contextlib.suppress(KeyError, ValueError, TypeError):
            wanted.add(uuid.UUID(str(clip["asset_id"])))
    if project.current_plan_id:
        for src, pic in await session.execute(
            select(Scene.source_asset_id, Scene.preview_asset_id).where(
                Scene.plan_id == project.current_plan_id
            )
        ):
            wanted.update(x for x in (src, pic) if x is not None)
    if not wanted:
        return False
    return any(purged(a) for a in await session.scalars(select(Asset).where(Asset.id.in_(wanted))))


async def _activity(session: AsyncSession) -> dict[uuid.UUID, datetime]:
    """When each project was last worked on: its own row, its plans, lines and exports."""
    latest: dict[uuid.UUID, datetime] = {}

    def bump(pid: uuid.UUID, at: datetime | None) -> None:
        if at is not None and (pid not in latest or at > latest[pid]):
            latest[pid] = at

    for pid, at in await session.execute(select(Project.id, Project.updated_at)):
        bump(pid, at)
    for pid, at in await session.execute(
        select(Plan.project_id, func.max(Plan.updated_at)).group_by(Plan.project_id)
    ):
        bump(pid, at)
    for pid, at in await session.execute(
        select(Plan.project_id, func.max(Scene.updated_at))
        .join(Scene, Scene.plan_id == Plan.id)
        .group_by(Plan.project_id)
    ):
        bump(pid, at)
    for pid, at in await session.execute(
        select(Render.project_id, func.max(Render.updated_at)).group_by(Render.project_id)
    ):
        bump(pid, at)
    return latest


async def _uses(session: AsyncSession) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Which projects each uploaded original is the source of, however it was attached."""
    uses: dict[uuid.UUID, set[uuid.UUID]] = {}
    for pid, aid in await session.execute(
        select(Project.id, Project.source_asset_id).where(Project.source_asset_id.is_not(None))
    ):
        uses.setdefault(aid, set()).add(pid)
    #: A joined upload is a scene's source; a narration's footage is a scene's picture.
    for pid, aid in await session.execute(
        select(Plan.project_id, Scene.source_asset_id)
        .join(Scene, Scene.plan_id == Plan.id)
        .where(Scene.source_asset_id.is_not(None))
    ):
        uses.setdefault(aid, set()).add(pid)
    for pid, content in await session.execute(select(Plan.project_id, Plan.content)):
        for raw in (content or {}).get("pictures") or []:
            with contextlib.suppress(ValueError):
                uses.setdefault(uuid.UUID(str(raw)), set()).add(pid)
    return uses


async def expired(session: AsyncSession, days: int, now: datetime | None = None) -> list[Asset]:
    """Uploaded videos that every project using them has left alone for `days` days."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    activity = await _activity(session)
    uses = await _uses(session)
    exported = {aid for aid in await session.scalars(select(Render.asset_id)) if aid is not None}
    out: list[Asset] = []
    for asset in await session.scalars(
        select(Asset).where(Asset.id.in_(list(uses)), Asset.kind == AssetKind.VIDEO.value)
    ):
        if asset.id in exported or purged(asset):
            continue
        last = max((activity[p] for p in uses[asset.id] if p in activity), default=None)
        if last is not None and last < cutoff:
            out.append(asset)
    return out


def _delete_bytes(key: str) -> None:
    store = blobs()
    root = Path(get_settings().local_media_root)
    if isinstance(store, S3Blobs):
        store.drop(key)
        with contextlib.suppress(OSError):
            (root / CACHE_DIR / key).unlink()
    elif isinstance(store, LocalBlobs):
        with contextlib.suppress(OSError):
            (root / key).unlink()


async def purge(session: AsyncSession, assets: list[Asset], days: int) -> int:
    """Delete their bytes and mark the rows. Committed per asset, so a crash half way leaves
    every row telling the truth about its bytes."""
    for asset in assets:
        await asyncio.to_thread(_delete_bytes, asset.storage_key)
        asset.provenance = {
            **(asset.provenance or {}),
            "purged_at": datetime.now(UTC).isoformat(),
            "purged_after_days": days,
        }
        await session.commit()
        log.info("retention.purged", asset=str(asset.id), bytes=asset.bytes)
    return len(assets)


async def run(apply: bool, days: int) -> dict[str, Any]:
    from lumina.db.base import sessionmaker_for

    async with sessionmaker_for()() as session:
        found = await expired(session, days)
        size = sum(a.bytes for a in found)
        if apply and found:
            await purge(session, found, days)
        return {"originals": len(found), "bytes": size, "deleted": apply}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="delete; without it, only report")
    parser.add_argument("--days", type=int, default=None, help="override ORIGINALS_KEEP_DAYS")
    args = parser.parse_args()
    days = args.days if args.days is not None else get_settings().originals_keep_days
    if days <= 0:
        print("ORIGINALS_KEEP_DAYS is 0: originals are kept forever. Nothing to do.")
        return 0
    result = asyncio.run(run(args.apply, days))
    verb = "Deleted" if args.apply else "Would delete"
    print(
        f"{verb} {result['originals']} uploaded originals untouched for {days}+ days "
        f"({result['bytes'] / 1e9:.2f} GB). Exports and other files are never deleted."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
