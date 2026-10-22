"""Text to speech, and the placement of it against a clock.

Dubbing is not narration. Narration is one long read that the picture is then cut to fit;
a dub is the opposite — the picture is fixed, and every line has to land in the window the
original speaker used. So this module does two jobs that are usually one: it synthesizes
each line, and it decides where in the finished track that line sits.

The second job is the one that makes a dub watchable. A translated line is rarely the same
length as the line it replaces — Burmese runs longer than English about as often as it runs
shorter — and a track built by laying the clips end to end drifts further out of sync with
every line, so by the third minute the voice is answering a question nobody has asked yet.
Each clip is therefore placed at its own cue's timestamp, and a clip too long for its window
is gently sped up rather than allowed to run over the next one.

INVARIANT 1 holds here as everywhere: which model speaks a language, what a preview of it
says, and which voices suit it are all read off the language pack, never branched on here.
"""

from __future__ import annotations

import asyncio
import random
import re
import struct
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import structlog

from lumina.config import get_settings
from lumina.domain.voice import Quality, quality_of
from lumina.domain.voice import eleven as eleven_of
from lumina.intelligence.languages import get_pack
from lumina.intelligence.languages.base import Voice
from lumina.platform import gemini

log = structlog.get_logger(__name__)

#: Gemini returns raw little-endian 16-bit mono PCM at this rate. Declared rather than
#: probed because every arithmetic below — offsets, padding, the length of the track — is in
#: samples, and guessing the rate wrong shifts the whole dub rather than failing.
RATE = 24_000
WIDTH = 2

#: How much a line may be sped up to fit its window before we stop trying.
#:
#: Past about 1.5x a voice stops sounding hurried and starts sounding comic, which is worse
#: than a line that runs slightly long — an overrun costs sync, a chipmunk costs the video.
MAX_TEMPO = 1.5

#: How long the ramp to silence is on a line that had to be cut short. Long enough not to
#: click, short enough not to swallow a word.
FADE_MS = 40

#: Lines shorter than their window by less than this are left alone. Re-encoding audio to
#: correct forty milliseconds is audible work for an inaudible gain.
SLACK_MS = 120


class NoVoiceError(RuntimeError):
    """No engine here can speak this language.

    Distinct from a failed request: this is knowable before anything is sent, and the caller
    should say so rather than retry.
    """

    def __init__(self, language: str, *, configured: bool = True) -> None:
        self.language = language
        self.configured = configured
        super().__init__(
            f"no speech engine is configured for {language}"
            if configured
            else "no speech engine is configured"
        )


class EmptyResponseError(RuntimeError):
    """The engine answered without any audio in it.

    Its own type because it is retryable and almost nothing else here is: a bad voice name or
    a malformed request fails the same way every time, and this one succeeds on the next
    attempt.
    """

    def __init__(self, model: str) -> None:
        super().__init__(f"{model} returned no audio")


@dataclass(frozen=True, slots=True)
class Cue:
    """One line, and the moment in the finished video it belongs at."""

    text: str
    start_ms: int
    duration_ms: int


def engine_for(language: str) -> str | None:
    """Which engine speaks this language on this server, or None if none can.

    The pack lists the engines that read it well, best first; the first one with a key here
    wins. Read per call rather than once, so adding a key is a restart and not a migration.
    """
    pack = get_pack(language)
    if not pack.tts.speakable:
        return None
    settings = get_settings()
    keys = {"openai": settings.openai_api_key, "gemini": settings.gemini_api_key}
    return next((e for e in pack.tts.engines if keys.get(e)), None)


def _voices_of(language: str, engine: str) -> tuple[Voice, ...]:
    tts = get_pack(language).tts
    return tts.openai_voices if engine == "openai" else tts.voices


def voices_for(language: str) -> tuple[Voice, ...]:
    """The voices offered for a language, or nothing if it cannot be spoken here.

    Offered even when no key is set — by the pack's preferred engine — so the picker can show
    what the language would sound like; `can_speak` is what says whether it will.
    """
    pack = get_pack(language)
    if not pack.tts.speakable:
        return ()
    return _voices_of(language, engine_for(language) or pack.tts.engines[0])


