"""Transcribe and analyze: what a source says, and which moments in it matter.

Listening is two steps in two pools: `prepare_audio` (asr pool) decodes and cuts the
recording — and hears it, when the engine runs on this machine — and `transcribe` (light pool)
waits on the engine that hears it.
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.execution import subtitles
from lumina.execution import transcribe as transcribe_mod
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import (
    Ctx,
    log,
)
from lumina.intelligence import moments as moments_mod
from lumina.intelligence.languages import get_pack
from lumina.transcript import lines as lines_mod
from lumina.transcript import speech
from lumina.transcript.lines import Heard, Segment


async def transcribe(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Speech to timed text — the light pool's half of listening: the pieces `prepare_audio`
    made ready (`payload["audio"]`) sent to a hosted engine, and what it heard made into
    lines.

    Only the recipes that start from existing media need this. Where the narration is our own
    TTS the script is already known, and forced alignment against known text is both cheaper
    and more accurate than transcribing it back — a distinction that matters most in the
    languages where ASR is weakest, which are exactly the ones the language packs target.

    The engine sits behind `Transcriber`; nothing here knows which one is running.
    """
    asset_id = uuid.UUID(payload["asset_id"])
    duration = int(payload.get("duration_ms", 0))
    language = payload.get("language", "en")

    # A file the creator already has beats listening every time: it is exact, it is free, and
    # it works on a server with no speech engine installed — which is the only kind this
    # product has today. Listening is the fallback.
    supplied = payload.get("transcript_asset_id")
    if supplied:
        raw = (await ctx.assets.read(uuid.UUID(str(supplied)))).decode("utf-8", "replace")
        read = subtitles.parse(raw, duration_ms=duration, language=language)
        lines = [
            {"text": x.text, "start_ms": x.start_ms, "duration_ms": x.duration_ms}
            for x in read.segments
        ]
        log.info("stage.transcribe", asset=str(asset_id), lines=len(lines), engine=read.format)
        return {"lines": lines, "engine": read.format, "timed": read.timed}

    prepared: dict[str, Any] = payload.get("audio") or {}
    if "lines" in prepared:
        #: Heard where it was made ready, by an engine that runs on this machine.
        log.info("stage.transcribe", asset=str(asset_id), engine=prepared["engine"])
        return {"lines": prepared["lines"], "engine": prepared["engine"], "timed": True}

    if not prepared.get("pieces"):
        engine = transcribe_mod.transcriber(payload.get("text") or "", language=language)
        if not isinstance(engine, transcribe_mod.EvenSplit):
            raise RuntimeError("the recording was not made ready to hear (listen.prepare_audio)")
        # The split reads no audio, so the bytes are never fetched. Not an optimisation worth
        # skipping: the asset here is the creator's whole upload, and pulling a gigabyte out
        # of storage to ignore it would dominate the runtime of every development run.
        # Its lines are text the creator gave, not speech a model heard, so they are not
        # cleaned as though a model had invented them.
        spread = await engine.hear(Path(), language=language, duration_ms=duration)
        log.info("stage.transcribe", asset=str(asset_id), engine=engine.name)
        return {"lines": _as_lines(spread.lines), "engine": engine.name, "timed": True}

    #: The engine the recording was cut for, not chosen again.
    engine = transcribe_mod.transcriber_named(str(prepared["engine"]))
    with tempfile.TemporaryDirectory(prefix="lumina-asr-") as tmp:
        pieces: list[tuple[Path, int]] = []
        for i, (piece_id, at_ms) in enumerate(prepared["pieces"]):
            path = Path(tmp) / f"piece{i:03d}.wav"
            await ctx.assets.save_to(uuid.UUID(str(piece_id)), path)
            pieces.append((path, int(at_ms)))
        heard = await transcribe_mod.heard_in(
            engine, pieces, language=language, duration_ms=duration
        )
    voice = None
    if prepared.get("voice"):
        frames = await ctx.assets.read(uuid.UUID(str(prepared["voice"])))
        voice = np.frombuffer(frames, dtype=np.uint8).astype(bool)
    segments = _lines_of(heard, voice, language)
    log.info("stage.transcribe", asset=str(asset_id), lines=len(segments), engine=engine.name)
    return {"lines": _as_lines(segments), "engine": engine.name, "timed": True}


