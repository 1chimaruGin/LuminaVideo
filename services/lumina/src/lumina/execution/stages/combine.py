"""Several videos joined into one new video — see `domain.combine`.

Like a split, this belongs to no recipe: it makes the file a task starts from, costs nothing,
and nothing in a project waits on it. At-least-once: a combine already written is not written
again.
"""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select

from lumina.db.models import Asset, Channel, Combine
from lumina.domain.assets import AssetKind
from lumina.domain.combine import CombineState
from lumina.domain.jobs import Stage
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import Ctx, log
from lumina.execution.stages.ingest import wants_proxy
from lumina.queue.queue import Queue


async def run(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """The parts, in order, written as one video and recorded on the row."""
    combine = await ctx.session.get(Combine, uuid.UUID(str(payload["combine_id"])))
    if combine is None:
        return {"skipped": "gone"}
    if combine.state == CombineState.DONE and combine.asset_id:
        return {"state": combine.state}
    ids = [uuid.UUID(str(p["asset_id"])) for p in combine.parts]
    cuts = [
        (int(p["start_ms"]), int(p["end_ms"])) if p.get("end_ms") is not None else None
        for p in combine.parts
    ]
    with tempfile.TemporaryDirectory(prefix="lumina-combine-") as tmp:
        work = Path(tmp)
        files = [await ctx.assets.save_to(aid, work / f"part-{i:03d}") for i, aid in enumerate(ids)]
        first = await ffmpeg.probe(files[0])
        out, copied = await ffmpeg.combine(
            list(zip(files, cuts, strict=True)),
            work / "combined.mp4",
            size=(ffmpeg.even(first.width), ffmpeg.even(first.height)),
            work=work,
        )
        media = await ffmpeg.probe(out)
        made = await ctx.assets.put_path(
            out,
            kind=AssetKind.VIDEO,
            mime="video/mp4",
            duration_ms=media.duration_ms,
            width=media.width or None,
            height=media.height or None,
        )
    #: How many it was made from — not *which*: an id in provenance counts as a reference
    #: (`retention.mentioned_anywhere`), and the parts are the row's to keep, not the file's.
    made.provenance = {**(made.provenance or {}), "combined_from": len(ids)}
    combine.asset_id = made.id
    combine.state = CombineState.DONE
    combine.error = None
    await _want_proxy(ctx, made, combine)
    log.info(
        "stage.combine",
        combine=str(combine.id),
        parts=len(ids),
        copied=copied,
        ms=media.duration_ms,
    )
    return {"asset_id": str(made.id), "copied": copied}


async def _want_proxy(ctx: Ctx, asset: Asset, combine: Combine) -> None:
    """The editor's light copy, asked for as an upload's is (`stages.proxy`), so a project
    started from the combined video plays as smoothly as from a fresh upload."""
    if (asset.provenance or {}).get("proxy") or not wants_proxy(asset.width, asset.height):
        return
    owner = await ctx.session.scalar(
        select(Channel.user_id).where(Channel.id == combine.channel_id)
    )
    await Queue(ctx.session).enqueue(Stage.PROXY, {"asset_id": str(asset.id)}, owner=owner)