def eleven_voices_for(language: str) -> tuple[Voice, ...]:
    """The Standard and Premium voices for a language — ElevenLabs's — or nothing when this
    server has no ElevenLabs key or the language is not one anything here can speak."""
    tts = get_pack(language).tts
    if not tts.speakable or not get_settings().elevenlabs_api_key:
        return ()
    return tts.eleven_voices


#: What a creator is told when the month's ElevenLabs allowance is used up. Said the same way
#: by the voice picker, a failed dub and the API's error handling.
ELEVEN_SPENT = (
    "Standard and Premium voices are unavailable until next month's allowance. Choose a Basic "
    "voice to carry on."
)

#: Credits left this month, and when that was asked: `(asked_at, left)`.
_ELEVEN_LEFT: list[Any] = [0.0, None]


async def eleven_left() -> int | None:
    """ElevenLabs credits left this month, or None when that cannot be told.

    Asked at most every five minutes — the picker calls this on every open, and the answer
    moves only as dubs are spoken. None (no key, the service unreachable) is read as "not
    known to be spent": a picker that hides every natural voice because one status request
    failed would be a worse mistake than a dub that fails with the reason.
    """
    key = get_settings().elevenlabs_api_key
    if not key:
        return None
    now = time.monotonic()
    if now - _ELEVEN_LEFT[0] < 300:
        return _ELEVEN_LEFT[1]  # type: ignore[no-any-return]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
            response = await client.get(
                "https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": key}
            )
            response.raise_for_status()
            body = response.json()
        left: int | None = int(body["character_limit"]) - int(body["character_count"])
    except Exception:
        log.warning("speak.eleven_left_unknown", exc_info=True)
        left = None
    _ELEVEN_LEFT[:] = [now, left]
    return left


def can_speak(language: str) -> bool:
    """Whether a dub can actually be spoken in this language on this server.

    Two conditions, and both have to hold: the pack says an engine covers the language, and
    that engine is configured here. Asked as one question because the screen has one thing to
    decide — whether to offer the voice picker at all — and mirrors `transcribe.can_hear`,
    which answers the same shape of question for listening.
    """
    return engine_for(language) is not None


def is_voice(language: str, voice: str, own: str | None = None) -> bool:
    """Whether `voice` names a voice of any engine this language lists.

    Wider than `voices_for` on purpose: a project saved with a Gemini voice before its
    language moved to OpenAI still has a voice — `speaker` carries it across — and refusing
    it would strand every such project with "no voice" it never removed.
    """
    tts = get_pack(language).tts
    if not tts.speakable:
        return False
    #: The creator's own voice, made in Lumina — any language the engine speaks.
    if own is not None and voice == own:
        return True
    if quality_of(voice) is not Quality.BASIC:
        return voice.partition(":")[2] in {v.id for v in tts.eleven_voices}
    named = {v.id for v in tts.voices} | {v.id for v in tts.openai_voices}
    return voice.split(":", 1)[-1] in named


def speaker(language: str, voice: str) -> str:
    """The voice that will actually speak, named so its engine is part of the name.

    Gemini voices keep their bare names, so every line cached before OpenAI existed is still
    found. OpenAI voices are `openai:<name>`. Every cache key is built from this, which is what
    keeps one dub from mixing two engines: lines spoken by Gemini as "Kore" are never reused
    once the language is spoken by OpenAI, because the name being looked up has changed.

    A voice from the other engine is carried across by kind — the n-th female voice becomes
    the n-th female voice — so a project keeps a voice that sounds like what was chosen.

    An ElevenLabs voice is its own engine and is spoken as named: the creator paid for that
    voice at that quality, and there is no other engine to carry it to.
    """
    if quality_of(voice) is not Quality.BASIC:
        return voice
    engine = engine_for(language) or "gemini"
    bare = voice.split(":", 1)[-1]
    tts = get_pack(language).tts
    mine, theirs = (
        (tts.openai_voices, tts.voices) if engine == "openai" else (tts.voices, tts.openai_voices)
    )
    if not any(v.id == bare for v in mine):
        source = next((v for v in theirs if v.id == bare), None)
        if source is not None and mine:
            same = [v for v in theirs if v.gender == source.gender]
            target = [v for v in mine if v.gender == source.gender] or list(mine)
            bare = target[min(same.index(source), len(target) - 1)].id
    return f"openai:{bare}" if engine == "openai" else bare