async def prepare_audio(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """The upload's speech made ready to hear — the asr pool's half of listening.

    The ffmpeg and the numpy: the video decoded to mono 16 kHz, which is what every ASR model
    wants — or the sound the creator's browser already took out of it (`_speech`); where in
    it someone is speaking, which lines are put onto (`lines.fit`); and the recording cut on
    its pauses into pieces the engine takes (`hearing.cut`), each stored for
    `transcribe` to send from the light pool. An engine that runs on this machine is heard
    here as well, since its work is this pool's too.

    Nothing to make ready for a subtitle file, or where no engine can listen (the even
    split): neither reads the audio, and an hour's upload is not fetched to be ignored.
    """
    if payload.get("transcript_asset_id"):
        return {}
    asset_id = uuid.UUID(payload["asset_id"])
    duration = int(payload.get("duration_ms", 0))
    language = payload.get("language", "en")
    # Language-aware: the pack ranks the engines that can read its script, and the
    # environment says which of those are configured. See `transcribe.transcriber`.
    engine = transcribe_mod.transcriber(payload.get("text") or "", language=language)
    if isinstance(engine, transcribe_mod.EvenSplit):
        return {}

    with tempfile.TemporaryDirectory(prefix="lumina-asr-") as tmp:
        work = Path(tmp)
        audio, wave = await _speech(ctx, payload, asset_id, work)
        #: Loudness, not a neural detector. Silero VAD was tried and measured worse: on the
        #: same dialogue under music and noise it ended subtitles 70-120 ms late, where
        #: loudness landed within 10-30 ms. See `scripts/timing_bench.py`.
        voice = await asyncio.to_thread(speech.speaking, wave) if wave is not None else None

        if engine.hears.runs == "here":
            heard = await transcribe_mod.heard(
                engine, audio, language=language, duration_ms=duration
            )
            lines = _as_lines(_lines_of(heard, voice, language))
            log.info("stage.audio", asset=str(asset_id), engine=engine.name, heard=len(lines))
            return {"engine": engine.name, "lines": lines}

        cut = await asyncio.to_thread(transcribe_mod.cut, engine, audio, work, duration_ms=duration)
        pieces = []
        for i, (piece, at_ms) in enumerate(cut):
            until_ms = cut[i + 1][1] if i + 1 < len(cut) else duration
            stored = await ctx.assets.put_path(
                piece, kind=AssetKind.AUDIO, mime="audio/wav", duration_ms=until_ms - at_ms
            )
            pieces.append([str(stored.id), at_ms])
    frames = None
    if voice is not None:
        frames = await ctx.assets.put_bytes(
            voice.astype(np.uint8).tobytes(),
            kind=AssetKind.DATA,
            mime="application/octet-stream",
        )
    log.info("stage.audio", asset=str(asset_id), engine=engine.name, pieces=len(pieces))
    return {
        "engine": engine.name,
        "pieces": pieces,
        "voice": str(frames.id) if frames is not None else None,
    }


async def _speech(
    ctx: Ctx, payload: dict[str, Any], asset_id: uuid.UUID, work: Path
) -> tuple[Path, np.ndarray | None]:
    """The recording as every model hears it — mono 16 kHz WAV — and its samples.

    The sound the creator's browser took out of the video (`listen_asset_id`) when it is
    there and reads as that: the video is then never fetched or decoded here, and for a task
    that started before its video finished uploading it is all there is. Otherwise, or if it
    does not read, the video decoded with ffmpeg, as it always was.
    """
    sound = payload.get("listen_asset_id")
    if sound:
        given = await ctx.assets.save_to(uuid.UUID(str(sound)), work / "given.wav")
        wave = await asyncio.to_thread(speech.read_wav, given)
        if wave is not None:
            log.info("stage.audio.given", asset=str(asset_id), sound=str(sound))
            return given, wave
        log.warning("stage.audio.given_unreadable", asset=str(asset_id), sound=str(sound))
        if str(sound) == str(asset_id):
            #: Nothing else to decode: the video has not arrived, and this is not a 16 kHz
            #: mono WAV after all.
            raise StepFailedError(
                "The video's sound could not be read. Choose the video again.", status=400
            )
    source = await ctx.assets.save_to(asset_id, work / "source")
    audio = await ffmpeg.extract_audio(source, work / "speech.wav")
    return audio, await asyncio.to_thread(speech.read_wav, audio)


def _lines_of(heard: Heard, voice: np.ndarray | None, language: str) -> list[Segment]:
    """What an engine heard, as subtitle lines: made and cleaned the same whichever engine
    heard (`lines.finish`), then each edge put onto the voice and spaced like subtitles —
    Whisper's whole segments as much as Gemini's word-grouped lines (`lines.fit`)."""
    pack = None if language == transcribe_mod.AUTO else get_pack(language)
    return lines_mod.fit(lines_mod.finish(heard, pack), voice)


def _as_lines(segments: Sequence[Segment]) -> list[dict[str, Any]]:
    return [
        {
            "text": s.text,
            "start_ms": s.start_ms,
            "duration_ms": s.duration_ms,
            #: Only when the engine timed them; see `Scene.words`.
            **({"words": [[w.text, w.start_ms, w.end_ms] for w in s.words]} if s.words else {}),
        }
        for s in segments
    ]


async def analyze(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Find the moments worth posting inside a long video.

    The Clip lane's whole value. Ranking is a judgement, so the score and its reason are
    returned alongside each moment rather than used to silently discard anything — a creator
    who disagrees with the ranking needs to see that it was a guess. See `intelligence.moments`
    for where a moment can be and how they are ranked.
    """
    moments = await moments_mod.find(
        payload.get("lines") or [],
        language=str(payload.get("language") or "en"),
        #: The clip's length, which caps how long one moment may run.
        target_ms=int(payload.get("target_ms") or payload.get("window_ms") or 40_000),
        video_ms=int(payload.get("duration_ms") or 0),
    )
    log.info("stage.analyze", found=len(moments))
    return {"moments": moments}
