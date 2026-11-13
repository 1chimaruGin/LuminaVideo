"""Ingest and proxy: a source brought in, and a small copy made to edit against."""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path
from typing import Any

from lumina.db.models import Asset
from lumina.domain.assets import AssetKind
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import (
    Ctx,
    log,
)


async def ingest(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Take in a file the user already has.

    The entry point for every recipe that starts from existing media rather than from an
    idea — Subtitles only, and Clip my long video. It probes the real duration and dimensions
    rather than trusting what the client claimed, because everything downstream sizes itself
    from those numbers.
    """
    source = Path(payload["path"])
    # Even a stat is blocking, and this runs on the light pool's loop alongside thousands of
    # in-flight provider calls.
    if not await asyncio.to_thread(source.is_file):
        raise ValueError(f"nothing at {source}")

    duration = await ffmpeg.probe_duration_ms(source)
    asset = await ctx.assets.put_path(
        source,
        kind=AssetKind.VIDEO,
        mime=payload.get("mime", "video/mp4"),
        duration_ms=duration,
    )
    log.info("stage.ingest", asset=asset.storage_key, ms=duration)
    return {"asset_id": str(asset.id), "storage_key": asset.storage_key, "duration_ms": duration}


#: The preview copy's short side, in pixels. Sharp enough to judge a caption by on a laptop,
#: and a fraction of a 4K upload's bytes — which is what makes play and scrub instant.
PROXY_SHORT_SIDE = 540

#: Videos with a short side above this get a light copy for the editor; smaller ones already
#: play well as they are. Asked for by an upload (`api.routers.uploads`) and by an episode
#: cut from one (`stages.split`).
PROXY_ABOVE = 720


def wants_proxy(width: int | None, height: int | None) -> bool:
    """Whether a video this size is worth a light copy — see `PROXY_ABOVE`."""
    return min(width or 0, height or 0) > PROXY_ABOVE


async def proxy(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """A light copy of an upload, for the editor to play.

    The creator's file plays as they filmed it — often 1080p or 4K at a high bitrate with a
    keyframe every few seconds — so the editor waited to start, stuttered while scrubbing and
    landed seeks late. The copy is 540p with a keyframe every second and the index at the
    front, so playing starts at once and every seek lands on a nearby frame. Exports never
    use it: they render from the original.

    The copy's id is kept on the original's provenance, which is what the edit's video list
    reads to tell the editor which file to play.
    """
    asset_id = uuid.UUID(str(payload["asset_id"]))
    source_row = await ctx.session.get(Asset, asset_id)
    if source_row is None:
        return {"skipped": "gone"}
    if (source_row.provenance or {}).get("proxy"):
        return {"proxy": source_row.provenance["proxy"]}
    with tempfile.TemporaryDirectory(prefix="lumina-proxy-") as tmp:
        work = Path(tmp)
        source = await ctx.assets.save_to(asset_id, work / "source")
        out = work / "proxy.mp4"
        side = PROXY_SHORT_SIDE
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
            "-vf", f"scale='if(gt(iw,ih),-2,{side})':'if(gt(iw,ih),{side},-2)'",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-g", "30",
            "-keyint_min", "30", "-sc_threshold", "0", *ffmpeg.threads(), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        _, err = await proc.communicate()
        if proc.returncode != 0 or not out.exists():
            raise RuntimeError(f"proxy encode failed: {err.decode('utf-8', 'replace')[-300:]}")
        made = await ctx.assets.put_path(
            out,
            kind=AssetKind.VIDEO,
            mime="video/mp4",
            duration_ms=source_row.duration_ms,
        )
    source_row.provenance = {**(source_row.provenance or {}), "proxy": str(made.id)}
    log.info("stage.proxy", source=str(asset_id), proxy=str(made.id))
    return {"proxy": str(made.id)}
