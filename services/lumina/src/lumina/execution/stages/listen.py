"""Transcribe and analyze: what a source says, and which moments in it matter."""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path
from typing import Any

from lumina.execution import subtitles
from lumina.execution import transcribe as transcribe_mod
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import (
    Ctx,
    log,
)
from lumina.intelligence import moments as moments_mod
from lumina.transcript import lines as lines_mod
from lumina.transcript import speech


async def transcribe(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Speech to timed text.

    Only the recipes that start from existing media need this. Where the narration is our own
    TTS the script is already known, and forced alignment against known text is both cheaper
    and more accurate than transcribing it back — a distinction that matters most in the
    languages where ASR is weakest, which are exactly the ones the language packs target.

    The engine sits behind `Transcriber`; nothing here knows which one is running. Audio is
    extracted to mono 16 kHz first because that is what every ASR model wants, it is the same
    conversion for all of them, and doing it once means a re-transcribe never re-decodes the
    video.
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

    # Language-aware: the pack ranks the engines that can read its script, and the
    # environment says which of those are configured. See `transcribe.transcriber`.
    engine = transcribe_mod.transcriber(payload.get("text") or "", language=language)

    if isinstance(engine, transcribe_mod.EvenSplit):
        # The split reads no audio, so the bytes are never fetched. Not an optimisation worth
        # skipping: the asset here is the creator's whole upload, and pulling a gigabyte out
        # of storage to ignore it would dominate the runtime of every development run.
        segments = await engine.transcribe(Path(), language=language, duration_ms=duration)
    else:
        with tempfile.TemporaryDirectory(prefix="lumina-asr-") as tmp:
            work = Path(tmp)
            source = work / "source"
            await ctx.assets.save_to(asset_id, source)
            audio = await ffmpeg.extract_audio(source, work / "speech.wav")
            segments = await engine.transcribe(audio, language=language, duration_ms=duration)
            # Every engine's edges onto the voice and spaced like subtitles — Whisper's whole
            # segments as much as Gemini's word-grouped lines. See `transcript/lines.py`.
            wave = await asyncio.to_thread(speech.read_wav, audio)
            #: Loudness, not a neural detector. Silero VAD was tried and measured worse: on
            #: the same dialogue under music and noise it ended subtitles 70-120 ms late,
            #: where loudness landed within 10-30 ms. See `scripts/timing_bench.py`.
            voice = await asyncio.to_thread(speech.speaking, wave) if wave is not None else None
            segments = lines_mod.fit(segments, voice)

    lines = [
        {
            "text": s.text,
            "start_ms": s.start_ms,
            "duration_ms": s.duration_ms,
            #: Only when the engine timed them; see `Scene.words`.
            **({"words": [[w.text, w.start_ms, w.end_ms] for w in s.words]} if s.words else {}),
        }
        for s in segments
    ]
    log.info("stage.transcribe", asset=str(asset_id), lines=len(lines), engine=engine.name)
    return {"lines": lines, "engine": engine.name, "timed": True}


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
