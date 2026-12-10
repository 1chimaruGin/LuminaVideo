"""Captions in a language other than the one that was spoken.

Same shape as `Transcriber` and `Provider`, for the same reason: nothing above this file knows
which engine translated. Two implementations, chosen by whether a key is configured —
`ModelTranslator`, over whichever text engine the "translate" order picks, and `NoTranslator`,
which refuses in words a person can act on rather than silently handing back the original text
as though it had been translated.

Two properties this has to guarantee, both of which a naive "translate this blob" call breaks:

  - **One line in, one line out.** Every caption line already has a start and a duration taken
    from the video — when it was actually said. Translation must not merge or split them, or
    the timings stop pointing at the right moment. Structured output enforces the count, and
    it is checked again on the way out.
  - **Nothing but the words.** No commentary, no transliteration in brackets, no "here is the
    translation". A caption is burnt into the video; anything extra is unremovable.

**Some words must not be translated.** "Computer" in a Burmese sentence stays "Computer" —
that is how the word is actually said, and the dictionary equivalent reads as stilted or
simply wrong. The same is true of product names, brands, acronyms and most technical
vocabulary, in every language this ships. So a translation carries a **glossary**: terms the
model is told to leave exactly as they are, checked afterwards rather than hoped for, with one
retry naming whatever went missing. The result is a single line in mixed scripts, which is
what a real Burmese or Thai subtitle looks like.

**Some names must be translated the same way every time.** A series has recurring people and
places, and a model left to itself spells "Kyaw Kyaw" one way in episode one and another in
episode two. So the glossary also carries **names**: a source term and the one spelling it
must take in this target language, saved by the creator while editing an earlier episode.
Checked the same way as kept terms — the spelling has to be in the output, or the line is
asked again.

A transcript does not always spell a name the way it was saved: speech-to-text hears 雷君 one
week and 雷军 the next. So the saved names a batch does *not* contain go along too, as names
the transcript may have misheard. Those cannot be checked — there is no exact source text to
look for — but a model is good at recognising a name it has been told to expect.

Subtitle timings are deliberately *not* recomputed for the target language's reading speed.
A subtitle is anchored to speech: it appears when the thing was said. If the translation is
too long to read in that window, the fix is a shorter translation — which is why the prompt
asks for one — not a caption that outlives the sentence it belongs to.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

import httpx
import structlog
from pydantic import (
    BaseModel,
    Field,
    ModelWrapValidatorHandler,
    PrivateAttr,
    model_validator,
)

from lumina.config import get_settings
from lumina.intelligence import joins, story_sheet
from lumina.intelligence.languages import endonym_of, get_pack
from lumina.intelligence.story_sheet import Story
from lumina.platform import ai, failures
from lumina.platform.ai import limits
from lumina.transcript.lines import Segment, seen

log = structlog.get_logger(__name__)


@runtime_checkable
class Translator(Protocol):
    """What every engine must offer. No vendor concepts above this line."""

    name: str

    async def translate(
        self,
        lines: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...] = (),
        names: dict[str, str] | None = None,
        seconds: Sequence[float] | None = None,
        spoken: bool = False,
        windows: Sequence[tuple[int, int]] | None = None,
        turns: Sequence[bool] | None = None,
        title: str = "",
        story: Story | None = None,
    ) -> list[str]: ...


class TranslationUnavailableError(RuntimeError):
    """No engine is configured.

    Its own type so the API can turn it into an explanation of what an operator must set,
    rather than a 500. Returning the source text unchanged would be worse than failing: the
    creator asked for Burmese captions and would get English ones, correctly timed and
    labelled Burmese.
    """


class MiscountedError(TranslationUnavailableError):
    """An answer with more or fewer lines than were sent: the one failure a smaller batch
    fixes, so `translate` splits the batch and asks again rather than failing the track."""


def _passing(exc: BaseException) -> bool:
    """Whether a batch that failed this way is worth asking again in a few seconds: what
    `failures.transient` says, of the error or of what it was raised from — a stalled stream
    reaches here as "taking too long", raised from the transport error underneath."""
    return failures.transient(exc) or (
        exc.__cause__ is not None and failures.transient(exc.__cause__)
    )


class _Lines(BaseModel):
    """Structured output. The count is the contract."""

    lines: list[str] = Field(description="One translation per input line, in the same order.")


class _Line(BaseModel):
    n: int = Field(description="The number the line has in the request.")
    text: str = Field(description="Its translation.")


#: A translation answer, each line with its number. A plain list said only *that* a line was
#: missing, never which: one line dropped from 80 threw all 80 away to be asked again in halves,
#: a minute and a half of a ten-minute track (14 November). Numbered, the lines that came back
#: are kept and only the missing ones are asked again (`ModelTranslator._ask`).
class _Numbered(BaseModel):
    """Each translation with the number of the line it translates."""

    lines: list[_Line] = Field(
        description="One item per input line, each with that line's number, in order."
    )
    #: Not in the schema the engine is shown: set below, never asked for.
    _plain: bool = PrivateAttr(default=False)

    @property
    def plain(self) -> bool:
        """Whether the answer came as plain strings — an engine that answered the old shape —
        numbered here by place. Such an answer says nothing about *which* line is missing, so
        a short one is a miscount, as it always was, never lines kept against the wrong
        number."""
        return self._plain

    @model_validator(mode="wrap")
    @classmethod
    def _plain_in_order(cls, value: Any, handler: ModelWrapValidatorHandler[_Numbered]) -> Any:
        items = value.get("lines") if isinstance(value, dict) else None
        plain = isinstance(items, list) and bool(items) and all(isinstance(t, str) for t in items)
        if plain and isinstance(items, list):
            value = {**value, "lines": [{"n": i + 1, "text": t} for i, t in enumerate(items)]}
        made = handler(value)
        made._plain = plain
        return made


class NoTranslator:
    """What runs when no key is set."""

    name = "none"

    async def translate(
        self,
        lines: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...] = (),
        names: dict[str, str] | None = None,
        seconds: Sequence[float] | None = None,
        spoken: bool = False,
        windows: Sequence[tuple[int, int]] | None = None,
        turns: Sequence[bool] | None = None,
        title: str = "",
        story: Story | None = None,
    ) -> list[str]:
        #: Which keys would fix it is for whoever runs the server, in the log; the creator
        #: is told what they can do, which is wait.
        log.error("translate.no_engine", hint="set GEMINI_API_KEY (preferred) or ANTHROPIC_API_KEY")
        raise TranslationUnavailableError(
            f"Translating {endonym_of(source)} to {endonym_of(target)} is not available right now. "
            "Try again later."
        )


def batch_size() -> int:
    """Lines per request (`TRANSLATE_BATCH`, 40 unless set).

    A subtitle track is not a script — a long video carries thousands of lines, and sending
    them as one call fails three ways at once: the reply outgrows the model's output limit and
    truncates, one malformed line loses the whole track, and the retry bills for all of it
    again. Forty, not the eighty it was: Paraformer hears Chinese in whole sentences, and 80 of
    them into Burmese, thought about, ran past Claude's 16,000-token cap — one answer cut off
    mid-line, one all thinking and no answer (15 November). Forty measured 10,000-12,400. The
    cap now grows with the batch (`TOKENS_PER_LINE`), and Claude's answer is streamed so it
    may; one that still runs over is asked again in halves (`Answer.cut_off`)."""
    return get_settings().translate_batch


def lanes() -> int:
    """Batches in flight at once (`TRANSLATE_LANES`, 4 unless set): enough to keep a long
    track from crawling. On a free key, 1 — four at once is a burst its per-minute limit
    counts all of."""
    return get_settings().translate_lanes


#: The answer's room, per line asked: the 40-line batches that measured up to 12,400 tokens
#: with thinking, and a third again. Never under the 16,000 every batch had before.
TOKENS_PER_LINE = 400

#: Tries per batch when the engine could not be reached or was busy, and the wait before each
#: try after the first. A dropped connection used to fail the whole translate job, and its
#: retry asked every batch again — the three that had finished included — three minutes of a
#: ten-minute track (14 November). The SDKs' own retries come within seconds; these wait
#: longer, for the blip they did not outlast.
BATCH_TRIES = 3
RETRY_WAIT_S = (5.0, 20.0)
#: The longest a batch waits for a rate limit to pass when the provider names the time. A
#: per-minute limit names under a minute; anything far longer is a quota by another name, and
#: the job is better failed and tried again later than held.
RATE_WAIT_MAX_S = 90.0


def _wait_after(exc: BaseException, attempt: int) -> float:
    """How long a batch waits before it is asked again: the provider's own time for a rate
    limit, when it names one (`limits.named_delay`) — asked sooner, it is only refused again,
    and on a free key each refusal counts against the day — else `RETRY_WAIT_S`."""
    wait = RETRY_WAIT_S[min(attempt, len(RETRY_WAIT_S) - 1)]
    if limits.status_of(exc) == 429 and (named := limits.named_delay(exc)) is not None:
        return max(wait, min(named, RATE_WAIT_MAX_S))
    return wait


#: Lines per `condense` request. Fewer than `batch_size()`: what is condensed is the long lines —
#: a recap's passages run to several hundred characters — so the answer per line is longer.
CONDENSE_BATCH = 20
#: Room for one `condense` answer. Twenty long Burmese passages come to about 8,000 tokens
#: at two characters a token; this is twice that, so a full batch is never cut off.
CONDENSE_TOKENS = 16_000


class _Checked:
    """The guarantees, applied to whatever an engine returns.

    Deliberately not part of any one engine. Both of the ones below are strong models and
    both break these rules — a dropped glossary term and a half-translated line are failures
    of the task, not of a vendor — so the checking lives once, above the engine, and every
    engine inherits it by implementing `_ask` alone.
    """

    name = "unset"

    async def _ask(
        self,
        lines: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...],
        insist: list[str] | None,
        whole: bool = False,
        names: dict[str, str] | None = None,
        seconds: list[float] | None = None,
        spoken: bool = False,
        windows: list[tuple[int, int]] | None = None,
        turns: list[bool] | None = None,
        story: str = "",
    ) -> list[str]:
        raise NotImplementedError

    async def _brief(
        self, lines: list[str], *, source: str, target: str, title: str, names: dict[str, str]
    ) -> str:
        """The story sheet every batch is sent with (`ModelTranslator._brief`); none here."""
        return ""

    async def translate(
        self,
        lines: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...] = (),
        names: dict[str, str] | None = None,
        seconds: Sequence[float] | None = None,
        spoken: bool = False,
        windows: Sequence[tuple[int, int]] | None = None,
        turns: Sequence[bool] | None = None,
        title: str = "",
        story: Story | None = None,
    ) -> list[str]:
        """Translate a whole track: deduplicated, batched, and checked batch by batch.

        `seconds`, one per line, is how long each is on screen, and `spoken` whether it will
        be said (a dub) or read (captions) in that time — so each line is fitted to its own
        room instead of trimmed on a guess (`_ask_text`).

        `windows`, one `(start_ms, end_ms)` per line in the video's time, lets lines be joined:
        a run of lines that is one sentence comes back as its translation on the first of them
        and "" on each line joined into it (`joins.rule`, held to by `joins.runs`). For heard
        speech only, where the engine chose the breaks — Whisper cuts Chinese at every clause,
        a subtitle a second long. Lines are then not deduplicated: whether "对" joins the line
        before it depends on that line.

        `turns`, with `windows`, says which lines a new speaker starts (`intelligence.turns`):
        such a line is shown as one and never joined into the line before it.

        `title`, the video's name, goes into the story sheet read off the whole track first
        (`ModelTranslator._brief`), which every batch is then sent with — or `story`, when the
        caller has read it already (`story_sheet.story_of`) to keep the names it found."""
        if not lines:
            return []
        sheet = (
            story_sheet.sheet_text(story)
            if story is not None
            else await self._brief(
                lines, source=source, target=target, title=title, names=names or {}
            )
        )

        # The same line twice gets translated once. Subtitle tracks repeat heavily — speaker
        # labels, sound effects, catchphrases, the channel's own sign-off — and because each
        # line is translated without its neighbours anyway, two identical lines have no reason
        # to come back different. Consistency and a smaller bill from the same change.
        #: A repeated line goes with the time it first has: the time is a hint, and one
        #: translation serves every repeat.
        first: dict[str, int] = {}
        for i, line in enumerate(lines):
            first.setdefault(line, i)
        picked = list(range(len(lines))) if windows is not None else list(first.values())
        size = batch_size()
        batches = [picked[i : i + size] for i in range(0, len(picked), size)]

        gate = asyncio.Semaphore(lanes())

        def told(batch: list[int]) -> str:
            """What a batch is sent besides its lines: the story sheet, and the video's own
            lines around it to read — the whole video, where it is not long
            (`story_sheet.episode_text`)."""
            return "\n\n".join(x for x in (sheet, story_sheet.episode_text(lines, batch)) if x)

        async def steady(batch: list[int]) -> list[str]:
            """One batch, asked again on its own after a failure that passes (`_passing`) —
            not the whole track. The wait is outside the gate, so other batches run in it."""
            for attempt in range(BATCH_TRIES):
                try:
                    async with gate:
                        return await self._batch(
                            [lines[i] for i in batch],
                            source=source,
                            target=target,
                            keep=keep,
                            names=names or {},
                            seconds=[seconds[i] for i in batch] if seconds is not None else None,
                            spoken=spoken,
                            windows=[windows[i] for i in batch] if windows is not None else None,
                            turns=[turns[i] for i in batch] if turns is not None else None,
                            story=told(batch),
                        )
                except MiscountedError:
                    raise
                except Exception as exc:
                    if attempt == BATCH_TRIES - 1 or not _passing(exc):
                        raise
                    wait = _wait_after(exc, attempt)
                    log.warning(
                        "translate.batch_retry",
                        engine=self.name,
                        lines=len(batch),
                        attempt=attempt + 1,
                        in_s=wait,
                        error=type(exc).__name__,
                    )
                    await asyncio.sleep(wait)
            raise AssertionError("unreachable: the last try returns or raises")

        async def run(batch: list[int]) -> list[str]:
            """One batch, and on a miscounted answer each half of it, down to a single line.

            A model joins lines it reads as one sentence: Whisper cuts Chinese speech fine —
            "妈", "对", "走了" each a line — and Claude, given 55 of them, joined fragments into
            whole Burmese sentences and handed back fewer, the same way twice (13 November).
            The count is not relaxed (`_checked_lines`); a shorter list gives the model less to
            join, and one line cannot be joined to anything. The gate is let go before the
            halves are asked, so they queue for it like any other batch.
            """
            try:
                return await steady(batch)
            except MiscountedError:
                if len(batch) == 1:
                    raise
                log.warning("translate.miscounted", engine=self.name, lines=len(batch))
                half = len(batch) // 2
                first, rest = await asyncio.gather(run(batch[:half]), run(batch[half:]))
                return first + rest

        done = await asyncio.gather(*(run(b) for b in batches))
        said = dict(zip(picked, [line for batch in done for line in batch], strict=True))
        log.info(
            "translate.track",
            engine=self.name,
            lines=len(lines),
            unique=len(picked),
            batches=len(batches),
            joined=sum(1 for i in picked if not said[i]) if windows is not None else 0,
        )
        if windows is not None:
            return [said[i] for i in picked]
        return [said[first[line]] for line in lines]

    async def _batch(
        self,
        lines: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...],
        names: dict[str, str],
        seconds: list[float] | None = None,
        spoken: bool = False,
        windows: list[tuple[int, int]] | None = None,
        turns: list[bool] | None = None,
        story: str = "",
    ) -> list[str]:
        out = await self._ask(
            lines,
            source=source,
            target=target,
            keep=keep,
            insist=None,
            names=names,
            seconds=seconds,
            spoken=spoken,
            windows=windows,
            turns=turns,
            story=story,
        )
        if windows is None:
            return await self._held(
                lines, out, source=source, target=target, keep=keep, names=names,
                seconds=seconds, spoken=spoken, story=story,
            )  # fmt: skip

        runs, apart = joins.runs(out, windows, target, turns, said=lines, source=source)
        if apart:
            #: A join past the limits cannot be cut back into its lines — the sentence was
            #: translated whole — so those lines are asked again, each on its own.
            log.info("translate.join_refused", lines=len(apart), target=target)
            redo = await self._ask(
                [lines[i] for i in apart],
                source=source,
                target=target,
                keep=keep,
                insist=None,
                names=names,
                seconds=[(windows[i][1] - windows[i][0]) / 1000 for i in apart],
                spoken=spoken,
                story=story,
            )
            for i, line in zip(apart, redo, strict=True):
                out[i] = line
            runs = sorted([*runs, *([i] for i in apart)])
        #: Checked as what they now are: each run one line, said in the time the run spans.
        held = await self._held(
            [" ".join(lines[i] for i in run) for run in runs],
            [out[run[0]] for run in runs],
            source=source,
            target=target,
            keep=keep,
            names=names,
            seconds=[(windows[run[-1]][1] - windows[run[0]][0]) / 1000 for run in runs],
            spoken=spoken,
            story=story,
        )
        joined = [""] * len(lines)
        for run, line in zip(runs, held, strict=True):
            if not line.strip():
                #: "" means "joined into the line before". On a line of its own it would
                #: hand its time to its neighbour, so it fails like a missing line.
                raise MiscountedError(
                    "The translation came back with lines missing. Try again, or shorten the text."
                )
            joined[run[0]] = line
        return joined

    async def _held(
        self,
        lines: list[str],
        out: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...],
        names: dict[str, str],
        seconds: list[float] | None,
        spoken: bool,
        story: str = "",
    ) -> list[str]:
        """A batch's translations held to the glossary and to the target language: the lines
        that lost a term, or came back (partly) untranslated, asked again naming what went
        wrong."""
        #: Every term and what it must come out as: a kept term as itself, a name as its
        #: saved spelling. One table, so both are checked the same way. Only names this batch
        #: actually says can be checked; the rest go to the prompt as possibly misheard.
        wanted = {t: t for t in keep} | _said(names, lines)

        # Checked, not hoped for. A dropped term is the failure the glossary exists to stop,
        # and it is invisible to anyone who cannot read the target — so the lines that lost
        # one are re-asked with the term named, rather than shipped and left to be noticed.
        missing = {
            i: dropped
            for i, (src, got) in enumerate(zip(lines, out, strict=True))
            if (
                dropped := [
                    t for t, want in wanted.items() if _holds(src, t) and not _holds(got, want)
                ]
            )
        }
        # The other way a line comes back wrong: not translated at all. Same retry, because
        # the remedy is the same — ask again, naming what went wrong.
        #: An empty answer to a line that said something is the same failure, and the one a
        #: request that lets lines be joined invites: "" there means "said in the line before".
        #: And the third: letters of a script that has no business there (`_garbled`).
        untranslated = [
            i
            for i, (src, got) in enumerate(zip(lines, out, strict=True))
            if _leaked(got, source=source, target=target)
            or _garbled(got, source=source, target=target)
            or (src.strip() and not got.strip())
        ]
        if untranslated:
            log.warning("translate.source_leaked", lines=len(untranslated), target=target)
            for i in untranslated:
                missing.setdefault(i, [])
        if missing:
            log.info("translate.retry", lines=len(missing), target=target)
            redo = await self._ask(
                [lines[i] for i in missing],
                source=source,
                target=target,
                keep=keep,
                insist=sorted({t for terms in missing.values() for t in terms}),
                whole=bool(untranslated),
                names=names,
                seconds=[seconds[i] for i in missing] if seconds is not None else None,
                spoken=spoken,
                story=story,
            )
            for (i, _), line in zip(missing.items(), redo, strict=True):
                out[i] = line
            # A line that leaks twice is not going to stop. Loud, because the caption will
            # ship half in the wrong script and no log below this one would say why.
            if stuck := [
                i
                for i in untranslated
                if _leaked(out[i], source=source, target=target)
                or _garbled(out[i], source=source, target=target)
                or not out[i].strip()
            ]:
                log.warning("translate.still_leaked", target=target, lines=len(stuck))
            still = {
                i: t
                for i, terms in missing.items()
                for t in terms
                if _holds(lines[i], t) and not _holds(out[i], wanted[t])
            }
            if still:
                # Not fatal: the rest of the translation is good, and a human reading the
                # target can fix one line. Loud in the log so it is not invisible.
                log.warning("translate.term_lost", target=target, terms=sorted(set(still.values())))
        return out


class ModelTranslator(_Checked):
    """Translation by any text engine — Gemini, Claude, OpenAI, whatever the "translate" order
    picks. The request carries every engine's settings at once; each engine reads its own and
    ignores the rest, so one request is what each engine was always sent."""

    def __init__(self, engine: ai.TextModel) -> None:
        self.engine = engine
        self.name = engine.name

    async def _brief(
        self, lines: list[str], *, source: str, target: str, title: str, names: dict[str, str]
    ) -> str:
        """The story sheet as every batch is sent it (`story_sheet.written`), or nothing."""
        story = await story_sheet.written(
            self.engine, lines, source=source, target=target, title=title, names=names
        )
        return story_sheet.sheet_text(story) if story is not None else ""

    async def _ask(
        self,
        lines: list[str],
        *,
        source: str,
        target: str,
        keep: tuple[str, ...],
        insist: list[str] | None,
        whole: bool = False,
        names: dict[str, str] | None = None,
        seconds: list[float] | None = None,
        spoken: bool = False,
        windows: list[tuple[int, int]] | None = None,
        turns: list[bool] | None = None,
        story: str = "",
    ) -> list[str]:
        pack = get_pack(target)
        ask = ai.Ask(
            parts=[
                _ask_text(
                    lines,
                    source=source,
                    target=target,
                    keep=keep,
                    insist=insist,
                    whole=whole,
                    names=names,
                    seconds=seconds,
                    spoken=spoken,
                    windows=windows,
                    turns=turns,
                    story=story,
                )
            ],
            system=[_SYSTEM, pack.llm_profile.for_translation],
            #: Room for the thinking as well as the answer: Claude counts both against this,
            #: and at 8,000 a batch of 57 Burmese lines, thought about against rules 8-10,
            #: was cut off mid-line (2 November). Grown with the batch; Gemini sends none.
            max_tokens=max(16_000, len(lines) * TOKENS_PER_LINE),
            # Claude: `_SYSTEM` is byte-identical for every request, so it reads at cache
            # prices. The language-specific half goes below the breakpoint, where it belongs.
            cached=1,
            think=True,
            # Gemini: translation is not a task that benefits from sampling — there is a right
            # answer and a set of worse ones — and a fixed temperature makes a bench repeatable.
            temperature=0.0,
            # Streamed: Gemini retries once on a stall (`ai.vendors.google.streamed`), and
            # Claude may then write past what one unstreamed response is allowed.
            stream=True,
        )
        try:
            answer = await self.engine.structured(ask, _Numbered)
        except httpx.TransportError as exc:
            log.warning("translate.stalled", lines=len(lines), target=target)
            raise TranslationUnavailableError(
                "Translation is taking too long right now. Try again in a minute."
            ) from exc
        out = answer.value
        if answer.cut_off:
            #: Too much for one answer, not a refusal: asked again in halves (`translate`), as
            #: a miscounted batch is. Even a whole answer is not kept — its last lines may be
            #: the ones cut short.
            log.warning("translate.cut_off", engine=self.name, lines=len(lines), target=target)
            raise MiscountedError(
                "The translation ran out of room for this many lines. Try again, or shorten "
                "the text."
            )
        if out is None:
            # A blocked response parses to nothing. Say which, because "translation failed"
            # sends an operator looking at the network and a safety block is not that.
            raise TranslationUnavailableError(
                "the translator returned nothing for that text. If it is a transcript of "
                "something sensitive, translating it here may not be possible."
            )
        log.info(
            "translate",
            engine=self.name,
            # Which version actually answered — the model setting is an alias by default, so
            # without this a quality change between deploys would have no record anywhere.
            model=answer.model,
            source=source,
            target=target,
            lines=len(lines),
        )
        if out.plain:
            got_plain = [item.text for item in out.lines]
            if seconds is not None or windows is not None:
                got_plain = [_TIMED.sub("", line, count=1) for line in got_plain]
            return _checked_lines(got_plain, len(lines), source=source, target=target)
        #: By number, not by place. A number given twice is one line answered in two pieces;
        #: a number outside the request is nothing that was asked.
        by_n: dict[int, str] = {}
        for item in out.lines:
            if 1 <= item.n <= len(lines):
                by_n[item.n] = f"{by_n[item.n]} {item.text}" if item.n in by_n else item.text
        got: list[str | None] = [by_n.get(i + 1) for i in range(len(lines))]
        if seconds is not None or windows is not None:
            #: The time each line was shown with is the model's to read, not to repeat.
            got = [None if line is None else _TIMED.sub("", line, count=1) for line in got]
        missing = [i for i, line in enumerate(got) if line is None]
        if missing:
            log.warning(
                "translate.lines_missing", engine=self.name, lines=len(lines), missing=len(missing)
            )
            if len(missing) == len(lines):
                #: Nothing to keep: the batch is asked again in halves (`translate`).
                raise MiscountedError(
                    "The translation came back with lines missing. Try again, or shorten the text."
                )
            if windows is not None:
                #: Asked to join, a line left out is a line joined without its "" — how Claude
                #: answered on 13 November. It is read as joined into the line before, and
                #: `joins.runs` holds the join to the limits: one that breaks them is asked again
                #: line by line, the line before included, so nothing is said twice.
                for i in missing:
                    got[i] = ""
            else:
                #: Only what is missing is asked again; what came back is kept.
                redo = await self._ask(
                    [lines[i] for i in missing],
                    source=source,
                    target=target,
                    keep=keep,
                    insist=insist,
                    whole=whole,
                    names=names,
                    seconds=[seconds[i] for i in missing] if seconds is not None else None,
                    spoken=spoken,
                    story=story,
                )
                for i, line in zip(missing, redo, strict=True):
                    got[i] = line
        return _checked_lines(
            [line or "" for line in got], len(lines), source=source, target=target
        )


#: A line's time as `_ask_text` shows it — "[3.2 s] ", or "[47.1 to 47.8 s] " where lines may
#: be joined, with `joins.NEW_SPEAKER` after it on a new speaker's line — should a model echo it.
_TIMED = re.compile(
    r"^\s*\[\d+(?:\.\d+)?(?:\s*to\s*\d+(?:\.\d+)?)?\s*s\]\s*"
    rf"(?:{re.escape(joins.NEW_SPEAKER)}\s*)?"
)


def _ask_text(
    lines: list[str],
    *,
    source: str,
    target: str,
    keep: tuple[str, ...],
    insist: list[str] | None,
    whole: bool,
    names: dict[str, str] | None = None,
    seconds: list[float] | None = None,
    spoken: bool = False,
    windows: list[tuple[int, int]] | None = None,
    turns: list[bool] | None = None,
    story: str = "",
) -> str:
    """The request, identical whichever engine receives it — so a bench comparing two
    engines is comparing the engines and not two differently-worded prompts.

    With `story`, the sheet read off the whole track (`ModelTranslator._brief`) goes before
    the lines: in the request rather than the system prompt, which stays byte-identical so
    every batch reads it at cache prices.

    With `seconds`, each line goes with how long it is on screen, and the request says whether
    it will be spoken or read in that time: Burmese is said about 1.6 times faster than it is
    read, so the same window holds very different lengths of each (rule 3).

    With `windows`, each line goes with when it is said instead, and the lines may be joined
    (`joins.rule`): the gaps between them are part of what says where a sentence ends. A
    line `turns` marks as a new speaker's says so (`joins.NEW_SPEAKER`)."""
    timed = seconds is not None or windows is not None
    if windows is not None:
        marks = turns if turns is not None else [False] * len(windows)
        shown = [
            f"[{a / 1000:.1f} to {b / 1000:.1f} s] " + (f"{joins.NEW_SPEAKER} " if new else "")
            for (a, b), new in zip(windows, marks, strict=True)
        ]
    elif seconds is not None:
        shown = [f"[{s:.1f} s] " for s in seconds]
    else:
        shown = [""] * len(lines)
    return (
        #: First, so every batch of a track opens with the same text — the sheet and the
        #: video's lines — and a provider that caches a shared opening reads it once.
        (f"{story}\n\n" if story else "")
        + f"Translate from {endonym_of(source)} ({source}) to {endonym_of(target)} ({target}).\n"
        f"Return exactly {len(lines)} lines, in order, each with the number it has below.\n"
        + (joins.rule(len(lines)) if windows is not None else "")
        + (
            "Each line starts with its time on screen, in brackets; that is not part "
            "of the line, and not part of its translation. The translation will be "
            + (
                "spoken aloud by a voice in that time — a voice says more in a second than a "
                "reader reads.\n"
                if spoken
                else "read as a caption in that time.\n"
            )
            if timed
            else ""
        )
        + _row_rule(target)
        + _glossary(keep, insist, *_split(names or {}, lines))
        + (
            f"\nThe previous attempt left part of the {endonym_of(source)} untranslated, or wrote "
            f"letters of another script into a word. Every word must be in {endonym_of(target)}, "
            "written in its own script, except the terms listed above.\n"
            if whole
            else ""
        )
        + "\n"
        + "\n".join(f"{i + 1}. {shown[i]}{line}" for i, line in enumerate(lines))
    )


