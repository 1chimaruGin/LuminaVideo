"""A long upload measured for cutting, and cut into episodes — see `domain.split`.

Neither step belongs to a recipe: like the editor's light copy (`stages.proxy`) they run beside
the work, cost nothing, and nothing in a project waits on them. Both are at-least-once: a
measured split is not measured again, and an episode already written is not written again.
"""

from __future__ import annotations

import asyncio
import math
import tempfile
import uuid
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import select

from lumina.db.models import Asset, Channel, Split
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.split import (
    DEFAULT_EVERY_MS,
    OUTLINE,
    SplitState,
    default_name,
    episodes,
    pauses_between,
    started_early,
    suggest,
)
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import Ctx, log
from lumina.execution.stages.ingest import wants_proxy
from lumina.queue.queue import Queue
from lumina.transcript import speech

#: Quiet shorter than this is a breath inside a sentence, not a place to end an episode.
PAUSE_MS = 400


async def _split(ctx: Ctx, payload: dict[str, Any]) -> Split | None:
    return await ctx.session.get(Split, uuid.UUID(str(payload["split_id"])))


async def scan(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Where the upload can be cut: the pauses in its speech and its keyframes.

    The speech is found as it is for captions (`transcript.speech`) — by loudness, on the
    16 kHz mono every transcriber takes — so a cut lands where a caption would end.
    """
    split = await _split(ctx, payload)
    if split is None:
        return {"skipped": "gone"}
    if split.state != SplitState.SCANNING:
        return {"state": split.state}
    with tempfile.TemporaryDirectory(prefix="lumina-split-") as tmp:
        work = Path(tmp)
        source = await ctx.assets.save_to(split.source_asset_id, work / "source")
        media = await ffmpeg.probe(source)
        frames = await ffmpeg.keyframes(source)
        pauses: list[list[int]] = []
        outline: list[int] = []
        if media.has_audio:
            audio = await ffmpeg.extract_audio(source, work / "speech.wav")
            wave = await asyncio.to_thread(speech.read_wav, audio)
            if wave is not None:
                outline = await asyncio.to_thread(loudness, wave)
                stretches = await asyncio.to_thread(speech.find_speech, wave)
                pauses = pauses_between(
                    [(s.start_ms, s.end_ms) for s in stretches],
                    media.duration_ms,
                    least_ms=PAUSE_MS,
                )
    split.pauses = pauses
    split.keyframes = frames
    split.loudness = outline
    #: A first suggestion, so the page opens with episodes on it rather than an empty line.
    if not split.episodes:
        cuts = suggest(media.duration_ms, pauses, frames, every_ms=DEFAULT_EVERY_MS)
        split.episodes = [
            {"name": default_name(i), "start_ms": s.start_ms, "end_ms": s.end_ms, "asset_id": None}
            for i, s in enumerate(episodes(cuts, media.duration_ms))
        ]
    split.state = SplitState.READY
    split.error = None
    log.info(
        "stage.split_scan",
        split=str(split.id),
        pauses=len(pauses),
        keyframes=len(frames),
        ms=media.duration_ms,
    )
    return {"pauses": len(pauses), "keyframes": len(frames)}


async def cut(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Each episode not yet written, as a video of its own.

    Written one at a time and recorded as each is done, so a worker that dies halfway resumes
    from the next episode rather than the first. The spans this job was asked for are in its
    payload: if the creator has moved a cut since, the row no longer matches and a newer job
    is on its way, so this one stops rather than write episodes nobody wants.
    """
    split = await _split(ctx, payload)
    if split is None:
        return {"skipped": "gone"}
    asked = [[int(a), int(b)] for a, b in payload.get("spans", [])]
    if asked != [[int(e["start_ms"]), int(e["end_ms"])] for e in split.episodes]:
        return {"skipped": "superseded"}
    written = 0
    with tempfile.TemporaryDirectory(prefix="lumina-split-") as tmp:
        work = Path(tmp)
        source: Path | None = None
        episodes = [dict(e) for e in split.episodes]
        for i, episode in enumerate(episodes):
            if episode.get("asset_id"):
                continue
            if source is None:
                source = await ctx.assets.save_to(split.source_asset_id, work / "source")
            out = await ffmpeg.copy_span(
                source,
                work / f"episode-{i + 1:03d}.mp4",
                start_ms=int(episode["start_ms"]),
                end_ms=int(episode["end_ms"]),
            )
            media = await ffmpeg.probe(out)
            length = int(episode["end_ms"]) - int(episode["start_ms"])
            if started_early(length, media.duration_ms):
                #: Began on a keyframe before its cut, repeating the end of the one before:
                #: this one is cut again exactly, by re-encoding.
                log.warning(
                    "stage.split_cut.early",
                    split=str(split.id),
                    episode=i + 1,
                    early_ms=media.duration_ms - length,
                )
                out = await ffmpeg.exact_span(
                    source,
                    work / f"episode-{i + 1:03d}-exact.mp4",
                    start_ms=int(episode["start_ms"]),
                    end_ms=int(episode["end_ms"]),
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
            #: Where in its upload it came from — not *which* upload: an id in provenance counts
            #: as a reference (`retention.mentioned_anywhere`), and would keep the long original
            #: stored for as long as any one of its episodes is.
            made.provenance = {
                **(made.provenance or {}),
                "cut_from_ms": int(episode["start_ms"]),
                "cut_to_ms": int(episode["end_ms"]),
            }
            await _want_proxy(ctx, made, split)
            episode["asset_id"] = str(made.id)
            #: Recorded now, not at the end: the next episode is minutes of work on a long
            #: file, and this one should survive a worker that dies during it.
            split.episodes = [dict(e) for e in episodes]
            await ctx.session.commit()
            written += 1
    split.state = SplitState.DONE
    split.error = None
    log.info("stage.split_cut", split=str(split.id), written=written, episodes=len(episodes))
    return {"written": written, "episodes": len(episodes)}


async def _want_proxy(ctx: Ctx, asset: Asset, split: Split) -> None:
    """The editor's light copy of an episode, asked for as an upload's is (`stages.proxy`),
    so starting a project from one plays as smoothly as from a fresh upload. In the split's
    creator's line, as the cut that made it was."""
    if (asset.provenance or {}).get("proxy") or not wants_proxy(asset.width, asset.height):
        return
    owner = await ctx.session.scalar(select(Channel.user_id).where(Channel.id == split.channel_id))
    await Queue(ctx.session).enqueue(Stage.PROXY, {"asset_id": str(asset.id)}, owner=owner)


def loudness(wave: np.ndarray, buckets: int = OUTLINE) -> list[int]:
    """The sound's loudness along the video, `buckets` values from 0 to 100, for drawing it
    under the cuts: where people talk, and where it goes quiet.

    The loudest part of each stretch (RMS over 50 ms windows), against the loud end of the
    whole video (its 98th percentile) so one bang does not flatten the rest, then a square root
    so quiet speech still shows.
    """
    window = speech.SAMPLE_RATE // 20
    usable = len(wave) // window * window
    if usable == 0:
        return []
    frames = wave[:usable].astype(np.float32).reshape(-1, window)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    edges = np.linspace(0, len(rms), num=min(buckets, len(rms)) + 1).astype(int)
    peaks = np.array([rms[a:b].max() if b > a else 0.0 for a, b in pairwise(edges)])
    top = float(np.percentile(rms, 98)) or 1.0
    return [min(100, round(100 * math.sqrt(min(1.0, float(v) / top)))) for v in peaks]
