"""The transcription engines that run on this machine: Whisper (faster-whisper), Seamless,
and the even split that spreads known text over a recording when nothing can listen."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import ClassVar

import structlog

from lumina.config import get_settings
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.hearing import Hears, NoSpeechError
from lumina.transcript.lines import Heard, Segment

log = structlog.get_logger(__name__)


class EvenSplit:
    """The no-engine fallback.

    Distributes text it was given across the duration. Given nothing it returns **nothing** —
    not a segment reading "No speech detected", which was the old behaviour and was worse than
    it looks: that string is not empty, so every check for "did we get anything" passed, and it
    became the script. One upload produced a 300-second scene whose narration was the words
    "No speech detected", padded out with filler.

    An empty result is a state the caller has to handle. A plausible-looking sentence is a
    fabrication that travels all the way to the rendered video.
    """

    name = "even-split"
    #: Hears nothing: the times are the text's share of the file.
    hears: ClassVar[Hears] = Hears(timing="guessed", detects=False, runs="here")

    def __init__(self, known_text: str = "") -> None:
        self._text = known_text

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        sentences = [s.strip() for s in self._text.replace("\n", " ").split(".") if s.strip()]
        if not sentences:
            return Heard()

        # Weighted by length rather than split evenly: an even split visibly lags on a long
        # sentence, and a caption drifting out of sync is the first thing anyone notices.
        total = sum(len(s) for s in sentences)
        out: list[Segment] = []
        at = 0
        for s in sentences:
            share = round(duration_ms * len(s) / total) if total and duration_ms else 2500
            out.append(Segment(f"{s}.", at, max(600, share)))
            at += max(600, share)
        return Heard(lines=tuple(out))


class LocalWhisper:
    """faster-whisper, on the render pool.

    Model id and decode parameters come from the language pack, not from here — reading speed,
    script and the right beam width all vary by language, and hardcoding one engine's defaults
    is exactly the leak `LanguagePack` exists to prevent.

    Loaded lazily and once. The model is hundreds of megabytes and takes seconds to bring up;
    doing that per job would dominate the runtime of a short clip.
    """

    name = "faster-whisper"
    hears: ClassVar[Hears] = Hears(timing="lines", detects=False, runs="here")
    _model: object | None = None

    def __init__(self, compute_type: str = "int8") -> None:
        self._compute_type = compute_type

    def _load(self, model_id: str) -> object:
        if LocalWhisper._model is None:
            from faster_whisper import WhisperModel  # imported here: optional dependency

            LocalWhisper._model = WhisperModel(model_id, compute_type=self._compute_type)
            log.info("transcribe.model.loaded", model=model_id)
        return LocalWhisper._model

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        pack = get_pack(language)
        # Decoding is CPU-bound and blocking. This runs on the render pool, whose whole job is
        # work like this, but it still must not sit on the event loop.
        # The local runner takes a faster-whisper size, not whatever model the language's
        # preferred engine uses — a language that prefers Scribe would otherwise ask
        # faster-whisper to load "scribe_v1". A language with no Whisper model named has none
        # for a reason, and gets refused rather than transcribed by an engine that cannot
        # read it.
        wanted = pack.asr.models.get("whisper")
        if wanted is None:
            raise NoSpeechError(configured=False)
        return await asyncio.to_thread(self._run, audio, _local_size(wanted), language)

    def _run(self, audio: Path, model_id: str, language: str) -> Heard:
        model = self._load(model_id)
        segments, _info = model.transcribe(  # type: ignore[attr-defined]
            str(audio),
            language=language.split("-")[0],
            vad_filter=True,  # drops silence, which otherwise becomes empty caption states
            word_timestamps=False,
        )
        out: list[Segment] = []
        for seg in segments:
            start = round(seg.start * 1000)
            out.append(Segment(seg.text, start, round(seg.end * 1000) - start))
        log.info("transcribe.whisper", segments=len(out), model=model_id)
        return Heard(lines=tuple(out))


#: Hosted Whisper names its models the way OpenAI does; faster-whisper wants a bare size.
_LOCAL_SIZES = {"whisper-large-v3-turbo": "large-v3", "whisper-large-v3": "large-v3"}


def _local_size(model: str) -> str:
    return _LOCAL_SIZES.get(model, model)


#: Resolved at import, not per call: `Path.resolve` touches the filesystem, and doing that
#: inside a coroutine is the habit that matters for real in a worker.
#: `parents[5]` is `services/lumina`, from `src/lumina/platform/ai/vendors/`.
_WORKER = Path(__file__).resolve().parents[5] / "scripts" / "seamless_worker.py"


class Seamless:
    """SeamlessM4T v2, out of process.

    Meta's open model, and the reason it earns a slot is Burmese: every hosted option is
    either untested on it or reports a figure that is not comparable to any other figure, and
    a model that runs here is a model that can be measured on real audio.

    Two consequences it does not hide:

    *It runs in another interpreter.* torch and the CUDA build live in a conda environment;
    the service does not. So this shells out to `scripts/seamless_worker.py` and speaks JSON
    over a pipe, which keeps a nine-gigabyte dependency out of the API image.

    One process per call, which costs about seven seconds of torch import and model load each
    time. That is the right trade for a subtitle job — one call per video, against a worker
    that would otherwise hold nine gigabytes of VRAM between jobs — but it is why the bench
    reports ten seconds for a four-second clip whose inference took under two.

    *It has no timestamps.* Seamless is sequence-to-sequence — it returns a sentence, not an
    alignment. The worker therefore splits the audio on silence and gives each stretch of
    speech the times it actually occupies. The captions land where someone is speaking, which
    is true, rather than at offsets computed from character counts, which would not be.
    """

    name = "seamless"
    #: Sentences with no times; the worker times the stretches of speech it splits on.
    hears: ClassVar[Hears] = Hears(timing="stretches", detects=False, runs="here")

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        settings = get_settings()
        if not (settings.seamless_model_dir and settings.seamless_python):
            raise NoSpeechError(configured=False)

        job = json.dumps(
            {
                "model_dir": settings.seamless_model_dir,
                "audio": str(audio),
                "language": language,
            }
        )

        process = await asyncio.create_subprocess_exec(
            settings.seamless_python,
            str(_WORKER),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate(job.encode())
        if process.returncode != 0:
            # The worker's own last line, not a generic failure: it is usually a missing
            # weight file or a CUDA mismatch, and both are fixed by reading it.
            tail = err.decode(errors="replace").strip().splitlines()[-1:] or ["no output"]
            raise RuntimeError(f"seamless worker failed: {tail[0][:200]}")

        body = json.loads(out.decode().strip().splitlines()[-1])
        if "error" in body:
            raise RuntimeError(f"seamless: {body['error']}")

        segments = [
            Segment(
                text=str(seg["text"]),
                start_ms=int(seg["start_ms"]),
                duration_ms=int(seg["duration_ms"]),
            )
            for seg in body.get("segments", [])
        ]
        log.info(
            "transcribe.local",
            engine="seamless",
            segments=len(segments),
            language=language,
            device=body.get("device"),
        )
        return Heard(lines=tuple(segments))
