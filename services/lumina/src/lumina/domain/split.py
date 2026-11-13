"""Where to cut a long video into episodes.

The cuts are stream copies — no re-encode, so a two-hour file splits in seconds and loses
nothing — and a stream copy can only start on a keyframe. So every cut is a keyframe, and the
question is which: the one inside a pause in speech near where the creator wanted it, so an
episode never begins or ends mid-sentence.

Pure on purpose: the screen keeps a copy of these rules (`apps/web/src/app/split.ts`) to show
where a dragged cut will land, and its tests pin these answers.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise


class SplitState(StrEnum):
    #: Measuring the upload: where the pauses and the keyframes are.
    SCANNING = "scanning"
    #: Measured; the creator is placing the cuts.
    READY = "ready"
    #: The episodes are being written.
    CUTTING = "cutting"
    #: Every episode is a file.
    DONE = "done"
    FAILED = "failed"


#: No episode shorter than this: a cut dropped next to another by a slip of the hand would
#: otherwise make a two-second "episode" nobody asked for.
MIN_EPISODE_MS = 10_000

#: How far a suggested cut may move from its target to land in a pause. A minute either side
#: of a ten-minute episode is unnoticeable; landing mid-sentence is not.
REACH_MS = 60_000

#: A pause this long is as good as any longer one: past it, being nearer the target wins.
GOOD_PAUSE_MS = 2_000

#: The episode length a split is first suggested at, before the creator asks for another.
DEFAULT_EVERY_MS = 10 * 60_000


@dataclass(frozen=True, slots=True)
class Span:
    start_ms: int
    end_ms: int

    @property
    def ms(self) -> int:
        return self.end_ms - self.start_ms


def snap(ms: int, keyframes: Sequence[int]) -> int:
    """The keyframe nearest `ms` — where a cut asked for there really lands. With no
    keyframes known, `ms` itself."""
    if not keyframes:
        return ms
    i = bisect_left(keyframes, ms)
    near = [keyframes[j] for j in (i - 1, i) if 0 <= j < len(keyframes)]
    return min(near, key=lambda k: (abs(k - ms), k))


def _inside(keyframes: Sequence[int], a: int, b: int) -> list[int]:
    lo = bisect_left(keyframes, a)
    hi = bisect_left(keyframes, b + 1)
    return list(keyframes[lo:hi])


#: How far inside a pause a cut keeps from speech, when the pause is long enough: a cut on the
#: very edge of a word clips its breath.
CLEAR_MS = 500


def pauses_between(
    stretches: Sequence[Sequence[int]], duration_ms: int, *, least_ms: int
) -> list[list[int]]:
    """The quiet between stretches of speech — and before the first and after the last — as
    `[start_ms, end_ms]`, keeping those at least `least_ms` long.

    None at all when nobody speaks: the whole video would be one "pause", and every cut would
    be pulled to its middle. Without speech the cuts simply go where they were aimed.
    """
    if not stretches:
        return []
    edges = [0, *(x for s in stretches for x in (int(s[0]), int(s[1]))), duration_ms]
    out: list[list[int]] = []
    for a, b in zip(edges[::2], edges[1::2], strict=False):
        if b - a >= least_ms:
            out.append([a, b])
    return out


def _aim(target: int, a: int, b: int) -> int:
    """Where in the pause from `a` to `b` to cut for `target`: the target itself, held `CLEAR_MS`
    clear of the speech either side — or the middle, for a pause shorter than twice that."""
    clear = min(CLEAR_MS, (b - a) // 2)
    return min(max(target, a + clear), b - clear)


def place(
    target: int,
    pauses: Sequence[Sequence[int]],
    keyframes: Sequence[int],
    *,
    reach_ms: int = REACH_MS,
) -> int:
    """Where one cut goes, given where it was aimed.

    In order of preference: a keyframe inside a pause within `reach_ms` — the longest pause,
    counting anything past `GOOD_PAUSE_MS` as equally long, then the nearest; else the keyframe
    nearest the nearest pause; else the keyframe nearest the target. Inside a pause the cut
    goes as near the target as it can while keeping clear of the speech (`_aim`).
    """
    near = [
        (int(a), int(b))
        for a, b in pauses
        if b >= target - reach_ms and a <= target + reach_ms and b > a
    ]

    def away(a: int, b: int) -> int:
        return abs(_aim(target, a, b) - target)

    framed = [(a, b, ks) for a, b in near if (ks := _inside(keyframes, a, b))]
    if framed:
        a, b, ks = min(framed, key=lambda p: (-min(p[1] - p[0], GOOD_PAUSE_MS), away(p[0], p[1])))
        aim = _aim(target, a, b)
        #: A keyframe on the very edge of the pause is where the speech starts; one clear of
        #: it is preferred whenever the pause has one.
        clear = min(CLEAR_MS, (b - a) // 2)
        ks = _inside(keyframes, a + clear, b - clear) or ks
        return min(ks, key=lambda k: (abs(k - aim), k))
    if near:
        a, b = min(near, key=lambda p: away(*p))
        return snap(_aim(target, a, b), keyframes)
    return snap(target, keyframes)


def suggest(
    duration_ms: int,
    pauses: Sequence[Sequence[int]],
    keyframes: Sequence[int],
    *,
    every_ms: int | None = None,
    parts: int | None = None,
) -> list[int]:
    """Cuts for episodes of about `every_ms`, or for `parts` episodes, each placed by `place`.

    "About" ten minutes means the video is shared evenly between as many episodes as fit,
    rather than ten-minute episodes and a short remainder: a 24-minute video in ten-minute
    episodes is two of 12, not 10, 10 and 4. Halfway rounds up — not Python's `round`, which
    rounds a half to even, unlike the screen's `Math.round` that must give the same answer.
    """
    if parts is None:
        if not every_ms or every_ms <= 0:
            raise ValueError("either every_ms or parts")
        parts = max(1, int(duration_ms / every_ms + 0.5))
    parts = max(1, min(parts, duration_ms // MIN_EPISODE_MS or 1))
    #: A cut moves at most a quarter of an episode to find a pause: a minute is nothing to a
    #: ten-minute episode, but on short ones it pulled two cuts to the same pause.
    reach = min(REACH_MS, duration_ms // parts // 4)
    cuts: list[int] = []
    for i in range(1, parts):
        at = place(duration_ms * i // parts, pauses, keyframes, reach_ms=reach)
        floor = (cuts[-1] if cuts else 0) + MIN_EPISODE_MS
        if floor <= at <= duration_ms - MIN_EPISODE_MS:
            cuts.append(at)
    return cuts


def episodes(cuts: Sequence[int], duration_ms: int) -> list[Span]:
    """The episodes between the cuts, start to end of the video.

    Cuts outside the video, or repeated, are dropped; an episode shorter than
    `MIN_EPISODE_MS` is refused rather than quietly merged — the creator placed that cut.
    """
    marks = sorted({int(c) for c in cuts if 0 < c < duration_ms})
    edges = [0, *marks, duration_ms]
    spans = [Span(a, b) for a, b in pairwise(edges)]
    short = [s for s in spans if s.ms < MIN_EPISODE_MS]
    if short:
        raise ValueError(
            f"an episode would be {short[0].ms / 1000:.1f} s long; "
            f"each needs at least {MIN_EPISODE_MS // 1000} s"
        )
    return spans


#: How much longer than asked a copied episode may come out before it is taken to have started
#: early: a copy ends on the frame after its end, which is a fraction of a second, never one.
EARLY_MS = 1_000


def started_early(asked_ms: int, got_ms: int) -> bool:
    """Whether a copied episode began before its cut: it came out longer than asked by more
    than a frame's slack. A copy that seeks to an earlier keyframe keeps everything from there,
    so the extra length is exactly how early it starts."""
    return got_ms - asked_ms > EARLY_MS


#: How many loudness values a split keeps for drawing its sound along the bar: enough for a
#: bar as wide as any screen, small enough to send with the split (a few kilobytes).
OUTLINE = 1_200


def default_name(index: int) -> str:
    """What an episode is called until the creator names it: "Episode 3", counted from one."""
    return f"Episode {index + 1}"
