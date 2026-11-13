"""Groq: hosted Whisper, for transcription."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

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

    Lines are Whisper's segments — its text and where it breaks — but each starts at its
    first word (`_started`). A segment starts where the one before it ended, pause and all:
    on a Chinese drama its starts were 0.39 s early at the median and over a second early on
    43 of 239 lines, worst on a short reply after a pause ("什么", 5.4 s), and the snap onto
    the voice (`lines.fit`) could not pull them later, since the score under the dialogue
    reads as speech. Its first words landed 0.02 s from Gemini's measured ones, with one line
    in a hundred over 0.3 s out (1111-1902, 13 November). Asked for in the same request, at
    no extra cost. Only the start: the end was not measured, and stays the segment's.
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
                            #: Both: the segments say what is a line, the words when it starts.
                            "timestamp_granularities[]": ["segment", "word"],
                        },
                    )

            reply = await hearing.sent(send, engine=self.label)

        said = reply.json()
        out = [
            _started(seg, said.get("words") or [])
            for seg in said.get("segments", [])
            # The model's own verdict on whether anyone was speaking — Whisper's alone, so read
            # here; what any engine invents is `lines.finish`'s. Over a music bed it runs high
            # while the words still look confident, which is exactly the case a reader cannot
            # tell from a real caption.
            if float(seg.get("no_speech_prob", 0.0)) < NO_SPEECH
        ]
        log.info("transcribe.hosted", engine=self.label, segments=len(out), language=language)
        return Heard(lines=tuple(out))


#: How far before a segment's start its first word may begin and still be its own: the two
#: are rounded separately, to hundredths of a second.
_WORD_SLACK_S = 0.05


def _started(seg: dict[str, Any], words: list[dict[str, Any]]) -> Segment:
    """A Whisper segment as a line that starts at its first word, not at the end of the
    pause before it (see `HostedWhisper`). A segment with no word inside it — a provider that
    ignored the request for words — keeps its own start. Never later than its own end."""
    start = float(seg.get("start", 0))
    end = float(seg.get("end", 0))
    first = next(
        (
            float(w["start"])
            for w in words
            if start - _WORD_SLACK_S <= float(w.get("start", -1)) < end
        ),
        start,
    )
    begin = min(max(first, start), end)
    return Segment(
        text=str(seg.get("text", "")),
        start_ms=round(begin * 1000),
        duration_ms=round((end - begin) * 1000),
    )