def sample_text(language: str) -> str:
    """The sentence a voice preview reads, in the language being previewed."""
    return get_pack(language).tts.sample


async def say(text: str, *, language: str, voice: str) -> bytes:
    """One utterance, as raw PCM.

    Returns the samples rather than a file because the caller is assembling a timeline out of
    them and every write to disk in between is a temp file to clean up and a decode to redo.
    """
    named = speaker(language, voice)
    if (spec := eleven_of(named)) is not None:
        model, voice_id = spec
        return await _say_eleven(text, language=language, model=model, voice=voice_id)
    if named.startswith("openai:"):
        return await _say_openai(text, language=language, voice=named.split(":", 1)[1])
    voice = named

    from google.genai import types

    settings = get_settings()
    if not settings.gemini_api_key:
        raise NoVoiceError(language, configured=False)

    pack = get_pack(language)
    if not pack.tts.speakable:
        raise NoVoiceError(language)

    client = gemini.client()
    #: The primary, then whatever the pack says can stand in for it. Quota is counted per
    #: model, so this is a second allowance rather than a second attempt at the same one —
    #: which is the difference between a dub that finishes and one that stops half way with
    #: "that voice could not be prepared".
    chain = (
        pack.tts.models.get("gemini", "gemini-3.1-flash-tts-preview"),
        *pack.tts.alternates,
    )

    exhausted: Exception | None = None
    silent = False
    #: Skip what is known to be out of quota. Without this every line in a dub pays a round
    #: trip to a model that has already refused — thirty-six wasted requests on a thirty-six
    #: line video, each one a chance to be counted against the allowance again.
    usable = [m for m in chain if not _is_spent(m)] or [chain[-1]]
    for model in usable:
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=pack.normalize(text),
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                        )
                    ),
                ),
            )
        except Exception as exc:
            #: Only quota moves us down the chain. A bad voice name or a malformed request
            #: fails identically on every model, and walking the whole list to discover that
            #: turns one clear error into three slow ones.
            if not is_quota(exc):
                raise
            exhausted = exc
            _mark_spent(model, _retry_after(exc) or 60.0)
            if model == usable[-1]:
                break
            log.info(
                "speak.exhausted", model=model, falling_back_to=usable[usable.index(model) + 1]
            )
            continue

        spoken = _audio_of(response)
        if spoken is not None:
            return await as_pcm(spoken)
        #: An answer with no audio in it. Measured on Burmese against the same model and the
        #: same line, this succeeds on the next attempt three times out of three — so it is a
        #: transient, not a refusal, and reporting it as a failure would give up on a line the
        #: engine was perfectly willing to speak.
        log.info("speak.no_audio", model=model, language=language)
        silent = True

    if silent:
        raise EmptyResponseError(chain[0])
    if exhausted is not None:
        raise exhausted
    raise EmptyResponseError(chain[0])


#: ElevenLabs slots, per event loop: a semaphore belongs to the loop it was first used on, and
#: the server has one loop while tests make many.
_ELEVEN_SLOTS: dict[int, asyncio.Semaphore] = {}


