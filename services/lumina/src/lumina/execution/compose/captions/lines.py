"""A caption's line and the stills drawn of it: its words, when each is lit, and when each
still is on screen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lumina.intelligence.languages import LanguagePack


@dataclass(frozen=True, slots=True)
class CaptionState:
    """One rendered still of a caption, and when it is on screen."""

    png: Path
    start_ms: int
    end_ms: int
    #: How tall the caption is drawn, in pixels — what a cover behind it must reach over.
    tall: float = 0.0


@dataclass(frozen=True, slots=True)
class Line:
    """A caption line, with the word timings alignment produced.

    `also` carries the same line in the other burnt-in languages, in the order they stack
    under the primary. A bilingual subtitle is one caption, not two overlapping ones: they
    share this line's window exactly, which is the point — a translation appears when the
    thing it translates is said.
    """

    text: str
    start_ms: int
    end_ms: int
    words: list[tuple[str, int]]  # (word, start offset within the line)
    #: Where the creator pressed Enter: word index -> how many line breaks come before it.
    #: Kept apart from the words so highlighting still steps one unit at a time.
    breaks: dict[int, int] = field(default_factory=dict)
    #: Units the text had a space before. A script written in runs — Burmese, Thai — is split
    #: into syllables to light one at a time and joined back with nothing, and still puts a
    #: space between its phrases: that space is the writer's, and stays.
    spaces: frozenset[int] = frozenset()
    #: (language, text) for each secondary track, primary first.
    also: list[tuple[str, str]] = field(default_factory=list)


def word_timings(text: str, start_ms: int, duration_ms: int, pack: LanguagePack) -> Line:
    """Distribute a line's duration across its highlightable units.

    A stand-in for forced alignment. Weighting by length rather than splitting evenly matters
    even here: an even split visibly lags on long units, and the highlight drifting out of
    sync with the voice is the first thing anyone notices.

    The units come from the pack, not from `str.split`. Splitting on whitespace is invariant
    1's exact failure: Burmese and Thai are written continuously, so a whole caption is one
    "word" and the highlight never moves at all.
    """
    #: Line by line, because `normalize` folds every run of whitespace — newlines included —
    #: into one space, and a break the creator typed is a decision about how the caption looks,
    #: not whitespace to tidy. Each line is normalized and tokenized on its own, and where the
    #: next line starts is remembered as a break before that unit.
    units: list[str] = []
    breaks: dict[int, int] = {}
    spaces: set[int] = set()
    newlines = 0
    for i, raw in enumerate(text.split("\n")):
        newlines += 1 if i else 0
        norm = pack.normalize(raw)
        #: Each unit as written, and whether the text had a space before it — found by walking
        #: the line, since a tokenizer may hang the space on a unit ("လား ") or drop it.
        found: list[tuple[str, bool]] = []
        pos, spaced = 0, False
        for token in pack.tokenize(norm):
            core = token.text.strip()
            if not core:
                spaced = True
                continue
            at = norm.find(core, pos)
            if at < 0:
                at = pos
            if at > pos and not norm[pos:at].strip():
                spaced = True
            found.append((core, spaced and bool(found)))
            pos, spaced = at + len(core), False
        if not found:
            continue
        #: Before the first unit there is nothing to break from; a blank line in between is
        #: two breaks, and kept.
        if units:
            breaks[len(units)] = newlines
        for unit, before in found:
            if before:
                spaces.add(len(units))
            units.append(unit)
        newlines = 0
    if not units:
        return Line(text=text, start_ms=start_ms, end_ms=start_ms + duration_ms, words=[])

    total = sum(len(u) for u in units)
    timed: list[tuple[str, int]] = []
    offset = 0
    for u in units:
        timed.append((u, offset))
        offset += round(duration_ms * (len(u) / total))
    return Line(
        text=text,
        start_ms=start_ms,
        end_ms=start_ms + duration_ms,
        words=timed,
        breaks=breaks,
        spaces=frozenset(spaces),
    )