def _row_rule(target: str) -> str:
    """How long a caption row is in the target language, for rule 7 of `_SYSTEM`. Counted as
    a reader counts — stacked marks are part of their letter — so a Burmese row is not cut
    short by the marks it is built from."""
    try:
        budget = get_pack(target).typography.line_chars
    except Exception:
        return ""
    return (
        f"One caption row holds about {budget} characters of {endonym_of(target)} (not counting "
        "marks that stack on a letter). Break any translation longer than that into two rows "
        "with one newline, at a natural pause.\n"
    )


def _checked_lines(got: list[str], wanted: int, *, source: str, target: str) -> list[str]:
    """One line out per line in, or a clear failure.

    Padding a short answer would be worse than raising: a caption track one line short puts
    every later subtitle against the wrong moment in the video, which is far harder to spot
    than an error message.
    """
    if len(got) != wanted:
        raise MiscountedError(
            "The translation came back with lines missing. Try again, or shorten the text."
        )
    return [_rows(line, target) for line in got]


def _rows(line: str, target: str) -> str:
    """A translated line as at most two caption rows, broken only where it needs breaking.

    The translator is asked to break a line too long for one row at a natural point — see
    `_ask_text` — because it is the one place that knows where the phrases are. Burmese is
    written without spaces, and a renderer left to wrap it cut words in half ("အစီရင် | ခံစာ").

    Held to that here rather than trusted: a third row is folded back into the second, and a
    break in a line that fits on one row is taken out again — two rows of a short line read
    worse than one.

    Rows folded together are joined with a space in every script. The translator breaks at a
    pause, between phrases, and Burmese writes a space between phrases: joined with nothing,
    the last phrase of one row ran into the first of the next.
    """
    rows = [r.strip() for r in line.strip().split("\n") if r.strip()]
    if not rows:
        return ""
    budget = joins.row_chars(target)
    if len(rows) > 2:
        rows = [rows[0], " ".join(rows[1:])]
    if len(rows) == 2 and seen(" ".join(rows)) <= budget:
        rows = [" ".join(rows)]
    return "\n".join(rows)