def _eleven_slot() -> asyncio.Semaphore:
    """A place in the queue for ElevenLabs, shared by every request on this server.

    Without it a dub asked for all its lines at once: sixty-four requests against a plan that
    takes five, nearly all refused, every refusal retried at the same instant three seconds
    later and refused again, until the dub failed having spoken almost nothing.
    """
    loop = id(asyncio.get_running_loop())
    gate = _ELEVEN_SLOTS.get(loop)
    if gate is None:
        gate = _ELEVEN_SLOTS[loop] = asyncio.Semaphore(
            max(1, get_settings().elevenlabs_concurrency)
        )
    return gate


async def _say_eleven(text: str, *, language: str, model: str, voice: str) -> bytes:
    """One utterance from ElevenLabs, as raw PCM in the same shape Gemini returns.

    `pcm_24000` is 24 kHz, 16-bit, mono — `RATE` and `WIDTH` — and measured at the same
    loudness as Gemini (about -17 LUFS), so unlike OpenAI it needs no lift. The language is
    named rather than detected: a Burmese line with "Like" and "Subscribe" in it must still
    be read as Burmese.
    """
    settings = get_settings()
    if not settings.elevenlabs_api_key:
        raise NoVoiceError(language, configured=False)
    async with (
        _eleven_slot(),
        httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client,
    ):
        response = await client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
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
    if "quota_exceeded" in body:
        #: The month's allowance, not a rate: waiting does not bring it back, so this is not
        #: phrased as a 429 the retry loop would sit on.
        _ELEVEN_LEFT[:] = [time.monotonic(), 0]
        raise RuntimeError(ELEVEN_SPENT)
    if response.status_code == 429:
        #: Too many at once for the plan — gone in a moment. Worded so `_retry_after` reads
        #: a short wait rather than a quota's half minute.
        raise RuntimeError("ElevenLabs speech 429 busy; try again in 2s")
    raise RuntimeError(f"ElevenLabs speech {response.status_code} {body}")


async def _say_openai(text: str, *, language: str, voice: str) -> bytes:
    """One utterance from OpenAI, as raw PCM in the same shape Gemini returns.

    `pcm` is 24 kHz, 16-bit, mono, little-endian — exactly `RATE` and `WIDTH` — so nothing
    downstream knows which engine spoke. Called over plain HTTP, as the hosted Whisper is,
    rather than through another SDK.
    """
    settings = get_settings()
    if not settings.openai_api_key:
        raise NoVoiceError(language, configured=False)
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        response = await client.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json={
                "model": settings.openai_tts_model,
                "voice": voice,
                "input": get_pack(language).normalize(text),
                "response_format": "pcm",
            },
        )
    if response.status_code == 200 and response.content:
        return await _filtered(response.content, OPENAI_LIFT)
    if response.status_code == 200:
        raise EmptyResponseError(settings.openai_tts_model)
    body = response.text[:300]
    if "insufficient_quota" in body:
        #: Out of credit, not out of breath: waiting does not help, and the retry loop must
        #: not read the 429 as a rate limit. Phrased without the status for that reason.
        raise RuntimeError(
            "OpenAI speech: the account has no credit left. Add credit at platform.openai.com."
        )
    raise RuntimeError(f"OpenAI speech {response.status_code} {body}")


def strip_wav(data: bytes) -> bytes | None:
    """The samples inside a WAV file that is already `RATE` Hz, 16-bit mono — or None when the
    data is not such a file. Walks the chunks rather than assuming a 44-byte header."""
    if not data.startswith(b"RIFF") or data[8:12] != b"WAVE":
        return None
    at, rate, channels, bits = 12, 0, 0, 0
    while at + 8 <= len(data):
        kind, size = data[at : at + 4], struct.unpack_from("<I", data, at + 4)[0]
        body = data[at + 8 : at + 8 + size]
        if kind == b"fmt " and len(body) >= 16:
            _, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", body)
        elif kind == b"data":
            return body if (rate, channels, bits) == (RATE, 1, 8 * WIDTH) else None
        at += 8 + size + (size & 1)
    return None


