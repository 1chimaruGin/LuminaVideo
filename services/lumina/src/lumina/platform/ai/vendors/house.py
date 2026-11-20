"""Lumina's own trained voices — `house:m1` and the rest — spoken by our voice server
(`services/voice/server.py`) rather than by a vendor.

Each is a real person's voice, trained with their agreement, and offered to every account
(21 November: "everyone can use them"). `HOUSE_VOICES_FOR` can still narrow that to a list of
accounts; it is "*" unless set. They are spoken at Premium quality and price, like the other
natural voices.

The server holds every voice on one GPU and reads one line at a time, so this engine is asked
one line at a time too. Its answer is a WAV at the model's own rate, which `speak.as_pcm` brings
to the rate every engine is brought to.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Literal

import httpx

from lumina.config import get_settings
from lumina.domain.voice import Quality
from lumina.platform.ai.kinds import Pacing, Speaks
from lumina.platform.ai.speech import (
    EmptyResponseError,
    NoVoiceError,
    SpeechBusyError,
    SpeechFalteredError,
    SpeechRejectedError,
)

#: Long, because the first line after the server starts waits for the model to load (about
#: two and a half minutes measured, 4 November) and a long line is several takes.
TIMEOUT_S = 300.0

#: How long to wait when the server says it is still loading and does not say for how long.
LOADING_WAIT_S = 20.0


@dataclass(frozen=True, slots=True)
class HouseSpeaker:
    """One trained voice: its id on the server, the name it is shown by, and what it speaks."""

    id: str
    name: str
    gender: Literal["female", "male"]
    languages: tuple[str, ...]
    #: What kind of voice, where there is more to say than man or woman.
    note: str = ""


#: The trained voices. Only names and what they speak: the recordings and checkpoints stay
#: with the voice server, outside the repository.
SPEAKERS: tuple[HouseSpeaker, ...] = (
    HouseSpeaker("m1", "M1", "male", ("my",), "Narrator"),
    HouseSpeaker("m2", "M2", "male", ("my",)),
    HouseSpeaker("f1", "F1", "female", ("my",)),
    HouseSpeaker("f2", "F2", "female", ("my",)),
)

PREFIX = "house"


def name_of(speaker: HouseSpeaker) -> str:
    """How a trained voice is named wherever a voice is chosen: `house:m1`."""
    return f"{PREFIX}:{speaker.id}"


def speakers_for(language: str) -> list[HouseSpeaker]:
    return [s for s in SPEAKERS if language in s.languages]


def allowed(email: str | None) -> bool:
    """Whether the account with this email may choose the trained voices."""
    listed = {e.strip().lower() for e in get_settings().house_voices_for.split(",") if e.strip()}
    return "*" in listed or (email is not None and email.strip().lower() in listed)


class HouseVoice:
    """Our trained voices, named `house:<id>`."""

    name = "house"
    speaks: ClassVar[Speaks] = Speaks(names={PREFIX: ("", Quality.PREMIUM)})
    #: A WAV at the model's rate, converted by `speak.as_pcm`.
    container: Literal["pcm", "any"] = "any"
    lift: str | None = None

    def ready(self) -> bool:
        return bool(get_settings().house_voice_url)

    def pacing(self) -> Pacing:
        #: One GPU, one line at a time; the minute's count is never what limits it.
        return Pacing(per_minute=600, at_once=1)

    async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes:
        settings = get_settings()
        if not self.ready():
            raise NoVoiceError(language, configured=False)
        headers = (
            {"Authorization": f"Bearer {settings.house_voice_key}"}
            if settings.house_voice_key
            else {}
        )
        try:
            #: Followed redirects: on Modal a request that outlasts its web timeout (a cold start
            #: loading the model) is answered with a 303 to where the result will be.
            async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=True) as client:
                reply = await client.post(
                    f"{settings.house_voice_url.rstrip('/')}/speak",
                    json={"voice": voice, "text": text, "language": language},
                    headers=headers,
                )
        except httpx.TransportError as exc:
            #: Not running, or dropped mid-line: the server's trouble, asked again shortly.
            raise SpeechFalteredError(self.name, f"{type(exc).__name__} {exc}"[:200]) from exc
        status = reply.status_code
        if status == 503:
            wait = reply.headers.get("Retry-After", "")
            raise SpeechBusyError(
                self.name,
                f"503 {reply.text}"[:200],
                retry_after=float(wait) if wait.isdigit() else LOADING_WAIT_S,
            )
        if status >= 500:
            raise SpeechFalteredError(self.name, f"{status} {reply.text}"[:200])
        if status >= 400:
            #: A voice it does not have, a language that voice was not trained on, a wrong key:
            #: the same answer every time.
            raise SpeechRejectedError(self.name, f"{status} {reply.text}"[:200])
        if not reply.content:
            raise EmptyResponseError(self.name)
        return reply.content


__all__ = ["SPEAKERS", "HouseSpeaker", "HouseVoice", "allowed", "name_of", "speakers_for"]
