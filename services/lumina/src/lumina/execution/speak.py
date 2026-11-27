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
import contextlib
import random
import re
import struct
import time
from collections import deque
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import Any

import httpx
import structlog

from lumina.domain.voice import Quality
from lumina.intelligence.languages import get_pack
from lumina.intelligence.languages.base import Voice
from lumina.platform import ai
from lumina.platform.ai import speech as speech_ai
from lumina.platform.ai.vendors import elevenlabs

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

#: The slowest a line is played to fill its window, where the recipe asks for that
#: (`RecipeSpec.fills_windows`). A tenth slower still sounds like the voice taking its time;
#: much past it the voice starts to drawl. What is left of a window after that stays quiet.
MIN_TEMPO = 0.9

#: How long the ramp to silence is on a line that had to be cut short. Long enough not to
#: click, short enough not to swallow a word.
FADE_MS = 40

#: Lines shorter than their window by less than this are left alone. Re-encoding audio to
#: correct forty milliseconds is audible work for an inaudible gain.
SLACK_MS = 120

#: How early a line too long for its room may start, into the quiet after the line before.
#: A voice a few tenths of a second ahead of the mouth reads as natural; sped up or cut, the
#: same line reads as a fault.
LEAD_MS = 300

#: How many lines one track retimes at once when the creator changed the voice's pace. Each
#: is an ffmpeg process: a 274-line dub started 274 together, more than the render pool's
#: one job at a time is meant to take.
RETIME_AT_ONCE = 4


#: Kept under their old names: the API, the stages and the tests ask `speak` for them. They
#: live with the engines now (`platform.ai.speech`), which raise and read them.
NoVoiceError = speech_ai.NoVoiceError
EmptyResponseError = speech_ai.EmptyResponseError
SpeechRefusedError = speech_ai.SpeechRefusedError
SpeechBusyError = speech_ai.SpeechBusyError
SpeechSpentError = speech_ai.SpeechSpentError
SpeechFalteredError = speech_ai.SpeechFalteredError
SpeechRejectedError = speech_ai.SpeechRejectedError
ELEVEN_SPENT = speech_ai.ELEVEN_SPENT
_SPENT = speech_ai.SPENT
_is_spent = speech_ai.is_spent
_mark_spent = speech_ai.mark_spent
eleven_left = elevenlabs.eleven_left


@dataclass(frozen=True, slots=True)
class Cue:
    """One line, and the moment in the finished video it belongs at."""

    text: str
    start_ms: int
    duration_ms: int


def engine_for(language: str) -> str | None:
    """Which engine speaks this language on this server, or None if none can.

    The pack lists the engines that read it well, best first, and `AI_ORDER_SPEECH` can replace
    that list; the first one with a key here wins. Read per call rather than once, so adding a
    key is a restart and not a migration.
    """
    pack = get_pack(language)
    if not pack.tts.speakable:
        return None
    return ai.speech_engine_for(pack.tts.engines)


def _voices_of(language: str, engine: str) -> tuple[Voice, ...]:
    return tuple(get_pack(language).tts.voices.get(engine, ()))


def voices_for(language: str) -> tuple[Voice, ...]:
    """The voices offered for a language, or nothing if it cannot be spoken here.

    Offered even when no key is set — by the pack's preferred engine — so the picker can show
    what the language would sound like; `can_speak` is what says whether it will.
    """
    pack = get_pack(language)
    if not pack.tts.speakable:
        return ()
    return _voices_of(language, engine_for(language) or pack.tts.engines[0])


def natural_voices_for(language: str) -> list[tuple[Quality, str, Voice]]:
    """The Standard and Premium voices for a language: each voice once per quality its engine
    speaks it at, with the name it goes by at that quality — so the picker can switch quality
    and keep who is speaking. Nothing from an engine this server has no key for, or for a
    language nothing here can speak."""
    return _named_voices(language, (Quality.STANDARD, Quality.PREMIUM))


