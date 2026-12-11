"""A caption's line and the stills drawn of it: its words, when each is lit, and when each
still is on screen.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path

from lumina.intelligence.languages import LanguagePack, get_pack
from lumina.transcript.lines import ends_at, seen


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


def one_row(
    line: Line, pack: LanguagePack, *, row: int | None = None, parts: int | None = None
) -> list[Line]:
    """The line as captions of one row each, shown one after another over the line's time.

    For a creator who wants a single row on screen. A line was cut for two rows — when it was
    heard, or by the translator, who breaks a long one with a newline — and its timing is
    fixed, so a longer line is not re-heard: it is shown in pieces, each on screen while its
    own units are said (`word_timings`), and together they fill the line's window exactly.

    A piece ends where a reader would pause: the row break the line already has, then a
    sentence end, a clause, the writer's space — inside a word only when nothing else fits —
    and holds as much of the line as its row does (`fill`).

    Where two rows become one, the join is a space, never nothing: a Burmese or Chinese row
    break joined with nothing ran the last phrase of one row into the first of the next.

    `row` is how many characters fit on one row where the caption is drawn (`row_chars`, from
    its size and box); without a screen — a subtitle file, which a player sets itself — the
    script's reading norm, `line_chars`. `parts` asks for exactly that many pieces — a
    secondary track split alongside its primary.
    """
    words = line.words
    if not words:
        return [line]
    budget = row or pack.typography.line_chars
    joined = pack.typography.space_between_units

    def gap(j: int) -> bool:
        """Whether a space comes before unit `j` once the line is on one row."""
        return j > 0 and (joined or j in line.spaces or j in line.breaks)

    def width(i: int, j: int) -> int:
        return sum(seen(words[k][0]) for k in range(i, j)) + sum(gap(k) for k in range(i + 1, j))

    def rank(b: int) -> int:
        """How good a place the boundary before unit `b` is to cut: never before punctuation
        (a Chinese row that opens on the previous row's full stop has lost it), then from
        inside a word up to where the line already breaks."""
        if all(unicodedata.category(ch).startswith("P") for ch in words[b][0]):
            return -1
        if b in line.breaks:
            return 4
        said = ends_at(words[b - 1][0], pack)
        if said:
            return said + 1
        return 1 if gap(b) else 0

    def fill() -> list[int]:
        """Pieces as full as the row allows, each ending at the best pause in its second half.

        Full rather than even: pieces cut to equal shares came out at a third of a row and
        under a second each, on screen too briefly to read. A cut at a pause or a space comes
        before any cut inside a word, however much shorter the row — between two syllables of
        a Burmese word ("သေနတ်ကောင်း | ဖို့က") reads worse than a short row. A single unit wider
        than the row (a long name) is the one thing that may still wrap.
        """
        cuts: list[int] = []
        start = 0
        while width(start, len(words)) > budget:
            options = range(start + 1, len(words))
            pool = [b for b in options if width(start, b) <= budget] or [start + 1]
            pool = [b for b in pool if rank(b) > 0] or [b for b in pool if rank(b) == 0] or pool
            #: A sentence end early in the row is not worth a row of two words.
            pool = [b for b in pool if width(start, b) * 2 >= budget] or pool
            #: The fullest row, with a stronger pause worth a little width: a clause mark at
            #: half a row lost to a space at a full one, and pieces came out half empty.
            best = max(pool, key=lambda b: width(start, b) + rank(b) * budget * 0.15)
            cuts.append(best)
            start = best
        return [0, *cuts, len(words)]

    def share(n: int) -> list[int]:
        """Where `n` pieces of about equal length start — a secondary track laid under its
        primary's pieces — each cut at the best pause near its even share."""
        cuts: list[int] = []
        start = 0
        for k in range(1, n):
            #: What is left, shared over the pieces still to make.
            aim = width(start, len(words)) / (n - k + 1)
            #: Room for the pieces still to come: each needs at least one unit.
            options = range(start + 1, len(words) - (n - k) + 1)
            if not options:
                break
            #: Near the even share — a third of it either side — then the best kind of cut.
            near = [b for b in options if abs(width(start, b) - aim) <= max(1.0, aim / 3)]
            best = max(near or options, key=lambda b: (rank(b), -abs(width(start, b) - aim)))
            cuts.append(best)
            start = best
        return [0, *cuts, len(words)]

    bounds = share(max(1, min(parts, len(words)))) if parts is not None else fill()
    pieces: list[Line] = []
    for i, j in pairwise(bounds):
        begin = line.start_ms + words[i][1]
        end = line.start_ms + words[j][1] if j < len(words) else line.end_ms
        units = [(w, offset - words[i][1]) for w, offset in words[i:j]]
        spaces = frozenset(k - i for k in range(i + 1, j) if gap(k) and not joined)
        text = "".join((" " if gap(k) and k > i else "") + words[k][0] for k in range(i, j))
        pieces.append(
            Line(
                text=text,
                start_ms=begin,
                end_ms=max(end, begin),
                words=units,
                spaces=spaces,
            )
        )
    if line.also:
        shares = [(code, _shared(text, code, len(pieces))) for code, text in line.also]
        pieces = [
            replace(p, also=[(code, split[k]) for code, split in shares])
            for k, p in enumerate(pieces)
        ]
    return pieces


def _shared(text: str, language: str, parts: int) -> list[str]:
    """A secondary track's line in `parts` pieces, one under each piece of its primary — cut
    the same way, at its own pauses. Fewer units than pieces leaves the last pieces empty."""
    pack = get_pack(language)
    out = [p.text for p in one_row(word_timings(text, 0, 1, pack), pack, parts=parts) if p.words]
    return out + [""] * (parts - len(out))


def row_text(
    text: str, start_ms: int, end_ms: int, pack: LanguagePack
) -> list[tuple[str, int, int]]:
    """A line as `one_row` shows it, as text and times — for a subtitle file, which carries
    what the screen shows."""
    pieces = one_row(word_timings(text, start_ms, end_ms - start_ms, pack), pack)
    return [(p.text, p.start_ms, p.end_ms) for p in pieces if p.text.strip()] or [
        (text, start_ms, end_ms)
    ]
