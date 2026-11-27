"""Freezes: the finished video stopping on a frame while the creator speaks over it.

Made as the last pass, over the video as it would be without them: each hold cuts the video
at its moment, holds that frame — captions, text and all — for as long as the creator's
voice-over runs, and carries on. Nothing laid out before it has to know: a caption, a text
layer or a blur is where it was in the video it was laid on, and the freeze stops it there.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import structlog

from lumina.execution.compose.ffmpeg.probing import probe
from lumina.execution.compose.ffmpeg.process import run, video_codec

log = structlog.get_logger(__name__)

#: One sound format for every piece joined: `concat` refuses pieces that differ.
_SOUND = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"

#: A hold this close to the start, the end or the hold before it has no frames of its own to
#: stop on: it is moved to the first moment that does.
EDGE_MS = 100


@dataclass(frozen=True, slots=True)
class Hold:
    """A moment the video stops on, in its own time: the frame held for `ms`, `voice` heard."""

    at_ms: int
    ms: int
    voice: Path
    volume: float = 1.0


def placed(holds: Sequence[Hold], total_ms: int) -> list[Hold]:
    """The holds that can be made in a video `total_ms` long, in order: each at least
    `EDGE_MS` from the start, the end and the hold before it; one with no length dropped."""
    out: list[Hold] = []
    for hold in sorted(holds, key=lambda h: h.at_ms):
        if hold.ms <= 0:
            continue
        at = max(hold.at_ms, EDGE_MS, (out[-1].at_ms + EDGE_MS) if out else 0)
        if at > total_ms - EDGE_MS:
            continue
        out.append(Hold(at, hold.ms, hold.voice, hold.volume))
    return out


def graph(holds: Sequence[Hold], *, picture: bool, sound: str = "0:a") -> str:
    """The filter graph: the video cut at each hold, the frame before the cut held for the
    hold's length (`tpad`) with its voice-over as the sound, and everything joined in order.
    Input 0 is the video; input k + 1 is hold k's voice; `sound` is the video's sound — its
    own, or silence made for one that has none."""
    parts: list[str] = []
    joined: list[str] = []
    edges = [0, *[h.at_ms for h in holds]]
    for k, start in enumerate(edges):
        end = edges[k + 1] if k + 1 < len(edges) else None
        span = f"start={start / 1000:.3f}" + (f":end={end / 1000:.3f}" if end is not None else "")
        hold = holds[k] if k < len(holds) else None
        if picture:
            still = f",tpad=stop_mode=clone:stop_duration={hold.ms / 1000:.3f}" if hold else ""
            parts.append(f"[0:v]trim={span},setpts=PTS-STARTPTS{still}[v{k}]")
            joined.append(f"[v{k}]")
        own = f"[{sound}]atrim={span},asetpts=PTS-STARTPTS,{_SOUND}"
        if hold is None:
            parts.append(f"{own}[a{k}]")
        else:
            seconds = f"{hold.ms / 1000:.3f}"
            parts.append(f"{own}[s{k}]")
            parts.append(
                f"[{k + 1}:a]volume={hold.volume:.3f},{_SOUND},apad,atrim=0:{seconds},"
                f"asetpts=PTS-STARTPTS[h{k}]"
            )
            parts.append(f"[s{k}][h{k}]concat=n=2:v=0:a=1[a{k}]")
        joined.append(f"[a{k}]")
    count = len(edges)
    if picture:
        parts.append(f"{''.join(joined)}concat=n={count}:v=1:a=1[vout][aout]")
    else:
        parts.append(f"{''.join(joined)}concat=n={count}:v=0:a=1[aout]")
    return ";".join(parts)


async def with_holds(
    video: Path,
    out: Path,
    holds: Sequence[Hold],
    *,
    total_ms: int,
    bitrate: int | None = None,
    sound_only: bool = False,
) -> Path:
    """`video` with its holds made (`graph`), as `out`; `video` itself when none can be.

    `sound_only` for a browser's export, whose picture is drawn there: the sound alone, with
    the same holds in it, so the two line up (`export_plan.ExportPlan.holds`). A video with no
    sound of its own is given silence to join the holds' sound into.
    """
    made = placed(holds, total_ms)
    if not made:
        return video
    args = ["-i", str(video)]
    for hold in made:
        args += ["-i", str(hold.voice)]
    sound = "0:a"
    if not (await probe(video)).has_audio:
        args += ["-f", "lavfi", "-t", f"{total_ms / 1000:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        sound = f"{len(made) + 1}:a"
    args += ["-filter_complex", graph(made, picture=not sound_only, sound=sound)]
    if sound_only:
        args += ["-map", "[aout]", "-vn"]
    else:
        args += ["-map", "[vout]", "-map", "[aout]", *video_codec(bitrate), "-pix_fmt", "yuv420p"]
    args += ["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    held_ms = sum(h.ms for h in made)
    await run(*args, total_ms=total_ms + held_ms)
    log.info("compose.holds", holds=len(made), held_ms=held_ms, sound_only=sound_only)
    return out