def free_voices_for(language: str) -> list[tuple[Quality, str, Voice]]:
    """The Free voices for a language, by the names they are spoken as — offered beside
    Basic's rather than in their place. Nothing while no Free engine is turned on here."""
    return _named_voices(language, (Quality.FREE,))


def _named_voices(
    language: str, qualities: tuple[Quality, ...]
) -> list[tuple[Quality, str, Voice]]:
    tts = get_pack(language).tts
    if not tts.speakable:
        return []
    out: list[tuple[Quality, str, Voice]] = []
    for quality in qualities:
        for engine in ai.speech_engines(quality):
            if ai.speech_engine(engine).ready():
                out += [
                    (quality, ai.voice_name(engine, v.id, quality), v)
                    for v in _voices_of(language, engine)
                ]
    return out


def voices_like(language: str, voice: str) -> list[Voice]:
    """The language's voices at the quality `voice` speaks at, each by the name it is spoken as
    — so a story whose narrator is a natural voice gives its characters natural voices too,
    never a basic one beside it."""
    quality = ai.voice_quality(voice)
    if quality is Quality.BASIC:
        return list(voices_for(language))
    same = [
        Voice(id=name, character=v.character, gender=v.gender, name=v.name)
        for q, name, v in _named_voices(language, (quality,))
        if q is quality
    ]
    return same or list(voices_for(language))


def can_speak(language: str) -> bool:
    """Whether a dub can actually be spoken in this language on this server.

    Two conditions, and both have to hold: the pack says an engine covers the language, and
    that engine is configured here. Asked as one question because the screen has one thing to
    decide — whether to offer the voice picker at all — and mirrors `transcribe.can_hear`,
    which answers the same shape of question for listening.
    """
    return engine_for(language) is not None


def is_voice(language: str, voice: str, own: Collection[str] = ()) -> bool:
    """Whether `voice` names a voice of any engine this language lists.

    Wider than `voices_for` on purpose: a project saved with a Gemini voice before its
    language moved to OpenAI still has a voice — `speaker` carries it across — and refusing
    it would strand every such project with "no voice" it never removed.
    """
    if not get_pack(language).tts.speakable:
        return False
    #: The creator's own voices — the one made in Lumina, any language the engine speaks, and
    #: the trained voices their account is allowed — as `state.channels.own_voices` lists them.
    if voice in own:
        return True
    engine, voice_id, _model = ai.voice_named(voice)
    if ai.voice_quality(voice) is not Quality.BASIC:
        return voice_id in {v.id for v in _voices_of(language, engine)}
    #: Any Basic engine's: a Basic voice is carried to whichever engine speaks the language.
    return voice_id in {
        v.id for basic in ai.speech_engines(Quality.BASIC) for v in _voices_of(language, basic)
    }


def speaker(language: str, voice: str) -> str:
    """The voice that will actually speak, named so its engine is part of the name.

    Each engine names its voices its own way (`ai.voice_named`): Gemini's keep their bare
    names, so every line cached before a second engine existed is still found; OpenAI's are
    `openai:<name>`. Every cache key is built from this, which is what keeps one dub from
    mixing two engines: lines spoken by Gemini as "Kore" are never reused once the language
    is spoken by OpenAI, because the name being looked up has changed.

    A Basic voice from another engine is carried across by kind — the n-th female voice
    becomes the n-th female voice — so a project keeps a voice that sounds like what was
    chosen.

    A Standard or Premium voice is its own engine's and is spoken as named: the creator paid
    for that voice at that quality, and there is no other engine to carry it to.
    """
    if ai.voice_quality(voice) is not Quality.BASIC:
        return voice
    basics = ai.speech_engines(Quality.BASIC)
    engine = engine_for(language) or basics[0]
    _named_for, bare, _model = ai.voice_named(voice)
    mine = _voices_of(language, engine)
    if not any(v.id == bare for v in mine):
        for other in basics:
            theirs = _voices_of(language, other)
            source = next((v for v in theirs if v.id == bare), None)
            if source is not None and mine:
                same = [v for v in theirs if v.gender == source.gender]
                target = [v for v in mine if v.gender == source.gender] or list(mine)
                bare = target[min(same.index(source), len(target) - 1)].id
                break
    return ai.voice_name(engine, bare)


