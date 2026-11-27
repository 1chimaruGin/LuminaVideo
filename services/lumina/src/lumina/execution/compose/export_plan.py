"""What a browser needs to make an export's picture: the description the server writes instead
of encoding it.

The server's render pool is small, and an export is the heaviest thing it does — so the
picture can be made in the creator's own browser instead (Chrome's WebCodecs). The server still
does what it does cheaply and exactly: lays out the edit, draws the captions with the fonts it
has (`stages.captions`), and mixes the sound — the dub over the original, the music under it —
into one finished track. Then it writes this, and the browser draws and encodes each frame.

Written by `stages.compose` from the same values it would hand ffmpeg, so a browser export and
a server export of one project are the same video. What a browser cannot draw yet is named in
`unsupported`, and such an export is made on the server instead.
"""

from __future__ import annotations

import dataclasses
import uuid
from dataclasses import dataclass
from typing import Any

from lumina.execution.compose.captions.overlay import (
    LOGO_HEIGHT,
    LOGO_MAX_WIDTH,
    MARK_INSET,
    MARK_WIDTH,
)
from lumina.execution.compose.ffmpeg import Blur, Framing, Size


@dataclass(frozen=True, slots=True)
class TimedImage:
    """A still on screen from `start_ms` to `end_ms` of the finished video: a caption."""

    asset_id: uuid.UUID
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class PlanPiece:
    """One stretch of an upload, in the order the edit plays them: `start_ms` to `end_ms` of
    the upload's own time. The whole upload, on a video nobody cut."""

    asset_id: uuid.UUID
    start_ms: int
    end_ms: int
    #: The regions blurred on this upload, timed in the upload's own time.
    blurs: tuple[Blur, ...] = ()


@dataclass(frozen=True, slots=True)
class PlanSticker:
    """A sticker as the server would lay it over the picture (`stickers.Placed.chain`): its
    file's `crop` (the part anything is ever drawn in), scaled to `w` by `h` with its top left
    at `x`, `y` — all in pixels of the frame — from `start_ms` to `end_ms` of the finished
    video. A sticker that does not `loop` holds its last frame to the end of its window."""

    asset_id: uuid.UUID
    crop: tuple[int, int, int, int]
    x: int
    y: int
    w: int
    h: int
    start_ms: int
    end_ms: int
    loop: bool
    animated: bool


@dataclass(frozen=True, slots=True)
class Mark:
    """The mark in the bottom-right corner, `inset` pixels in from both edges: the image fitted
    inside `width` by `height`, its own shape kept — or, with no `height`, `width` wide."""

    asset_id: uuid.UUID
    width: int
    height: int | None
    inset: int


def mark_box(size: Size, asset_id: uuid.UUID, *, ours: bool) -> Mark:
    """Where the mark goes in a frame of this size: as `captions.overlay._brand` places it."""
    short = min(size.w, size.h)
    if ours:
        return Mark(asset_id, round(short * MARK_WIDTH), None, round(short * MARK_INSET))
    return Mark(
        asset_id,
        round(short * LOGO_MAX_WIDTH),
        round(short * LOGO_HEIGHT),
        round(short * MARK_INSET),
    )


@dataclass(frozen=True, slots=True)
class PlanHold:
    """A moment the picture stops on (`ffmpeg.Hold`): `at_ms` in the video as laid out, held
    for `ms`. The sound already has it (`ffmpeg.with_holds`)."""

    at_ms: int
    ms: int


@dataclass(frozen=True, slots=True)
class ExportPlan:
    """One export, described: its frame, the footage through its edit, the captions, the mark
    and the finished sound."""

    width: int
    height: int
    fps: int
    #: Bits per second for the encoder (`ffmpeg.bitrate_for`).
    bitrate: int
    duration_ms: int
    #: Where the picture sits in the frame.
    framing: Framing
    pieces: tuple[PlanPiece, ...]
    captions: tuple[TimedImage, ...]
    #: The finished sound, the whole video long; None for a video with none.
    sound_asset_id: uuid.UUID | None
    mark: Mark | None
    #: The text layers, drawn as the captions are, under them.
    layers: tuple[TimedImage, ...] = ()
    #: Over the text layers and under the captions, in order.
    stickers: tuple[PlanSticker, ...] = ()
    #: The blur over the footage's own subtitles, in shares of the frame, on the whole video.
    cover: Blur | None = None
    #: What this export has that a browser cannot draw yet. Not empty: make it on the server.
    unsupported: tuple[str, ...] = ()
    #: Where the picture stops, in order. `duration_ms` counts them; every other time here —
    #: pieces, captions, layers, stickers — is in the video as laid out, before them.
    holds: tuple[PlanHold, ...] = ()

    def to_json(self) -> dict[str, Any]:
        """As stored on the render (`Render.plan`) and served (`GET /renders/{id}/plan`)."""
        plain: dict[str, Any] = _plain(dataclasses.asdict(self))
        return plain


def _plain(value: Any) -> Any:
    """`dataclasses.asdict`'s output with every id as a string, for JSON."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value
