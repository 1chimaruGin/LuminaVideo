"""The one way to build a Gemini client: with a deadline.

The SDK's default is to wait forever. A request that stalls — it happens, and on a thinking
model a slow answer and a dead one look the same for a long while — then holds the worker
that made it with no error and no log line, until the queue's lease runs out. Every other
engine here already gives up after five minutes; this gives Gemini the same rule, so a stall
fails the job and the queue retries it.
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


def client(timeout_s: int = TEXT_TIMEOUT_S) -> genai.Client:
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=get_settings().gemini_api_key,
        http_options=types.HttpOptions(timeout=timeout_s * 1000),
    )