def engine_speaking(language: str, voice: str | None = None) -> str | None:
    """The engine that will say `language` in `voice` — the language's own engine while no
    voice is chosen — or None when none can. What a recap is written to the pace of."""
    if voice:
        return ai.voice_named(speaker(language, voice))[0]
    return engine_for(language)


def sample_text(language: str) -> str:
    """The sentence a voice preview reads, in the language being previewed."""
    return get_pack(language).tts.sample


async def say(text: str, *, language: str, voice: str) -> bytes:
    """One utterance, as raw PCM.

    Returns the samples rather than a file because the caller is assembling a timeline out of
    them and every write to disk in between is a temp file to clean up and a decode to redo.
    """
    #: A scene with no words is silence, not a request. Gemini answers an empty line with a
    #: 400 or with no audio on every model in the chain, so one blank scene failed the whole
    #: dub as "the voice service did not answer properly".
    if not text.strip():
        return b""
    #: The voice says whose it is, and with which model — see `ai.voice_named`.
    name, voice_id, model = ai.voice_named(speaker(language, voice))
    engine = ai.speech_engine(name)
    async with _place(name, engine.pacing().at_once):
        spoken = await engine.say(text, language=language, voice=voice_id, model=model)
    #: Every engine's audio made the same shape and loudness, so nothing downstream knows which
    #: engine spoke.
    pcm = spoken if engine.container == "pcm" else await as_pcm(spoken)
    return await _filtered(pcm, engine.lift) if engine.lift else pcm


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


def is_mp3(data: bytes) -> bool:
    """Whether these bytes are an MP3: an ID3 tag first, or straight into an MPEG audio frame
    (eleven set bits of frame sync, then layer III)."""
    if data.startswith(b"ID3"):
        return True
    return len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE6) == 0xE2


async def as_pcm(data: bytes) -> bytes:
    """Samples as `RATE` Hz 16-bit mono, whatever an engine wrapped them in.

    Newer Gemini speech models answer with a whole WAV file where the earlier ones sent bare
    samples. Treated as samples, its header is forty-four bytes of noise — a click at the
    start of every line, and the whole narration sounding as if it crackled. A file already
    in our format is unwrapped; one in any other is converted, and so is an MP3 — Edge only
    ever answers in one (`ai.vendors.edge`), and read as samples it is loud static.
    """
    if not (data.startswith(b"RIFF") or is_mp3(data)):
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


#: Told how many of the lines asked for have been spoken so far, and of how many.
Said = Callable[[int, int], Awaitable[None]]


async def lines(
    texts: list[str], *, language: str, voice: str, on_said: Said | None = None
) -> list[bytes]:
    """Each text spoken, as raw PCM, in order — the part that costs quota.

    Apart from `place` so a caller can speak only the lines it has not heard before: a dub
    edited in one line needs one line spoken, not the whole video again. `on_said` hears of
    each line as it is done, in whatever order they finish: a hundred lines at the engine's
    pace is minutes, and the creator waiting should see them go by.
    """
    #: Paced, not merely bounded. The speech API's quota is counted in *requests per minute*
    #: and the free tier allows ten; a dub is one request per line, so a thirty-six line video
    #: is three and a half times over the limit before the first minute is out. Running four
    #: at a time simply reached the wall sooner — the whole preview failed with "that voice
    #: could not be prepared", which reads as a broken voice rather than as a quota.
    pace = _pace_for(language, voice)

    done = 0

    async def one(text: str) -> bytes:
        nonlocal done
        pcm = await _with_retry(lambda: say(text, language=language, voice=voice), pace)
        done += 1
        if on_said is not None:
            await on_said(done, len(texts))
        return pcm

    if on_said is not None:
        await on_said(0, len(texts))
    return list(await asyncio.gather(*(one(t) for t in texts)))


