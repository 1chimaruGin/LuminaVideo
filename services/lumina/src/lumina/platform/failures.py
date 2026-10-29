"""What a failure means, said once for the API and the workers alike.

Three questions about any exception nobody raised on purpose:

- `explain` — the status a request should answer with, and the sentence a creator reads.
- `public` — the sentence stored on a failed job, scene or export, which the Studio shows.
- `transient` — whether trying the same thing again in a minute is likely to work.

Nothing from inside the exception reaches the sentence. Provider messages carry request ids,
URLs and sometimes the key's project name; ffmpeg's carry temporary paths and filter graphs; a
traceback carries file paths. Those go to the log, which is where someone can act on them.
The few messages written *for* creators — the voice allowance, a missing voice — are kept.
"""

from __future__ import annotations

import asyncio

import httpx

from lumina.domain.errors import VOICE_ALLOWANCE, FfmpegError, RejectedError, StepFailedError
from lumina.intelligence.languages import UnsupportedLanguageError
from lumina.platform.ai.speech import ELEVEN_SPENT, EmptyResponseError, NoVoiceError
from lumina.platform.ai.vendors.google import EmptyMusicError

#: Statuses that mean "not now", not "never".
_RETRYABLE = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 529})


def _status(exc: BaseException) -> int | None:
    """The HTTP status a provider answered with, whichever SDK raised it."""
    try:
        from anthropic import APIStatusError
    except ImportError:  # pragma: no cover
        APIStatusError = ()  # type: ignore[misc,assignment]  # noqa: N806
    try:
        from google.genai.errors import APIError
    except ImportError:  # pragma: no cover
        APIError = ()  # type: ignore[misc,assignment]  # noqa: N806
    if isinstance(exc, APIStatusError):
        return int(exc.status_code)
    if isinstance(exc, APIError):
        return int(getattr(exc, "code", 0) or 0) or None
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    return None


#: What a provider says when the account itself can spend no more — a monthly spend cap, a
#: prepaid balance at zero, a daily quota. All arrive as a 429 (Anthropic's as a 400) and look
#: like "busy", but they last until someone raises the limit or the period turns over. Told
#: "wait a minute", a creator waited, tried again and got the same answer all evening (Gemini,
#: 28 Oct 2026). Matched on the providers' own wording, since no status code separates them.
_SPENT = (
    "spending cap",  # Gemini: "Your project has exceeded its monthly spending cap."
    "spend cap",
    "insufficient_quota",  # OpenAI
    "credit balance is too low",  # Anthropic
    "PerDay",  # Gemini's daily quota ids, e.g. GenerateRequestsPerDayPerProjectPerModel
)


def _spent(exc: BaseException) -> bool:
    """Whether a provider refused because the account has reached its usage limit."""
    if _status(exc) not in (400, 429):
        return False
    message = str(exc)
    return any(marker in message for marker in _SPENT)


def _unreachable(exc: BaseException) -> bool:
    try:
        from anthropic import APIConnectionError
    except ImportError:  # pragma: no cover
        APIConnectionError = ()  # type: ignore[misc,assignment]  # noqa: N806
    return isinstance(exc, APIConnectionError | httpx.TransportError)


def _storage(exc: BaseException) -> bool:
    try:
        from boto3.exceptions import Boto3Error
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:  # pragma: no cover
        return False
    return isinstance(exc, ClientError | BotoCoreError | Boto3Error)


def _service(exc: BaseException) -> str:
    """Which service a provider failure came from, in the creator's words."""
    module = type(exc).__module__
    if module.startswith("anthropic"):
        return "writing"
    return "AI"


