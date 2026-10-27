"""The moments worth cutting out of a long video — the Clip lane's whole value.

Two halves, kept apart because only one of them is a judgement.

**Where a moment can be** is measured, not guessed: consecutive lines of speech grouped into
runs, split at their longest pauses into stretches a short can hold. Every candidate starts on
the first word of a line and ends on the last word of one, so nothing begins or ends mid-sentence,
and no two candidates overlap — a clip made of them never plays the same footage twice.

**Which are worth posting** is a judgement. A language model makes it when one is configured —
it can read Burmese, which no keyword list can. Without one, or when it fails, a measure that
holds in every script ranks them: how densely and continuously someone is talking.

This replaced a placeholder that scored each line on English words ("why", "never"), digits and
`len(text) % 10`, and made every moment the clip's whole target length from wherever its line
started. On a Burmese video the ranking was noise, a 30-second target produced a 3-minute clip,
and moments said seconds apart played the same footage twice.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

import structlog
from pydantic import BaseModel, Field

from lumina.config import get_settings
from lumina.execution.lines import seen
from lumina.intelligence.languages import UnsupportedLanguageError, get_pack

log = structlog.get_logger(__name__)

#: A pause at least this long ends a run of speech. Shorter is a breath inside one thought.
GAP_MS = 1_500
#: How long a moment aims to be. Shorter is a line, not a moment; longer is not a short.
MIN_MS = 8_000
MAX_MS = 25_000
#: Two short stretches this close are joined into one moment rather than both dropped.
JOIN_MS = 4_000
#: The first and last seconds of a video are greetings and sign-offs, and rank lower.
EDGE_MS = 5_000
#: How many candidates come back, best first.
KEEP = 8
#: A question or an exclamation, in Latin and in the full-width forms CJK scripts write
#: (U+FF1F, U+FF01 — by code point, as they look the same as the Latin pair).
_LIVELY = frozenset({"?", "!", chr(0xFF1F), chr(0xFF01)})


@dataclass(frozen=True, slots=True)
class Said:
    """One transcript line: what was said, and when."""

    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class Span:
    """A candidate moment: consecutive lines, from the first one's start to the last one's end."""

    lines: tuple[Said, ...]

    @property
    def start_ms(self) -> int:
        return self.lines[0].start_ms

    @property
    def end_ms(self) -> int:
        return self.lines[-1].end_ms

    @property
    def length(self) -> int:
        return self.end_ms - self.start_ms

    @property
    def text(self) -> str:
        return " ".join(line.text for line in self.lines)

    @property
    def spoken_ms(self) -> int:
        return sum(line.end_ms - line.start_ms for line in self.lines)


def said(lines: Sequence[dict[str, Any]]) -> list[Said]:
    """The transcript as `stages.transcribe` returns it, in time order, without empty lines."""
    out = [
        Said(
            str(x["text"]).strip(),
            int(x["start_ms"]),
            int(x["start_ms"]) + max(1, int(x["duration_ms"])),
        )
        for x in lines
        if str(x["text"]).strip()
    ]
    return sorted(out, key=lambda s: s.start_ms)


def spans(lines: Sequence[Said], target_ms: int) -> list[Span]:
    """Every stretch a moment could be, in time order, none overlapping.

    Runs of speech are found first — a pause of `GAP_MS` ends one. A run too long for a moment
    is split at its longest pause, again and again, so the cut falls where the speaker stopped
    rather than at a fixed length. Stretches too short to stand alone are joined to a neighbour
    a few seconds away when the two still fit, and dropped otherwise — unless nothing longer
    exists, when the short ones are all there is.
    """
    cap = max(1, min(MAX_MS, target_ms))
    runs: list[list[Said]] = []
    for line in lines:
        if runs and line.start_ms - runs[-1][-1].end_ms < GAP_MS:
            runs[-1].append(line)
        else:
            runs.append([line])

    pieces: list[Span] = []
    for run in runs:
        pieces.extend(_split(run, cap))

    joined: list[Span] = []
    for piece in pieces:
        prev = joined[-1] if joined else None
        if (
            prev is not None
            and (prev.length < MIN_MS or piece.length < MIN_MS)
            and piece.start_ms - prev.end_ms <= JOIN_MS
            and piece.end_ms - prev.start_ms <= cap
        ):
            joined[-1] = Span(prev.lines + piece.lines)
        else:
            joined.append(piece)

    long_enough = [s for s in joined if s.length >= min(MIN_MS, cap)]
    return long_enough or joined


def _split(run: list[Said], cap: int) -> list[Span]:
    """A run of speech as stretches no longer than `cap`, cut at its longest pauses."""
    span = Span(tuple(run))
    if span.length <= cap or len(run) == 1:
        return [span]
    gaps = [(run[i + 1].start_ms - run[i].end_ms, i) for i in range(len(run) - 1)]
    _, at = max(gaps)
    return [*_split(run[: at + 1], cap), *_split(run[at + 1 :], cap)]


def measured(candidates: Sequence[Span], video_ms: int) -> list[dict[str, Any]]:
    """Rank by a measure that holds in every script: how much is said, and how continuously.

    Density is characters a reader sees per second (`lines.seen`, so a Burmese syllable built
    from stacked marks counts as what is seen), against the video's own median — a fast
    talker and a slow one are each judged by their own pace. Continuity is the share of the
    stretch that is speech rather than pause. A question, an exclamation or a number adds a
    little; the opening and closing seconds lose a little.
    """
    if not candidates:
        return []
    rates = [seen(s.text) / max(1.0, s.length / 1000) for s in candidates]
    usual = median(rates) or 1.0
    out = []
    for span, rate in zip(candidates, rates, strict=True):
        density = min(1.5, rate / usual) / 1.5
        continuity = min(1.0, span.spoken_ms / max(1, span.length))
        lively = any(ch in _LIVELY for ch in span.text) or any(ch.isdigit() for ch in span.text)
        edge = span.start_ms < EDGE_MS or (video_ms and span.end_ms > video_ms - EDGE_MS)
        score = 30 + 40 * density + 25 * continuity + (6 if lively else 0) - (10 if edge else 0)
        reason = (
            "dense, continuous speech"
            if density > 0.75 and continuity > 0.7
            else "talks quickly here"
            if density > 0.75
            else "steady speech with few pauses"
            if continuity > 0.7
            else "a quieter stretch"
        )
        out.append(_moment(span, round(score), reason))
    return out


class _Pick(BaseModel):
    index: int = Field(description="The number of the candidate, as given.")
    score: int = Field(description="How likely it is to work as a short on its own, 1 to 99.")
    reason: str = Field(description="Why, in one short sentence, in English.")
    title: str = Field(
        default="",
        description=(
            "The hook a creator would put on this clip: under eight words, in the same "
            "language as the candidate's own words."
        ),
    )


class _Picks(BaseModel):
    picks: list[_Pick] = Field(description="The candidates worth posting, best first.")


_ASK = """You choose the moments of a long video worth posting as a short clip.