async def as_pcm(data: bytes) -> bytes:
    """Samples as `RATE` Hz 16-bit mono, whatever an engine wrapped them in.

    Newer Gemini speech models answer with a whole WAV file where the earlier ones sent bare
    samples. Treated as samples, its header is forty-four bytes of noise — a click at the
    start of every line, and the whole narration sounding as if it crackled. A file already
    in our format is unwrapped; one in any other is converted.
    """
    if not data.startswith(b"RIFF"):
        return data
    bare = strip_wav(data)
    if bare is not None:
        return bare
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "error",
        "-i",
        "pipe:0",
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(data)
    if proc.returncode != 0:
        raise RuntimeError(
            f"could not read the engine's audio: {err.decode(errors='ignore')[:200]}"
        )
    return out


def _audio_of(response: Any) -> bytes | None:
    """The samples in a response, or None if it carried none.
    Walked rather than indexed. A refusal comes back as a well-formed response with no audio
    in it — `finish_reason` OTHER and an empty `parts` — and `candidates[0].content.parts[0]`
    raises a `TypeError` from inside the SDK on that shape, which reads like a bug in this
    file rather than a line the engine declined to read.
    """
    for candidate in response.candidates or ():
        for part in (candidate.content.parts if candidate.content else None) or ():
            if part.inline_data and part.inline_data.data:
                return bytes(part.inline_data.data)
    return None