#: Where typed words are split into the lines spoken one by one: at each sentence's end — the
#: Myanmar full stop among them — and at each new line.
_SENTENCE = re.compile(r"(?<=[.!?။\n])\s*")
#: Silence between two sentences of typed words.
SCRIPT_GAP_MS = 250


def sentences(text: str) -> list[str]:
    """Typed words as the lines they are spoken in."""
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


async def script(text: str, *, language: str, voice: str, speed: float = 1.0) -> bytes:
    """Words a creator typed, read aloud as one piece of speech, as raw PCM: sentence by
    sentence with a breath between, at `speed` times the natural pace, pitch kept.

    Sentence by sentence because an engine reads a long paragraph worse than its sentences,
    and some refuse one past a length. Empty when there was nothing in it to say.
    """
    said = await lines(sentences(text), language=language, voice=voice)
    gap = b"\0" * (WIDTH * _samples(SCRIPT_GAP_MS))
    pcm = gap.join(p for p in said if p)
    return await _atempo(pcm, speed) if speed != 1.0 else pcm


async def place(
    cues: list[Cue],
    clips: list[bytes],
    *,
    total_ms: int,
    language: str = "",
    voice: str = "",
    speed: float = 1.0,
    volume: float = 1.0,
    fill: bool = False,
) -> tuple[bytes, list[tuple[int, int]]]:
    """Write each line's speech at its own timestamp into one silent track, as a WAV — and
    say where each line ended up, start and end in milliseconds, for the captions to follow.

    No quota: the speech is already made. Building the buffer this way rather than with an
    ffmpeg filter graph is not a micro-optimisation: a 274-line video is 274 `adelay` filters
    and one `amix`, which is a command line long enough to hit the argument limit, and the
    arithmetic here is exact — a sample offset is an integer, not a rounded filter argument.

    `speed` is the creator's pace for the whole voice, applied to every line alike — pitch
    kept, so faster is not higher. A dub keeps that one pace from the first line to the last
    (`layout`): a line too long for its room starts a little early or moves the next one
    later, and is never sped up — ended early only past `MOST_LATE_MS`. Squeezing each line
    to its slot made a third of a Burmese episode run at up to 1.5x and cut the rest
    mid-word (24 November) — a voice that changes speed from line to line sounds broken,
    where one a beat behind does not.

    With `fill` (`RecipeSpec.fills_windows`), every line is fitted to its window instead:
    short ones slowed toward it as far as `MIN_TEMPO`, long ones sped up as far as
    `MAX_TEMPO` and faded at the next line.

    The lines may come in any order — a caller lists them by their place in the editor,
    and a line added later is listed last wherever it is said — and the spans come back in
    that same order. They are placed in the order they are said: placed in the editor's, a
    line from minute seven listed after the last one was put after the end of the video and
    never heard (26 November).
    """
    said_in = sorted(range(len(cues)), key=lambda i: (cues[i].start_ms, i))
    if said_in != list(range(len(cues))):
        audio, placed = await place(
            [cues[i] for i in said_in],
            [clips[i] for i in said_in],
            total_ms=total_ms,
            language=language,
            voice=voice,
            speed=speed,
            volume=volume,
            fill=fill,
        )
        spans = [(0, 0)] * len(cues)
        for at, i in enumerate(said_in):
            spans[i] = placed[at]
        return audio, spans
    if speed != 1.0:
        #: A few at a time, not every line at once — see `RETIME_AT_ONCE`.
        retiming = asyncio.Semaphore(RETIME_AT_ONCE)

        async def retimed(clip: bytes) -> bytes:
            async with retiming:
                return await _atempo(clip, speed)

        clips = list(await asyncio.gather(*(retimed(c) for c in clips)))
    track = bytearray(_samples(total_ms) * WIDTH)
    if not fill:
        spans, cut, late = _steady(track, cues, clips, total_ms)
        log.info(
            "speak.dub",
            lines=len(cues),
            voice=voice,
            language=language,
            late=late,
            cut=cut,
        )
        return wav(await _gain(bytes(track), volume)), spans
    spans = []
    trimmed = 0
    #: The fit speeds a line up only as far as the pace already chosen leaves: the two used to
    #: multiply, and at 1.2x a line squeezed to fit came out at 1.8x (23 November).
    most = max(1.0, MAX_TEMPO / speed)

    #: Each line's room is up to where the next one starts, never past it.
    #:
    #: Speeding a clip up is capped (`most`), so a line can still come back longer than its
    #: window. Writing it anyway used to run it into the next line's slot, where the next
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
        at = _samples(cue.start_ms) * WIDTH
        if at >= len(track):
            spans.append((cue.start_ms, cue.start_ms))
            continue
        fitted = await _fit(clip, room_ms, fill=fill, most=most)
        ceiling = min(at + _samples(room_ms) * WIDTH, len(track))
        if at + len(fitted) > ceiling:
            fitted = _faded(fitted[: ceiling - at])
            trimmed += 1

        track[at : at + len(fitted)] = fitted
        spans.append((cue.start_ms, cue.start_ms + len(fitted) // WIDTH * 1000 // RATE))

    log.info(
        "speak.dub",
        lines=len(cues),
        voice=voice,
        language=language,
        trimmed=trimmed,
        filled=True,
    )
    return wav(await _gain(bytes(track), volume)), spans


#: The least quiet kept between one line and the next when a long line pushes the next one
#: later: two lines run together with no breath between them sound like one.
GAP_MS = 120

#: A line starting this much after its own moment is counted as late in the log — the sign a
#: line was left too long for its room, which shortening it (`stages.speaking`) is for.
LATE_MS = 400

#: The latest a line may start after its own moment. Past it the line before is ended
#: (faded) to make way: the last resort, for a line nobody could shorten. Without a limit
#: the delay has nowhere to go in fast dialogue — a Burmese episode whose long lines were
#: left as they were drifted 30 s behind the picture on average, 80 s by the end
#: (24 November).
MOST_LATE_MS = 1000


def layout(cues: list[Cue], lengths_ms: list[int], total_ms: int) -> list[tuple[int, int]]:
    """Where each line is said at one steady pace: start and end in milliseconds.

    A line starts at its own moment when it fits before the next line's. One too long starts
    up to `LEAD_MS` early instead, never into the line before it; whatever is still over runs
    on, and the next line waits for it with `GAP_MS` of quiet. The delay is soaked up by the
    next pause long enough to hold it, and is never more than `MOST_LATE_MS`: a line that
    would hold the next one back further is ended there. A line with no speech keeps its
    moment and takes no time.
    """
    spans: list[tuple[int, int]] = []
    free = 0
    spoken = [i for i, length in enumerate(lengths_ms) if length > 0]
    after = {i: spoken[n + 1] for n, i in enumerate(spoken[:-1])}
    for i, (cue, length) in enumerate(zip(cues, lengths_ms, strict=True)):
        if length <= 0:
            spans.append((cue.start_ms, cue.start_ms))
            continue
        next_at = cues[i + 1].start_ms if i + 1 < len(cues) else total_ms
        start = cue.start_ms
        over = length - (next_at - start)
        if over > 0:
            start -= min(LEAD_MS, over)
        start = min(max(start, free, 0), total_ms)
        #: The next line said may start at most `MOST_LATE_MS` after its moment, so this one
        #: ends a breath before that. Moving the next line later is how a creator gives this
        #: one more time to be said in.
        limit = cues[after[i]].start_ms + MOST_LATE_MS - GAP_MS if i in after else total_ms
        end = min(start + length, max(start, limit), total_ms)
        spans.append((start, end))
        free = end + GAP_MS
    return spans


def _steady(
    track: bytearray, cues: list[Cue], clips: list[bytes], total_ms: int
) -> tuple[list[tuple[int, int]], int, int]:
    """Every clip written where `layout` puts it, as it was spoken. Returns the spans, how
    many lines the end of the video cut, and how many start late."""
    lengths = [len(c) // WIDTH * 1000 // RATE for c in clips]
    spans = layout(cues, lengths, total_ms)
    cut = late = 0
    for cue, clip, length, (start, end) in zip(cues, clips, lengths, spans, strict=True):
        if end <= start:
            continue
        at = _samples(start) * WIDTH
        piece = clip[: min(len(clip), _samples(end - start) * WIDTH, len(track) - at)]
        if end - start < length:
            piece = _faded(piece)
            cut += 1
        track[at : at + len(piece)] = piece
        if start - cue.start_ms > LATE_MS:
            late += 1
    return spans, cut, late


async def _gain(pcm: bytes, volume: float) -> bytes:
    """The whole voice made louder or quieter — the creator's level for it.

    Through ffmpeg's `volume`, which saturates at full scale when turned up rather than
    wrapping around into noise, and over the finished track in one pass rather than per line.
    """
    if volume == 1.0 or not pcm:
        return pcm
    return await _filtered(pcm, f"volume={max(0.0, volume):.3f}")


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
    """The allowance of whichever engine will speak, as it declares it (`Pacing`)."""
    name, _voice_id, _model = ai.voice_named(speaker(language, voice))
    return _Pace(ai.speech_engine(name).pacing().per_minute)


#: Places in the queue for each engine that takes only so many requests at once, per event
#: loop: a semaphore belongs to the loop it was first used on, and the server has one loop
#: while tests make many.
_AT_ONCE: dict[tuple[int, str], asyncio.Semaphore] = {}


def _place(engine: str, at_once: int | None) -> contextlib.AbstractAsyncContextManager[Any]:
    """A place in `engine`'s queue, shared by every request on this server — or no queue,
    for an engine only its minute's count limits."""
    if at_once is None:
        return contextlib.nullcontext()
    key = (id(asyncio.get_running_loop()), engine)
    gate = _AT_ONCE.get(key)
    if gate is None:
        gate = _AT_ONCE[key] = asyncio.Semaphore(max(1, at_once))
    return gate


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
        #: Busy: as long as the service says. Faltered — a 5xx, or a dropped connection — the
        #: request did not land and the allowance is untouched: a moment. Seen for real
        #: mid-dub, where a single 500 with thirty-five lines already spoken would otherwise
        #: have thrown them all away. Spent and rejected answer the same way every time, and
        #: go straight up.
        except (SpeechBusyError, SpeechFalteredError, httpx.TransportError) as exc:
            if attempt == _RETRIES - 1:
                raise
            after = exc.retry_after if isinstance(exc, SpeechBusyError) else 2.0
            #: Spread out, not all at once: lines refused together and retried after the same
            #: wait were refused together again. Up to half again, at random, and longer each
            #: time.
            after = min(70.0, after * (1 + attempt * 0.5) * random.uniform(1.0, 1.5))
            log.info(
                "speak.throttled",
                wait_s=round(after, 1),
                attempt=attempt + 1,
                why=type(exc).__name__,
            )
            await asyncio.sleep(after)
    raise RuntimeError("unreachable")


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


async def _fit(pcm: bytes, window_ms: int, *, fill: bool = False, most: float = MAX_TEMPO) -> bytes:
    """Speed a clip up if it overruns its window, within reason (`most`) — and with `fill`,
    slow one that comes in short, within less.

    A line that comes in long talks over the next one, which reads as a bug, so it is always
    sped up. One that comes in short leaves a gap: in a dub that reads as a pause the speaker
    took, and is left; in a recap, which talks over the whole video with the original off, it
    is dead air, so the caller asks for `fill`.
    """
    spoken_ms = len(pcm) // WIDTH * 1000 // RATE
    if window_ms <= 0 or spoken_ms <= 0:
        return pcm
    if spoken_ms > window_ms + SLACK_MS:
        return await _atempo(pcm, min(spoken_ms / window_ms, most))
    if fill and spoken_ms < window_ms - SLACK_MS:
        return await _atempo(pcm, max(spoken_ms / window_ms, MIN_TEMPO))
    return pcm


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
