"""Splitting a long upload into episodes: start, place the cuts, cut, and list.

The measuring and the cutting are jobs on the render pool (`stages.split`), queued in the
same transaction as the row they change; these routes only check, record and enqueue. A split
belongs to the creator's channel, and anyone else's is answered exactly as one that does not
exist — 404, as projects are.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from lumina.api.deps import CurrentChannel, Session
from lumina.api.schemas import EpisodesIn, SplitEpisodeOut, SplitIn, SplitOut, SplitSummaryOut
from lumina.db.models import Asset, Split
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.split import MIN_EPISODE_MS, SplitState, default_name, episodes, snap
from lumina.queue import Queue
from lumina.state.retention import drop_later

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/splits", tags=["splits"])

#: What a split is called when the creator gives it no name.
UNTITLED = "Untitled video"


def _asked() -> str:
    """When a job was asked for, so a second request after a failure is a new job rather than
    the failed one again — identical inputs collapse to one job (`idempotency_key`)."""
    return datetime.now(UTC).isoformat()


async def _mine(session: Session, channel: CurrentChannel, split_id: uuid.UUID) -> Split:
    split = await session.get(Split, split_id)
    if split is None or split.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such split")
    return split


async def _out(session: Session, split: Split) -> SplitOut:
    """The split as the screen reads it, with each file's light copy where one has been made."""
    ids = [split.source_asset_id] + [
        uuid.UUID(str(e["asset_id"])) for e in split.episodes if e.get("asset_id")
    ]
    rows = {a.id: a for a in await session.scalars(select(Asset).where(Asset.id.in_(ids)))}

    def proxy(asset_id: uuid.UUID | None) -> uuid.UUID | None:
        row = rows.get(asset_id) if asset_id else None
        found = (row.provenance or {}).get("proxy") if row else None
        return uuid.UUID(str(found)) if found else None

    source = rows.get(split.source_asset_id)
    shown: list[SplitEpisodeOut] = []
    for e in split.episodes:
        aid = uuid.UUID(str(e["asset_id"])) if e.get("asset_id") else None
        shown.append(
            SplitEpisodeOut(
                name=str(e["name"]),
                start_ms=int(e["start_ms"]),
                end_ms=int(e["end_ms"]),
                asset_id=aid,
                proxy_asset_id=proxy(aid),
            )
        )
    return SplitOut(
        id=split.id,
        title=split.title,
        state=split.state,
        source_asset_id=split.source_asset_id,
        source_proxy_asset_id=proxy(split.source_asset_id),
        duration_ms=(source.duration_ms or 0) if source else 0,
        pauses=split.pauses,
        keyframes=split.keyframes,
        loudness=split.loudness,
        episodes=shown,
        error=split.error,
        created_at=split.created_at,
        updated_at=split.updated_at,
    )


@router.post("", response_model=SplitOut, status_code=status.HTTP_202_ACCEPTED)
async def start_split(body: SplitIn, session: Session, channel: CurrentChannel) -> SplitOut:
    """Begin splitting an uploaded video: the row, and the job that measures it, together."""
    asset = await session.get(Asset, body.asset_id)
    if asset is None or asset.kind != AssetKind.VIDEO.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "only a video can be split")
    if (asset.duration_ms or 0) < 2 * MIN_EPISODE_MS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"this video is too short to split — it needs at least {2 * MIN_EPISODE_MS // 1000} s",
        )
    split = Split(
        channel_id=channel.id,
        source_asset_id=asset.id,
        title=body.title.strip() or UNTITLED,
        state=SplitState.SCANNING,
    )
    session.add(split)
    await session.flush()
    await Queue(session).enqueue(
        Stage.SPLIT_SCAN, {"split_id": str(split.id), "asked": _asked()}, owner=channel.user_id
    )
    await session.commit()
    await session.refresh(split)
    log.info("split.start", split=str(split.id), ms=asset.duration_ms)
    return await _out(session, split)


@router.get("", response_model=list[SplitSummaryOut])
async def list_splits(session: Session, channel: CurrentChannel) -> list[SplitSummaryOut]:
    """The creator's splits, most recently changed first."""
    rows = (
        await session.execute(
            select(Split, Asset.duration_ms)
            .join(Asset, Asset.id == Split.source_asset_id)
            .where(Split.channel_id == channel.id)
            .order_by(Split.updated_at.desc())
        )
    ).all()
    return [
        SplitSummaryOut(
            id=s.id,
            title=s.title,
            state=s.state,
            source_asset_id=s.source_asset_id,
            duration_ms=ms or 0,
            episodes=len(s.episodes),
            updated_at=s.updated_at,
        )
        for s, ms in rows
    ]


@router.get("/{split_id}", response_model=SplitOut)
async def get_split(split_id: uuid.UUID, session: Session, channel: CurrentChannel) -> SplitOut:
    return await _out(session, await _mine(session, channel, split_id))


