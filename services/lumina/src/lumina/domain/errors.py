"""Failures that mean something to the creator, named where every layer can read them.

`platform.failures` turns a failure into the sentence a creator sees. It used to import these
from the stages and the compositor to recognise them, which made the cross-cutting layer
depend on the execution layer. They live here now; the stages and the compositor raise them
under their old names.
"""

from __future__ import annotations


class StepFailedError(Exception):
    """A step that cannot go on, for a reason the creator can act on.

    Carries the sentence they read and the HTTP status it means — 400 for something wrong with
    what they asked, 422 for a file that turned out not to work, 502 for an engine that came
    back unusable. A step run inside a request answers with both; a step run as a job leaves
    the sentence on the project.
    """

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class RejectedError(Exception):
    """Content policy said no. Never retry; always refund."""


class FfmpegError(RuntimeError):
    def __init__(self, args: list[str], stderr: str) -> None:
        tail = stderr.strip().splitlines()[-6:]
        super().__init__("ffmpeg failed: " + " ".join(args[:6]) + "\n" + "\n".join(tail))


#: Said the same way wherever speech runs out, so a creator reads a limit and not a fault.
VOICE_ALLOWANCE = (
    "The voice service's allowance is used up for now. It refills every minute and allows "
    "about a hundred lines a day on this key — try again shortly."
)
