"""Deleting the footage creators uploaded, once nobody has used it for a while.

    python -m lumina.state.retention              # report what would go — changes nothing
    python -m lumina.state.retention --apply      # delete it
    python -m lumina.state.retention --orphans    # report videos nothing uses any more
    python -m lumina.state.retention --orphans --apply

Uploaded originals are most of what is stored — a phone video is hundreds of megabytes, the
short made from it a few dozen — and almost none is opened again once its video is exported.
So an original goes once **every** project that uses it has been untouched for
`ORIGINALS_KEEP_DAYS` (off when 0). Untouched means no edit, no new plan, no export: the
latest of the project's own update, its plans, its lines and its renders.

What it never deletes: a finished export, a subtitle file, a picture, a voice, music — only
videos that were uploaded as the source of something. The row stays, marked in its
provenance, so the project can say what happened instead of failing to load. A video split
into episodes (`db.models.Split`), and the episodes themselves until a project uses one, are
not a project's source and so are left alone here.

Deleting a project, a split or an account frees its files then and there (`files_of`,
`drop_later`, `drop_unused`), keeping any something else still uses. `--orphans` is for what
was deleted before that: videos no row names at all. Videos only — spoken lines and voice
tracks are kept unnamed on purpose, found again by fingerprint (`dubtrack`), and deleting
them would only mean paying to speak the same words again.

Not a bucket lifecycle rule, deliberately. Originals and exports share one content-addressed
namespace, so a rule on the prefix would delete finished videos too, and a rule counts from
the upload rather than from the last time anyone worked on it.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import re
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.config import get_settings
from lumina.db.base import Base
from lumina.db.models import (
    Asset,
    Channel,
    Combine,
    Episode,
    Job,
    Plan,
    Project,
    Render,
    Sample,
    Scene,
    Show,
    Split,
    User,
)
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.queue import Queue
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


def delete_bytes(key: str) -> None:
    store = blobs()
    root = Path(get_settings().local_media_root)
    if isinstance(store, S3Blobs):
        store.drop(key)
        with contextlib.suppress(OSError):
            (root / CACHE_DIR / key).unlink()
    elif isinstance(store, LocalBlobs):
        with contextlib.suppress(OSError):
            (root / key).unlink()


async def mentioned_anywhere(session: AsyncSession, aid: uuid.UUID) -> bool:
    """Whether any row names this file inside its JSON — references the database does not
    enforce, so they are searched for. Column references are the database's to refuse
    (`drop_unused`)."""
    needle = f"%{aid}%"
    checks = [
        select(Project.id).where(
            or_(
                *(
                    cast(col, String).like(needle)
                    for col in (
                        Project.sequence,
                        Project.texts,
                        Project.blurs,
                        Project.framing,
                        Project.dub_audio,
                        #: What each step of a phase handed the next (`pipeline`).
                        Project.phases,
                    )
                )
            )
        ),
        select(Plan.id).where(cast(Plan.content, String).like(needle)),
        select(Scene.id).where(cast(Scene.ref_asset_ids, String).like(needle)),
        select(Channel.id).where(cast(Channel.identity, String).like(needle)),
        #: Another split's episodes: the same upload split twice is the same files, since
        #: they are content-addressed.
        select(Split.id).where(cast(Split.episodes, String).like(needle)),
        #: The videos a combined video was made from: kept while it is, so it can be made
        #: again, and a part uploaded only to be combined is not swept as an orphan.
        select(Combine.id).where(cast(Combine.parts, String).like(needle)),
        #: A Series picture, clip, cast sheet or sample strip: ids inside their JSON.
        select(Episode.id).where(
            or_(
                *(
                    cast(col, String).like(needle)
                    for col in (Episode.files, Episode.film, Episode.versions, Episode.character)
                )
            )
        ),
        select(Show.id).where(
            or_(*(cast(col, String).like(needle) for col in (Show.character, Show.roles)))
        ),
        select(Sample.id).where(cast(Sample.strip, String).like(needle)),
        select(Asset.id).where(Asset.id != aid, cast(Asset.provenance, String).like(needle)),
        #: Work still to run, or to retry: the pieces of sound a transcription is waiting on.
        #: Not the job doing the dropping, whose payload names every file it was given.
        select(Job.id).where(
            Job.stage != Stage.DROP_FILES.value,
            Job.status.not_in(("succeeded", "cancelled")),
            or_(cast(Job.payload, String).like(needle), cast(Job.result, String).like(needle)),
        ),
    ]
    for q in checks:
        if await session.scalar(q.limit(1)) is not None:
            return True
    return False


#: An id as it appears inside JSON.
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


async def files_of(
    session: AsyncSession,
    *,
    user_ids: Sequence[uuid.UUID] = (),
    channel_ids: Sequence[uuid.UUID] = (),
    project_ids: Sequence[uuid.UUID] = (),
) -> list[uuid.UUID]:
    """Every file these users, channels or projects point at — by column, and by id inside
    their JSON — in the order `drop_unused` needs: each file before its light copy.

    A user brings their picture; a channel brings its own (the voice, the logo, the identity
    kit's pictures), its splits and combined videos, its Series shows, episodes and samples,
    and all its projects;
    a project brings its upload and subtitle file, what its steps handed each other
    (`phases`), its scenes' pictures, previews, finals and voices, its exports, and the sound
    its jobs cut into pieces. Collected before the rows go: once they have, nothing
    names these files, and nothing would ever find them again.
    """
    found: set[uuid.UUID] = set()
    texts: list[str] = []
    for ch in await session.scalars(select(Channel).where(Channel.id.in_(channel_ids))):
        found.update(x for x in (ch.voice_profile_asset_id, ch.logo_asset_id) if x)
        texts.append(json.dumps(ch.identity or {}))
    for user in await session.scalars(select(User).where(User.id.in_(user_ids))):
        if user.avatar_asset_id:
            found.add(user.avatar_asset_id)
    for ep in await session.scalars(select(Episode).where(Episode.channel_id.in_(channel_ids))):
        if ep.video_asset_id:
            found.add(ep.video_asset_id)
        texts.append(json.dumps([ep.files, ep.film, ep.versions, ep.character]))
    for sh in await session.scalars(select(Show).where(Show.channel_id.in_(channel_ids))):
        texts.append(json.dumps([sh.character, sh.roles]))
    for sa in await session.scalars(select(Sample).where(Sample.channel_id.in_(channel_ids))):
        if sa.video_asset_id:
            found.add(sa.video_asset_id)
        texts.append(json.dumps(sa.strip))
    for sp in await session.scalars(select(Split).where(Split.channel_id.in_(channel_ids))):
        found.add(sp.source_asset_id)
        texts.append(json.dumps(sp.episodes))
    for co in await session.scalars(select(Combine).where(Combine.channel_id.in_(channel_ids))):
        if co.asset_id:
            found.add(co.asset_id)
        texts.append(json.dumps(co.parts))
    projects = list(
        await session.scalars(
            select(Project).where(
                or_(Project.channel_id.in_(channel_ids), Project.id.in_(project_ids))
            )
        )
    )
    pids = [p.id for p in projects]
    for p in projects:
        found.update(x for x in (p.source_asset_id, p.transcript_asset_id) if x)
        texts.append(json.dumps([p.sequence, p.texts, p.blurs, p.framing, p.dub_audio, p.phases]))
    plans = list(await session.scalars(select(Plan).where(Plan.project_id.in_(pids))))
    for pl in plans:
        texts.append(json.dumps(pl.content or {}))
    for s in await session.scalars(select(Scene).where(Scene.plan_id.in_([p.id for p in plans]))):
        found.update(
            x
            for x in (
                s.source_asset_id,
                s.preview_asset_id,
                s.final_asset_id,
                s.vo_asset_id,
                s.before_asset_id,
            )
            if x
        )
        texts.append(json.dumps(s.ref_asset_ids or []))
    for r in await session.scalars(select(Render).where(Render.project_id.in_(pids))):
        if r.asset_id:
            found.add(r.asset_id)
    for job in await session.scalars(select(Job).where(Job.project_id.in_(pids))):
        texts.append(json.dumps([job.payload, job.result], default=str))
    mentioned = {uuid.UUID(m) for t in texts for m in _UUID.findall(t)}
    if mentioned:
        #: Only ids that are files: the JSON names projects, scenes and jobs as well.
        found.update(await session.scalars(select(Asset.id).where(Asset.id.in_(mentioned))))
    copies: list[uuid.UUID] = []
    for a in await session.scalars(select(Asset).where(Asset.id.in_(list(found)))):
        proxy = (a.provenance or {}).get("proxy")
        if proxy:
            with contextlib.suppress(ValueError):
                copies.append(uuid.UUID(str(proxy)))
    return [x for x in found if x not in copies] + copies


async def drop_later(session: AsyncSession, files: Sequence[uuid.UUID], *, why: str) -> None:
    """Ask for `files` to be dropped where unused, by a job (`Stage.DROP_FILES`) queued in the
    caller's transaction — so the rows that named them and the job that frees them commit or
    roll back together. Does not commit. `why` is for the log: what was deleted."""
    if not files:
        return
    await Queue(session).enqueue(Stage.DROP_FILES, {"files": [str(f) for f in files], "why": why})


async def drop_unused(session: AsyncSession, candidates: list[uuid.UUID]) -> int:
    """Delete each candidate file nothing else points at; keep any that something does.

    Two checks, because references come two ways. A column reference is the database's to
    enforce: deleting the row inside a savepoint fails while anything still points at it. An
    id inside JSON is not enforced, so those are searched for first. In order, and committed
    one by one: a file's light copy is named in the file's own provenance, so it can only go
    once the file has — list a file before its copy.
    """
    dropped = 0
    for aid in candidates:
        if await mentioned_anywhere(session, aid):
            continue
        asset = await session.get(Asset, aid)
        if asset is None:
            continue
        key = asset.storage_key
        try:
            async with session.begin_nested():
                await session.delete(asset)
        except IntegrityError:
            continue
        await session.commit()
        await asyncio.to_thread(delete_bytes, key)
        dropped += 1
    return dropped


async def purge(session: AsyncSession, assets: list[Asset], days: int) -> int:
    """Delete their bytes and mark the rows. Committed per asset, so a crash half way leaves
    every row telling the truth about its bytes."""
    for asset in assets:
        await asyncio.to_thread(delete_bytes, asset.storage_key)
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


async def stranded(apply: bool) -> int:
    """Projects started from their sound whose video never came — the tab uploading it was
    closed, and nobody chose the file again within a day (`projects.VIDEO_WAIT`) — thrown
    away with what only they used. Returns how many there were."""
    from lumina.db.base import sessionmaker_for

    #: Imported here: `state.projects` throws a project away with this module's helpers.
    from lumina.state import projects

    async with sessionmaker_for()() as session:
        found = await projects.never_got_video(session)
        if apply and found:
            for project in found:
                await projects.remove(session, project)
            await session.commit()
        return len(found)


#: An upload is a file before it is a project: the form takes it, then the creator chooses a
#: language and presses go. Anything this new is not called an orphan, however unnamed.
ORPHAN_GRACE = timedelta(days=1)

#: Every column that names a file, read off the schema so a table added later is never missed:
#: a column left off this list would make every file it names look like an orphan. The
#: database enforces these; `mentioned_anywhere` covers the ids inside JSON.
_NAMED_BY = tuple(
    column
    for table in Base.metadata.sorted_tables
    for column in table.columns
    if any(fk.column.table.name == Asset.__tablename__ for fk in column.foreign_keys)
)


async def orphan_videos(session: AsyncSession, now: datetime | None = None) -> list[Asset]:
    """Videos no row names — left behind by projects, splits and accounts deleted before
    deleting them freed their files. Each before its light copy, as `drop_unused` needs.

    Videos only: see the module's docstring for why spoken audio is never swept.
    """
    cutoff = (now or datetime.now(UTC)) - ORPHAN_GRACE
    named: set[uuid.UUID] = set()
    for col in _NAMED_BY:
        named.update(x for x in await session.scalars(select(col).where(col.is_not(None))) if x)
    rows = [
        a
        for a in await session.scalars(
            select(Asset).where(
                Asset.kind == AssetKind.VIDEO.value,
                Asset.created_at < cutoff,
                Asset.id.not_in(named) if named else Asset.id.is_not(None),
            )
        )
        if not purged(a)
    ]
    found = [a for a in rows if not await mentioned_anywhere(session, a.id)]
    #: A light copy is named by its original's provenance, so it shows as an orphan only once
    #: that original is gone — list the originals first, then any copy of theirs.
    copies = {str((a.provenance or {}).get("proxy")) for a in found}
    return [a for a in found if str(a.id) not in copies] + [a for a in found if str(a.id) in copies]


async def sweep(apply: bool) -> dict[str, Any]:
    from lumina.db.base import sessionmaker_for

    async with sessionmaker_for()() as session:
        found = await orphan_videos(session)
        size = sum(a.bytes for a in found)
        ids = [a.id for a in found]
        dropped = await drop_unused(session, ids) if apply else 0
        return {"videos": len(found), "bytes": size, "dropped": dropped}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="delete; without it, only report")
    parser.add_argument("--days", type=int, default=None, help="override ORIGINALS_KEEP_DAYS")
    parser.add_argument(
        "--orphans", action="store_true", help="videos no row names any more, instead"
    )
    args = parser.parse_args()
    if args.orphans:
        swept = asyncio.run(sweep(args.apply))
        if args.apply:
            print(f"Deleted {swept['dropped']} of {swept['videos']} videos nothing used.")
        else:
            print(
                f"Would delete {swept['videos']} videos nothing uses "
                f"({swept['bytes'] / 1e9:.2f} GB). Run again with --apply to delete them."
            )
        return 0
    left = asyncio.run(stranded(args.apply))
    if left:
        verb = "Deleted" if args.apply else "Would delete"
        print(f"{verb} {left} projects whose video never finished uploading.")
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