@router.put("/{split_id}/episodes", response_model=SplitOut)
async def set_episodes(
    split_id: uuid.UUID, body: EpisodesIn, session: Session, channel: CurrentChannel
) -> SplitOut:
    """Where the cuts go and what the episodes are called.

    Each cut is moved to the keyframe it will really start on (`snap`), as the screen shows
    it. An episode whose span is unchanged keeps the file already cut for it; one that moved
    loses it, and is cut again.
    """
    split = await _mine(session, channel, split_id)
    if split.state in (SplitState.SCANNING, SplitState.CUTTING):
        raise HTTPException(status.HTTP_409_CONFLICT, "wait until this has finished")
    source = await session.get(Asset, split.source_asset_id)
    duration = (source.duration_ms or 0) if source else 0
    cuts = [snap(int(c), split.keyframes) for c in body.cuts]
    try:
        spans = episodes(cuts, duration)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    had = {(int(e["start_ms"]), int(e["end_ms"])): e.get("asset_id") for e in split.episodes}
    split.episodes = [
        {
            "name": (body.names[i].strip() if i < len(body.names) else "") or default_name(i),
            "start_ms": s.start_ms,
            "end_ms": s.end_ms,
            "asset_id": had.get((s.start_ms, s.end_ms)),
        }
        for i, s in enumerate(spans)
    ]
    cut_all = all(e["asset_id"] for e in split.episodes)
    if split.keyframes or split.pauses:
        split.state = SplitState.DONE if cut_all else SplitState.READY
        split.error = None
    await session.commit()
    await session.refresh(split)
    return await _out(session, split)


@router.post("/{split_id}/cut", response_model=SplitOut, status_code=status.HTTP_202_ACCEPTED)
async def cut_split(split_id: uuid.UUID, session: Session, channel: CurrentChannel) -> SplitOut:
    """Write every episode that is not a file yet."""
    split = await _mine(session, channel, split_id)
    if split.state in (SplitState.SCANNING, SplitState.CUTTING):
        raise HTTPException(status.HTTP_409_CONFLICT, "wait until this has finished")
    if not split.episodes:
        raise HTTPException(status.HTTP_409_CONFLICT, "place the cuts first")
    if all(e.get("asset_id") for e in split.episodes):
        split.state = SplitState.DONE
    else:
        spans = [[int(e["start_ms"]), int(e["end_ms"])] for e in split.episodes]
        split.state = SplitState.CUTTING
        split.error = None
        await Queue(session).enqueue(
            Stage.SPLIT_CUT,
            {"split_id": str(split.id), "spans": spans, "asked": _asked()},
            owner=channel.user_id,
        )
    await session.commit()
    await session.refresh(split)
    return await _out(session, split)


@router.post("/{split_id}/scan", response_model=SplitOut, status_code=status.HTTP_202_ACCEPTED)
async def rescan_split(split_id: uuid.UUID, session: Session, channel: CurrentChannel) -> SplitOut:
    """Measure the video again — the way back from a measurement that failed."""
    split = await _mine(session, channel, split_id)
    if split.state != SplitState.FAILED or split.keyframes:
        raise HTTPException(status.HTTP_409_CONFLICT, "this video has already been measured")
    split.state = SplitState.SCANNING
    split.error = None
    await Queue(session).enqueue(
        Stage.SPLIT_SCAN, {"split_id": str(split.id), "asked": _asked()}, owner=channel.user_id
    )
    await session.commit()
    await session.refresh(split)
    return await _out(session, split)


@router.delete("/{split_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_split(split_id: uuid.UUID, session: Session, channel: CurrentChannel) -> Response:
    """Delete a split, and its files that nothing else uses.

    The long upload and the episodes are most of what a creator stores, and once the split is
    gone nothing would ever list them again — not even deleting the account, which finds files
    through the rows that name them. So they go now, except any a project still uses: an
    episode a dub was started from, or the upload itself made into a project of its own
    (`retention.drop_unused` keeps whatever is still referenced). Freed by a job queued with
    the delete (`stages.drop`), so a long video's episodes do not hold the request.
    """
    split = await _mine(session, channel, split_id)
    #: An episode written after the row has gone would be a file nothing names, for ever.
    if split.state == SplitState.CUTTING:
        raise HTTPException(status.HTTP_409_CONFLICT, "wait until the episodes are cut")
    files = await _files_of(session, split)
    await session.delete(split)
    await drop_later(session, files, why="split")
    await session.commit()
    log.info("split.deleted", split=str(split_id), files=len(files))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _files_of(session: Session, split: Split) -> list[uuid.UUID]:
    """The split's files, each before its light copy — the copy is named in the file's own
    provenance, so it is only unreferenced once the file has gone."""
    ids = [uuid.UUID(str(e["asset_id"])) for e in split.episodes if e.get("asset_id")]
    ids.append(split.source_asset_id)
    rows = {a.id: a for a in await session.scalars(select(Asset).where(Asset.id.in_(ids)))}
    out: list[uuid.UUID] = []
    for aid in ids:
        out.append(aid)
        proxy = (rows[aid].provenance or {}).get("proxy") if aid in rows else None
        if proxy:
            out.append(uuid.UUID(str(proxy)))
    return out
