"""What every speech engine shares: its errors — each kind of refusal a type of its own — and
how an SDK's error is read as one.

Here rather than in `execution.speak` because the vendor engines raise these, and `speak` is
what calls the engines. Every engine says *which* no it got as one of the four refusals below,
so the retry in `speak` and the wording in `platform.failures` read a type, not a message: they
used to match "OpenAI speech 429" and "ElevenLabs speech 5" by their opening words.
"""

from __future__ import annotations

import re
import time
from typing import ClassVar

from lumina.domain.errors import VOICE_ALLOWANCE
from lumina.platform.ai import limits

#: What a creator reads when the voice service is busy, failing, or out of what it can spend
#: for a while — none of it theirs to fix but the waiting.
BUSY = "The voice service is busy right now. Nothing was charged — try again in a minute."
FALTERED = "The voice service did not answer properly. Try again."
UNAVAILABLE = "The voice service is not available right now. We are on it — try again later."


class SpeechRefusedError(RuntimeError):
    """A speech engine said no to a line — and which kind of no, as a type.

    Carries the sentence a creator reads (`said`) and the status a request that met it answers
    with; the engine's own words (`detail`) go to the log, never to the screen.
    """

    status: ClassVar[int] = 502

    def __init__(self, engine: str, detail: str, *, said: str = FALTERED) -> None:
        super().__init__(f"{engine} speech: {detail}"[:400])
        self.engine = engine
        self.detail = detail
        self.said = said


class SpeechBusyError(SpeechRefusedError):
    """Too many requests for now — a per-minute allowance, or too many at once. Waited out
    for as long as the service says (`retry_after`), then asked again."""

    status = 503

    def __init__(self, engine: str, detail: str, *, retry_after: float, said: str = BUSY) -> None:
        super().__init__(engine, detail, said=said)
        self.retry_after = retry_after


class SpeechSpentError(SpeechRefusedError):
    """What the account can spend is used up — a month's allowance, a balance at zero, a
    day's quota. Waiting does not bring it back, so it is never asked again."""

    status = 503

    def __init__(
        self, engine: str, detail: str, *, said: str = UNAVAILABLE, status: int = 503
    ) -> None:
        super().__init__(engine, detail, said=said)
        self.status = status  # type: ignore[misc]


class SpeechFalteredError(SpeechRefusedError):
    """The engine failed on its own account — a 5xx. The allowance is untouched and the
    request did not land: asked again shortly."""


class SpeechRejectedError(SpeechRefusedError):
    """The request itself was refused — a voice that does not exist, a bad key. It fails the
    same way every time, and is never asked again."""


def refusal(
    engine: str, exc: BaseException, *, busy_said: str = VOICE_ALLOWANCE
) -> SpeechRefusedError | None:
    """An SDK's error as the refusal it is, or None for one that is not a refusal at all — a
    dropped connection, which the job's own retry is for.

    Read off the status where the SDK gives one, and its message where it does not: the SDK
    raises one class for every 4xx, so the status is what tells "slow down" from "that voice
    does not exist". A 429 that names a day's quota or a spend cap is spent, not busy.
    """
    text = str(exc)
    status = limits.status_of(exc)
    if status is None and (lead := re.match(r"\s*(\d{3})\b", text)):
        status = int(lead.group(1))
    if status == 429 or "RESOURCE_EXHAUSTED" in text:
        if limits.says_spent(text):
            return SpeechSpentError(engine, text)
        return SpeechBusyError(engine, text, retry_after=retry_after(exc) or 30.0, said=busy_said)
    if status is not None and status >= 500:
        return SpeechFalteredError(engine, text)
    if status is not None and status >= 400:
        return SpeechRejectedError(engine, text)
    return None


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


#: What a creator is told when the month's ElevenLabs allowance is used up. Said the same way
#: by the voice picker, a failed dub and the API's error handling.
ELEVEN_SPENT = (
    "Standard and Premium voices are unavailable until next month's allowance. Choose a Basic "
    "voice to carry on."
)


def retry_after(exc: BaseException) -> float | None:
    """Seconds a rate limit says to wait, read out of its message — capped, so a bad number
    cannot hang the request. None if it is no rate limit. See `refusal`."""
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


#: Models known to be out of quota, and when it is worth asking them again. Per process and
#: deliberately short-lived: the allowance may be per minute or per day and the error does not
#: always say which, so this is a way to stop hammering a closed door rather than a record of
#: when it opens.
SPENT: dict[str, float] = {}


def is_spent(model: str) -> bool:
    until = SPENT.get(model)
    if until is None:
        return False
    if time.monotonic() >= until:
        del SPENT[model]
        return False
    return True


def mark_spent(model: str, seconds: float) -> None:
    SPENT[model] = time.monotonic() + min(max(seconds, 5.0), 120.0)