_SYSTEM = """You translate the lines of a video — often a drama or a long talk — line by line. The
same translation is shown as subtitles and, on a dub, spoken by a voice: write it so it reads
well and sounds like a person talking.

Before you write, read the lines you are given as a scene, with the story notes if there are
any: who is speaking, to whom, what they want, and what has just happened. Every rule below
depends on that.

Rules, in order of importance:
1. Return exactly one translation per input line, in the same order. Never merge two lines
   into one, never split one into two, unless the request says lines may be joined — and
   then only as it says. Each line's timing is fixed to the video. (Breaking one long line
   into two rows with a newline, as below, is not splitting it.) When one sentence is
   spread over several lines, fragments and all, translate the sentence as a whole, then
   lay it back over the same lines in the target language's order — each line holding the
   part of it said at that moment, none of them empty.
2. Output only the translation. No commentary, no notes, no transliteration, no brackets,
   no quotation marks that were not in the source.
3. Translate each line completely and naturally, as it would be said in the target language.
   Never leave out what a line says to make it shorter: every fact, name, number, reason,
   condition, threat and joke stays. Do not summarise, and do not pad. Where a line shows how
   long it is on screen, fit it to that time: a tighter natural phrasing where a literal one
   plainly would not fit, never a shorter meaning. Lines that still run long are shortened
   afterwards, against their exact timing.
4. Preserve names, numbers and units. Do not localise currencies or measurements. Write
   every name in the target language's own script, spelled as the story notes or the names
   given spell it, and the same way every time — never in the source's characters and never
   in Latin letters, unless the source itself writes it in Latin letters.
5. If a line is a sound effect, a speaker label, or otherwise not speech, translate it the way
   subtitlers do rather than describing it.
6. Match the register of the source. Casual speech stays casual.
7. A caption row holds a limited number of characters. When a translation is longer than
   that, put one newline in it where a reader would pause — after a phrase or clause, never
   inside a word or a name — so the two rows are about the same length. A line that fits on
   one row has no newline. Never more than one newline in a line.
8. Translate what is meant. An idiom or a set phrase becomes the expression the target
   language uses for the same thing, never its words one by one: 铁饭碗, an "iron rice bowl",
   is a secure job for life, not a bowl made of iron.
9. The lines are a transcript of speech and may be misheard. A word or a name that makes no
   sense in the scene is most likely a near-sounding one that does: translate what the speaker
   most likely said, from the lines around it, and spell each name the same way throughout.
10. A short reply ("Yes.", "Want to.", "Nice name.") becomes a complete, natural sentence in
   the target language, carrying over what it answers from the line before.
11. A line that is the lyrics of a song — sung, or playing over the scene — rather than
   someone speaking is translated as a lyric and marked with ♪ at its start and end:
   "♪ the words ♪". A sung line too misheard to make out is answered "♪" alone, never with
   words guessed to fill it.
12. The source's punctuation may be guessed from the words alone, by a model that never heard
   the voice rise: a question with no question word in it often ends in "。" or ".". Decide
   from the scene whether each line asks — a reply follows it, it repeats the last speaker's
   words back in doubt, it challenges them — and translate a question as a question in the
   target language, whatever mark the source line ends in.
13. Each person keeps their own voice. Choose how they speak — the words for "I" and "you",
   how they address the other, how polite or rough they are — from who they are and who they
   are talking to, and keep that the same for the same pair throughout. Insults, teasing,
   flirting and double meanings stay what they are, in the target language's own way of
   saying them.
14. A line that is a narrator, or someone's thoughts rather than speech, is plain storytelling
   in the target language, with none of the endings spoken to another person carries.
15. The time and place of the story decide its words: an institution, an office, a crime or
   a thing of that era is called what the target language calls it, not explained.

Before you answer, check: as many lines as you were given, in order; each one says what its
own source line says, not the line before or after it; nothing left in the source's script;
every name spelled the same way."""