You are given numbered candidate moments: what was said in each, and how long it runs. Pick the
ones a viewer would stop scrolling for — a strong opinion, a surprising fact, a joke that lands,
a story with a turn, an emotional peak — and that make sense on their own, without the rest of
the video. Skip greetings, sign-offs, housekeeping and anything that needs earlier context.

Score each pick from 1 to 99 and give the reason in one short sentence, in English. Give each a
title: the hook a creator would put on it, under eight words, written in the same language as
that candidate's words — never translated. Use only the numbers given."""


async def ranked_by_model(candidates: Sequence[Span], language: str) -> list[dict[str, Any]] | None:
    """The configured model's ranking, or None when there is no model or no usable answer.

    The same engine order as `translate.translator()`: Gemini, then Claude. Any failure — a
    refusal, output that does not parse, a number that is not a candidate, the network — is
    None, and the caller falls back to `measured`: a worse ranking beats a failed Clip.
    """
    settings = get_settings()
    if not candidates or not (settings.gemini_api_key or settings.anthropic_api_key):
        return None
    #: The language's prompting, when it is one we have a pack for. "auto" — the creator asked
    #: for the spoken language to be detected — is not, and looking it up crashed planning for
    #: every such clip with a bare 500: the screen said only "That did not work". The model
    #: reads the lines whatever language they are in; the pack only tunes how it is asked.
    try:
        suffix = get_pack(language).llm_profile.system_suffix
    except UnsupportedLanguageError:
        suffix = ""
    asked = "\n".join(
        f"{i + 1}. [{round(s.length / 1000)}s] {s.text[:600]}" for i, s in enumerate(candidates)
    )
    prompt = f"Language: {language}\n\n{len(candidates)} candidates:\n\n{asked}"
    try:
        if settings.gemini_api_key:
            picks = await _ask_gemini(prompt, suffix)
        else:
            picks = await _ask_claude(prompt, suffix)
    except Exception:
        log.warning("moments.model_failed", language=language, exc_info=True)
        return None
    if picks is None:
        log.warning("moments.model_unusable", language=language)
        return None

    out: list[dict[str, Any]] = []
    taken: set[int] = set()
    for pick in picks.picks:
        i = pick.index - 1
        if not 0 <= i < len(candidates) or i in taken:
            continue
        taken.add(i)
        out.append(
            _moment(candidates[i], pick.score, pick.reason.strip()[:200] or None, pick.title)
        )
    if not out:
        log.warning("moments.model_picked_nothing", language=language)
        return None
    log.info("moments.model", language=language, candidates=len(candidates), picked=len(out))
    return out


