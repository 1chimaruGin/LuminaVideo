"""Running ffmpeg: the binary, the codec every encode uses, and an encode's progress."""

from __future__ import annotations

import asyncio
import contextlib
import shutil
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import TYPE_CHECKING

from lumina.config import get_settings
from lumina.domain import errors

if TYPE_CHECKING:
    from lumina.execution.compose.ffmpeg.frame import Size

FPS = 30


class Quality(StrEnum):
    """How much of the picture an export keeps, chosen by the creator at Export."""

    SMALLER = "smaller"
    RECOMMENDED = "recommended"
    BEST = "best"


#: Bits per pixel per frame for each quality — a bitrate, not an x264 `crf`, so the same choice
#: means the same thing to any encoder that might make the file, a browser's (WebCodecs takes a
#: bitrate and has no crf) as much as this one. Measured on 30 s of a 720p drama framed 9:16 on
#: a blurred backdrop at 1080x1920, by SSIM against a lossless encode (21 November):
#:
#:     crf 23 (what this was)  3.7 Mbps  0.9832
#:     0.03                    1.8 Mbps  0.9792
#:     0.05                    3.0 Mbps  0.9820
#:     0.08                    4.8 Mbps  0.9835
#:
#: Recommended is set where crf 23 was. Encode time was the same at every one: the quality
#: decides the size of the file, not how long it takes — that is the picture's size.
BITS_PER_PIXEL: dict[Quality, float] = {
    Quality.SMALLER: 0.03,
    Quality.RECOMMENDED: 0.065,
    Quality.BEST: 0.10,
}


def bitrate_for(size: Size, quality: Quality) -> int:
    """The video bitrate, in bits per second, of an export this size at this quality."""
    return round(size.w * size.h * FPS * BITS_PER_PIXEL[quality])


def video_codec(bitrate: int | None = None) -> list[str]:
    """The encoder settings every render shares.

    With `bitrate`, the finished video's: that average, a peak of half again over a two-second
    buffer — so a fast cut gets the bits it needs without a still one taking the same. Without,
    `crf`: for what is decoded again straight away — a piece, a shot — where only the quality
    matters and nobody downloads the file.

    Measured on a 3:21 720p source scaled to 1080x1920, which is the shape of the real work:

        veryfast crf 20   66.0s   137 MB    (what this was)
        veryfast crf 23   67.7s   102 MB
        superfast crf 20  35.8s   193 MB
        superfast crf 23  34.3s   140 MB    (what this is)

    So: the same file size in a little over half the time. The preset is what buys the speed —
    `crf` barely moves it — and raising `crf` alongside gives the size back that a faster
    preset costs. Quality per bit is slightly lower than `veryfast` at the same size; on video
    every platform re-encodes on upload anyway, that is the right side of the trade.

    Copying the audio instead of re-encoding it saved 0.1s. Not enlarging a 720p source to
    1080p was measured at 14% here first; on a 16-core machine, where x264 rather than decoding
    is the bottleneck, it was 43% (12.2 s a minute against 7.0 s, 21 November) — which is why
    an export is no bigger than its footage (`size_for`).

    Settable, because the right point on this curve depends on hardware nobody has measured yet.
    """
    settings = get_settings()
    rate = (
        [
            "-b:v",
            str(bitrate),
            "-maxrate",
            str(bitrate * 3 // 2),
            "-bufsize",
            str(bitrate * 2),
        ]
        if bitrate
        else ["-crf", str(settings.ffmpeg_crf)]
    )
    return ["-c:v", "libx264", "-preset", settings.ffmpeg_preset, *rate, *threads()]


def threads() -> list[str]:
    """How many cores a video encode may use, for every libx264 encode to carry.

    Nothing by default: x264 takes every core, which is right for one render at a time. With
    two at once (`RENDER_CONCURRENCY`), two encodes each taking every core spend the
    difference switching between them; `FFMPEG_THREADS` at half the cores gives each its own.
    """
    n = get_settings().ffmpeg_threads
    return ["-threads", str(n)] if n > 0 else []


#: Defined in `domain.errors`, so `platform.failures` can read it without importing this.
FfmpegError = errors.FfmpegError


def available() -> bool:
    return shutil.which("ffmpeg") is not None


#: Told how far an encode has got, as a share of its output from 0 to 1.
Progress = Callable[[float], Awaitable[None]]


async def run(*args: str, total_ms: int | None = None, on_progress: Progress | None = None) -> None:
    """Run ffmpeg, quietly, and surface only the tail of stderr on failure.

    With `on_progress` and the output's length, ffmpeg reports how much it has written
    (`-progress pipe:1`), and each whole percent more is passed on — the export's progress is
    almost entirely this one encode, so this is what makes the number move.
    """
    report = on_progress is not None and bool(total_ms)
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        *(["-progress", "pipe:1", "-nostats"] if report else []),
        *args,
        # DEVNULL, not inherited: under a test runner or a daemonised worker, stdin may be a
        # closed or captured pipe, and ffmpeg will block on it forever rather than exiting.
        # `-nostdin` covers ffmpeg's own reads; this covers everything else.
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        err = await _finish(proc, total_ms if report else None, on_progress)
    except BaseException:
        #: Cancelled — a worker stopping for a deploy hands its job back — or failed reading
        #: progress. Left running, the encode carried on beside the one that replaced it: two
        #: full-HD encodes of the same long video, which is how a render box runs out of memory.
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(proc.wait(), timeout=5)
        raise
    if proc.returncode != 0:
        raise FfmpegError(list(args), err.decode("utf-8", "replace"))


async def _finish(
    proc: asyncio.subprocess.Process, total_ms: int | None, on_progress: Progress | None
) -> bytes:
    """Wait for ffmpeg, reporting progress when asked; its stderr."""
    if total_ms is None or on_progress is None:
        _, err = await proc.communicate()
    else:
        assert proc.stdout is not None and proc.stderr is not None

        async def follow(stdout: asyncio.StreamReader) -> None:
            told = -1
            async for raw in stdout:
                key, _, value = raw.decode("ascii", "replace").strip().partition("=")
                #: Microseconds, whatever the `_ms` in the older key's name says.
                if key != "out_time_us" or not value.isdigit():
                    continue
                share = min(1.0, int(value) / 1000 / total_ms)
                if int(share * 100) > told:
                    told = int(share * 100)
                    await on_progress(share)

        #: Both pipes at once: a stderr left unread can fill and stall ffmpeg mid-encode.
        _, err = await asyncio.gather(follow(proc.stdout), proc.stderr.read())
        await proc.wait()
    return err
