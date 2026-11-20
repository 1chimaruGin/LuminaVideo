"""What every transcription engine shares: the protocol, what an engine can do, how a long
recording is heard in pieces, how a request to one is sent and tried again, the errors, and the
language code that means "detect it".

`execution.transcribe` keeps every name below under its old spelling, so nothing that asked
`transcribe` for them had to change."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Literal, Protocol, runtime_checkable

import httpx
import structlog

from lumina.domain.errors import StepFailedError
from lumina.platform.ai import limits
from lumina.transcript import speech
from lumina.transcript.lines import Heard

log = structlog.get_logger(__name__)

#: How an engine times what it heard, best first:
#:
#: - `words`: each word, as the engine heard it.
#: - `lines`: each line it chose, as a whole.
#: - `stretches`: the stretches of speech it found by listening for silence, not by reading.
#: - `guessed`: times written by a model asked for them, or spread over the file — not
#:   measured at all.
Timing = Literal["words", "lines", "stretches", "guessed"]


@dataclass(frozen=True, slots=True)
class Hears:
    """What a transcription engine can do, declared on the engine so the code around it
    decides by fact rather than by name — which engines may be handed a file in no named
    language, and how long a piece of a recording each is sent at a time.
    """

    timing: Timing
    #: It can be handed a file in no named language (`AUTO`) and finds the languages itself.
    detects: bool
    #: Where it runs: on a vendor's servers, or on this machine.
    runs: Literal["hosted", "here"]
    #: The longest audio to send it in one request, in seconds, with room under the provider's
    #: own cap. A longer recording is cut on its pauses and heard a piece at a time (`heard`).
    #: None when there is no limit that matters here: it uploads the file, or runs here.
    longest_s: int | None = None

    def takes(self, duration_ms: int) -> bool:
        """Whether a recording this long goes in one request. Unknown length (0) does."""
        return self.longest_s is None or duration_ms <= self.longest_s * 1000


@runtime_checkable
class Transcriber(Protocol):
    """What every engine must offer. No vendor concepts above this line.

    `runtime_checkable` so the seam can be asserted at the boundary: a structural check here
    catches a half-wired engine at startup instead of inside a worker three stages later.
    """

    name: str
    hears: ClassVar[Hears]

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        """What was said in the recording, as the engine heard it: its timed words, or its
        lines. Made into subtitles by `transcript.lines.finish`, the same for every engine.
        Handed no more than `hears.longest_s` of it at a time — see `heard`."""
        ...


def cut(
    engine: Transcriber, audio: Path, into: Path, *, duration_ms: int
) -> list[tuple[Path, int]]:
    """A recording in pieces the engine takes, cut on its pauses, with where each begins —
    the recording itself, whole, when it fits. Blocking numpy work: the asr pool's.

    Here rather than in each engine: Whisper cut its own files to fit Groq's upload cap, and
    Chirp and Vertex, which take a minute and seven, were sent an hour inline and refused.
    """
    longest_s = engine.hears.longest_s
    if longest_s is None or engine.hears.takes(duration_ms):
        return [(audio, 0)]
    return speech.pieces(audio, into, longest_ms=longest_s * 1000)


async def heard_in(
    engine: Transcriber,
    pieces: Sequence[tuple[Path, int]],
    *,
    language: str,
    duration_ms: int,
) -> Heard:
    """What an engine heard across the pieces of one recording (`cut`), each piece's times
    moved back to where in the video it was cut from. Waits on the engine: the light pool's."""
    parts: list[Heard] = []
    for i, (piece, at_ms) in enumerate(pieces):
        until_ms = pieces[i + 1][1] if i + 1 < len(pieces) else duration_ms
        said = await engine.hear(piece, language=language, duration_ms=until_ms - at_ms)
        parts.append(said.moved(at_ms))
    if len(pieces) > 1:
        log.info("transcribe.pieces", engine=engine.name, pieces=len(pieces), language=language)
    return Heard(
        words=tuple(w for part in parts for w in part.words),
        lines=tuple(s for part in parts for s in part.lines),
        read_marks=any(part.read_marks for part in parts),
    )