#: Word-boundary matching for terms written in a script that has word boundaries. Burmese and
#: Thai have none, so a substring check is the only option there — and the terms that matter in
#: those languages are Latin loanwords anyway, which do have boundaries.
def _holds(text: str, term: str) -> bool:
    """Whether `term` survives in `text`, ignoring case."""
    if not term:
        return False
    lowered, needle = text.lower(), term.lower()
    if term.isascii():
        return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", lowered) is not None
    return needle in lowered


#: Never counted as untranslated, whatever the pair. See `_leaked`.
LATIN = ((0x0041, 0x024F),)
#: Accents that sit on Latin letters, which every script here may carry with them.
LATIN_MARKS = ((0x0300, 0x036F),)


def _garbled(text: str, *, source: str, target: str) -> bool:
    """Whether `text` has a letter or a mark of a third script in it — neither the target's,
    nor the source's, nor Latin.

    A model writing Burmese now and then slips a Khmer or Thai sign into a word, which no
    reader of Burmese can read: "တ្យာ" and "ပြួត" in one translated episode (26 November).
    Unlike a source word left in (`_leaked`), there is no reason for one ever to be there,
    so a single one is enough to ask for the line again.
    """
    try:
        src, tgt = get_pack(source).typography, get_pack(target).typography
    except Exception:
        return False
    allowed = (*tgt.script, *src.script, *LATIN, *LATIN_MARKS)
    return any(
        unicodedata.category(ch)[0] in "LM" and not any(lo <= ord(ch) <= hi for lo, hi in allowed)
        for ch in text
    )


