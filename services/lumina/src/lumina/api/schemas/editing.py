"""How a video looks and sounds: captions and their layout, music, the dub's mix, framing,
text layers, stickers, blurs, and the edit's clips."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, Field

from lumina.execution.compose import fonts, stickers


def _known_typeface(v: str) -> str:
    if v not in fonts.TYPEFACES:
        raise ValueError(f"no typeface {v!r}; one of {', '.join(fonts.TYPEFACES)}")
    return v


#: One of `GET /fonts` typefaces. A string checked against the catalogue rather than a
#: literal, so adding a face to the catalogue is the whole change.
Typeface = Annotated[str, AfterValidator(_known_typeface)]


class CaptionsShownIn(BaseModel):
    shown: bool


#: How hard the footage behind the captions is blurred, to hide subtitles burnt into it.
CaptionCover = Literal["off", "soft", "medium", "hard"]


class CaptionCoverIn(BaseModel):
    """Cover the video's own burnt-in subtitles: a blur behind the caption box, or none."""

    cover: CaptionCover


class MusicIn(BaseModel):
    """New music for a video, in place of what it has."""

    #: The mood, in a few words of the creator's own; else the kind of video sets it.
    mood: str = Field(default="", max_length=300)


class MusicOut(BaseModel):
    price: int


class DubMusic(BaseModel):
    """Background music under a dub: an uploaded audio file and how it sits in the mix.

    `volume` is its level, 0 to 1 — under a voice, not over it, so 30% by default. `duck`
    dips it while the voice speaks; `loop` repeats a track shorter than the video, else it
    plays once and the rest is quiet; `fade_out` lets it fall away over the last seconds
    rather than stopping dead. `name` and `duration_ms` are the file's, for the timeline.

    Where it sits, as the timeline's music bar is dragged and trimmed: it comes in at
    `start_ms` of the finished video, playing the file from `in_ms`, and stops at `end_ms`
    (the video's end when unset). Fading out, it fades where it stops.
    """

    asset_id: uuid.UUID
    name: str = ""
    duration_ms: int = 0
    volume: float = Field(default=0.3, ge=0.0, le=1.0)
    duck: bool = True
    loop: bool = True
    fade_out: bool = True
    start_ms: int = Field(default=0, ge=0)
    in_ms: int = Field(default=0, ge=0)
    end_ms: int | None = Field(default=None, ge=0)


class DubAudio(BaseModel):
    """How a dub sits over the creator's own sound.

    `original`: `under` keeps it, silenced only while the voice speaks — the music and the room
    carry on between lines; `off` mutes it for the whole video, for footage whose sound is only
    the speech being replaced. `fade`: under the voice, whether the original falls away over a
    tenth of a second around each line or switches off and on.
    """

    original: Literal["under", "off"] = "under"
    fade: bool = True
    #: How loud the original is wherever it is heard, from silent (0) to twice as loud (2).
    #: Quiet footage under a strong voice needs lifting; a loud room under it needs lowering.
    volume: float = Field(default=1.0, ge=0.0, le=2.0)
    #: How fast the voice speaks, pitch kept: a tenth of its natural pace up to ten times it.
    #: Applied when the spoken lines are placed, so changing it speaks nothing again.
    speed: float = Field(default=1.0, ge=0.1, le=10.0)
    #: How loud the voice is, from silent (0) to twice as loud (2). Built into the voice track,
    #: like the pace, so the preview and the export hear the same thing and nothing is spoken.
    voice_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    #: Music under the voice, if any — the usual companion to muting the original throughout.
    music: DubMusic | None = None

    @classmethod
    def of(cls, stored: dict[str, Any] | None) -> DubAudio:
        """The stored settings, with anything missing or unreadable at its default."""
        try:
            return cls.model_validate(stored or {})
        except ValueError:
            return cls()


class FramingIn(BaseModel):
    """Where the picture sits inside one export shape. See `ffmpeg.Framing`.

    `zoom` is measured from fit: 1 shows the whole picture over `background`, larger grows it
    until it fills the frame and then crops. `x`/`y` place it (0.5 is centred).
    """

    x: float = Field(default=0.5, ge=0.0, le=1.0)
    y: float = Field(default=0.5, ge=0.0, le=1.0)
    zoom: float = Field(default=1.0, ge=1.0, le=10.0)
    background: Literal["black", "blur", "color"] = "black"
    #: The fill when `background` is "color".
    color: str = Field(default="#000000", pattern=r"^#[0-9a-fA-F]{6}$")
    #: How blurred the backdrop is when `background` is "blur": 0 to 100, 40 the old fixed one.
    blur: float = Field(default=40.0, ge=0.0, le=100.0)
    #: Mirrored left to right — the footage only, never the text over it.
    flip: bool = False


class Spot(BaseModel):
    """Where a text layer's centre sits in one shape, as shares of the frame."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


TextStyle = Literal[
    "title", "pop", "line", "glow", "outline", "news", "spot", "paper", "gold", "tag", "halo"
]


class TextLayerIn(BaseModel):
    """One line of text over the video — as many as the creator wants, like subtitles.

    Shown from `start_ms` to `end_ms` (null: to the end). `at` is where it sits per export
    shape; a shape it has not been placed in borrows another shape's spot.
    """

    id: str = Field(min_length=1, max_length=40)
    text: str = Field(default="", max_length=300)
    style: TextStyle = "title"
    #: A multiplier on the base size (5% of the frame's short edge), as the caption size is.
    size: float = Field(default=1.0, ge=0.4, le=3.0)
    #: Overrides the style's text colour.
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    bold: bool = False
    italic: bool = False
    #: Outline colour over the style's own; None keeps the style's.
    stroke: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$")
    #: Outline thickness in em of the text's size; None keeps the style's.
    stroke_width: float | None = Field(default=None, ge=0.02, le=0.4)
    #: A plate behind the words, over the style's own; its opacity from 0 to 1.
    background: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$")
    background_opacity: float | None = Field(default=None, ge=0, le=1)
    #: A drop shadow, over the style's own; its blur in em of the text's size.
    shadow: str | None = Field(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$")
    shadow_blur: float | None = Field(default=None, ge=0, le=1)
    #: A second outline outside the first, and how far past it, in em; None draws none.
    ring: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    ring_width: float | None = Field(default=None, ge=0.02, le=0.3)
    #: Which family: the language pack says what "serif" means for its script.
    typeface: Typeface = "sans"
    start_ms: int = Field(default=0, ge=0)
    end_ms: int | None = Field(default=None, ge=0)
    at: dict[str, Spot] = Field(default_factory=dict)


class TracksIn(BaseModel):
    """Every language burnt onto the video, in order: the first is the main caption, drawn
    large; the rest stack under it, smaller. Three at most — past that the stack covers more of
    the picture than it explains."""

    languages: list[str] = Field(min_length=1, max_length=3)


class TextsIn(BaseModel):
    """Every text layer on the project, in drawing order (later ones on top)."""

    layers: list[TextLayerIn] = Field(default_factory=list, max_length=30)


class StickerLayerIn(BaseModel):
    """One sticker over the video: which (`kind/style`, one of `GET /stickers`), how big,
    when, and where its centre sits per export shape, as a text layer's does.

    Shown from `start_ms` to `end_ms` (null: to the end). `loop` starts it over when it runs
    out; off, it plays once and holds its last frame for the rest of its window.

    The sticker is checked against the catalogue by the route that saves it, not here: this
    model also reads stored projects back, and a project must still open if a sticker it
    uses were ever taken out of the catalogue.
    """

    id: str = Field(min_length=1, max_length=40)
    sticker: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*/[a-z0-9]+(-[a-z0-9]+)*$")
    #: A multiplier on the base size (`stickers.STICKER_SIZE` of the short edge).
    size: float = Field(default=1.0, ge=0.25, le=2.5)
    loop: bool = True
    start_ms: int = Field(default=0, ge=0)
    end_ms: int | None = Field(default=None, ge=0)
    at: dict[str, Spot] = Field(default_factory=dict)


class StickersIn(BaseModel):
    """Every sticker on the project, in drawing order (later ones on top). At most
    `compose.stickers.MAX_PER_PROJECT`: each is its own overlay on every frame."""

    layers: list[StickerLayerIn] = Field(default_factory=list, max_length=stickers.MAX_PER_PROJECT)


class StickerOut(BaseModel):
    """One sticker the editor can place: where to fetch it, how long it runs, its size, and
    the box its visible part sits in (`x, y, w, h` in the file's pixels) — the editor crops to
    it as the renderer does, so a sticker previews at the size and spot it exports at."""

    key: str
    kind: str
    style: str
    url: str
    animated: bool
    duration_ms: int
    width: int
    height: int
    box: tuple[int, int, int, int]


class BlurIn(BaseModel):
    """A region of the footage to blur, on the source picture: shares of its width and height
    from the top-left. Shown from `start_ms` to `end_ms` (null: to the end)."""

    id: str = Field(min_length=1, max_length=40)
    shape: Literal["rect", "rounded", "ellipse"] = "rect"
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)
    #: 1-100: the blur radius as a share of the picture's short side.
    strength: float = Field(default=40.0, ge=1.0, le=100.0)
    start_ms: int = Field(default=0, ge=0)
    end_ms: int | None = Field(default=None, ge=0)
    #: Which upload it covers, when a project joins several. Null: the project's own.
    asset_id: uuid.UUID | None = None


class BlursIn(BaseModel):
    regions: list[BlurIn] = Field(default_factory=list, max_length=20)


class CaptionAlsoOut(BaseModel):
    """The same line in a secondary burnt-in language, and how it is set."""

    code: str
    text: str
    family: str
    line_height: float


class CaptionPieceOut(BaseModel):
    """A one-row piece of a line (`captions.one_row`): shown from `start` to `end`, as shares
    of the line's time, with its own units — each starting at a share of the piece's time —
    and its own share of every secondary track. On one row, so no breaks."""

    start: float
    end: float
    units: list[str]
    at: list[float]
    spaces: list[int] = Field(default_factory=list)
    also: list[CaptionAlsoOut]


class CaptionLineOut(BaseModel):
    """One line as the renderer sets it: its units (what lights up one at a time), where
    each starts as a share of the line's time, where the creator broke the line, and its
    secondary tracks."""

    units: list[str]
    at: list[float]
    breaks: dict[int, int]
    #: Units the text had a space before — the preview joins them as the renderer does.
    spaces: list[int] = Field(default_factory=list)
    also: list[CaptionAlsoOut]
    #: With captions on one row, the pieces the line is shown in, one after another; empty
    #: on two rows, where the line is shown whole.
    pieces: list[CaptionPieceOut] = Field(default_factory=list)


class CaptionCoverOut(BaseModel):
    """The blur hiding the footage's own subtitles, in export pixels, for the preview to draw
    where the caption box is: as tall as `height`, its lower edge `below` under the caption's
    bottom, blurred by `blur` (a CSS blur radius)."""

    height: float
    below: float
    blur: float


class CaptionLayoutOut(BaseModel):
    """Everything the editor needs to draw captions exactly as the export will: the export
    size, the renderer's own CSS for this look, and every line split the renderer's way."""

    width: int
    height: int
    css: str
    joiner: str
    lines: dict[str, CaptionLineOut]
    #: None when the footage's subtitles are not covered.
    cover: CaptionCoverOut | None = None


class StyleDefaults(BaseModel):
    """A preset's own fill, outline, plate and shadow — `captions.style_defaults`. None where
    the preset has none. What the Format menu shows until the creator sets their own."""

    color: str | None = None
    stroke: str | None = None
    stroke_width: float | None = None
    background: str | None = None
    background_opacity: float | None = None
    shadow: str | None = None
    shadow_blur: float | None = None
    #: The spoken word's colour in karaoke captions.
    highlight: str | None = None


class TextStyleOut(BaseModel):
    """A caption or text layer look, with the exact CSS the renderer draws it with."""

    id: str
    name: str
    css: str
    defaults: StyleDefaults = StyleDefaults()


class ClipIn(BaseModel):
    """One stretch of one upload in the edit."""

    id: str = Field(min_length=1, max_length=40)
    asset_id: uuid.UUID
    in_ms: int = Field(ge=0)
    out_ms: int = Field(gt=0)


class SequenceIn(BaseModel):
    """The edit: clips in the order they play."""

    clips: list[ClipIn] = Field(min_length=1, max_length=200)


class VideoOut(BaseModel):
    """An upload the edit can draw from, with what the editor needs to trim it."""

    asset_id: uuid.UUID
    duration_ms: int
    width: int | None = None
    height: int | None = None
    #: A light copy to play in the editor, once one has been made — same length, same moments.
    #: Null until then (and for small uploads, which play well as they are).
    proxy_asset_id: uuid.UUID | None = None


class SequenceOut(BaseModel):
    clips: list[ClipIn]
    videos: list[VideoOut]
    total_ms: int


class QuietSpan(BaseModel):
    """A stretch of one upload where the voice says nothing, in that upload's time."""

    asset_id: uuid.UUID
    start_ms: int
    end_ms: int


class QuietOut(BaseModel):
    """Where the voice is silent inside its lines — what the editor's clean-up offers to cut
    from a recap. `finding` while its track is still being measured; ask again shortly."""

    state: Literal["ready", "finding", "failed"]
    spans: list[QuietSpan] = Field(default_factory=list)


class NewClip(BaseModel):
    """Join another upload onto the end of the video, with its own lines."""

    asset_id: uuid.UUID
    #: A subtitle file for it, if the creator has one — read rather than listened to.
    transcript_asset_id: uuid.UUID | None = None