def explain(exc: BaseException) -> tuple[int, str, str]:
    """`(status, sentence, log event)` for a request that failed unexpectedly."""
    status = _status(exc)
    if status is not None:
        what = _service(exc)
        if status in (401, 403):
            #: The creator cannot fix a server's key, so they are not told to; the log says
            #: which key, for whoever can.
            return (
                503,
                f"The {what} service is not available right now. We are on it — try again later.",
                f"{what}.refused",
            )
        if _spent(exc):
            return (
                503,
                f"The {what} service has reached its usage limit. It works again once the "
                "limit is raised.",
                f"{what}.quota",
            )
        if status == 429:
            return (
                503,
                f"The {what} service is busy right now. Wait a minute and try again.",
                f"{what}.busy",
            )
        return (
            502,
            f"The {what} service is unavailable right now. Try again in a moment.",
            f"{what}.failed",
        )
    if _unreachable(exc):
        return 502, "A service this needs could not be reached. Try again shortly.", "upstream.down"
    if _storage(exc):
        return (
            503,
            "Storage is not answering right now. Nothing was lost — try again in a moment.",
            "storage.failed",
        )
    if isinstance(exc, TimeoutError | asyncio.TimeoutError):
        return 504, "That took too long and was stopped. Try again.", "request.timeout"
    if (voice := _voice_trouble(exc)) is not None:
        return voice
    return 500, "Something went wrong on our side. Try again.", "request.crashed"


def _voice_trouble(exc: BaseException) -> tuple[int, str, str] | None:
    """The speech engines' own failures, which arrive as plain runtime errors."""
    message = str(exc)
    if _is_allowance(message):
        return 503, message, "voice.allowance"
    if message == ELEVEN_SPENT:
        return 402, message, "voice.eleven_spent"
    if message.startswith("OpenAI speech: the account has no credit left"):
        return (
            503,
            "The voice service is not available right now. We are on it — try again later.",
            "voice.no_credit",
        )
    if message.startswith("ElevenLabs speech 429"):
        return (
            503,
            "The voice service is busy right now. Nothing was charged — try again in a minute.",
            "voice.busy",
        )
    if message.startswith(("OpenAI speech", "ElevenLabs speech")) or isinstance(
        exc, EmptyResponseError
    ):
        return 502, "The voice service did not answer properly. Try again.", "voice.failed"
    return None


def transient(exc: BaseException) -> bool:
    """Whether the same work, tried again shortly, is likely to succeed.

    A provider that said "busy" or "down", a dropped connection, storage that blinked, a
    timeout, an empty answer from a speech engine, the voice allowance that refills each
    minute. Not: a refused key, a content-policy refusal, a bad request, our own bug, an
    account out of credit — those fail the same way every time, and each try may be paid for.
    """
    status = _status(exc)
    if status is not None:
        return status in _RETRYABLE and not _spent(exc)
    if _unreachable(exc) or isinstance(exc, TimeoutError | asyncio.TimeoutError):
        return True
    if _storage(exc):
        #: A missing object stays missing; a connection or throttle comes back.
        code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
        return code not in {"NoSuchKey", "404", "AccessDenied", "403", "NoSuchBucket"}
    if isinstance(exc, EmptyResponseError | EmptyMusicError):
        return True
    message = str(exc)
    if message.startswith(
        (
            "OpenAI speech 429",
            "OpenAI speech 5",
            "ElevenLabs speech 429",
            "ElevenLabs speech 5",
            "Lyria music 429",
            "Lyria music 5",
        )
    ):
        return True
    return _is_allowance(message)


def _is_allowance(message: str) -> bool:
    return message == VOICE_ALLOWANCE


def public(exc: BaseException) -> str:
    """The sentence a failed job leaves on the thing it was making."""
    message = str(exc)
    if _is_allowance(message) or message == ELEVEN_SPENT:
        return message
    if isinstance(exc, StepFailedError):
        #: Written for the creator by the step that refused — see `domain.errors`.
        return exc.message
    if message.startswith("OpenAI speech: the account has no credit left"):
        return "The voice service is not available right now. We are on it — try again later."
    if isinstance(exc, NoVoiceError):
        return "No voice can speak this language yet. Choose another language or voice."
    if isinstance(exc, RejectedError):
        return "The picture service refused this description. Change the words and try again."
    if isinstance(exc, FfmpegError):
        return "The video could not be put together. Try again; if it fails again, re-upload it."
    if isinstance(exc, UnsupportedLanguageError):
        return f"Lumina does not support the language {exc.code!r} yet."
    if isinstance(exc, KeyError | FileNotFoundError):
        return "A file this needs is missing. Upload it again, then try again."
    if "No face found" in message:
        #: fal's face swap and lip sync, given a photo with no face it can find.
        return "No face was found in the photo. Use a clear photo of one face, looking ahead."
    status, sentence, _ = explain(exc)
    if status == 500:
        return "Something went wrong while making this. Try again."
    return sentence
