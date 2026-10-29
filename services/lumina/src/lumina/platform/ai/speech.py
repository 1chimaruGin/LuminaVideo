"""What every speech engine shares: its errors, and how a refusal for quota is read.

Here rather than in `execution.speak` because the vendor engines raise and read these, and
`speak` is what calls the engines. `speak` keeps every name below under its old spelling, so
nothing that asked `speak` for them had to change.
"""

from __future__ import annotations

import re
import time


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


def is_quota(exc: BaseException) -> bool:
    """Whether this failure was the per-minute request allowance running out.

    Public because the API says something different for it: every other failure is ours to
    explain, and this one is the creator's key to raise.
    """
    return retry_after(exc) is not None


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
