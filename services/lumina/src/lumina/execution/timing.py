"""Whether a caption can actually be read in the time it is on screen, and widening it if not.

Every cue in a translated video inherits its window from the *original* speech. That is
correct for the picture — the words have to appear when they are said — and frequently wrong
for the reading: the translation is a different length in a script with a different reading
speed, and the window did not change to match.

The size of the mismatch is not marginal. English sustains about 17 characters per second;
Burmese about 9, Chinese about 7.5. So the same sentence, translated faithfully, can need
twice the time it was given, and the creator sees a caption that flashes past before it can
be read. Nothing about it looks broken — the words are right, the timing is "in sync" — which
is why it survives review and reaches the audience.

No model is involved and none should be. How long a line takes to read is a property of the
script and its length, both of which are known exactly; asking an LLM would be slower, cost
money, and give a different answer each time for the same input. What the algorithm cannot
invent is *time* — a cue can only grow into silence around it, never over its neighbours — so
this widens what it can and reports honestly on what it cannot.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

from lumina.execution.lines import seen
from lumina.intelligence.languages import get_pack

#: Never leave two cues touching. A caption that swaps at the exact frame the next begins
#: reads as a flicker rather than as two lines.
GAP_MS = 80

#: No caption is comfortable below this, however short the text. Two words still need a beat
#: to be noticed, and a 200ms flash is a subliminal frame rather than a subtitle.
FLOOR_MS = 700

#: A gap smaller than this between two captions is closed rather than left.
#:
#: Below about a third of a second the caption does not read as having ended — it reads as
#: having flickered, and the eye is pulled to the blink instead of the words. The time is also
#: the cheapest there is to give away: it is already silence, and the line before it is
#: usually the one that needed more room.
STITCH_MS = 340

#: Reading time is measured against this much of the shortfall before a line is called tight.
#: A cue 5% short is not what anyone is complaining about, and flagging it buries the ones
#: that are genuinely unreadable.
TOLERANCE = 1.08

#: How fast Latin text is read, wherever it appears — English's own rate. Letters, digits, and
#: the spaces and punctuation between them: none of it is read at a slower script's pace.
LATIN_CPS = 17.0
_LATIN = re.compile(r"[\x20-\x7e]")


def reading_units(text: str) -> tuple[int, int]:
    """What a reader spends time on in `text`: (letters of its own script, Latin characters).

    Letters as `lines.seen` counts them, less three things nobody reads as a letter:

    - A letter a virama-class mark closes (canonical combining class 9: Burmese ် and ္,
      the Indic viramas). It ends the syllable before it — "လည်း" is one syllable, and was
      counted as two, so a Burmese line measured half as long again as it reads and most of a
      drama was flagged too fast to read.
    - Punctuation of a non-Latin script — "။", "၊", "。": a full stop is not read.
    - A space between two letters of a non-Latin script: a phrase break, not a character.
      Between Latin words it stays — English's rate is measured with its spaces.
    """
    shown = text.strip()
    others = latin = 0
    for i, ch in enumerate(shown):
        if _mark(ch) or _closed(shown, i):
            continue
        if _LATIN.fullmatch(ch):
            if ch == " " and 0 < i < len(shown) - 1 and shown[i - 1] > "~" and shown[i + 1] > "~":
                continue
            latin += 1
        elif not unicodedata.category(ch).startswith("P"):
            others += 1
    return others, latin


def _mark(ch: str) -> bool:
    return unicodedata.category(ch).startswith("M")


def _closed(text: str, i: int) -> bool:
    """Whether a virama-class mark is among the marks on the letter at `i`."""
    for ch in text[i + 1 :]:
        if not _mark(ch):
            return False
        if unicodedata.combining(ch) == 9:
            return True
    return False


@dataclass(frozen=True, slots=True)
class Cue:
    """One caption, and the window it currently occupies.

    `lo_ms` and `hi_ms` bound the part of the video that is actually shown around it — the clip
    it plays in, when the creator has cut the video. A caption is only read while its clip is
    on screen, so a line half in a stretch that was cut out has only its kept half to be read
    in, and growing it into the cut part buys nothing. Unbounded, it is the whole video.
    """

    id: str
    text: str
    start_ms: int
    duration_ms: int
    lo_ms: int = 0
    hi_ms: int | None = None

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms

    @property
    def visible_ms(self) -> int:
        """How long it is on screen in the finished video: its window inside its bounds."""
        hi = self.end_ms if self.hi_ms is None else min(self.end_ms, self.hi_ms)
        return max(0, hi - max(self.start_ms, self.lo_ms))


@dataclass(frozen=True, slots=True)
class Verdict:
    """What one cue needs, against what it has."""

    cue: Cue
    needed_ms: int

    @property
    def tight(self) -> bool:
        return self.cue.visible_ms * TOLERANCE < self.needed_ms

    @property
    def short_by_ms(self) -> int:
        return max(0, self.needed_ms - self.cue.visible_ms)

    @property
    def budget(self) -> int:
        """How many of its letters (`lines.seen`) the line can keep and be read in its window —
        its own letters scaled by the share of the time it needs that it has. Not the window
        times `cps`: that is in reading units, which for Burmese are syllables, and asking a
        rewriter for that many letters cut a line to two thirds of what fits."""
        share = min(1.0, self.cue.visible_ms / max(1, self.needed_ms))
        return max(1, int(seen(self.cue.text) * share))


def needed_ms(text: str, language: str) -> int:
    """How long this line needs to be on screen to be read.

    From the pack's `cps`, which is the only place reading speed is allowed to live — it is a
    property of the script, not of the renderer or the screen asking the question.

    Counted as a reader sees letters, without combining marks. `len()` counted every vowel
    sign, medial, asat and tone mark as a letter of its own: a Burmese line of 19 letters
    measured 44, so "Fix the pace" gave it more than twice the time it needed — 67 seconds
    added to a 3:38 video, where counting letters adds 20.

    Latin text inside another script is read at Latin speed. A Burmese line
    naming "Total War: Three Kingdoms" was measured as if every one of those letters were read
    at Burmese speed — half the rate — so it looked twice as long as it reads, could never be
    fixed, and gave the rewriter nothing to cut: the brand name is the part that cannot change.
    """
    pack = get_pack(language)
    others, latin = reading_units(pack.normalize(text))
    latin_cps = max(pack.typography.cps, LATIN_CPS)
    return max(FLOOR_MS, round((others / pack.typography.cps + latin / latin_cps) * 1000))


def check(cues: list[Cue], language: str) -> list[Verdict]:
    """Every cue, with the time it needs. Read-only — nothing is changed."""
    return [Verdict(cue=cue, needed_ms=needed_ms(cue.text, language)) for cue in cues]


def fit(cues: list[Cue], language: str) -> list[Cue]:
    """Give each cue the time it needs, as far as the silence around it allows.

    Growing forward first is deliberate. A caption may start late and still be read; a caption
    that starts *before* the line is spoken is out of sync in the way viewers actually notice,
    because the words appear under the wrong shot. So a cue takes the pause after it before it
    takes any of the pause before it, and takes neither past a neighbour.

    The two bounds are asymmetric, and that asymmetry is what makes overlaps impossible.
    Backwards, a cue may reach only as far as the previous cue's *final* end — already decided,
    because the list is walked in order. Forwards, it may reach only the next cue's *original*
    start. The next cue may then want to begin earlier than that, but it cannot cross this
    one, because its own backward bound is this cue's final end.

    Bounding backwards against the previous cue's original end instead is the obvious version
    and it is wrong: a cue that had already grown forwards was then reached back into by the
    one after it, and the pair overlapped. On a video with tight lines that produced captions
    stacked two-deep on screen.

    Only the cues `check` flags as tight are touched. Every other cue keeps its window exactly,
    including one a few percent short of its reading time: the editor counts the flagged lines
    and offers to fix *those*, and topping up lines it never flagged moved captions the creator
    had no reason to think would move.
    """
    if not cues:
        return []

    ordered = sorted(cues, key=lambda c: c.start_ms)
    wants = [needed_ms(c.text, language) for c in ordered]
    flagged = {
        c.id for c, want in zip(ordered, wants, strict=True) if c.visible_ms * TOLERANCE < want
    }
    out: list[Cue] = []
    settled_end = 0

    for i, cue in enumerate(ordered):
        if cue.id not in flagged:
            settled_end = cue.end_ms
            out.append(cue)
            continue
        want = wants[i]
        floor = max(settled_end + GAP_MS if i > 0 else 0, cue.lo_ms)
        ceiling = ordered[i + 1].start_ms - GAP_MS if i + 1 < len(ordered) else None
        if cue.hi_ms is not None:
            ceiling = cue.hi_ms if ceiling is None else min(ceiling, cue.hi_ms)

        #: Measured on the part that is shown: a line straddling a cut grows from its kept
        #: edge, and only into time that is on screen.
        start = max(cue.start_ms, floor)
        end = max(
            start + cue.visible_ms, cue.end_ms if cue.hi_ms is None else min(cue.end_ms, cue.hi_ms)
        )
        if end - start < want:
            end = end + (want - (end - start))
        if ceiling is not None:
            end = min(end, max(ceiling, start + 1))

        #: Only reach backwards for time the forward growth could not find.
        if end - start < want:
            start = max(floor, start - (want - (end - start)))

        settled_end = end
        out.append(replace(cue, start_ms=start, duration_ms=max(1, end - start)))

    return _stitched(out, flagged)


def _stitched(cues: list[Cue], flagged: set[str]) -> list[Cue]:
    """Close the gaps too small to read as gaps.

    Run after fitting rather than inside it because it is a different question. Fitting asks
    "can this line be read"; this asks "does the track look continuous", and the answer
    matters even where every line already fits: a caption that vanishes for a fifth of a
    second between two sentences reads as a glitch in the render.

    Only ever extends the *earlier* cue, so nothing moves earlier than the speech it belongs
    to, and never past the gap the next line needs to stay separate. And only a flagged cue —
    the gap after a line nobody asked to fix is left as it was.
    """
    out = list(cues)
    for i in range(len(out) - 1):
        if out[i].id not in flagged:
            continue
        gap = out[i + 1].start_ms - out[i].end_ms
        if 0 < gap <= STITCH_MS:
            grown = out[i + 1].start_ms - GAP_MS
            if grown > out[i].start_ms:
                out[i] = replace(out[i], duration_ms=grown - out[i].start_ms)
    return out
