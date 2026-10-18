"""Long video -> the moments worth posting on their own.

The Clip lane's whole value, and a judgement no keyword list can make. A moment is worth
cutting out when it makes sense to someone who has not watched anything before it, opens on
something that stops a thumb, and ends on a landed thought rather than half way through one.
Those are properties of the *argument*, so the whole timed transcript goes to the model in
one call and comes back as ranges of line numbers.

Line numbers, not timestamps. The model is good at reading and poor at arithmetic on
milliseconds; asked for times, it invents plausible ones that fall mid-word. Asked which lines
belong together, it answers the question it is good at, and the times come from the
transcript, where speech detection already put every edge on a breath (`execution/lines.py`).

Falls back to a deterministic pass when no key is configured, so the lane runs end to end in
development and in tests without a network or a bill.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog
from pydantic import BaseModel, Field

from lumina.config import get_settings
from lumina.intelligence.languages import UnsupportedLanguageError, detect, get_pack

log = structlog.get_logger(__name__)

#: The stable prefix. Byte-identical for every request so it is read from the cache.
SYSTEM = """You find the moments in a long video that would work as standalone short-form
clips (TikTok, Reels, Shorts). You are given the timed transcript as numbered lines.

A good moment:
- Makes complete sense to someone who has not seen anything before it. No "as I said",
  no "this" pointing back at something earlier, no answer without its question.
- Opens strong. The first line is a claim, a surprise, a question or a number that makes
  a scrolling viewer stop. Never a greeting, never "so", never setup.
- Ends on a landed thought: a punchline, a conclusion, an answer. Never mid-explanation.
- Is one idea. Two good ideas are two moments.

Rules:
- Return between 3 and 8 moments, best first. Fewer is fine if the video has fewer.
- Each moment is a range of whole lines: first_line to last_line, inclusive.
- Respect the target length. A moment may run up to half again as long if cutting it shorter
  would break the thought, never more.
- Moments must not overlap.
- title is the hook a creator would put on the clip, in the transcript's language, under
  eight words.
- why is one plain sentence saying what makes it work, in English.
- score is 0-100: how likely this clip is to hold a stranger to the end.
"""


class FoundMoment(BaseModel):
    first_line: int = Field(ge=0)
    last_line: int = Field(ge=0)
    title: str
    why: str
    score: int = Field(ge=0, le=100)


class FoundMoments(BaseModel):
    moments: list[FoundMoment]


@dataclass(frozen=True, slots=True)
class Moment:
    """One clip worth making: whole lines, their edges padded into the pauses around them."""

    first_line: int
    last_line: int
    start_ms: int
    end_ms: int
    title: str
    why: str
    score: int

    def as_dict(self, lines: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "first_line": self.first_line,
            "last_line": self.last_line,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "title": self.title,
            "why": self.why,
            "score": self.score,
            #: The opening words, for a list that has no room for the whole moment.
            "line": str(lines[self.first_line]["text"]),
        }


#: How far a cut may reach into the silence around a moment. Enough that the first word is
#: not clipped and the last one rings out; not so much that the clip opens on dead air.
LEAD_MS = 250
TAIL_MS = 450


def edges(lines: list[dict[str, Any]], first: int, last: int) -> tuple[int, int]:
    """Where to cut a moment of lines `first..last`: into the pauses, never into a word.

    At most half of each neighbouring gap, so two adjacent moments can never share a frame.
    """
    start = int(lines[first]["start_ms"])
    end = int(lines[last]["start_ms"]) + int(lines[last]["duration_ms"])
    before = start - (
        int(lines[first - 1]["start_ms"]) + int(lines[first - 1]["duration_ms"]) if first > 0 else 0
    )
    after = (int(lines[last + 1]["start_ms"]) - end) if last + 1 < len(lines) else TAIL_MS
    return max(0, start - min(LEAD_MS, max(0, before) // 2)), end + min(TAIL_MS, max(0, after) // 2)


def _settle(lines: list[dict[str, Any]], found: list[FoundMoment]) -> list[Moment]:
    """The model's ranges, made safe: in bounds, in order, not overlapping, best first."""
    taken: set[int] = set()
    out: list[Moment] = []
    for m in sorted(found, key=lambda m: -m.score):
        first, last = sorted((m.first_line, m.last_line))
        if first >= len(lines):
            continue
        last = min(last, len(lines) - 1)
        span = set(range(first, last + 1))
        if span & taken:
            continue
        taken |= span
        start, end = edges(lines, first, last)
        out.append(Moment(first, last, start, end, m.title.strip(), m.why.strip(), m.score))
    return out


