"""Combining several videos into one: what can be combined, start, list, look, combine again,
delete.

The joining is a job on the render pool (`stages.combine`), queued in the same transaction as
the row it fills; these routes only check, record and enqueue. A combined video belongs to the
creator's channel, and anyone else's is answered exactly as one that does not exist — 404, as
splits and projects are.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from lumina.api.deps import CurrentChannel, Session
from lumina.api.schemas import CombineIn, CombineOut, CombinePartOut, CombineSourceOut
from lumina.db.models import Asset, Combine, Project, Split
from lumina.domain.assets import AssetKind
from lumina.domain.combine import CombineState, default_title, problem, span
from lumina.domain.jobs import Stage
from lumina.queue import Queue
from lumina.state.retention import drop_later, purged

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/combines", tags=["combines"])


async def _mine(session: Session, channel: CurrentChannel, combine_id: uuid.UUID) -> Combine:
    combine = await session.get(Combine, combine_id)
    if combine is None or combine.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such combined video")
    return combine


async def _assets(session: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, Asset]:
    if not ids:
        return {}
    return {a.id: a for a in await session.scalars(select(Asset).where(Asset.id.in_(ids)))}


def _proxy(asset: Asset | None) -> uuid.UUID | None:
    found = (asset.provenance or {}).get("proxy") if asset else None
    return uuid.UUID(str(found)) if found else None


async def _out(session: Session, combine: Combine) -> CombineOut:
    ids = [uuid.UUID(str(p["asset_id"])) for p in combine.parts]
    rows = await _assets(session, [*ids, *([combine.asset_id] if combine.asset_id else [])])
    parts: list[CombinePartOut] = []
    for aid, p in zip(ids, combine.parts, strict=True):
        length = (rows[aid].duration_ms or 0) if aid in rows else 0
        parts.append(
            CombinePartOut(
                asset_id=aid,
                title=str(p.get("title") or ""),
                duration_ms=length,
                start_ms=int(p.get("start_ms") or 0),
                end_ms=int(p["end_ms"]) if p.get("end_ms") is not None else length,
                proxy_asset_id=_proxy(rows.get(aid)),
            )
        )
    made = rows.get(combine.asset_id) if combine.asset_id else None
    return CombineOut(
        id=combine.id,
        title=combine.title,
        state=combine.state,
        parts=parts,
        asset_id=combine.asset_id,
        proxy_asset_id=_proxy(made),
        duration_ms=(made.duration_ms or 0) if made else sum(p.end_ms - p.start_ms for p in parts),
        error=combine.error,
        created_at=combine.created_at,
        updated_at=combine.updated_at,
    )


@router.get("/sources", response_model=list[CombineSourceOut])
async def sources(session: Session, channel: CurrentChannel) -> list[CombineSourceOut]:
    """Every video this creator already has that can go into a combined video, newest first:
    the uploads their projects were made from, the episodes their splits cut, and the videos
    they combined before. A file from their device is uploaded and added by its new id."""
    found: list[tuple[uuid.UUID, str, str, datetime]] = []
    projects = await session.execute(
        select(Project.source_asset_id, Project.title, Project.created_at)
        .where(Project.channel_id == channel.id, Project.source_asset_id.is_not(None))
        .order_by(Project.created_at.desc())
    )
    found += [(aid, title, "upload", at) for aid, title, at in projects.all() if aid]
    for split in await session.scalars(
        select(Split).where(Split.channel_id == channel.id).order_by(Split.updated_at.desc())
    ):
        at = split.updated_at
        found += [
            (uuid.UUID(str(e["asset_id"])), f"{split.title} · {e['name']}", "episode", at)
            for e in split.episodes
            if e.get("asset_id")
        ]
    for combine in await session.scalars(
        select(Combine).where(
            Combine.channel_id == channel.id,
            Combine.state == CombineState.DONE,
            Combine.asset_id.is_not(None),
        )
    ):
        if combine.asset_id:
            found.append((combine.asset_id, combine.title, "combined", combine.updated_at))
    rows = await _assets(session, list({aid for aid, *_ in found}))
    seen: set[uuid.UUID] = set()
    out: list[CombineSourceOut] = []
    for aid, title, kind, at in sorted(found, key=lambda f: f[3], reverse=True):
        asset = rows.get(aid)
        #: Each file once — the same upload subtitled twice is two projects and one video —
        #: and only a video whose bytes are still here.
        if aid in seen or asset is None or asset.kind != AssetKind.VIDEO.value or purged(asset):
            continue
        seen.add(aid)
        out.append(
            CombineSourceOut(
                asset_id=aid,
                title=title or "Untitled",
                duration_ms=asset.duration_ms or 0,
                kind=kind,
                proxy_asset_id=_proxy(asset),
                at=at,
            )
        )
    return out


async def _parts(session: Session, body: CombineIn) -> list[dict[str, Any]]:
    """The videos asked for, checked — each a video whose bytes are still here, trimmed to
    what it keeps (`domain.combine.span`), together within `domain.combine`'s limits — as the
    row keeps them. A part kept whole has no span: that is what lets it be copied."""
    rows = await _assets(session, list(body.asset_ids))
    for aid in body.asset_ids:
        asset = rows.get(aid)
        if asset is None or asset.kind != AssetKind.VIDEO.value or not asset.width:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "only videos can be combined")
        if purged(asset):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "one of these videos was deleted for disuse — upload it again",
            )
    parts: list[dict[str, Any]] = []
    kept: list[int] = []
    for i, aid in enumerate(body.asset_ids):
        length = rows[aid].duration_ms or 0
        asked = body.spans[i] if i < len(body.spans) else None
        cut = span(asked[0], asked[1], length) if asked and len(asked) == 2 else None
        part: dict[str, Any] = {
            "asset_id": str(aid),
            "title": (body.titles[i].strip() if i < len(body.titles) else "") or f"Video {i + 1}",
        }
        if cut is not None:
            part["start_ms"], part["end_ms"] = cut
        parts.append(part)
        kept.append(cut[1] - cut[0] if cut else length)
    said = problem(kept)
    if said:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, said)
    return parts


async def _enqueue(session: Session, combine: Combine, owner: uuid.UUID) -> None:
    await Queue(session).enqueue(
        Stage.COMBINE,
        #: When it was asked, so the same videos combined twice are two jobs, not one.
        {"combine_id": str(combine.id), "asked": datetime.now(UTC).isoformat()},
        owner=owner,
    )


@router.post("", response_model=CombineOut, status_code=status.HTTP_202_ACCEPTED)
async def start_combine(body: CombineIn, session: Session, channel: CurrentChannel) -> CombineOut:
    """Begin joining videos into one: the row, and the job that writes it, together."""
    parts = await _parts(session, body)
    combine = Combine(
        channel_id=channel.id,
        title=body.title.strip() or default_title(len(parts)),
        state=CombineState.WORKING,
        parts=parts,
    )
    session.add(combine)
    await session.flush()
    await _enqueue(session, combine, channel.user_id)
    await session.commit()
    await session.refresh(combine)
    log.info("combine.start", combine=str(combine.id), parts=len(parts))
    return await _out(session, combine)


@router.put("/{combine_id}", response_model=CombineOut, status_code=status.HTTP_202_ACCEPTED)
async def recombine(
    combine_id: uuid.UUID, body: CombineIn, session: Session, channel: CurrentChannel
) -> CombineOut:
    """Combine it again, as asked now — another order, a video added or taken out, a new name.

    The same row, so its card and its address stay; the video it had is replaced by a new
    file, never rewritten (assets are immutable). The old one, and any part no longer in it,
    are dropped unless something still uses them: a project started from the old video keeps
    it (`retention.drop_unused`)."""
    combine = await _mine(session, channel, combine_id)
    #: Two jobs writing one row: whichever finished last would win, whatever was asked last.
    if combine.state == CombineState.WORKING:
        raise HTTPException(status.HTTP_409_CONFLICT, "wait until the videos are combined")
    parts = await _parts(session, body)
    kept = {p["asset_id"] for p in parts}
    gone = [uuid.UUID(str(p["asset_id"])) for p in combine.parts if p["asset_id"] not in kept]
    if combine.asset_id:
        made = await session.get(Asset, combine.asset_id)
        gone.append(combine.asset_id)
        if (proxy := _proxy(made)) is not None:
            gone.append(proxy)
    combine.parts = parts
    combine.title = body.title.strip() or default_title(len(parts))
    combine.state = CombineState.WORKING
    combine.asset_id = None
    combine.error = None
    await _enqueue(session, combine, channel.user_id)
    #: Queued with the change, so the old files are only looked at once nothing names them.
    await drop_later(session, gone, why="recombine")
    await session.commit()
    await session.refresh(combine)
    log.info("combine.again", combine=str(combine.id), parts=len(parts), dropped=len(gone))
    return await _out(session, combine)


@router.get("", response_model=list[CombineOut])
async def list_combines(session: Session, channel: CurrentChannel) -> list[CombineOut]:
    """The creator's combined videos, most recently changed first."""
    rows = await session.scalars(
        select(Combine).where(Combine.channel_id == channel.id).order_by(Combine.updated_at.desc())
    )
    return [await _out(session, c) for c in rows]


@router.get("/{combine_id}", response_model=CombineOut)
async def get_combine(
    combine_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> CombineOut:
    return await _out(session, await _mine(session, channel, combine_id))


@router.delete("/{combine_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_combine(
    combine_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> Response:
    """Delete a combined video, and its files that nothing else uses: the video itself and
    its light copy, and any part uploaded only to be combined. An episode or an upload a
    project still uses stays (`retention.drop_unused` keeps whatever is still referenced),
    and so does the combined video if a project was started from it."""
    combine = await _mine(session, channel, combine_id)
    #: A video written after the row has gone would be a file nothing names, for ever.
    if combine.state == CombineState.WORKING:
        raise HTTPException(status.HTTP_409_CONFLICT, "wait until the videos are combined")
    files: list[uuid.UUID] = []
    if combine.asset_id:
        made = await session.get(Asset, combine.asset_id)
        files.append(combine.asset_id)
        if (proxy := _proxy(made)) is not None:
            files.append(proxy)
    files += [uuid.UUID(str(p["asset_id"])) for p in combine.parts]
    await session.delete(combine)
    await drop_later(session, files, why="combine")
    await session.commit()
    log.info("combine.deleted", combine=str(combine_id), files=len(files))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
