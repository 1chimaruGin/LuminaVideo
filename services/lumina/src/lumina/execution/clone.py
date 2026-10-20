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

import httpx
import structlog

from lumina.config import get_settings

log = structlog.get_logger(__name__)

#: The most of a recording sent. Instant cloning gains nothing past a few minutes, and a
#: camera-roll video can be an hour long.
MAX_SECONDS = 180
#: The least it can work from. Shorter clones come back sounding like someone else.
MIN_SECONDS = 20


class CloneError(RuntimeError):
    """A recording that could not be made into a voice, in words a creator can act on."""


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
            f"{MIN_SECONDS} — a minute is best."
        )
    return out, seconds


async def make(audio: Path, *, name: str, description: str = "") -> str:
    """A new voice in the account from a prepared recording. Returns its ElevenLabs id."""
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise CloneError("Voice cloning is not set up on this server.")
    sound = await asyncio.to_thread(audio.read_bytes)
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        response = await client.post(
            "https://api.elevenlabs.io/v1/voices/add",
            headers={"xi-api-key": settings.elevenlabs_api_key},
            data={
                "name": name[:100],
                "description": description[:500],
                "remove_background_noise": "true",
            },
            files={"files": ("voice.mp3", sound, "audio/mpeg")},
        )
    if response.status_code == 200:
        voice_id = str(response.json().get("voice_id") or "")
        if voice_id:
            log.info("clone.made", voice=voice_id)
            return voice_id
    body = response.text[:300]
    log.warning("clone.refused", status=response.status_code, body=body)
    if "voice_limit" in body or "too_many_voices" in body:
        raise CloneError("The voice library is full right now. Try again later.")
    if response.status_code in (401, 403):
        raise CloneError("Voice cloning is not available on this server's plan.")
    raise CloneError("That recording could not be made into a voice. Try again in a minute.")


async def remove(voice_id: str) -> None:
    """Delete a voice from the account. Gone already is fine — the outcome is the same."""
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        return
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        response = await client.delete(
            f"https://api.elevenlabs.io/v1/voices/{voice_id}",
            headers={"xi-api-key": settings.elevenlabs_api_key},
        )
    if response.status_code not in (200, 204, 404):
        log.warning("clone.remove_failed", voice=voice_id, status=response.status_code)
        raise CloneError("Your voice could not be deleted just now. Try again in a minute.")


def tempdir() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="lumina-clone-")
