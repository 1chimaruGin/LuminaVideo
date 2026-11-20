"""Several videos made one file, in order — the combined video (`stages.combine`).

Two ways, chosen by what the videos are:

  - **Copied**, when every one has the same streams: the same codecs, size, frame rate, pixel
    format and sound. Episodes cut from one upload always do (`stages.split` copies them), so
    joining episodes takes seconds however long they are, and loses nothing.
  - **Made alike first**, when they differ — an episode and a clip from a phone. The concat
    demuxer copies rather than converts, and mismatched inputs make a file that plays for some
    viewers and not others (`ffmpeg` package docstring). So each is re-encoded to the first
    one's size, fitted inside it with black bars where its shape differs, at one frame rate and
    one sound format; then they are copied together. Minutes, on a long one.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from lumina.execution.compose.ffmpeg.process import FPS, FfmpegError, run, video_codec

#: What a stream copy needs to match between two files for them to be joined that way.
_VIDEO_KEYS = ("codec_name", "width", "height", "pix_fmt", "r_frame_rate", "time_base")
_AUDIO_KEYS = ("codec_name", "sample_rate", "channels")


async def streams_of(path: Path) -> tuple[Any, ...]:
    """What `path`'s picture and sound streams are, as far as joining by copy cares: two files
    with the same answer can be joined without re-encoding."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type," + ",".join(sorted({*_VIDEO_KEYS, *_AUDIO_KEYS})),
        "-of",
        "json",
        str(path),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise FfmpegError(["ffprobe", str(path)], err.decode("utf-8", "replace"))
    streams: list[dict[str, Any]] = json.loads(out or b"{}").get("streams") or []
    video = [s for s in streams if s.get("codec_type") == "video"][:1]
    audio = [s for s in streams if s.get("codec_type") == "audio"][:1]
    return (
        tuple(str(v.get(k)) for v in video for k in _VIDEO_KEYS),
        tuple(str(a.get(k)) for a in audio for k in _AUDIO_KEYS),
    )


def alike(found: list[tuple[Any, ...]]) -> bool:
    """Whether files with these streams (`streams_of`) can be joined by copy: one picture
    stream each, all the same, and the same sound or none on all of them."""
    return bool(found) and all(f[0] for f in found) and len(set(found)) == 1


#: A part and what it keeps of its file, `(start_ms, end_ms)` — None for the whole of it.
Part = tuple[Path, tuple[int, int] | None]


async def combine(
    parts: list[Part], out: Path, *, size: tuple[int, int], work: Path
) -> tuple[Path, bool]:
    """`parts`, in order, as one video at `out`. Returns the file and whether it was copied
    (True) or the parts were made alike first (False). `size` is what they are made alike to
    — the first part's — when they must be; `work` holds the in-between files.

    A trimmed part is cut exactly where it was trimmed, which a copy cannot do — it starts
    only on a keyframe — so any trim sends every part through `_alike`, the cut made in the
    same encode."""
    found = [await streams_of(p) for p, _ in parts]
    copied = alike(found) and all(cut is None for _, cut in parts)
    joining = [p for p, _ in parts] if copied else [
        await _alike(
            p, work / f"alike-{i:03d}.mp4", size=size, sound=bool(found[i][1]), cut=cut
        )
        for i, (p, cut) in enumerate(parts)
    ]  # fmt: skip
    listing = work / "combine.txt"
    await asyncio.to_thread(
        listing.write_text,
        "".join(f"file '{_quoted(p)}'\n" for p in joining),
        encoding="utf-8",
    )
    await run(
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
        "-map",
        "0:v",
        "-map",
        "0:a?",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(out),
    )
    if await asyncio.to_thread(lambda: not out.exists() or out.stat().st_size == 0):
        raise FfmpegError(["ffmpeg", "concat", str(listing)], "no output written")
    return out, copied


async def _alike(
    source: Path,
    out: Path,
    *,
    size: tuple[int, int],
    sound: bool,
    cut: tuple[int, int] | None = None,
) -> Path:
    """One part re-encoded to the shared format: `size`, fitted inside with black bars,
    `FPS`, and stereo AAC at 48 kHz — a silent track where it has no sound, since a part
    without one cannot be joined to parts with one. With `cut`, only that stretch of it, cut
    exactly: the seek is before the input, and the encode starts on the frame asked for."""
    w, h = size
    fit = (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={FPS}"
    )
    silent = "anullsrc=channel_layout=stereo:sample_rate=48000"
    quiet = [] if sound else ["-f", "lavfi", "-i", silent]
    span = ["-ss", f"{cut[0] / 1000:.3f}", "-t", f"{(cut[1] - cut[0]) / 1000:.3f}"] if cut else []
    await run(
        *span,
        "-i",
        str(source),
        *quiet,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0" if sound else "1:a:0",
        *([] if sound else ["-shortest"]),
        "-vf",
        fit,
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-video_track_timescale",
        "90000",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out),
    )
    if await asyncio.to_thread(lambda: not out.exists() or out.stat().st_size == 0):
        raise FfmpegError(["ffmpeg", "alike", str(source)], "no output written")
    return out


def _quoted(path: Path) -> str:
    """A path as the concat list reads it: a single quote closed, escaped and reopened."""
    return str(path.resolve()).replace("'", "'\\''")


def even(n: int) -> int:
    """`n` rounded down to even, at least 2: x264 with 4:2:0 colour takes only even sizes."""
    return max(2, n - n % 2)
