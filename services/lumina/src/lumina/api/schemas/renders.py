"""Jobs and exports: what is queued, and the finished files with the words to post them with."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lumina.api.schemas.editing import Typeface


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    stage: str
    status: str
    attempts: int
    error: str | None


class NewRender(BaseModel):
    """Deliver. One storyboard, up to three aspects."""

    aspects: list[str] = Field(default_factory=lambda: ["9:16"], min_length=1, max_length=3)
    #: How much picture the file keeps for its size — a bitrate per pixel (`ffmpeg.Quality`).
    quality: Literal["smaller", "recommended", "best"] = "recommended"
    #: A smaller short edge than the footage allows, for a quicker export and a smaller file.
    #: None is the largest that shows the footage at its own size (`ffmpeg.size_for`).
    resolution: Literal[720] | None = None
    #: Where the picture is made: by the server's render pool, or by the creator's browser from
    #: a description (`GET /renders/{id}/plan`) — free, and footage only.
    target: Literal["server", "browser"] = "server"
    caption_style: str = "outline"
    #: Where the captions sit, as a share of the frame measured up from the bottom edge. The
    #: creator drags this on the preview; 0.16 is where it was hardcoded, which is right for
    #: a talking head and wrong whenever the subject is standing in the lower third.
    caption_bottom: float = Field(default=0.16, ge=0.02, le=0.85)
    #: Caption size, as a multiplier on the default. The default is 5% of the frame's short
    #: edge, which holds the same physical size across every export; this is taste on top.
    #: The same range a text layer has; the editor offers 5 to 32, with 12 as the default.
    caption_scale: float = Field(default=1.0, ge=0.4, le=3.0)
    #: How wide the caption may run before it wraps, and where its middle sits — both shares
    #: of the frame's width, set by resizing and dragging the caption's box on the preview.
    #: 0.84 centred is the margin captions always had.
    caption_width: float = Field(default=0.84, ge=0.3, le=0.96)
    caption_x: float = Field(default=0.5, ge=0.0, le=1.0)
    #: Where the caption was put on the *picture* — its middle, and its bottom up from the
    #: picture's bottom edge, as shares of the picture. When given, they win over `caption_x`
    #: and `caption_bottom` on footage, so the caption keeps its spot of the picture in every
    #: shape and framing (`captions.on_frame`). Outside 0 to 1 for a caption in the band beside it.
    caption_pic_x: float | None = Field(default=None, ge=-2.0, le=3.0)
    caption_pic_bottom: float | None = Field(default=None, ge=-2.0, le=3.0)
    #: Whether the caption highlights word by word as it is spoken.
    #:
    #: True is the short-form convention and what this shipped with. False holds each line
    #: whole and still, which is what a documentary or anything a viewer *reads* wants — and
    #: what someone asks for when the moving highlight is the thing they do not like.
    caption_karaoke: bool = False
    #: How many rows a caption may take. 1 shows a longer line as one-row pieces, each while
    #: its own words are said (`captions.one_row`); 2 is the subtitling norm.
    caption_rows: Literal[1, 2] = 2
    #: The captions' face, one of `GET /fonts` typefaces.
    caption_typeface: Typeface = "sans"
    #: The words' colour over the style's, as a text layer's is; None keeps the style's.
    caption_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    caption_bold: bool = False
    caption_italic: bool = False
    #: The words' outline colour ("Stroke"); None keeps the style's own.
    caption_stroke: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$")
    #: Its thickness, in em of the caption's size; None keeps the style's.
    caption_stroke_width: float | None = Field(default=None, ge=0.02, le=0.4)
    #: A plate behind the words and a drop shadow, over the style's own. None keeps the style's.
    caption_background: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$")
    caption_background_opacity: float | None = Field(default=None, ge=0, le=1)
    caption_shadow: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$")
    caption_shadow_blur: float | None = Field(default=None, ge=0, le=1)
    #: A second outline outside the first, and how far past it, in em; None draws none.
    caption_ring: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    caption_ring_width: float | None = Field(default=None, ge=0.02, le=0.3)
    #: The spoken word's colour in karaoke, over the style's own; None keeps the style's.
    caption_highlight: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class RenderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    aspect: str
    status: str
    asset_id: uuid.UUID | None
    #: Made before the project's latest edits — the file is not what the editor shows.
    stale: bool = False
    #: How far along it is, 0 to 100; None while it waits for a worker.
    progress: int | None = None
    #: Why it did not finish, when it failed — a sentence to show as it is.
    error: str | None = None
    #: "server", or "browser" — whose `status` reaches "described" rather than "ready".
    target: str = "server"


class FramingOut(BaseModel):
    """Where the picture sits in the frame — `ffmpeg.Framing`, as the editor sets it."""

    x: float
    y: float
    zoom: float
    background: str
    color: str
    blur: float
    #: How much darker the backdrop is, 0 to 100 (`ffmpeg.Framing.dim`).
    dim: float = 12.0
    #: The picture as a card: a glow and a border round it (`ffmpeg.Framing`).
    glow: float = 0.0
    border: float = 0.0
    border_color: str = "#ffffff"
    #: Mirrored left to right — drawn after its blur regions, before anything over the frame.
    flip: bool = False
    #: Three panels: the picture in the middle band, the same moment above and below
    #: (`ffmpeg.Framing.panels`).
    panels: bool = False
    panel_size: float = 25.0
    top_x: float = 0.5
    top_y: float = 0.5
    top_zoom: float = 1.0
    bottom_x: float = 0.5
    bottom_y: float = 0.5
    bottom_zoom: float = 1.0
    #: A side panel's picture in place of the footage — an asset's id, "" for the footage.
    top_image: str = ""
    bottom_image: str = ""
    #: A side panel with nothing in it — the background's colour.
    top_none: bool = False
    bottom_none: bool = False
    #: The picture behind the footage when `background` is "image" — an asset's id, or "".
    background_image: str = ""
    #: The background picture stretched rather than cropped (`ffmpeg.Framing.image_stretch`).
    image_stretch: bool = False


class BlurOut(BaseModel):
    """A region of an upload to blur, as shares of its picture, in the upload's own time."""

    x: float
    y: float
    w: float
    h: float
    shape: str
    strength: float
    start_ms: int
    end_ms: int | None
    asset_id: str | None