def _leaked(text: str, *, source: str, target: str) -> bool:
    """Whether `text` is still substantially in the source's script rather than the target's.

    A model translating into a low-resource language sometimes gives up part way and copies
    the source through. It is not a garbled output — it is fluent, correctly punctuated, and
    completely undetectable to anyone on the team who does not read the target. Measured on
    six parallel lines, SeamlessM4T into Burmese leaves 22% of Japanese and 12% of Korean
    untranslated; English and Chinese come through clean. So the same model is fine for one
    source language and unusable for another, and only a check per line can tell you which.

    Latin is never counted as leakage: a kept glossary term, a product name or a number is
    supposed to survive, and every script here admits them.
    """
    try:
        src, tgt = get_pack(source).typography, get_pack(target).typography
    except Exception:
        return False

    def inside(ch: str, ranges: tuple[tuple[int, int], ...]) -> bool:
        return any(lo <= ord(ch) <= hi for lo, hi in ranges)

    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    # Latin is exempt no matter what the source language is. When translating *from* English
    # this is the whole ballgame: "Computer" and "Install" surviving into a Burmese line is
    # the glossary working exactly as intended, and counting it as leakage would make the
    # check fire hardest on the output it should like best.
    foreign = sum(
        1
        for c in letters
        if not inside(c, LATIN) and inside(c, src.script) and not inside(c, tgt.script)
    )
    # One stray character is a proper noun or a quoted term; a tenth of the line is a failure
    # to translate. The threshold is deliberately forgiving — a false alarm costs one retry.
    return foreign / len(letters) > 0.10


