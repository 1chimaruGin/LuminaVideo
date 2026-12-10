"""When an engine has run out — and for how long.

Two kinds of "no" look alike, and must not be treated alike. A rate limit (429, "busy") passes
in seconds: wait and try the same engine again. A spent quota or spend cap — a monthly cap, a
prepaid balance at zero, a free tier's daily allowance — lasts until someone raises it or the
period turns over: trying the same engine again never helps (Gemini, 28 and 30 Oct 2026).

`platform.failures` uses this to word the error for the creator; the registry's fallback
(`fallback`) uses it to move on to the next engine, and remembers the engine is spent until
the time the provider names, so the next request does not ask it again first.
"""

from __future__ import annotations

import re
import time

import httpx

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
    "credits are depleted",  # Gemini, prepaid: "Your prepayment credits are depleted." (a 402)
    "PerDay",  # Gemini's daily quota ids, e.g. GenerateRequestsPerDayPerProjectPerModel
)
#: Payment Required: the account has nothing left to spend, whatever the words say. Gemini
#: answers an empty prepaid balance with one (12 Nov 2026); read as a 400 or 429 it was
#: neither, and creators were told "unavailable, try again in a moment".
_PAYMENT_REQUIRED = 402

#: How long an engine is left alone when the provider names no time: long enough not to ask it
#: on every request, short enough that a raised cap is noticed within the hour.
DEFAULT_REST_S = 3600.0


def status_of(exc: BaseException) -> int | None:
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


def spent(exc: BaseException) -> bool:
    """Whether a provider refused because the account has reached its usage limit."""
    status = status_of(exc)
    if status == _PAYMENT_REQUIRED:
        return True
    if status not in (400, 429):
        return False
    return says_spent(str(exc))


def says_spent(text: str) -> bool:
    """Whether a provider's own words say the account can spend no more — read off a reply's
    body where the exception for it does not carry one."""
    return any(marker in text for marker in _SPENT)


def rest_after(exc: BaseException) -> float:
    """How long until the limit lifts, as the provider says it — Gemini names a `retryDelay`
    ("31703s") and writes it out ("retry in 8h48m23.9s") — or `DEFAULT_REST_S`."""
    named = named_delay(exc)
    return DEFAULT_REST_S if named is None else named


def named_delay(exc: BaseException) -> float | None:
    """The wait a provider names in its refusal, in seconds, or None when it names none.

    For a rate limit as well as a spent quota: a free Gemini key allows five requests a minute
    and answers the sixth with `retryDelay: '57s'`. Asked again after five seconds instead, it
    refused again, and every refusal counted against the day's twenty (18 November)."""
    message = str(exc)
    if m := re.search(r"retryDelay['\"]?:\s*['\"](\d+(?:\.\d+)?)s", message):
        return float(m.group(1))
    if m := re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", message):
        h, mins, s = (float(x) if x else 0.0 for x in m.groups())
        if h or mins or s:
            return h * 3600 + mins * 60 + s
    return None


#: Engines known to be spent, by name, until when (`time.monotonic`). Per process: each worker
#: learns it for itself, at the cost of one refused request.
_resting: dict[str, float] = {}


def rest(engine: str, exc: BaseException) -> float:
    """Remember that `engine` is spent, for as long as the provider says. Returns the seconds."""
    seconds = rest_after(exc)
    _resting[engine] = time.monotonic() + seconds
    return seconds


def resting(engine: str) -> bool:
    """Whether `engine` was found spent and its limit has not lifted yet."""
    until = _resting.get(engine)
    if until is None:
        return False
    if time.monotonic() >= until:
        del _resting[engine]
        return False
    return True
