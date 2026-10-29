"""What every transcription engine shares: the protocol, the error for having none, and
the language code that means "detect it".

`execution.transcribe` keeps every name below under its old spelling, so nothing that asked
`transcribe` for them had to change."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from lumina.transcript.lines import Segment


@runtime_checkable
class Transcriber(Protocol):
    """What every engine must offer. No vendor concepts above this line.

    `runtime_checkable` so the seam can be asserted at the boundary: a structural check here
    catches a half-wired engine at startup instead of inside a worker three stages later.
    """

    name: str

    async def transcribe(
        self, audio: Path, *, language: str, duration_ms: int
    ) -> list[Segment]: ...


class NoSpeechError(RuntimeError):
    """Nothing was transcribed.

    Its own type because the two reasons need different answers from the person: no engine is
    configured (an operator fixes that), or an engine ran and heard nothing (they picked the
    wrong file). `configured` says which.
    """

    def __init__(self, *, configured: bool) -> None:
        super().__init__(
            "the transcriber heard no speech"
            if configured
            else "no speech-to-text engine is configured"
        )
        self.configured = configured


#: "Work it out yourself" — not a language, and deliberately not a pack.
#:
#: A real file is not always in one language: a Japanese video with an English song over it
#: is two, and naming either one mistranscribes the other. This is the absence of an answer,
#: so it never reaches `get_pack`; it selects an engine that can detect, and the languages
#: come back in the transcript itself.
AUTO = "auto"
