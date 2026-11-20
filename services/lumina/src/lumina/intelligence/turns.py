"""Where one speaker stops and another starts, inside lines a speech engine heard as one.

A speech engine cuts lines at pauses and sentence ends, and a quick reply has neither: at 9:48
of a drama, "我不希望在大院里看见第二件重样的" (a customer: "…a second one like it") and "放心"
(the seller: "don't worry") came out as one subtitle, with no pause between them and no mark,
because the punctuation model reads text and hears nothing (15 November).

Speaker diarization was measured first and did not do it: on that scene it heard the customer
and the seller as one voice for ten seconds, and found 68 speakers in fifteen minutes. A reader
sees the turn at once, from what is said — so a text model is asked, and the characters' own
times (Paraformer times every one) turn its answer into an exact cut.

Asked of the smart tier — the fast one missed the turns this exists for (`_asked`) — and checked
rather than trusted: the text a turn starts at must be in the line, on a character boundary,
and each part long enough to read (`lines.cut_before`). A line with no timed words is never
cut.

**Deliberate fallback:** when no text engine is set up, one is briefly unavailable, or its
provider refuses the request (a rejected key, a spent quota), the lines are kept as heard — the
subtitles are as they were before this step existed — and the log says so (`turns.skipped`).
Anything else — our own bug — is raised.
"""

from __future__ import annotations

import asyncio
import unicodedata
from typing import Any

import structlog
from pydantic import BaseModel, Field

from lumina.intelligence.languages import LanguagePack, UnsupportedLanguageError, get_pack
from lumina.platform import ai, failures
from lumina.platform.ai import limits
from lumina.transcript.lines import Segment, Word, cut_before

log = structlog.get_logger(__name__)

#: Lines per request: the answer is a handful of short quotes, so the batch is sized by what
#: the model reads — enough of the scene around each line to tell who is speaking.
BATCH = 80
#: Requests in flight at once, as translation runs them.
LANES = 4

_SYSTEM = """You read the transcript of a video's speech — a drama, an interview, a vlog — line by
line, as a speech engine cut it, and find the lines that hold more than one speaker.

A speech engine cuts lines at pauses, and a quick reply comes with no pause. So one line can
hold one person's sentence and another person's answer, run together: in
"我不希望在大院里看见第二件重样的放心。" a customer says she does not want to see a second one
like it, and the seller answers "放心" — don't worry.

For each line that holds a change of speaker, give where each new speaker starts: the first
characters the new speaker says, copied exactly from the line.

Rules:
1. Only a change of person. One person's sentence stays whole, however long, through its
   clauses and its pauses. Narration is one speaker.
2. Only when it is clear from what is said: a reply, an answer, a question back, a different
   person talking. When unsure, leave the line as it is.
3. Copy exactly from the line, from the first character the new speaker says: two to four
   characters, or one if the turn is one character long. Never correct, translate or add
   punctuation.
4. List only the lines that need it. Most lines hold one speaker and are not listed."""


class _Turn(BaseModel):
    n: int = Field(description="The line's number, as given.")
    starts: list[str] = Field(
        description="Where each new speaker starts in the line: the first characters they "
        "say, copied exactly, in the order they come."
    )


class _Turns(BaseModel):
    lines: list[_Turn] = Field(default_factory=list)


async def split(lines: list[dict[str, Any]], *, language: str) -> list[dict[str, Any]]:
    """The heard lines with each change of speaker inside one made a line of its own. A line
    a new speaker starts carries `"turn": True`, which keeps translation from joining it
    back into the line before (`translate._runs`). Lines as stored by the hearing steps:
    `text`, `start_ms`, `duration_ms`, and `words` where the engine timed them."""
    if not any(line.get("words") for line in lines):
        return lines
    engine = ai.text("translate")
    if engine is None:
        log.info("turns.skipped", reason="no text engine")
        return lines

    pack: LanguagePack | None
    try:
        pack = get_pack(language)
    except UnsupportedLanguageError:
        #: A file heard in no named language (`auto`): cut by the script the words are in.
        pack = None
    lanes = asyncio.Semaphore(LANES)

    async def batch(start: int) -> dict[int, list[str]]:
        async with lanes:
            return await _asked(engine, lines[start : start + BATCH], start, language)

    try:
        found = await asyncio.gather(*(batch(i) for i in range(0, len(lines), BATCH)))
    except Exception as exc:
        #: Any answer from the provider that says no — a key it rejects, a quota spent — as
        #: well as one that is briefly down. This step only improves lines that are already
        #: usable: a rejected Gemini key (401) failed the whole transcribe step, and the
        #: video with it, over a split it can do without (19 November).
        refused = limits.status_of(exc) is not None
        if not (refused or failures.transient(exc)):
            raise
        log.warning(
            "turns.skipped",
            reason="engine refused" if refused else "engine unavailable",
            error=type(exc).__name__,
            status=limits.status_of(exc),
        )
        return lines
    starts = {n: quoted for part in found for n, quoted in part.items()}

    out: list[dict[str, Any]] = []
    cuts = 0
    for i, line in enumerate(lines):
        pieces = _cut(line, starts.get(i, []), pack)
        cuts += len(pieces) - 1
        out.extend(pieces)
    log.info("turns", lines=len(lines), cut=cuts, engine=engine.name)
    return out


async def _asked(
    engine: ai.TextModel, lines: list[dict[str, Any]], first: int, language: str
) -> dict[int, list[str]]:
    """One batch: line index (in the whole track) → where new speakers start in it."""
    try:
        named = get_pack(language).english_name
    except UnsupportedLanguageError:
        named = "the language it is in"
    shown = "\n".join(f"{i + 1}. {str(line['text']).strip()}" for i, line in enumerate(lines))
    ask = ai.Ask(
        parts=[f"The transcript is in {named}.\n\n{shown}"],
        system=[_SYSTEM],
        #: The smart tier, not the fast: on 178 lines of that drama the fast one (Haiku) found
        #: one turn and missed both at 9:48 and 9:57; Sonnet found fourteen, both among them,
        #: in thirteen seconds.
        temperature=0.0,
        max_tokens=4_000,
    )
    answer = await engine.structured(ask, _Turns)
    if answer.value is None:
        #: Nothing usable — cut off, or declined: this batch's lines stay as heard.
        log.warning("turns.unusable", lines=len(lines), cut_off=answer.cut_off)
        return {}
    return {
        first + t.n - 1: [s for s in t.starts if s.strip()]
        for t in answer.value.lines
        if 1 <= t.n <= len(lines)
    }


def _cut(
    line: dict[str, Any], quoted: list[str], pack: LanguagePack | None
) -> list[dict[str, Any]]:
    """A line cut where each quoted turn starts, as stored lines; the line whole when it has no
    timed words or a quote cannot be placed."""
    words = [Word(str(t), int(a), int(b)) for t, a, b in line.get("words") or []]
    if not quoted or not words:
        return [line]
    segment = Segment(
        str(line["text"]), int(line["start_ms"]), int(line["duration_ms"]), tuple(words)
    )
    pieces = [segment]
    for quote in quoted:
        last = pieces[-1]
        at = _word_at(last.words, quote)
        made = cut_before(last, at, pack) if at is not None else None
        if made is None:
            log.info("turns.unplaced", quote=len(quote))
            continue
        pieces[-1:] = list(made)
    if len(pieces) == 1:
        return [line]
    return [
        {
            **{
                k: v
                for k, v in line.items()
                if k not in ("text", "start_ms", "duration_ms", "words")
            },
            "text": p.text,
            "start_ms": p.start_ms,
            "duration_ms": p.duration_ms,
            "words": [[w.text, w.start_ms, w.end_ms] for w in p.words],
            #: Every piece after the first starts a new speaker; the first keeps the line's own.
            **({"turn": True} if i or line.get("turn") else {}),
        }
        for i, p in enumerate(pieces)
    ]


def _word_at(words: tuple[Word, ...], quote: str) -> int | None:
    """The index of the word the quoted text starts at — the first such place after the line's
    first word — or None when it is not there, or starts inside a word."""
    bare = _bare(quote)
    if not bare:
        return None
    starts: list[int] = []
    text = ""
    for w in words:
        starts.append(len(text))
        text += _bare(w.text)
    at = text.find(bare, 1)
    while at != -1:
        if at in starts:
            return starts.index(at)
        at = text.find(bare, at + 1)
    return None


def _bare(text: str) -> str:
    """Text without spaces or punctuation, lowered: what a quote and the words are matched by."""
    return "".join(
        ch.lower()
        for ch in text
        if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )
