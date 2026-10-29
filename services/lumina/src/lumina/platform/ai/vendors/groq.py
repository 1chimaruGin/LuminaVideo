"""Groq: hosted Whisper, for transcription."""

from __future__ import annotations

import asyncio
import itertools
import tempfile
from pathlib import Path

import numpy as np
import structlog

from lumina.config import get_settings
from lumina.intelligence.languages import LanguagePack, get_pack
from lumina.platform.ai.hearing import NoSpeechError
from lumina.transcript.cleanup import NO_SPEECH, collapse_loops, looks_hallucinated
from lumina.transcript.lines import Segment
from lumina.transcript.speech import split_points

log = structlog.get_logger(__name__)


def has_key() -> bool:
    return bool(get_settings().groq_api_key)


#: How much audio goes in one request to a hosted Whisper.
#:
#: Groq caps an upload at 25 MB on the free tier, and mono 16 kHz PCM — what `extract_audio`
#: produces, because it is what every ASR model wants — runs at 1.92 MB a minute. So the wall
#: is about thirteen minutes, and it is not a polite refusal: a larger file returns a 502.
#: Ten minutes leaves room for the container header and for a boundary nudged backwards onto
#: a pause, and stays under the limit on the free tier as well as the paid one.
WHISPER_CHUNK_MS = 10 * 60 * 1000


def _wav_chunks(audio: Path, into: Path) -> list[tuple[Path, int]]:
    """Split a mono 16-bit PCM wav into pieces small enough to send, with their offsets.

    Returns `[(path, offset_ms)]` — one entry, the file itself, when it already fits. The
    offsets are what makes the result usable: each chunk is transcribed as though it began at
    zero, so every timing it reports has to be moved back to where it belongs in the video.
    """
    import wave as wavefile

    try:
        with wavefile.open(str(audio), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate()
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            if frames / rate * 1000 <= WHISPER_CHUNK_MS:
                return [(audio, 0)]
            raw = handle.readframes(frames)
    except (wavefile.Error, EOFError):
        # Not a wav this can parse. Send it whole and let the engine judge it — which is what
        # happened before there was any splitting here. Anything `extract_audio` produced is
        # parseable, so in practice this is a caller that skipped it.
        log.debug("transcribe.chunk.unparseable", audio=audio.name)
        return [(audio, 0)]

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    edges = [0, *split_points(samples, max_ms=WHISPER_CHUNK_MS), samples.size]
    out: list[tuple[Path, int]] = []
    for i, (a, b) in enumerate(itertools.pairwise(edges)):
        if b <= a:
            continue
        piece = into / f"chunk{i:03d}.wav"
        with wavefile.open(str(piece), "wb") as sink:
            sink.setnchannels(1)
            sink.setsampwidth(width)
            sink.setframerate(rate)
            sink.writeframes((samples[a:b] * 32768.0).astype(np.int16).tobytes())
        out.append((piece, round(a / rate * 1000)))
    return out


class HostedWhisper:
    """Whisper, hosted. OpenAI-compatible, so any provider of that shape works.

    Groq by default because the economics are not close: Whisper large-v3-turbo there runs at
    a couple of hundred times real time for about four cents an hour of audio, against roughly
    thirty-six at OpenAI. A forty-minute lecture costs less than three cents and comes back in
    around ten seconds.

    Segment timings rather than word timings on purpose. Whisper's word timestamps are
    interpolated rather than measured and drift on long files; the caption stage re-times
    within a line anyway, from the language pack's reading speed, so asking for a precision
    the model does not have would only be a slower way to get the same answer.
    """

    name = "whisper"
    #: Where, with whose key and which model — all a provider of this shape differs in.
    #: `vendors.openai.OpenAIWhisper` overrides these four and nothing else.
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    label = "groq"

    def _key(self) -> str:
        return get_settings().groq_api_key

    def _model(self, pack: LanguagePack) -> str:
        return pack.asr.models["whisper"]

    async def transcribe(self, audio: Path, *, language: str, duration_ms: int) -> list[Segment]:
        import httpx

        pack = get_pack(language)
        key = self._key()
        if not key:
            raise NoSpeechError(configured=False)

        out: list[Segment] = []
        with tempfile.TemporaryDirectory(prefix="lumina-asr-") as tmp:
            pieces = await asyncio.to_thread(_wav_chunks, audio, Path(tmp))
            async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:
                for piece, offset_ms in pieces:
                    with piece.open("rb") as fh:
                        reply = await client.post(
                            self.url,
                            headers={"Authorization": f"Bearer {key}"},
                            files={"file": (piece.name, fh, "audio/wav")},
                            data={
                                # Named, never guessed. Whisper's own language detection is a
                                # coin toss between Chinese and Japanese on short clips, and
                                # being wrong produces fluent output in the wrong script
                                # rather than an error.
                                "model": self._model(pack),
                                "language": pack.asr.decode.get("language", language),
                                "response_format": "verbose_json",
                                "temperature": "0",
                            },
                        )
                    reply.raise_for_status()
                    out.extend(
                        Segment(
                            text=collapse_loops(str(seg.get("text", "")).strip()),
                            # Back to where it belongs in the video: the engine timed this
                            # chunk from its own zero.
                            start_ms=offset_ms + round(float(seg.get("start", 0)) * 1000),
                            duration_ms=max(
                                200,
                                round(
                                    (float(seg.get("end", 0)) - float(seg.get("start", 0))) * 1000
                                ),
                            ),
                        )
                        for seg in reply.json().get("segments", [])
                        if str(seg.get("text", "")).strip()
                        # The model's own verdict on whether anyone was speaking. Over a music
                        # bed it runs high while the words still look confident, which is
                        # exactly the case a reader cannot tell apart from a real caption.
                        and float(seg.get("no_speech_prob", 0.0)) < NO_SPEECH
                        and not looks_hallucinated(str(seg.get("text", "")))
                    )

        log.info(
            "transcribe.hosted",
            engine=self.label,
            segments=len(out),
            chunks=len(pieces),
            language=language,
        )
        return out
