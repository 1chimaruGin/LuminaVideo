"""The edit: which stretches of which videos make the finished one, in what order.

A project that keeps the creator's footage plays a *sequence* of clips, each a stretch
`[in_ms, out_ms)` of one uploaded video. Every edit is one of these:

  - **trim**: move the first clip's in-point or the last clip's out-point;
  - **cut out the middle**: split a clip at a moment and delete one side of the gap;
  - **combine**: add another upload as a clip, and reorder.

Nothing is destructive. A caption keeps the time it was *said* at in its own video; where it
appears in the finished video is worked out through the sequence. Cut a stretch out and the
lines in it disappear; put it back and they return, untouched.

With no edit the sequence is the whole upload, once — so every project made before editing
existed renders exactly as it did.

Pure functions, no I/O: the API validates with them, the renderer lays out with them, and the
editor runs the same arithmetic in the browser.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

#: Shorter than this is not a clip anyone meant to keep — it is a mis-click on a split.
MIN_CLIP_MS = 100


@dataclass(frozen=True, slots=True)
class Clip:
    """One stretch of one upload, in the finished video."""

    id: str
    asset_id: uuid.UUID
    in_ms: int
    out_ms: int

    @property
    def length(self) -> int:
        return self.out_ms - self.in_ms


@dataclass(frozen=True, slots=True)
class Placed:
    """A clip with where it starts in the finished video."""

    clip: Clip
    at_ms: int


@dataclass(frozen=True, slots=True)
class Sequence:
    clips: tuple[Clip, ...]

    @classmethod
    def of(cls, raw: object, source: uuid.UUID | None, source_ms: int | None) -> Sequence:
        """From what is stored on the project, or the whole upload when nothing is.

        Malformed entries are dropped rather than failing the render — the API refuses them on
        the way in, so finding one here means the row was written some other way.
        """
        clips: list[Clip] = []
        segments = raw.get("clips") if isinstance(raw, dict) else None
        for item in segments if isinstance(segments, list) else []:
            try:
                clip = Clip(
                    id=str(item["id"]),
                    asset_id=uuid.UUID(str(item["asset_id"])),
                    in_ms=max(0, int(item["in_ms"])),
                    out_ms=int(item["out_ms"]),
                )
            except (KeyError, TypeError, ValueError):
                continue
            if clip.length >= MIN_CLIP_MS:
                clips.append(clip)
        if not clips and source is not None and source_ms:
            clips.append(Clip(id="whole", asset_id=source, in_ms=0, out_ms=source_ms))
        return cls(tuple(clips))

    @property
    def placed(self) -> list[Placed]:
        out: list[Placed] = []
        at = 0
        for clip in self.clips:
            out.append(Placed(clip, at))
            at += clip.length
        return out

    @property
    def total_ms(self) -> int:
        return sum(c.length for c in self.clips)

    def is_whole(self, source: uuid.UUID | None, source_ms: int | None) -> bool:
        """Whether this is just the upload, untouched — the case the renderer can do in one
        pass, with no cutting and joining."""
        return (
            len(self.clips) == 1
            and self.clips[0].asset_id == source
            and self.clips[0].in_ms == 0
            and source_ms is not None
            and self.clips[0].out_ms >= source_ms
        )

    def place(self, asset: uuid.UUID, start_ms: int, end_ms: int) -> list[tuple[int, int]]:
        """Where a stretch of one upload lands in the finished video — every time it does.

        Usually once. Nothing, if it was cut out. Clipped to the kept part where it straddles
        a cut, so a line half inside a trimmed-off stretch keeps the half that remains. More
        than once if the creator used the same stretch twice.
        """
        out: list[tuple[int, int]] = []
        for p in self.placed:
            c = p.clip
            if c.asset_id != asset:
                continue
            lo, hi = max(start_ms, c.in_ms), min(end_ms, c.out_ms)
            if hi > lo:
                out.append((p.at_ms + lo - c.in_ms, p.at_ms + hi - c.in_ms))
        return out

    def at(self, ms: int) -> tuple[Placed, int] | None:
        """Which clip plays at a moment of the finished video, and the moment in its upload."""
        for p in self.placed:
            if p.at_ms <= ms < p.at_ms + p.clip.length:
                return p, p.clip.in_ms + ms - p.at_ms
        return None


def validate(clips: Iterable[Clip], lengths: dict[uuid.UUID, int]) -> str | None:
    """Why a sequence cannot be saved, or None. `lengths` is each upload's real duration."""
    seen: set[str] = set()
    count = 0
    for c in clips:
        count += 1
        if c.id in seen:
            return "two clips share an id"
        seen.add(c.id)
        if c.asset_id not in lengths:
            return "a clip is not one of this project's videos"
        if c.in_ms < 0 or c.out_ms > lengths[c.asset_id] + 50:
            return "a clip runs past the end of its video"
        if c.length < MIN_CLIP_MS:
            return "a clip is too short to keep"
    if not count:
        return "the video cannot be empty"
    return None