async def _ask_gemini(prompt: str, suffix: str) -> _Picks | None:
    from google.genai import types

    from lumina.platform import gemini

    settings = get_settings()
    client = gemini.client()
    response = await client.aio.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=[_ASK, suffix],
            response_mime_type="application/json",
            response_schema=_Picks,
            temperature=0.0,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        ),
    )
    out = response.parsed
    return out if isinstance(out, _Picks) else None


async def _ask_claude(prompt: str, suffix: str) -> _Picks | None:
    from anthropic import AsyncAnthropic

    settings = get_settings()
    response = await AsyncAnthropic(api_key=settings.anthropic_api_key).messages.parse(
        model=settings.fast_model,
        max_tokens=4_000,
        system=[{"type": "text", "text": f"{_ASK}\n\n{suffix}"}],
        messages=[{"role": "user", "content": prompt}],
        output_format=_Picks,
    )
    return response.parsed_output


def _moment(span: Span, score: int, reason: str | None, title: str = "") -> dict[str, Any]:
    text = span.text
    return {
        #: A hook to list it by. Only a model writes one; measured moments go by their words.
        "title": title.strip()[:80],
        "start_ms": span.start_ms,
        "end_ms": span.end_ms,
        "score": max(1, min(99, int(score))),
        #: What the Moments screen shows of it: its words, cut short when there are many.
        "line": text if len(text) <= 160 else text[:159].rstrip() + "…",
        "reason": reason,
    }


async def find(
    lines: Sequence[dict[str, Any]], *, language: str, target_ms: int, video_ms: int = 0
) -> list[dict[str, Any]]:
    """Up to `KEEP` candidate moments, best first, none overlapping."""
    heard = said(lines)
    candidates = spans(heard, target_ms)
    end = video_ms or (heard[-1].end_ms if heard else 0)
    ranked = await ranked_by_model(candidates, language) or measured(candidates, end)
    ranked.sort(key=lambda m: -int(m["score"]))
    return ranked[:KEEP]