class PlanPieceOut(BaseModel):
    """One stretch of an upload, in the order the edit plays them."""

    asset_id: uuid.UUID
    start_ms: int
    end_ms: int
    blurs: list[BlurOut]


class TimedImageOut(BaseModel):
    """A still on screen from `start_ms` to `end_ms` of the finished video."""

    asset_id: uuid.UUID
    start_ms: int
    end_ms: int


class PlanStickerOut(BaseModel):
    """A sticker laid over the picture: its file's `crop` (x, y, w, h of the file) scaled to
    `w` by `h` at `x`, `y` in the frame, from `start_ms` to `end_ms`; a sticker that does not
    `loop` holds its last frame to the end of that."""

    asset_id: uuid.UUID
    crop: list[int]
    x: int
    y: int
    w: int
    h: int
    start_ms: int
    end_ms: int
    loop: bool
    animated: bool


class MarkOut(BaseModel):
    """The corner mark: fitted inside `width` by `height` (or `width` wide when `height` is
    null), its shape kept, `inset` pixels in from the bottom and right edges."""

    asset_id: uuid.UUID
    width: int
    height: int | None
    inset: int


class PlanHoldOut(BaseModel):
    at_ms: int
    ms: int


class ExportPlanOut(BaseModel):
    """A browser export, described (`compose.export_plan.ExportPlan`): what to draw, at what
    size and bitrate, over which finished sound. The sound runs the video's `duration_ms`;
    where it is shorter, the rest is silence, and anything past it is cut."""

    width: int
    height: int
    fps: int
    bitrate: int
    duration_ms: int
    framing: FramingOut
    pieces: list[PlanPieceOut]
    captions: list[TimedImageOut]
    sound_asset_id: uuid.UUID | None
    mark: MarkOut | None
    #: Drawn in this order over the picture: the cover, the text layers, the stickers, then
    #: the captions and the mark.
    layers: list[TimedImageOut] = []
    stickers: list[PlanStickerOut] = []
    #: The blur over the footage's own subtitles, in shares of the frame.
    cover: BlurOut | None = None
    #: Present and not yet drawn by a browser — make this export on the server instead.
    unsupported: list[str]
    #: Where the picture stops while the creator speaks (`compose.export_plan.PlanHold`):
    #: `at_ms` before any hold, `ms` long. `duration_ms` includes them; the sound has them.
    holds: list[PlanHoldOut] = []


class BrowserFinished(BaseModel):
    """How a browser export ended, from the browser that made it."""

    saved: bool
    #: Why not, in words for the creator, when it did not.
    error: str | None = Field(default=None, max_length=500)


class PostCopy(BaseModel):
    """The caption and tags for one platform.

    Per platform, not one blob reused three times: the length that works on TikTok reads as
    truncated on YouTube, and hashtag conventions differ enough to matter.
    """

    platform: str
    text: str
    hashtags: list[str]
    limit: int = Field(description="The platform's caption limit, so the UI can count down")
