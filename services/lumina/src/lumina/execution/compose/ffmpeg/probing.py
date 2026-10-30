"""What a media file is: its length, size and streams, read with ffprobe."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lumina.execution.compose.ffmpeg.frame import ASPECTS
from lumina.execution.compose.ffmpeg.process import FfmpegError


async def probe_duration_ms(path: Path) -> int:
    """Read a rendered file's real duration, rather than trusting what we asked for."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(path),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    try:
        return round(float(out.decode().strip()) * 1000)
    except ValueError:
        return 0


@dataclass(frozen=True, slots=True)
class Probe:
    """What a source file actually is, as opposed to what the client claimed it was."""

    duration_ms: int
    width: int
    height: int
    has_audio: bool

    @property
    def aspect(self) -> str:
        """The closest delivery aspect. Used to pick a default, never to constrain output —
        one storyboard still produces all three."""
        if not self.height:
            return "9:16"
        ratio = self.width / self.height
        return min(ASPECTS, key=lambda a: abs(ratio - ASPECTS[a].w / ASPECTS[a].h))


async def probe(path: Path) -> Probe:
    """Dimensions, duration and whether there is anything to transcribe.

    Everything downstream sizes itself from these numbers, so they are measured rather than
    taken from the upload's metadata — a client can claim anything, and a mis-stated duration
    silently produces captions that drift further out of sync the longer the video runs.
    """
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,width,height",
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

    data: dict[str, Any] = json.loads(out or b"{}")
    streams: list[dict[str, Any]] = data.get("streams") or []
    video: dict[str, Any] = next((s for s in streams if s.get("codec_type") == "video"), {})

    duration = _ms(data.get("format", {}).get("duration"))
    if not duration:
        # Some containers carry no duration in their header, and every file a browser records
        # is one of them: MediaRecorder writes WebM as a stream, so the field is only known
        # once the file ends and is never written back. Falling through to a decode is the
        # only way to learn the length, and reporting zero would silently mistime everything
        # downstream that sizes itself from it.
        duration = max((_ms(s.get("duration")) for s in streams), default=0)
    if not duration:
        duration = await _decoded_duration_ms(path)

    return Probe(
        duration_ms=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )


def _ms(value: object) -> int:
    """Seconds as a string, in milliseconds. Zero for anything unparseable — including the
    literal "N/A" ffprobe emits when a container does not state a duration."""
    try:
        return round(float(str(value)) * 1000)
    except (TypeError, ValueError):
        return 0


async def _decoded_duration_ms(path: Path) -> int:
    """How long a file really is, by decoding it and discarding the output.

    The expensive answer, so it is only asked when the container did not carry one. `-f null`
    writes nothing; the length comes back on stderr as the last `time=` ffmpeg printed.
    """
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-i",
        str(path),
        "-f",
        "null",
        "-",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()

    found = re.findall(r"time=(\d+):(\d\d):(\d\d(?:\.\d+)?)", err.decode("utf-8", "replace"))
    if not found:
        return 0
    hours, minutes, seconds = found[-1]
    return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)