async def heard(engine: Transcriber, audio: Path, *, language: str, duration_ms: int) -> Heard:
    """What an engine heard in a whole recording: `cut`, then `heard_in`, in one place — for
    an engine that runs on this machine, which is heard where it is cut, and for the benches.
    """
    with tempfile.TemporaryDirectory(prefix="lumina-asr-") as tmp:
        pieces = await asyncio.to_thread(cut, engine, audio, Path(tmp), duration_ms=duration_ms)
        return await heard_in(engine, pieces, language=language, duration_ms=duration_ms)


#: Tries per request, the first included. Enough to ride out a server's passing failure;
#: few enough that one that keeps failing says so within seconds, and the job's own retry
#: (`workers.runner`) is there for anything longer.
TRIES = 3
#: The pause before each try again, when the service names none.
BACKOFF_S = (2.0, 6.0)
#: The longest a "too many requests" is waited out here. Asked to wait longer, it is not a
#: moment's crowding but an allowance used up for a while: failed now, for the job to retry.
LONGEST_WAIT_S = 60.0
#: What a server says when it failed on its own account, or is crowded: worth a second try.
_AGAIN = frozenset({429, 500, 502, 503, 504})


async def sent(send: Callable[[], Awaitable[httpx.Response]], *, engine: str) -> httpx.Response:
    """One request to a hosted engine, tried again the way every such request should be.

    A server error or a dropped connection is tried again after a pause; a "too many
    requests" after the wait the service names, when it names one this side of
    `LONGEST_WAIT_S`. Never again: a spent allowance or spend cap (`limits.says_spent`), a
    refused key, or a request the engine rejects — those answer the same way every time.

    For every engine called over plain HTTP. Gemini is not: it goes through Google's SDK,
    whose client (`vendors.google.client`) carries the deadline and the 5xx retry policy.

    `send` makes the request afresh each time, so a file is read again from its start. A
    refusal is raised with the provider's own words in it, which the log keeps and
    `platform.failures` reads to tell a spent allowance from a busy one; the creator is shown
    neither.
    """
    for attempt in range(1, TRIES + 1):
        try:
            reply = await send()
        except httpx.TransportError:
            if attempt == TRIES:
                raise
            wait = BACKOFF_S[attempt - 1]
        else:
            if reply.status_code < 400:
                return reply
            refused = httpx.HTTPStatusError(
                f"{engine} {reply.status_code}: {reply.text[:300]}",
                request=reply.request,
                response=reply,
            )
            if reply.status_code not in _AGAIN or limits.says_spent(reply.text) or attempt == TRIES:
                raise refused
            named = _named_wait(reply) if reply.status_code == 429 else None
            if named is not None and named > LONGEST_WAIT_S:
                raise refused
            wait = BACKOFF_S[attempt - 1] if named is None else named
        log.info("transcribe.retry", engine=engine, attempt=attempt, wait_s=wait)
        await asyncio.sleep(wait)
    raise AssertionError("unreachable: the last try returns or raises")


def _named_wait(reply: httpx.Response) -> float | None:
    """The seconds a "too many requests" says to wait, when it says (`Retry-After`)."""
    try:
        return float(reply.headers.get("retry-after", ""))
    except ValueError:
        return None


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


class UnreadableAnswerError(StepFailedError):
    """An engine answered, and the answer could not be read — which is a failure, not silence.

    Returning nothing in its place told the creator the video had no speech in it. Worth
    trying again (`platform.failures.transient`): a model asked for JSON writes it differently
    each time.
    """

    def __init__(self, engine: str) -> None:
        super().__init__(
            "The speech-to-text service gave an answer that could not be read. Try again.",
            status=502,
        )
        self.engine = engine


#: "Work it out yourself" — not a language, and deliberately not a pack.
#:
#: A real file is not always in one language: a Japanese video with an English song over it
#: is two, and naming either one mistranscribes the other. This is the absence of an answer,
#: so it never reaches `get_pack`; it selects an engine that can detect, and the languages
#: come back in the transcript itself.
AUTO = "auto"
