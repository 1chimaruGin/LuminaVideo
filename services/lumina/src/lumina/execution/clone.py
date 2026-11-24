"""A creator's own voice, made into one Lumina can speak with.

ElevenLabs' instant voice cloning: a minute or so of someone talking becomes a voice in the
account, spoken at Premium quality like any other ElevenLabs voice — `eleven:<id>`, priced by
`domain.voice` with nothing special-cased. The recording is prepared here (mono, the first
three minutes, a format the API takes) because a phone records whatever it likes: Opus in
WebM from Chrome, AAC in MP4 from Safari, a video from the camera roll.

Deleting is real: the voice is removed from the ElevenLabs account, not merely forgotten here,
because "delete it any time" is the promise the consent screen makes.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import structlog

from lumina.platform.ai.vendors import elevenlabs

log = structlog.get_logger(__name__)

#: The most of a recording sent. Instant cloning gains nothing past a few minutes, and a
#: camera-roll video can be an hour long.
MAX_SECONDS = 180
#: The least it can work from. Shorter clones come back sounding like someone else.
MIN_SECONDS = 30


#: A recording that could not be made into a voice, in words a creator can act on. One class
#: for preparing the recording here and for ElevenLabs refusing it, so a route catches both.
CloneError = elevenlabs.CloneError


async def _ffmpeg(*args: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    return proc.returncode or 0, err.decode("utf-8", "replace")[-400:]


async def _seconds(path: Path) -> float:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    try:
        return float(out.decode().strip() or 0)
    except ValueError:
        return 0.0


async def prepare(source: Path, work: Path) -> tuple[Path, float]:
    """The recording as mono MP3, at most `MAX_SECONDS`, and how long it is."""
    out = work / "voice.mp3"
    code, err = await _ffmpeg(
        "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "44100", "-t", str(MAX_SECONDS),
        "-b:a", "128k", str(out),
    )  # fmt: skip
    if code != 0 or not out.exists():
        log.warning("clone.prepare_failed", error=err)
        raise CloneError("That file has no sound Lumina can read. Try another recording.")
    seconds = await _seconds(out)
    if seconds < MIN_SECONDS:
        raise CloneError(
            f"That recording is {round(seconds)} seconds. A voice needs at least "
            f"{MIN_SECONDS}, and 3 minutes is best."
        )
    return out, seconds


async def make(audio: Path, *, name: str, description: str = "") -> str:
    """A new voice in the account from a prepared recording. Returns its ElevenLabs id."""
    sound = await asyncio.to_thread(audio.read_bytes)
    return await elevenlabs.add_voice(sound, name=name, description=description)


async def remove(voice_id: str) -> None:
    """Delete a voice from the account. Gone already is fine — the outcome is the same."""
    await elevenlabs.remove_voice(voice_id)


def tempdir() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="lumina-clone-")
