"""The kinds of work an AI vendor can do here, as the rest of the code sees them.

Three: answer a text question (`TextModel`), speak a line (`SpeechEngine`), and hear a recording
(`Transcriber`, in `execution.transcribe`, which owns the segment type it returns). A vendor
module offers whichever of these it has; the registry hands each task the first one, in the
configured order, that this server has a key for.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal, Protocol

from pydantic import BaseModel

from lumina.domain.voice import Quality

#: `fast` for narrow judgements (ranking, picking, short copy), `smart` for writing (plans,
#: scripts, translation, recaps). Each vendor maps them to its own two models.
Tier = Literal["fast", "smart"]

#: What a question may need beyond text. Only engines that have it are picked for it.
Need = Literal["images"]


@dataclass(frozen=True, slots=True)
class Image:
    """A still sent with the question, as JPEG unless said otherwise."""

    data: bytes
    mime_type: str = "image/jpeg"


Part = str | Image


@dataclass(frozen=True, slots=True)
class Ask:
    """One question, in terms every engine understands.

    The vendor-only knobs are named as such. They are set where a call already relied on them,
    and an engine without the knob ignores it rather than failing — so the same `Ask` can go
    to any engine, which is the point.
    """

    #: The user turn: text, and stills where the question is about pictures, in order.
    parts: Sequence[Part]
    #: The system prompt as blocks. Put what never changes first, so it can be cached.
    system: Sequence[str] = ()
    tier: Tier = "smart"
    max_tokens: int = 4_000
    #: Claude: a prompt-cache breakpoint on each of the first `cached` system blocks. Only
    #: blocks that are byte-identical across requests belong above a breakpoint; one with the
    #: request in it forfeits the discount for everyone.
    cached: int = 0
    #: Claude: adaptive thinking. Gemini and OpenAI decide for themselves.
    think: bool = False
    #: Gemini: sampling temperature. Claude and OpenAI run at their defaults (OpenAI's reasoning
    #: models refuse any other).
    temperature: float | None = None
    #: Collect the answer as it is written. Gemini: see `vendors.google.streamed` for why.
    #: Claude: what lets `max_tokens` go past what one unstreamed response may take.
    stream: bool = False
    #: Gemini: the request deadline in seconds. None is the client's default.
    timeout_s: int | None = None


@dataclass(frozen=True, slots=True)
class Answer[T]:
    """What came back. `value` is None when the model gave nothing usable — declined, or wrote
    something that does not fit the schema — and the caller decides what that means."""

    value: T | None
    #: The model that answered, as the vendor names it. An alias like `gemini-flash-latest`
    #: resolves to a dated version here, which is the only record of a quality change.
    model: str
    #: It stopped at `max_tokens` rather than finishing: what was asked was too much for one
    #: answer, and asking for less is the remedy — not asking the same again, and not reading
    #: the empty `value` as a refusal.
    cut_off: bool = False


class TextModel(Protocol):
    """A vendor that answers text questions — or several in order (`fallback.Fallback`), which
    is why `name` is read, never set: it is whichever engine would answer now."""

    @property
    def name(self) -> str: ...

    needs: frozenset[Need]

    async def structured[T: BaseModel](self, ask: Ask, schema: type[T]) -> Answer[T]: ...

    async def text(self, ask: Ask) -> Answer[str]: ...


@dataclass(frozen=True, slots=True)
class Speaks:
    """What a speech engine offers, declared on it so nothing above it branches on a vendor.

    `names` is how its voices are named: a voice is `<prefix>:<id>`, and the prefix says which
    engine speaks it, with which model and at what quality (`domain.voice.Quality`) — so a
    project stores one string, and its price and its cache key both follow from it. One
    engine has the empty prefix: Gemini's voices go by their bare names, as every line cached
    before a second engine existed was keyed.
    """

    #: Each prefix its voices are named by: the model it speaks them with ("" for the
    #: engine's own choice), and the quality that is.
    names: Mapping[str, tuple[str, Quality]]

    @property
    def qualities(self) -> frozenset[Quality]:
        return frozenset(quality for _model, quality in self.names.values())


@dataclass(frozen=True, slots=True)
class Pacing:
    """How fast a speech engine may be asked, as this server's settings for it say — read
    by `execution.speak`, which paces and queues every engine the same way."""

    #: Requests it allows in any minute: speech quotas count requests, not characters, and a
    #: dub is a request per line.
    per_minute: int
    #: Requests it takes at once, or None when only the minute's count limits it.
    at_once: int | None = None


class SpeechEngine(Protocol):
    """A vendor that speaks one line.

    `voice` is the vendor's own voice id, without the `openai:` or `eleven:` prefix the rest of
    the code names it by; `model` is the vendor model to use, or "" for the engine's own choice.

    The engine says what it hands back, and `execution.speak` makes every engine's audio the
    same — 16-bit mono PCM at 24 kHz, at one loudness — so nothing downstream knows which
    engine spoke: `container` is "pcm" when the bytes already are that, "any" when they may be
    wrapped (a WAV file) and need unwrapping; `lift` is an ffmpeg filter that brings a quiet
    engine up to the others, or None.
    """

    name: str
    speaks: ClassVar[Speaks]
    container: Literal["pcm", "any"]
    lift: str | None

    def ready(self) -> bool:
        """Whether this server has what the engine needs to speak — its key."""
        ...

    def pacing(self) -> Pacing:
        """How fast it may be asked, read per call so a changed setting is a restart."""
        ...

    async def say(self, text: str, *, language: str, voice: str, model: str = "") -> bytes: ...
