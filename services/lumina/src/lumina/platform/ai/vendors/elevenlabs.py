"""ElevenLabs: the Standard and Premium voices and their monthly allowance, the creator's own
cloned voice, and Scribe for transcription."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, ClassVar, Literal

import httpx
import structlog

from lumina.config import get_settings
from lumina.domain.voice import ELEVEN
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.hearing import Hears, NoSpeechError, sent
from lumina.platform.ai.kinds import Pacing, Speaks
from lumina.platform.ai.speech import (
    ELEVEN_SPENT,
    EmptyResponseError,
    NoVoiceError,
    SpeechBusyError,
    SpeechFalteredError,
    SpeechRejectedError,
    SpeechSpentError,
)
from lumina.transcript import lines

log = structlog.get_logger(__name__)

API = "https://api.elevenlabs.io/v1"


def has_key() -> bool:
    return bool(get_settings().elevenlabs_api_key)


#: Never asked. Not 0.0: `time.monotonic()` counts from boot, so on a machine booted under five
#: minutes ago a count "asked at 0" still looked fresh and the first ask waited five minutes.
_NEVER = float("-inf")
#: Credits left this month, and when that was asked: `(asked_at, left)`.
_LEFT: list[Any] = [_NEVER, None]


async def eleven_left() -> int | None:
    """ElevenLabs credits left this month, or None when that cannot be told.

    The picker calls this on every open, and the answer moves only as dubs are spoken: it is
    answered at once from the last count, and asked again in the background when that count is
    five minutes old — opening a voice picker waited 1.5 s on ElevenLabs every five minutes
    (8 Nov 2026, "I feel some delay"). None (no key, not asked yet, the service unreachable) is
    read as "not known to be spent": a picker that hides every natural voice because one status
    request failed would be a worse mistake than a dub that fails with the reason.
    """
    key = get_settings().elevenlabs_api_key
    if not key:
        return None
    if time.monotonic() - _LEFT[0] >= LEFT_FRESH_S and _ASKING[0] is None:
        _LEFT[0] = time.monotonic()  # one ask at a time, whoever opens the picker
        task = asyncio.create_task(_ask_left(key))
        _ASKING[0] = task
        task.add_done_callback(lambda _t: _ASKING.__setitem__(0, None))
    return _LEFT[1]  # type: ignore[no-any-return]


#: How long a count of the credits left is used before it is asked again.
LEFT_FRESH_S = 300
#: The ask under way, if one is.
_ASKING: list[asyncio.Task[None] | None] = [None]


async def _ask_left(key: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
            response = await client.get(f"{API}/user/subscription", headers={"xi-api-key": key})
            response.raise_for_status()
            body = response.json()
        left: int | None = int(body["character_limit"]) - int(body["character_count"])
    except Exception:
        log.warning("speak.eleven_left_unknown", exc_info=True)
        left = None
    _LEFT[:] = [time.monotonic(), left]


class ElevenVoice:
    """`pcm_24000` is 24 kHz, 16-bit, mono, and measured at the same loudness as Gemini (about
    -17 LUFS), so unlike OpenAI it needs no lift."""

    name = "eleven"
    #: Standard and Premium: the same voices on two models, `eleven-turbo:<id>` and
    #: `eleven:<id>` (`domain.voice.ELEVEN`).
    speaks: ClassVar[Speaks] = Speaks(
        names={prefix: (model, quality) for quality, (prefix, model) in ELEVEN.items()}
    )
    container: Literal["pcm", "any"] = "pcm"
    lift: str | None = None

    def ready(self) -> bool:
        return has_key()

    def pacing(self) -> Pacing:
        #: A plan takes a handful of requests at once and refuses the rest. Asked for all its
        #: lines together, a dub was refused nearly whole, every refusal retried at the same
        #: instant and refused again, until it failed having spoken almost nothing.
        settings = get_settings()
        return Pacing(
            per_minute=settings.elevenlabs_rpm, at_once=max(1, settings.elevenlabs_concurrency)
        )

    async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes:
        """One utterance. The language is named rather than detected: a Burmese line with
        "Like" and "Subscribe" in it must still be read as Burmese."""
        settings = get_settings()
        if not settings.elevenlabs_api_key:
            raise NoVoiceError(language, configured=False)
        #: Queued by `speak` to as many at once as `pacing` says.
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
            response = await client.post(
                f"{API}/text-to-speech/{voice}",
                params={"output_format": "pcm_24000"},
                headers={"xi-api-key": settings.elevenlabs_api_key},
                json={
                    "text": get_pack(language).normalize(text),
                    "model_id": model,
                    "language_code": language,
                },
            )
        if response.status_code == 200 and response.content:
            return response.content
        if response.status_code == 200:
            raise EmptyResponseError(model)
        body = response.text[:300]
        detail = f"{response.status_code} {body}"
        if "quota_exceeded" in body:
            #: The month's allowance, not a rate: waiting does not bring it back. A price, not
            #: a fault — the creator can choose a Basic voice and carry on.
            _LEFT[:] = [time.monotonic(), 0]
            raise SpeechSpentError(self.name, detail, said=ELEVEN_SPENT, status=402)
        if response.status_code == 429:
            #: Too many at once for the plan — gone in a moment, not a quota's half minute.
            raise SpeechBusyError(self.name, detail, retry_after=3.0)
        if response.status_code >= 500:
            raise SpeechFalteredError(self.name, detail)
        raise SpeechRejectedError(self.name, detail)


class Scribe:
    """ElevenLabs Scribe, for the languages Whisper cannot read.

    It exists in this codebase for one reason: Burmese. Published figures put Whisper past
    80% word error there and Scribe near 3% on FLEURS — and the failure mode of a bad ASR on a
    low-resource language is not silence, it is confident fluent nonsense that nobody in the
    room can check. That is worth paying more per hour for.

    Words come back individually timed, and are handed on as words: grouping them into lines
    is `lines.finish`'s, the same as for every engine that times words.
    """

    name = "scribe"
    #: Ten hours a file, as ElevenLabs's own guides put it (3 GB, far past ten hours of our
    #: 16 kHz WAV) — not confirmed against the API reference. Always told the language here,
    #: though the service can detect it.
    hears: ClassVar[Hears] = Hears(timing="words", detects=False, runs="hosted", longest_s=36_000)

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> lines.Heard:
        import httpx

        settings = get_settings()
        pack = get_pack(language)
        if not settings.elevenlabs_api_key:
            raise NoSpeechError(configured=False)

        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:

            async def send() -> httpx.Response:
                #: Opened for each try: a retried request sends the file from its start.
                with audio.open("rb") as fh:
                    return await client.post(
                        "https://api.elevenlabs.io/v1/speech-to-text",
                        headers={"xi-api-key": settings.elevenlabs_api_key},
                        files={"file": (audio.name, fh, "audio/wav")},
                        data={
                            "model_id": pack.asr.models["scribe"],
                            "language_code": pack.asr.decode.get("language", language),
                            "timestamps_granularity": "word",
                        },
                    )

            reply = await sent(send, engine=self.name)
        words = [w for w in reply.json().get("words", []) if w.get("type") == "word"]

        heard = tuple(lines.words_from(words))
        log.info("transcribe.hosted", engine="scribe", words=len(heard), language=language)
        return lines.Heard(words=heard)


# ------------------------------------------------------------------------- the creator's voice


class CloneError(RuntimeError):
    """The voice could not be made or removed. Worded for the creator."""


async def add_voice(sound: bytes, *, name: str, description: str = "") -> str:
    """A new voice in the account from a prepared MP3 recording. Returns its ElevenLabs id."""
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise CloneError("Voice cloning is not set up on this server.")
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
        response = await client.post(
            f"{API}/voices/add",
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


async def remove_voice(voice_id: str) -> None:
    """Delete a voice from the account. Gone already is fine — the outcome is the same."""
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        return
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        response = await client.delete(
            f"{API}/voices/{voice_id}",
            headers={"xi-api-key": settings.elevenlabs_api_key},
        )
    if response.status_code not in (200, 204, 404):
        log.warning("clone.remove_failed", voice=voice_id, status=response.status_code)
        raise CloneError("Your voice could not be deleted just now. Try again in a minute.")
