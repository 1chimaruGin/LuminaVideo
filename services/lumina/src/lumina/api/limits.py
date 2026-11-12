"""How often one visitor may try to sign up or sign in (issue #25).

Without a limit, anyone can try passwords against an account as fast as the server answers, and
fill the database with accounts (each one gets welcome credits). The limits are generous for a
person and tight for a script:

  - sign-up: 10 accounts per address per hour;
  - sign-in: 30 tries per address per 15 minutes, and 10 wrong passwords per account per
    15 minutes, wherever they come from (a password list spread over many addresses).

Kept in this process's memory. Production runs one API process; a restart forgets the counts,
which is fine for a limit whose job is to make guessing slow, not to keep a record.

The address is the visitor's, not Caddy's: Caddy puts it last in X-Forwarded-For, and the API is
only reachable through Caddy (compose `expose`, not `ports`), so that last entry can be trusted.
Any earlier entries came from the visitor and are ignored.
"""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

_LOCK = threading.Lock()
_HITS: dict[tuple[str, str], deque[float]] = defaultdict(deque)

#: (most, seconds) per bucket.
SIGNUP_PER_ADDRESS = (10, 3600)
SIGNIN_PER_ADDRESS = (30, 900)
WRONG_PER_ACCOUNT = (10, 900)


def address(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _wait(bucket: str, key: str, most: int, seconds: int, now: float) -> float:
    """Seconds until another hit is allowed (0 = allowed now). Drops hits older than the window."""
    hits = _HITS[(bucket, key)]
    while hits and hits[0] <= now - seconds:
        hits.popleft()
    if len(hits) < most:
        return 0.0
    return hits[0] + seconds - now


def _refuse(wait: float) -> HTTPException:
    minutes = max(1, math.ceil(wait / 60))
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        f"Too many tries. Please wait {minutes} minute{'s' if minutes > 1 else ''} and try again.",
        headers={"Retry-After": str(math.ceil(wait))},
    )


def check(bucket: str, key: str, limit: tuple[int, int], *, count: bool = True) -> None:
    """Refuse with 429 when `key` has used up `limit` in `bucket`; otherwise count this hit."""
    most, seconds = limit
    now = time.monotonic()
    with _LOCK:
        wait = _wait(bucket, key, most, seconds, now)
        if wait > 0:
            raise _refuse(wait)
        if count:
            _HITS[(bucket, key)].append(now)


def record(bucket: str, key: str) -> None:
    """Count a hit that `check(..., count=False)` let through, e.g. a wrong password."""
    with _LOCK:
        _HITS[(bucket, key)].append(time.monotonic())


def reset() -> None:
    """Forget every count. For tests."""
    with _LOCK:
        _HITS.clear()
