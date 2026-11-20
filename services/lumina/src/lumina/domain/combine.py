"""Several videos made one — the mirror of `domain.split`.

A creator splits a long drama into episodes, then wants three of them, and a clip from their
own phone, as one video to subtitle, dub or recap. Each task starts from one file, and a recap
in particular reads a whole story: so the videos are joined into a new file first, and that
file is made into a task like any other upload. Nothing a recipe does has to learn that it
came from several.

A row of its own (`db.models.Combine`), as a split is: nothing is heard or written, and the
row is what says whose the new file is. The joining is a job on the render pool
(`stages.combine`).
"""

from __future__ import annotations

from enum import StrEnum


class CombineState(StrEnum):
    #: The videos are being joined.
    WORKING = "working"
    #: The new video is a file.
    DONE = "done"
    FAILED = "failed"


#: At least two: one video is already a video.
MIN_PARTS = 2
#: Enough for a season's episodes, few enough that one mistaken pick does not start an
#: hour-long encode.
MAX_PARTS = 30
#: The longest a combined video may run: as long as the longest upload a split takes.
MAX_TOTAL_MS = 6 * 60 * 60 * 1000


#: The shortest a part may be trimmed to: less is a slip of the hand, not a shot.
MIN_PART_MS = 500


def span(start_ms: int | None, end_ms: int | None, length_ms: int) -> tuple[int, int] | None:
    """The stretch of a video of `length_ms` a part keeps, as asked — held inside the video and
    to at least `MIN_PART_MS` — or None when that is the whole of it, which is what lets
    untrimmed parts be joined without re-encoding (`ffmpeg.combine`)."""
    a = max(0, min(int(start_ms or 0), length_ms))
    b = length_ms if end_ms is None else max(0, min(int(end_ms), length_ms))
    if b - a < MIN_PART_MS:
        a, b = max(0, min(a, length_ms - MIN_PART_MS)), min(length_ms, max(b, a + MIN_PART_MS))
    return None if (a, b) == (0, length_ms) else (a, b)


def default_title(count: int) -> str:
    """What a combined video is called when the creator gives it no name."""
    return f"{count} videos combined"


def problem(lengths: list[int]) -> str | None:
    """Why these videos, of these lengths in ms, cannot be combined — or None when they can.
    Said to the creator, so in their words."""
    if len(lengths) < MIN_PARTS:
        return f"choose at least {MIN_PARTS} videos to combine"
    if len(lengths) > MAX_PARTS:
        return f"combine at most {MAX_PARTS} videos at a time"
    if any(ms <= 0 for ms in lengths):
        return "one of these videos has no length — upload it again"
    if sum(lengths) > MAX_TOTAL_MS:
        return f"together these run over {MAX_TOTAL_MS // 3_600_000} hours — combine fewer"
    return None