async def narrate(
    lines: list[str], *, language: str, voice: str, gap_ms: int = 220
) -> tuple[bytes, list[int]]:
    """Speak lines one after another, and report how long each one took.

    The counterpart to `dub`, and the opposite problem. `dub` is given a clock and has to fit
    speech into it. Here there is no clock until the speech exists: a line is as long as it
    takes to say, and those lengths *become* the cue timings. So this returns the durations
    alongside the audio, because the caller cannot lay out the video without them.

    A short silence follows each line and is counted as part of it, so the cues stay
    contiguous — a caption should still be on screen during the breath after its sentence,
    not blink off into a gap the viewer reads as a glitch.
    """
    if not lines:
        raise ValueError("nothing to narrate")

    pace = _pace_for(language, voice)

    async def one(text: str) -> bytes:
        return await _with_retry(lambda: say(text, language=language, voice=voice), pace)

    clips = await asyncio.gather(*(one(line) for line in lines))

    breath = b"\x00\x00" * _samples(gap_ms)
    track = bytearray()
    spans: list[int] = []
    for clip in clips:
        track += clip + breath
        spans.append(len(clip) // WIDTH * 1000 // RATE + gap_ms)

    log.info("speak.narrate", lines=len(lines), voice=voice, language=language, ms=sum(spans))
    return wav(bytes(track)), spans


async def dub(cues: list[Cue], *, language: str, voice: str, total_ms: int) -> bytes:
    """Every line spoken and placed, returned as one WAV: `lines`, then `place`."""
    if not cues:
        raise ValueError("nothing to say")
    clips = await lines([c.text for c in cues], language=language, voice=voice)
    return await place(cues, clips, total_ms=total_ms, language=language, voice=voice)


async def lines(texts: list[str], *, language: str, voice: str) -> list[bytes]:
    """Each text spoken, as raw PCM, in order — the part that costs quota.

    Apart from `place` so a caller can speak only the lines it has not heard before: a dub
    edited in one line needs one line spoken, not the whole video again.
    """
    #: Paced, not merely bounded. The speech API's quota is counted in *requests per minute*
    #: and the free tier allows ten; a dub is one request per line, so a thirty-six line video
    #: is three and a half times over the limit before the first minute is out. Running four
    #: at a time simply reached the wall sooner — the whole preview failed with "that voice
    #: could not be prepared", which reads as a broken voice rather than as a quota.
    pace = _pace_for(language, voice)

    async def one(text: str) -> bytes:
        return await _with_retry(lambda: say(text, language=language, voice=voice), pace)

    return list(await asyncio.gather(*(one(t) for t in texts)))


async def place(
    cues: list[Cue],
    clips: list[bytes],
    *,
    total_ms: int,
    language: str = "",
    voice: str = "",
    speed: float = 1.0,
    volume: float = 1.0,
) -> bytes:
    """Write each line's speech at its own timestamp into one silent track, as a WAV.

    No quota: the speech is already made. Building the buffer this way rather than with an
    ffmpeg filter graph is not a micro-optimisation: a 274-line video is 274 `adelay` filters
    and one `amix`, which is a command line long enough to hit the argument limit, and the
    arithmetic here is exact — a sample offset is an integer, not a rounded filter argument.

    `speed` is the creator's pace for the whole voice, applied to every line before it is
    fitted to its slot — pitch kept, so faster is not higher. A line that still runs long is
    then sped up further, as before, or faded at the next line.
    """
    if speed != 1.0:
        clips = list(await asyncio.gather(*(_atempo(c, speed) for c in clips)))
    track = bytearray(_samples(total_ms) * WIDTH)
    trimmed = 0

    #: Each line's room is up to where the next one starts, never past it.
    #:
    #: Speeding a clip up is capped at MAX_TEMPO, so a line can still come back longer than
    #: its window. Writing it anyway used to run it into the next line's slot, where the next
    #: clip then overwrote it — two voices colliding, the first cut off mid-word with a click
    #: at the join. A line that will not fit is faded out inside its own window instead: still
    #: a compromise, but one that sounds like a decision rather than a fault.
    for i, (cue, clip) in enumerate(zip(cues, clips, strict=True)):
        #: Room is the distance to the *next line*, not the length of this cue's own window.
        #: The last line has no next line, so it may run on to the end of the video — clamping
        #: it to its cue would cut the closing sentence off for a collision that cannot happen.
        room_ms = (
            cues[i + 1].start_ms - cue.start_ms if i + 1 < len(cues) else total_ms - cue.start_ms
        )
        room_ms = max(0, room_ms)

        fitted = await _fit(clip, room_ms)
        at = _samples(cue.start_ms) * WIDTH
        if at >= len(track):
            continue

        ceiling = min(at + _samples(room_ms) * WIDTH, len(track))
        if at + len(fitted) > ceiling:
            fitted = _faded(fitted[: ceiling - at])
            trimmed += 1

        track[at : at + len(fitted)] = fitted

    log.info("speak.dub", lines=len(cues), voice=voice, language=language, trimmed=trimmed)
    return wav(await _gain(bytes(track), volume))


async def _gain(pcm: bytes, volume: float) -> bytes:
    """The whole voice made louder or quieter — the creator's level for it.

    Through ffmpeg's `volume`, which saturates at full scale when turned up rather than
    wrapping around into noise, and over the finished track in one pass rather than per line.
    """
    if volume == 1.0 or not pcm:
        return pcm
    return await _filtered(pcm, f"volume={max(0.0, volume):.3f}")


#: How much quieter OpenAI speaks than Gemini, measured on the same sentence: -29.5 LUFS
#: against -17.8. Lifted by a fixed amount rather than normalised per line, so the natural
#: rise and fall between lines survives; the limiter keeps a loud syllable from clipping.
OPENAI_LIFT = "volume=11.5dB,alimiter=limit=0.89:level=disabled"


async def _filtered(pcm: bytes, chain: str) -> bytes:
    """Raw speech through an ffmpeg audio filter, same format and same length out."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-filter:a",
        chain,
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate(pcm)
    #: Same length or not at all: a track that came back short would shift every line after.
    return out if proc.returncode == 0 and len(out) == len(pcm) else pcm


#: Models known to be out of quota, and when it is worth asking them again. Per process and
#: deliberately short-lived: the allowance may be per minute or per day and the error does not
#: always say which, so this is a way to stop hammering a closed door rather than a record of
#: when it opens.
_SPENT: dict[str, float] = {}


def _is_spent(model: str) -> bool:
    until = _SPENT.get(model)
    if until is None:
        return False
    if time.monotonic() >= until:
        del _SPENT[model]
        return False
    return True


def _mark_spent(model: str, seconds: float) -> None:
    _SPENT[model] = time.monotonic() + min(max(seconds, 5.0), 120.0)


class _Pace:
    """Lets at most `rpm` calls start in any sixty-second window.

    A sliding window rather than a token bucket because that is what the quota actually is:
    the service counts requests in the last minute, so spacing them evenly would be slower
    than necessary and bursting to the limit and then waiting is exactly right.
    """

    def __init__(self, rpm: int) -> None:
        self.rpm = max(1, rpm)
        self.started: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def wait(self) -> None:
        while True:
            async with self.lock:
                now = time.monotonic()
                while self.started and now - self.started[0] >= 60:
                    self.started.popleft()
                if len(self.started) < self.rpm:
                    self.started.append(now)
                    return
                #: How long until the oldest call falls out of the window.
                sleep_for = 60 - (now - self.started[0]) + 0.05
            await asyncio.sleep(sleep_for)


def _pace_for(language: str, voice: str = "") -> _Pace:
    """The allowance of whichever engine will speak — Gemini's free ten a minute, OpenAI's
    far larger one, or ElevenLabs's. Pacing OpenAI at Gemini's rate would make a forty-line
    dub take four minutes for no reason."""
    settings = get_settings()
    if quality_of(voice) is not Quality.BASIC:
        return _Pace(settings.elevenlabs_rpm)
    rpm = settings.openai_speech_rpm if engine_for(language) == "openai" else settings.speech_rpm
    return _Pace(rpm)


async def _with_retry(call: Callable[[], Awaitable[bytes]], pace: _Pace) -> bytes:
    """One synthesis, waiting its turn and retrying if the service says to.

    Quota is shared with everything else using the same key, so pacing alone cannot guarantee
    a request is allowed — a translation running at the same time can put us over. The service
    says how long to wait when it refuses; that number is used rather than a guess, because
    guessing short means being refused again and guessing long wastes the minute.
    """
    for attempt in range(_RETRIES):
        await pace.wait()
        try:
            return await call()
        except EmptyResponseError:
            #: Measured as transient — see `say`. A short pause rather than the quota's, which
            #: would spend a minute waiting on something that is not a quota problem.
            if attempt == _RETRIES - 1:
                raise
            log.info("speak.retry_empty", attempt=attempt + 1)
            await asyncio.sleep(1.5)
        # Broad on purpose: the SDK raises one class for every HTTP error, so what a failure
        # *is* has to be read off the message either way — see `_retry_after`.
        except Exception as exc:
            after = _retry_after(exc) or _server_wobble(exc)
            if after is None or attempt == _RETRIES - 1:
                raise
            #: Spread out, not all at once: lines refused together and retried after the same
            #: wait were refused together again. Up to half again, at random, and longer each
            #: time.
            after = min(70.0, after * (1 + attempt * 0.5) * random.uniform(1.0, 1.5))
            log.info("speak.throttled", wait_s=round(after, 1), attempt=attempt + 1)
            await asyncio.sleep(after)
    raise RuntimeError("unreachable")


def is_busy(exc: BaseException) -> bool:
    """Whether ElevenLabs turned this away for having too many requests at once — a moment's
    wait, not an allowance used up."""
    return str(exc).startswith("ElevenLabs speech 429")


def is_quota(exc: BaseException) -> bool:
    """Whether this failure was the per-minute request allowance running out.

    Public because the API says something different for it: every other failure is ours to
    explain, and this one is the creator's key to raise.
    """
    return _retry_after(exc) is not None


def _server_wobble(exc: BaseException) -> float | None:
    """A short wait if the service failed on its own account, None otherwise.

    Separate from quota because it means something different and is handled differently: the
    allowance has not been spent, the request simply did not land, and the service's own
    advice is to try again. Seen for real mid-dub — a single 500 with thirty-five lines
    already synthesized would otherwise throw all of them away.
    """
    text = str(exc)
    codes = ("500 INTERNAL", "502 ", "503 ", "504 ", "speech 500", "speech 502", "speech 503")
    return 2.0 if any(code in text for code in codes) else None


def _retry_after(exc: BaseException) -> float | None:
    """Seconds to wait, if this is a rate limit. None if it is any other failure.

    Read out of the message rather than the exception type: the SDK raises one class for every
    4xx, so the status is the only thing that distinguishes "slow down" from "that voice does
    not exist", and retrying the second forever would hang the request.
    """
    text = str(exc)
    if "429" not in text and "RESOURCE_EXHAUSTED" not in text:
        return None
    found = (
        re.search(r"retry in ([0-9.]+)s", text)
        or re.search(r"retryDelay'?: '?([0-9.]+)s", text)
        # OpenAI: "Please try again in 1.234s."
        or re.search(r"try again in ([0-9.]+)s", text)
    )
    return min(float(found.group(1)) + 1 if found else 30.0, 65.0)


#: Enough to ride out a couple of quota windows, and not so many that a genuinely failing
#: request takes minutes to report itself.
_RETRIES = 4


def _faded(pcm: bytes) -> bytes:
    """The same samples with the last few milliseconds ramped to silence.

    Cutting PCM mid-waveform steps the signal to zero in one sample, which is heard as a click
    — and a click at the end of every over-long line is more noticeable than the truncation
    it comes from.
    """
    ramp = min(_samples(FADE_MS), len(pcm) // WIDTH)
    if ramp <= 0:
        return pcm

    out = bytearray(pcm)
    start = len(out) - ramp * WIDTH
    for i in range(ramp):
        at = start + i * WIDTH
        sample = int.from_bytes(out[at : at + WIDTH], "little", signed=True)
        faded = int(sample * (1 - (i + 1) / ramp))
        out[at : at + WIDTH] = faded.to_bytes(WIDTH, "little", signed=True)
    return bytes(out)


async def _fit(pcm: bytes, window_ms: int) -> bytes:
    """Speed a clip up if it overruns its window, within reason.

    Only ever faster, never slower. A line that comes in short leaves a gap, and a gap in a
    dub reads as a pause the speaker took; a line that comes in long talks over the next one,
    which reads as a bug.
    """
    spoken_ms = len(pcm) // WIDTH * 1000 // RATE
    if window_ms <= 0 or spoken_ms <= window_ms + SLACK_MS:
        return pcm

    return await _atempo(pcm, min(spoken_ms / window_ms, MAX_TEMPO))


async def _atempo(pcm: bytes, tempo: float) -> bytes:
    """The same speech at `tempo` times its pace, pitch kept.

    Chained in steps of at most 4x either way. One `atempo` refuses less than half, and far
    above 4x it measures the speech in windows longer than what is left of it: a second of
    speech at 50x came back as nothing at all, where 4x, 4x and 3.125x gives the 20ms asked
    for, near enough. A result with nothing in it is silence, not the line at its old pace.
    """
    if tempo == 1.0 or not pcm:
        return pcm
    steps: list[float] = []
    left = min(max(tempo, 0.01), 100.0)
    while left < 0.5:
        steps.append(0.5)
        left /= 0.5
    while left > 4.0:
        steps.append(4.0)
        left /= 4.0
    steps.append(left)
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-filter:a",
        ",".join(f"atempo={t:.4f}" for t in steps),
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate(pcm)
    #: A failed speed-up returns the original. The line runs long, which is a flaw; losing it
    #: entirely would be a hole in the dub, which is a defect. An empty success is different:
    #: the line was asked to be faster than it is long, and its old pace would be a lie.
    if proc.returncode != 0:
        return pcm
    return out


def _samples(ms: int) -> int:
    return max(0, ms) * RATE // 1000


def wav(pcm: bytes) -> bytes:
    """A RIFF header around the samples. Written here rather than through `wave` because the
    caller wants bytes, and `wave` insists on a file object it can seek."""
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * WIDTH, WIDTH, 8 * WIDTH)
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )
