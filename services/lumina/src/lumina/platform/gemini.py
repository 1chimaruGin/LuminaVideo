"""The one way to build a Gemini client: with a deadline.

The SDK's default is to wait forever. A request that stalls — it happens, and on a thinking
model a slow answer and a dead one look the same for a long while — then holds the worker
that made it with no error and no log line, until the queue's lease runs out. Every other
engine here already gives up after five minutes; this gives Gemini the same rule, so a stall
fails the job and the queue retries it.

And a second rule: a server error is tried again, twice, a few seconds apart. The SDK's
default is one attempt, so a single 503 from Google — they come in bursts when a model is
busy — failed a whole transcription or translation that the next request would have done.
Rate limits (429) are left to the callers: speech already waits out the delay Google names,
and a quick retry here would only spend the same minute's allowance faster.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from lumina.config import get_settings

if TYPE_CHECKING:
    from google import genai

#: A line-batch translation or a voice takes seconds to a minute. Five minutes is a stall.
TEXT_TIMEOUT_S = 300
#: A transcript is the whole video in one request, and its time grows with the video's length.
LONG_TIMEOUT_S = 900

#: Server errors only. See the module docstring for why 429 is not here.
RETRY_ON = (500, 502, 503, 504)


def client(timeout_s: int = TEXT_TIMEOUT_S) -> genai.Client:
    """Keep the client in a variable until its call is done: `client().aio.models...` inline
    leaves it unreferenced, and the SDK closes a client's connections when it is collected —
    mid-request, which fails as "Cannot send a request, as the client has been closed."
    """
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=get_settings().gemini_api_key,
        http_options=types.HttpOptions(
            timeout=timeout_s * 1000,
            retry_options=types.HttpRetryOptions(
                attempts=3, initial_delay=2.0, max_delay=20.0, http_status_codes=list(RETRY_ON)
            ),
        ),
    )
