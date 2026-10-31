"""Groq: hosted Whisper, for transcription."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import structlog

from lumina.config import get_settings
from lumina.intelligence.languages import LanguagePack, get_pack
from lumina.platform.ai import hearing
from lumina.platform.ai.hearing import Hears, NoSpeechError
from lumina.transcript.cleanup import NO_SPEECH
from lumina.transcript.lines import Heard, Segment

log = structlog.get_logger(__name__)


def has_key() -> bool:
    return bool(get_settings().groq_api_key)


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
    #: One language, named, for the whole file. Ten minutes a request: Groq caps an upload at
    #: 25 MB on the free tier, and mono 16 kHz PCM — what `extract_audio` produces, because it
    #: is what every ASR model wants — runs at 1.92 MB a minute. So the wall is about thirteen
    #: minutes, and it is not a polite refusal: a larger file returns a 502. Ten leaves room for
    #: the header, and a longer recording is cut on its pauses (`hearing.heard`).
    hears: ClassVar[Hears] = Hears(timing="lines", detects=False, runs="hosted", longest_s=600)
    #: Where, with whose key and which model — all a provider of this shape differs in.
    #: `vendors.openai.OpenAIWhisper` overrides these four and nothing else.
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    label = "groq"

    def _key(self) -> str:
        return get_settings().groq_api_key

    def _model(self, pack: LanguagePack) -> str:
        return pack.asr.models["whisper"]

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        import httpx

        pack = get_pack(language)
        key = self._key()
        if not key:
            raise NoSpeechError(configured=False)

        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:

            async def send() -> httpx.Response:
                #: Opened for each try: a retried request sends the file from its start.
                with audio.open("rb") as fh:
                    return await client.post(
                        self.url,
                        headers={"Authorization": f"Bearer {key}"},
                        files={"file": (audio.name, fh, "audio/wav")},
                        data={
                            # Named, never guessed. Whisper's own language detection is a coin
                            # toss between Chinese and Japanese on short clips, and being wrong
                            # produces fluent output in the wrong script rather than an error.
                            "model": self._model(pack),
                            "language": pack.asr.decode.get("language", language),
                            "response_format": "verbose_json",
                            "temperature": "0",
                        },
                    )

            reply = await hearing.sent(send, engine=self.label)

        out = [
            Segment(
                text=str(seg.get("text", "")),
                start_ms=round(float(seg.get("start", 0)) * 1000),
                duration_ms=round((float(seg.get("end", 0)) - float(seg.get("start", 0))) * 1000),
            )
            for seg in reply.json().get("segments", [])
            # The model's own verdict on whether anyone was speaking — Whisper's alone, so read
            # here; what any engine invents is `lines.finish`'s. Over a music bed it runs high
            # while the words still look confident, which is exactly the case a reader cannot
            # tell from a real caption.
            if float(seg.get("no_speech_prob", 0.0)) < NO_SPEECH
        ]
        log.info("transcribe.hosted", engine=self.label, segments=len(out), language=language)
        return Heard(lines=tuple(out))