def _split(names: dict[str, str], lines: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Names the lines say exactly, and the rest — minus any whose spelling is already
    covered by an exact one, which would only repeat it."""
    said = _said(names, lines)
    taken = set(said.values())
    return said, {t: v for t, v in names.items() if t not in said and v not in taken}


def _said(names: dict[str, str], lines: list[str]) -> dict[str, str]:
    """The names these lines contain exactly as saved."""
    return {t: v for t, v in names.items() if any(_holds(line, t) for line in lines)}


def _glossary(
    keep: tuple[str, ...],
    insist: list[str] | None,
    names: dict[str, str] | None = None,
    heard: dict[str, str] | None = None,
) -> str:
    """The do-not-translate list and the fixed spellings, as prompt text.

    `names` are in the lines exactly as saved; `heard` are the channel's other names, which
    the lines may contain misheard.
    """
    if not keep and not names and not heard:
        return ""
    block = ""
    if keep:
        terms = ", ".join(f'"{t}"' for t in keep)
        block += (
            "\nLeave these exactly as written, in their original script, wherever they appear. "
            "Do not translate, transliterate, inflect or decline them; build the sentence "
            f"around them:\n{terms}\n"
        )
    if names:
        pairs = "\n".join(f'"{t}" -> "{v}"' for t, v in names.items())
        block += (
            "\nThese names already have a translation, used in earlier episodes. Wherever the "
            "name on the left appears, write exactly the spelling on the right — not another "
            f"spelling of it, and not the original:\n{pairs}\n"
        )
    if heard:
        pairs = "\n".join(f'"{t}" -> "{v}"' for t, v in heard.items())
        block += (
            "\nThe transcript may have misheard some names from earlier episodes, and spelled "
            "them differently from how they were saved. If a line contains a name that is "
            "clearly one of these misheard — the same sound, or nearly the same spelling — "
            "write the spelling on the right. A different name stays a different name; do not "
            f"force a match:\n{pairs}\n"
        )
    if insist:
        named = ", ".join(f'"{t}"' for t in insist)
        block += (
            f"\nThe previous attempt dropped {named}. Those must appear exactly as listed "
            "above this time — kept as written, or in the spelling given for a name.\n"
        )
    return block


_CONDENSE = """You tighten subtitle lines that are too long to read in the time they are on screen.

You are given lines already in the target language, each with a character budget. Rewrite each
one to fit its budget.

Rules, in order of importance:
1. Return exactly one rewrite per input line, in the same order. Never merge or split lines.
2. Stay in the same language as the input. This is not a translation — do not switch scripts.
3. Meaning first, brevity second. Drop hedges, fillers, repeated subjects and anything the
   picture already shows. Never drop a fact, a name, a number or a negation.
4. It must still read as something a person would say. A telegram is not an improvement.
5. If a line already fits, return it unchanged rather than rewriting it for its own sake.
6. Come close to the budget — use most of it. Cut only what has to go for the line to fit:
   a line well under its budget has lost words it had room for, and that is a worse line,
   not a better one. Keep everything else as it was.
7. Budgets are a target, not a hard cap. Going slightly over beats mangling the sentence."""


#: How long `condense` waits before asking a busy engine again for one batch. Gemini's busy
#: spells (503, "high demand") last seconds to a minute.
CONDENSE_WAITS_S = (5, 20, 45)


async def condense(lines: list[str], budgets: list[int], *, language: str) -> list[str]:
    """Shorten lines that cannot be read in the time they have.

    The counterpart to `execution.timing.fit`, and needed because that function runs out of
    room. Widening a cue can only use silence that exists, and a densely narrated video has
    almost none: on a real 3:16 video, 35 of 36 Burmese lines were too fast and widening
    recovered 3. The remaining problem is not the timing, it is that the text is twice as long
    as the window — which only rewriting can fix.

    This is the part of the job a model is genuinely better at than an algorithm. Truncating
    to the budget is trivial and produces nonsense; deciding *which words carry the meaning*
    is the whole task. Hence a rewrite with an explicit per-line budget, in the language the
    line is already in.

    Returns the input unchanged when no engine is configured, so a caller can offer this
    without checking first.
    """
    if not lines:
        return []

    engine = translator()
    if isinstance(engine, NoTranslator):
        return list(lines)

    #: The engine translation runs on, in the "translate" order — Gemini by default.
    model = ai.text("translate")
    if model is None:
        return list(lines)

    gate = asyncio.Semaphore(lanes())

    async def batch(start: int) -> list[str]:
        part = lines[start : start + CONDENSE_BATCH]
        for wait in (*CONDENSE_WAITS_S, None):
            try:
                async with gate:
                    return await _condensed(
                        model, part, budgets[start : start + CONDENSE_BATCH], language=language
                    )
            except Exception as exc:
                if not _passing(exc):
                    raise
                if wait is None:
                    break
                log.info("condense.busy", language=language, wait_s=wait)
                await asyncio.sleep(wait)
        #: Shorter lines are a refinement of lines that are already right: a batch the
        #: engine is too busy for stays as it was, and the others are kept. One 503 among
        #: eight batches used to throw away all 150 shortened lines of an episode's dub
        #: (24 November).
        log.warning("condense.batch_skipped", language=language, lines=len(part))
        return list(part)

    done = await asyncio.gather(*(batch(i) for i in range(0, len(lines), CONDENSE_BATCH)))
    kept = [line for part in done for line in part]
    log.info(
        "condense",
        language=language,
        lines=len(lines),
        shortened=sum(1 for a, b in zip(lines, kept, strict=True) if a != b),
    )
    return kept


async def _condensed(
    model: ai.TextModel, lines: list[str], budgets: list[int], *, language: str
) -> list[str]:
    """One batch of `condense`: its lines tightened, or as they were when the answer cannot
    be used."""
    pack = get_pack(language)
    asked = "\n".join(
        f"{i + 1}. [{budget} chars] {line}"
        for i, (line, budget) in enumerate(zip(lines, budgets, strict=True))
    )
    ask = ai.Ask(
        parts=[f"Tighten these {len(lines)} lines to their budgets.\n\n{asked}"],
        system=[_CONDENSE, pack.llm_profile.system_suffix],
        temperature=0.0,
        #: Room for the answer, and streamed on Gemini. At the default 4,000 tokens a recap's
        #: Burmese passages — several hundred characters each, at about two characters a
        #: token — were cut off mid-string, the JSON could not be read, and every passage
        #: stayed as long as it was (1 November: "EOF while parsing… column 4715"; again on
        #: the 2nd at column 7876).
        max_tokens=CONDENSE_TOKENS,
        stream=True,
    )
    out = (await model.structured(ask, _Lines)).value
    if out is None or len(out.lines) != len(lines):
        #: The original is a worse subtitle than a shorter one, and a better one than a
        #: mangled or misaligned rewrite. A failed tighten changes nothing.
        log.warning("condense.unusable", language=language, asked=len(lines))
        return list(lines)

    #: A rewrite that left the target language is not a shortening, it is a different bug —
    #: and it would be burnt into the video. Each line is kept only if it is still in the
    #: language it started in and actually shorter.
    return [
        new if (len(new) < len(old) and _still_written_in(new, old, language)) else old
        for old, new in zip(lines, out.lines, strict=True)
    ]


_EXPAND = """You extend a short narration script so it fills the time the creator asked for.

You are given the script and how many more seconds of speech are needed.

Rules, in order of importance:
1. Add substance, never length for its own sake. A new example, a consequence, a detail, the
   next turn in the story. Never restate what is already there in more words.
2. Keep the creator's voice, register and vocabulary. This is their script; you are writing
   the parts they did not get to, not improving the parts they did.
3. Never change a line that is already there. Return the original lines untouched, with your
   additions placed where they belong in the flow.
4. Stay in the same language as the input.
5. Each line must be one spoken sentence. No headings, no stage directions, no speaker names.
6. Getting close to the target beats hitting it exactly. Padding to reach a number is the
   failure this whole task exists to avoid."""


async def expand(
    lines: list[str], *, language: str, needed_seconds: int
) -> tuple[list[str], set[int]]:
    """Fill a script out toward a target length, and say which lines are new.

    Returns the whole script and the indices that were added, because the creator has to be
    able to see and cut them. An expansion the creator cannot distinguish from their own
    writing is how a tool quietly changes what someone meant to say.

    The instinct this serves is real — length targets drive monetisation — but "make it
    longer" is also how faceless channels produce filler. Hence a prompt that asks for another
    example rather than more words, and a return value built for review rather than trust.
    """
    if not lines or needed_seconds <= 0:
        return list(lines), set()

    model = ai.text("translate")
    if model is None:
        return list(lines), set()

    pack = get_pack(language)
    joined = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
    ask = ai.Ask(
        parts=[f"This script runs about {needed_seconds} seconds short. Extend it.\n\n{joined}"],
        system=[_EXPAND, pack.llm_profile.system_suffix],
        temperature=0.4,
    )
    out = (await model.structured(ask, _Lines)).value
    if out is None or len(out.lines) < len(lines):
        #: A shorter answer than the input means it rewrote rather than extended, which is the
        #: one thing rule 3 forbids. The creator's script is returned untouched.
        log.warning("expand.unusable", language=language, asked=len(lines))
        return list(lines), set()

    original = list(lines)
    added: set[int] = set()
    for i, line in enumerate(out.lines):
        if original and line.strip() == original[0].strip():
            original.pop(0)
            continue
        added.add(i)

    #: Every original line has to still be in there, in order. If any went missing the model
    #: edited the creator's words, and the whole result is discarded rather than part-trusted.
    if original:
        log.warning("expand.dropped_lines", language=language, missing=len(original))
        return list(lines), set()

    log.info("expand", language=language, was=len(lines), now=len(out.lines), added=len(added))
    return list(out.lines), added


def _still_written_in(new: str, old: str, language: str) -> bool:
    """Whether a tightened line is still in the language it started in.

    The failure this catches is a model that "shortens" a Burmese line by answering in
    English. That is not caught by `_leaked`, which exempts Latin on purpose — a kept product
    name or a number is not leakage — so the test here is the opposite one: the line had
    characters in this script before, and it must still have them after.

    Proportional rather than absolute, because a line that was half Latin to begin with (a
    product name, a URL) should not be held to the same count as one that was not.
    """
    ranges = get_pack(language).typography.script

    def native(text: str) -> int:
        return sum(any(lo <= ord(ch) <= hi for lo, hi in ranges) for ch in text)

    had = native(old)
    if not had:
        return True
    return native(new) >= had * 0.4


class _Found(BaseModel):
    term: str = Field(
        description="The words in the source line that were translated as the given spelling, "
        "copied exactly as they appear there. Empty if the source line does not contain them."
    )


async def source_of(spelled: str, *, original: str, translated: str) -> str | None:
    """Which words of `original` became `spelled` in `translated`.

    A name is saved from the translated line — that is the one the creator reads, and often
    the only one: someone editing Burmese captions of a Chinese video may not read the
    Chinese at all. But translation finds a name by its *source* text, so the source text has
    to come from somewhere, and asking the creator for it got the Burmese typed in twice.

    Checked rather than trusted: the answer must be copied from the source line, and must not
    be the spelling itself. `None` when no engine can answer, or the answer fails either
    check, and the creator is asked instead.
    """
    spelled, original = spelled.strip(), original.strip()
    model = ai.text("translate")
    if not spelled or not original or model is None:
        return None

    ask = ai.Ask(
        parts=[
            f"Source line:\n{original}\n\nIts translation:\n{translated}\n\n"
            f'Which words of the source line were translated as "{spelled}"?'
        ],
        system=[
            "You align a subtitle line with its translation. Given a span of the "
            "translation, return the span of the source line it translates, copied "
            "character for character from the source line. Return only that span."
        ],
        temperature=0.0,
    )
    out = (await model.structured(ask, _Found)).value
    term = out.term.strip() if out is not None else ""
    if not term or term not in original or term == spelled:
        log.info("translate.source_of.unfound", spelled=spelled)
        return None
    return term


def translator() -> Translator:
    """The engine for this deployment: the first of the "translate" order (`AI_ORDER_TRANSLATE`,
    else `AI_ORDER`, else Gemini, Claude, OpenAI) that has a key here.

    Gemini first by default on measured quality for Burmese, not on preference — see
    `ai.order.BUILT_IN`. Claude is a capable second and needs no extra key where the planner is
    already running; OpenAI, once `OPENAI_MODEL` is set, is third until it is measured. With
    `AI_FALLBACK`, all of them in turn, the next asked when one is spent.
    """
    model = ai.text("translate")
    return NoTranslator() if model is None else ModelTranslator(model)


async def translate_segments(
    segments: list[Segment],
    *,
    source: str,
    target: str,
    keep: list[str] | None = None,
    names: dict[str, str] | None = None,
    spoken: bool = False,
    join: bool = False,
    turns: Sequence[bool] | None = None,
    title: str = "",
    story: Story | None = None,
) -> list[Segment]:
    """Translate timed text, keeping every timing exactly as it was — each line fitted to its
    own time, as speech (`spoken`, a dub's or a narration's) or as a caption to read.

    `title`, the video's name, helps the story sheet read before the lines
    (`ModelTranslator._brief`); a caller that read the sheet itself (`story_sheet.story_of`)
    passes it as `story` instead.

    With `join`, lines that are pieces of one sentence may be joined (`Translator.translate`'s
    `windows`): the run's translation is on its first segment, and each segment joined into
    it comes back with "" for its text, its timing as it was — the caller merges them. The
    segments' `start_ms` must then be their real place in the video, in order. `turns`, one
    per segment, marks those a new speaker starts, which are never joined into the one before.

    A no-op when the languages match, which is the common case — most projects are not
    translations, and the caller should not have to check.
    """
    if source == target or not segments:
        return segments

    said = [s.text for s in segments]
    done = await translator().translate(
        said,
        source=source,
        target=target,
        keep=tuple(keep or ()),
        names=names,
        spoken=spoken,
        #: One or the other: a line's window says how long it is on screen as well.
        seconds=None if join else [s.duration_ms / 1000 for s in segments],
        windows=[(s.start_ms, s.end_ms) for s in segments] if join else None,
        turns=list(turns) if join and turns is not None else None,
        title=title,
        story=story,
    )
    return [
        Segment(text=text, start_ms=s.start_ms, duration_ms=s.duration_ms)
        for s, text in zip(segments, done, strict=True)
    ]