async def find(lines: list[dict[str, Any]], *, language: str, target_ms: int) -> list[Moment]:
    """The moments worth posting, best first."""
    if not lines:
        return []
    if get_settings().anthropic_api_key:
        try:
            found = await _ask_claude(lines, language=language, target_ms=target_ms)
            settled = _settle(lines, found.moments)
            if settled:
                log.info("moments.claude", lines=len(lines), found=len(settled))
                return settled
        except Exception as exc:  # the lane must still produce something to choose from
            log.warning("moments.claude_failed", error=str(exc)[:200])
    return _offline(lines, target_ms=target_ms)


async def _ask_claude(
    lines: list[dict[str, Any]], *, language: str, target_ms: int
) -> FoundMoments:
    from anthropic import AsyncAnthropic

    settings = get_settings()
    named = _language_of(lines, language)
    numbered = "\n".join(
        f"{i} [{_clock(int(x['start_ms']))}] {str(x['text']).strip()}" for i, x in enumerate(lines)
    )
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.parse(
        model=settings.planner_model,
        max_tokens=8_000,
        thinking={"type": "adaptive"},
        system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
        messages=[
            {
                "role": "user",
                "content": (
                    f"The transcript is in {named}. Write every title in {named}.\n"
                    f"Target length per clip: about {target_ms // 1000} seconds\n"
                    f"Lines: {len(lines)}\n\n"
                    f"Transcript:\n{numbered}"
                ),
            }
        ],
        output_format=FoundMoments,
    )
    out = response.parsed_output
    if out is None:
        raise RuntimeError(f"no moments returned ({getattr(response, 'stop_reason', None)})")
    return out


def _language_of(lines: list[dict[str, Any]], language: str) -> str:
    """The transcript's language by name, for the prompt.

    Never "auto". A file uploaded as "detect it" arrived here as the code `auto`, and the
    model, told the language was "auto", wrote its titles in German. The packs read a
    language off its script, so it is recovered from the words themselves.
    """
    code = language
    try:
        get_pack(code)
    except UnsupportedLanguageError:
        code = detect(" ".join(str(x["text"]) for x in lines[:80])) or "en"
    try:
        return get_pack(code).english_name
    except UnsupportedLanguageError:
        return "English"


def _clock(ms: int) -> str:
    s = ms // 1000
    return f"{s // 60}:{s % 60:02d}"


def _offline(lines: list[dict[str, Any]], *, target_ms: int) -> list[Moment]:
    """Whole-line windows of about the target length, ranked by a crude hook signal.

    Not good, and not meant to be: it exists so the lane runs without a key. It still cuts on
    line edges, which is the property that matters most to someone watching the result.
    """
    hooks = ("why", "how", "what if", "never", "always", "secret", "mistake", "?")
    windows: list[FoundMoment] = []
    i = 0
    while i < len(lines):
        start = int(lines[i]["start_ms"])
        j = i
        while (
            j + 1 < len(lines)
            and int(lines[j + 1]["start_ms"]) + int(lines[j + 1]["duration_ms"]) - start
            <= target_ms
        ):
            j += 1
        text = str(lines[i]["text"]).lower()
        score = 50 + (25 if any(h in text for h in hooks) else 0)
        score += 10 if any(ch.isdigit() for ch in text) else 0
        windows.append(
            FoundMoment(
                first_line=i,
                last_line=j,
                title=str(lines[i]["text"]).strip()[:60],
                why="Starts on a line that sounds like a hook.",
                score=min(score, 95),
            )
        )
        i = j + 1
    return _settle(lines, windows)[:8]
