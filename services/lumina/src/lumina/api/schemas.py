"""Wire types.

Separate from the domain and the ORM on purpose: these are the shapes the frontend's
generated client is built from, so a rename in the database must not silently become a
breaking API change.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, field_validator

from lumina.execution.compose import fonts


def _known_typeface(v: str) -> str:
    if v not in fonts.TYPEFACES:
        raise ValueError(f"no typeface {v!r}; one of {', '.join(fonts.TYPEFACES)}")
    return v


#: One of `GET /fonts` typefaces. A string checked against the catalogue rather than a
#: literal, so adding a face to the catalogue is the whole change.
Typeface = Annotated[str, AfterValidator(_known_typeface)]


class SceneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    index: int
    prompt: str
    script_line: str
    caption: str | None
    #: The same line in the other burnt-in languages, keyed by BCP-47 tag. Empty for an
    #: ordinary single-language video.
    translations: dict[str, str] = Field(default_factory=dict)
    duration_ms: int
    #: Where this scene sits inside the project's source video, for the lanes that keep the
    #: creator's footage. Null when the picture is generated. The player seeks by it — a
    #: clip's moments are not contiguous, so the running total lands in the middle of neither.
    source_start_ms: int | None
    #: Which upload `source_start_ms` is in. Null: the project's own.
    source_asset_id: uuid.UUID | None = None
    #: The words as they were said, each `[text, start_ms, end_ms]` on the source's clock —
    #: what the editor cuts by. Empty for a line that was not heard word by word.
    words: list[tuple[str, int, int]] = Field(default_factory=list)
    tier: str
    state: str
    error: str | None

    preview_asset_id: uuid.UUID | None
    #: Whether this beat's picture is a clip rather than a still.
    #:
    #: The browser cannot tell from the asset URL — it is `/assets/<uuid>` with no extension —
    #: and it has to know, because a still is drawn as a background and a clip has to be
    #: played. Rendering an mp4 as a CSS background image produces a black frame and no error.
    picture_is_clip: bool = False
    final_asset_id: uuid.UUID | None
    vo_asset_id: uuid.UUID | None
    #: The picture before the last change made in the editor, while the creator has yet to keep
    #: the change or put this back; `magic` names that change ("restyle:anime", "talk").
    before_asset_id: uuid.UUID | None = None
    magic: str | None = None

    #: Which language *this* line is in.
    #:
    #: A project has one `source_language`, and for a file that changed language part way
    #: through that is only the commonest answer. A video of Japanese speech over an English
    #: song came back 35 English lines and 6 that were not — so a column headed "English" was
    #: wrong on six rows, and worse, those rows had been translated from the wrong language.
    #:
    #: Filled by the caller rather than computed here, because the answer depends on the other
    #: lines: kanji with no kana beside it is Chinese on its own and Japanese in a Japanese
    #: file, and a scene cannot see its siblings.
    spoken_language: str | None = None


class MediaLinkOut(BaseModel):
    """Where to fetch an asset from. `direct` is object storage — fetched anonymously, near the
    viewer; otherwise it is this API, fetched with the session cookie."""

    url: str
    direct: bool
    expires_in: int = 0


class UploadSessionIn(BaseModel):
    """A resumable upload about to begin: what the file is called, its type, and its size."""

    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)
    mime: str = Field(default="", max_length=120)


class UploadSessionOut(BaseModel):
    """Where to send a resumable upload's pieces, how big each is, and which have arrived."""

    upload_id: uuid.UUID
    chunk_bytes: int
    chunks: int
    received: list[int] = Field(default_factory=list)
    #: One signed link per piece, in order, when the pieces go straight to object storage.
    #: Empty when they come to this API instead.
    part_urls: list[str] = Field(default_factory=list)


class UploadCompleteIn(BaseModel):
    """For pieces sent straight to object storage: the receipt (ETag) each one came back with."""

    etags: list[str] = Field(default_factory=list, max_length=10_000)


class Moment(BaseModel):
    """One stretch of a long video that the ranker thought was worth posting.

    The score travels with it because the ranking is a judgement, not a measurement. A
    creator who disagrees needs to see that it was a guess rather than a verdict — which is
    also why nothing is silently discarded on the strength of it.
    """

    start_ms: int
    end_ms: int
    score: int
    #: The opening words.
    line: str
    #: Why it ranked where it did, in a sentence — the model's reading, or what was measured.
    reason: str | None = None
    #: The hook a creator would put on it, in the transcript's language. Empty when no model
    #: ranked the moments, and on clips made before titles existed.
    title: str = ""
    #: In the clip. The best that fit its length are, to start with; the creator ticks the rest.
    chosen: bool = False


class MomentsIn(BaseModel):
    """Which moments the clip is made of, each named by where it starts."""

    chosen: list[int] = Field(min_length=1, max_length=50)


class PictureOut(BaseModel):
    """One picture a narrated line can be shown over, and whether it plays or holds still."""

    id: uuid.UUID
    is_clip: bool = False


class PictureIn(BaseModel):
    """Which of the narration's pictures to show under a line."""

    asset_id: uuid.UUID


class MotionIn(BaseModel):
    """How a generated video's scenes move and meet: Preview's Timing."""

    camera: Literal["push", "still"] = "push"
    transition: Literal["cut", "fade"] = "cut"


class CastPlanOut(BaseModel):
    """Someone, or somewhere, found in the story: drawn once, then in every scene they are in."""

    item_id: uuid.UUID
    name: str
    kind: str
    description: str
    #: Their picture, when they are already in the library and drawn; else null.
    face_asset_id: uuid.UUID | None = None
    scene_ids: list[uuid.UUID] = Field(default_factory=list)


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


#: How real moving footage is made: Standard is MiniMax H3, cinematic and quick; Premium is
#: Wan 3.0, finer and slower. A shot of Myanmar people goes to Gemini whichever is picked.
VideoQuality = Literal["standard", "premium"]


class DrawIn(BaseModel):
    """Draw the story: everyone in `cast_plan` but the ones left out, then every scene."""

    skip: list[uuid.UUID] = Field(default_factory=list)
    #: For an explainer's moving shots.
    quality: VideoQuality = "standard"


class DrawQuoteOut(BaseModel):
    """What "Draw it" will hold, line by line."""

    #: Scenes drawn from their words alone.
    scenes: int
    #: Cast still to draw, each once.
    cast: int
    #: Scenes drawn from a cast member's picture.
    cast_scenes: int
    voice: int
    #: Music made for it — 0 when it has music already, or no music can be made here.
    music: int = 0
    #: Shots made as real moving footage from their words — an explainer's.
    shots: int = 0
    total: int


class CastIn(BaseModel):
    """Put a library character or place into this video, or redraw their scenes from their
    picture as it is now — after it was drawn again, or replaced by a photo."""

    item_id: uuid.UUID
    mode: Literal["add", "refresh"]


class CastOut(BaseModel):
    """A library character or place in this video, and the scenes it is drawn into."""

    id: uuid.UUID
    name: str
    kind: str
    #: The picture its scenes were drawn from — a person's face, a place's view.
    face_asset_id: uuid.UUID
    scene_ids: list[uuid.UUID] = Field(default_factory=list)


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    #: Every later call is keyed by the project, not the plan, so creating one has to answer
    #: with it — otherwise the client has to re-list and guess which row it just made.
    project_id: uuid.UUID
    version: int
    title: str
    summary: str
    scenes: list[SceneOut]
    #: How long the finished video will be. Not derivable by summing the scenes: subtitling
    #: hands the source back whole, so its output is the length of the video that went in,
    #: while its scenes only cover the moments that have captions. The screen showed both
    #: numbers at once — "Subtitles for 201 seconds of video" above "7 scenes · 24s" — and
    #: neither explained the other.
    duration_ms: int = 0
    #: Which caption tracks are burnt in, in the order they stack. One entry is an ordinary
    #: video; more is a bilingual subtitle.
    caption_languages: list[str] = Field(default_factory=list)
    #: Whether the creator's footage comes back whole. Drives what the editor shows: a lane
    #: that keeps the video can play it under the captions; one that re-cuts it cannot, until
    #: it has rendered.
    keeps_whole_source: bool = False
    #: Which lane this plan belongs to.
    #:
    #: Sent with the plan rather than looked up in the project list, because every screen that
    #: renders a plan needs to know its lane and the list is a different request with a
    #: different lifetime. The editor used to read the lane out of that list and fall back to
    #: "explainer" until it arrived — so on a reload a Dub project drew the Subtitle editor,
    #: with Subtitle's wording and no voice controls, for as long as the list took to land.
    recipe: str = "explainer"
    #: Indices of scenes whose line was written to fill a length target, not by the creator.
    written_by_us: list[int] = Field(default_factory=list)
    #: The file this project was made from, for the lanes that start from one. Without it the
    #: player has nothing to show until a render exists — the creator uploads a video and then
    #: cannot watch the video they uploaded.
    source_asset_id: uuid.UUID | None = None
    #: Only the Clip lane has these; every other recipe writes its scenes rather than finding
    #: them, so there is no ranking to show.
    moments: list[Moment] = Field(default_factory=list)
    #: Some footage this video is made from was deleted after a long time unused (see
    #: `state/retention.py`). Its exports still download; nothing new can be made from it.
    footage_gone: bool = False
    #: What one shape of the export costs, by the finished video's length — the number the
    #: Export buttons show and the export holds.
    export_credits: int = 2
    #: Narrate: the pictures a line can be shown over — the creator's uploads, or the
    #: backgrounds a narration without footage was given. Empty on every other lane.
    pictures: list[PictureOut] = Field(default_factory=list)
    #: The shape the video was made in — the first of the shapes its plan was written for.
    aspect: str = "9:16"
    #: The library characters and places drawn into it, and where.
    cast: list[CastOut] = Field(default_factory=list)
    #: How its scenes move and meet — see `MotionIn`.
    motion: MotionIn = Field(default_factory=lambda: MotionIn())
    #: The Generate tool that made it, if one did ("horror", "ad", "comic"…).
    tool: str | None = None
    #: The cast Lumina found in the story, waiting for "Draw it" — empty once drawn, or when
    #: there was nobody to find.
    cast_plan: list[CastPlanOut] = Field(default_factory=list)
    #: A story shown with its cast and its exact price, waiting for "Draw it".
    await_draw: bool = False
    #: Whether its subtitles are burnt in. Off is a video without any, until turned back on.
    captions_shown: bool = True
    #: A blur behind the caption box, hiding the subtitles the footage came with.
    caption_cover: CaptionCover = "off"
    #: Where an explainer's facts were found — the sites, by name.
    sources: list[str] = Field(default_factory=list)
    #: Whether "Fix the pace" has changed lines that can still be put back — what the editor's
    #: "Reset pace" is offered on. Kept apart from "lines too fast", which is zero after a
    #: fix that worked: exactly when someone who disliked the rewrite needs the way back.
    pace_fixed: bool = False
    #: The export shape the editor is on, as last picked. Null until one is picked — the
    #: editor then opens on "original", the upload as it was filmed.
    edit_shape: str | None = None
    #: A dub's voice against its subtitles: `none` until generated, `stale` once a line, a
    #: timing or the voice has changed since, `ready` when it says what is on screen. Null on
    #: lanes whose voice is not the creator's to generate.
    voice_state: Literal["none", "stale", "ready"] | None = None
    #: While the voice is out of date: how many lines generating it again would have to speak.
    #: Zero when only timings changed — then it is placement alone, and the editor redoes it
    #: by itself so the voice follows the subtitles.
    voice_unspoken: int = 0
    #: How far "Shift all" has moved the track in total, so the editor can offer to reset it.
    shifted_ms: int = 0
    #: How the dub sits over the original sound. Defaults on every lane; only a dub reads it.
    dub_audio: DubAudio = Field(default_factory=lambda: DubAudio())
    #: What the captions come out as.
    language: str = "en"
    #: What was actually spoken, when that differs. `None` means the project is not a
    #: translation — the scene's own `script_line` is already the language being written.
    #:
    #: The editor needs both to say anything useful about a line: a scene carries the source
    #: text and a map of translations, and without knowing which language the source *is*,
    #: "show me the original" has no answer.
    source_language: str | None = None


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


class NewClip(BaseModel):
    """Join another upload onto the end of the video, with its own lines."""

    asset_id: uuid.UUID
    #: A subtitle file for it, if the creator has one — read rather than listened to.
    transcript_asset_id: uuid.UUID | None = None


class LineEdit(BaseModel):
    """One caption's new words."""

    scene_id: uuid.UUID
    text: str = Field(max_length=2_000)


class LinesIn(BaseModel):
    """Many captions rewritten at once — a find-and-replace, or undoing one."""

    lines: list[LineEdit] = Field(min_length=1, max_length=5_000)


class LinesOut(BaseModel):
    changed: int


class ProjectRename(BaseModel):
    #: Trimmed, and never empty: a blank name lists as nothing at all.
    title: str = Field(min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def _trimmed(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("a name cannot be blank")
        return v


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    recipe: str
    language: str
    current_plan_id: uuid.UUID | None
    #: When it was started. What actually tells two episodes of a series apart — the titles
    #: are often near-identical, and the lane name is the same for every one of them.
    created_at: datetime
    #: The first scene's frame, if it has been drawn. A picture identifies a past project far
    #: faster than a truncated line of its brief does.
    poster_asset_id: uuid.UUID | None = None
    #: The footage this was made from, for the lanes that start from a file.
    #:
    #: Exposed so a creator can start a new job from a video they have already uploaded rather
    #: than sending the same bytes again. The same file is often wanted twice — subtitle it,
    #: then cut it — and the upload is the slowest step in the product.
    source_asset_id: uuid.UUID | None = None
    #: How long that footage runs, so the picker can say so without fetching each asset.
    source_duration_ms: int | None = None
    #: The shapes with a finished file — "9:16", "16:9" — empty until one is. What puts a
    #: video under "Exported" rather than "In progress" on Your videos.
    exported: list[str] = Field(default_factory=list)
    #: When the newest of those finished, which is what orders the exported ones.
    exported_at: datetime | None = None
    #: When it was last worked on — its own settings, its plan, any of its lines, or an
    #: export — which is what Home's "pick up where you left off" means. Not `updated_at`:
    #: most editing changes the plan and its scenes, and leaves the project row untouched.
    edited_at: datetime | None = None
    #: Which voice this dub is spoken in, so reopening the project shows the choice that was
    #: made rather than an unanswered picker.
    voice_id: str | None = None
    #: Where the picture sits in each export shape, keyed by aspect. A shape that is missing
    #: is a centred fill.
    framing: dict[str, FramingIn] = Field(default_factory=dict)
    #: Text layers, shared by every shape.
    texts: TextsIn = Field(default_factory=TextsIn)
    #: Regions of the footage to blur.
    blurs: BlursIn = Field(default_factory=BlursIn)
    #: The phases run as chains of jobs — `prepare` (transcribing, planning, translating),
    #: `voice` (a voice asked for), `join` (another upload added) — each as far as it has got.
    #: A phase that is missing has nothing to wait for: every project made before preparing
    #: ran in the background has none.
    phases: dict[str, PhaseOut] = Field(default_factory=dict)

    @field_validator("phases", mode="before")
    @classmethod
    def _shown(cls, value: Any) -> Any:
        """The stored records (`execution.pipeline`) as the Studio reads them."""
        from lumina.execution import pipeline

        if not isinstance(value, dict):
            return {}
        return {k: pipeline.progress(v) for k, v in value.items() if isinstance(v, dict)}


class PhaseStepOut(BaseModel):
    stage: str
    #: `done`, the one running `now`, still `todo`, or the one that `failed`.
    state: Literal["done", "now", "todo", "failed"]
    #: The job running it, for "Try again" (`POST /jobs/{id}/retry`) when it failed.
    job_id: uuid.UUID | None = None
    error: str | None = None


class PhaseOut(BaseModel):
    status: Literal["running", "ready", "failed"]
    #: The sentence to show when it failed.
    error: str | None = None
    steps: list[PhaseStepOut]


class VoiceOut(BaseModel):
    """A voice a dub can be spoken in.

    `character` rather than a name or a gender because that is the only part a creator can
    act on — they are choosing how the video sounds, and "Sulafat" describes nothing. The
    sample endpoint is what actually answers the question; this is the label on the button.
    """

    id: str
    character: str
    #: Female or male, so a dub can be matched to who is on screen. Null for the creator's own.
    gender: Literal["female", "male"] | None = None
    #: True for the creator's own recorded voice rather than an engine voice.
    mine: bool = False
    #: Why this option cannot be used, if it cannot. None means it can.
    unavailable: str | None = None
    #: The voice's own name where it has one ("Moe Moe"); empty for Gemini's and OpenAI's.
    name: str = ""
    #: Basic, Standard or Premium — which decides the engine and the price (`domain.voice`).
    quality: Literal["basic", "standard", "premium"] = "basic"
    #: What it costs, in credits per minute of speech.
    per_minute: int = 0


class LanguageOut(BaseModel):
    """A language Lumina can actually render.

    Served rather than hardcoded in the client: a pack is what makes a language renderable —
    its font, its reading speed, its unit segmentation — so the list of packs *is* the list of
    languages, and adding one must not need a frontend release.
    """

    code: str
    #: What it calls itself, in its own script. A Burmese creator is looking for "မြန်မာ".
    name: str
    #: English name, for the creator who is picking a language they do not read.
    english: str
    #: Whether speech can be read *from* this language on this server. False when no engine is
    #: configured, which is when the creator needs to be told to attach a subtitle file.
    can_listen: bool
    #: Whether captions can be drawn in it — the face is present.
    can_render: bool
    #: Line spacing this script needs. Sent because the caption preview has to match the
    #: rasterizer: Burmese stacks marks above and below and needs 1.75 where English needs
    #: 1.4, and a preview using its own number shows a wrap the export does not produce.
    line_height: float = 1.4
    #: Characters per second a reader of this language sustains. Sent so the editor can tell,
    #: without a round trip, which cues are too fast to read — it varies by about 3x across
    #: languages, so a number baked into the client would be right for English and wrong for
    #: every script that is not English.
    cps: float = 17.0
    #: How far (em) the words move down so their ink sits in the middle of a plate, per face —
    #: `Typography.ink_shift`. Sent so a text layer previews centred in its plate, as it renders.
    ink_shift: float = 0.0
    serif_ink_shift: float = 0.0
    #: A language creators commonly shoot in, and one they commonly subtitle into. Ordering
    #: hints for the two pickers, not restrictions: every language is offered on both sides.
    #: They overlap on purpose — Japanese is filmed in and subtitled into.
    common_source: bool = False
    common_target: bool = False
    #: Whether a dub can be *spoken* in this language here. A third, separate answer from
    #: `can_listen` and `can_render`: a server can read Burmese captions onto a video and
    #: still have no engine able to say them out loud.
    can_speak: bool = False


class NewProject(BaseModel):
    brief: str = Field(min_length=1, max_length=20_000)
    recipe: str = "explainer"
    #: What comes out: the caption language, the narration language, the pack that renders it.
    language: str = "en"
    #: What went in, when it differs. Null means "the same" — every project that is not a
    #: translation. Used to pick the speech engine's language, never the typography.
    source_language: str | None = None
    #: Which voice a dub is spoken in. Null on every other lane, and on a dub that has not
    #: been asked yet — see the column comment in the migration.
    voice_id: str | None = None
    #: The pictures a narrated video is cut from, in the order they should appear.
    #:
    #: A list because this lane is a *sequence*, not a backdrop: real faceless video changes
    #: visual every three to six seconds, so a three-minute script wants thirty to sixty of
    #: them. One asset is the degenerate case — a single clip with nothing else becomes a bed
    #: that loops, which is right for narration over gameplay and wrong for everything else.
    source_asset_ids: list[uuid.UUID] = Field(default_factory=list)
    #: What the creator called it, when they said.
    #:
    #: Separate from `brief` because the two are different things on a lane that starts from a
    #: file: the brief is the content, the title is what to call it. They used to be one field,
    #: so a typed name became the brief, became the project's title, and was then overwritten
    #: by the plan's — which on a transcribed lane is its first caption. Naming a video did
    #: nothing at all.
    title: str | None = Field(default=None, max_length=80)
    target_ms: int = Field(default=60_000, ge=5_000, le=180_000)
    #: Set for the lanes that start from a file the user already has. The brief is then a
    #: title or an instruction rather than the content, and the source is what gets worked on.
    source_asset_id: uuid.UUID | None = None
    #: Timed text the creator already has — an SRT, a WebVTT track, or the plain script. When
    #: this is set nothing is transcribed: reading it is exact, free, and needs no speech
    #: engine. Listening is the fallback, not the default.
    transcript_asset_id: uuid.UUID | None = None
    #: Recap only: who tells it — a storyteller in the third person, or the main character in
    #: the first. Ignored by every other lane.
    narrator: Literal["third", "first"] = "third"
    #: Recap only: how the video is looked at — stills from across each scene, or watched
    #: whole by a model, sound and all, which costs more. Ignored by every other lane.
    look: Literal["frames", "watch"] = "frames"


class NameSourceAsk(BaseModel):
    """A name picked in one translated line, to be traced back to the original."""

    #: The translated line as the creator sees it — sent rather than read from the row,
    #: because the editor saves a line a moment after typing stops and the name is usually
    #: picked straight after correcting it.
    line: str = Field(min_length=1, max_length=2_000)
    spelled: str = Field(min_length=1, max_length=120)


class NameSourceOut(BaseModel):
    #: The name as written in the original line, or `None` when it could not be found.
    term: str | None


class SceneEdit(BaseModel):
    """Partial edit. Every field is optional so one change never overwrites the others."""

    prompt: str | None = None
    script_line: str | None = None
    caption: str | None = None
    duration_ms: int | None = Field(default=None, gt=0, le=60_000)
    #: Corrections to this line in other languages, merged rather than replaced.
    #:
    #: A machine translation is a draft. Nobody could fix one before this existed: the map was
    #: written by the translator and by nothing else, so a Burmese line that came back wrong
    #: was wrong in the finished video. Merged so that correcting Burmese cannot wipe a
    #: Japanese track sitting beside it in the same map.
    translations: dict[str, str] | None = None
    #: Where this cue sits in the source video. Editable because a subtitle file being a
    #: second out of sync is the most ordinary thing that can be wrong with one, and a
    #: captioning tool that can fix the words but not when they appear fixes half the problem.
    source_start_ms: int | None = Field(default=None, ge=0)


class BalanceOut(BaseModel):
    available: int
    reserved: int
    committed: int


class VoicePriceOut(BaseModel):
    """What one video's voice costs at each quality, in credits."""

    basic: int
    standard: int
    premium: int


class TariffOut(BaseModel):
    """The price list, so the Studio and the pricing page show the numbers that are charged."""

    included_minutes: int
    listen_per_minute: int
    translate_per_minute: int
    #: A Basic voice, per minute of speech — the cheapest, and what a dub costs by default.
    voice_per_minute: int
    #: The Standard and Premium voices (`domain.voice`).
    voice_standard_per_minute: int
    voice_premium_per_minute: int
    export_minimum: int
    export_per_minute: int
    find_moments: int
    write_script: int
    recap_per_minute: int
    #: On top of `recap_per_minute`, when a model watches the video rather than its stills.
    recap_watch_per_minute: int
    #: Whether this server can watch a video at all: it takes a Gemini key.
    can_watch: bool
    draft: int
    scene_finish: int
    #: Five seconds at the premium finish; ten cost twice that.
    scene_finish_premium: int = 60
    #: One scene drawn again from a picture — a restyle, or a scene drawn from the library.
    restyle: int = 6


class QuoteOut(BaseModel):
    """What a plan would cost, before anything runs."""

    credits: int
    per_scene: list[int]


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    stage: str
    status: str
    attempts: int
    error: str | None


class UploadOut(BaseModel):
    """What a file turned out to be, measured rather than claimed.

    The Start screen decides which lanes to offer from these numbers: a file with no audio
    cannot be subtitled, and one under a minute is not worth clipping.
    """

    asset_id: uuid.UUID
    kind: str
    mime: str
    bytes: int
    filename: str
    duration_ms: int
    width: int
    height: int
    has_audio: bool
    aspect: str


class RecipeOut(BaseModel):
    """One lane, described for a menu the user never has to read.

    `stages` is included because the storyboard draws the pipeline from it — showing only the
    steps this recipe runs is what makes the five lanes visibly different rather than five
    labels on one progress bar.
    """

    id: str
    stages: list[str]
    needs_source: bool


class NewScene(BaseModel):
    """A scene added by hand to an existing plan.

    Appended by default; `index` inserts. Everything is optional because the storyboard adds
    an empty card first and the user fills it in — demanding a script line up front would
    make "add a scene" a form instead of a button.
    """

    index: int | None = Field(default=None, ge=0)
    prompt: str = ""
    script_line: str = ""
    caption: str | None = None
    duration_ms: int = Field(default=4_000, gt=0, le=60_000)
    #: Where in the source video this line belongs, for the lanes that keep the footage.
    #:
    #: Required in practice for a subtitle track and meaningless for a generated one. Without
    #: it an inserted cue has no moment: the caption stage falls back to the running total of
    #: the scenes before it, which on a lane that hands the video back whole is not a position
    #: in the video at all — so a line added between two others would appear at the wrong time.
    source_start_ms: int | None = Field(default=None, ge=0)
    #: Which upload `source_start_ms` is in, when the project joins several.
    source_asset_id: uuid.UUID | None = None
    #: A photo of the creator's to be the new scene's picture as it is — the editor's "+"
    #: between two scenes. Without one the scene is drawn from its line.
    picture_asset_id: uuid.UUID | None = None


class SceneMove(BaseModel):
    """Reordering. The scene goes to `index`; everything between shifts to make room."""

    index: int = Field(ge=0)


class NewRender(BaseModel):
    """Deliver. One storyboard, up to three aspects."""

    aspects: list[str] = Field(default_factory=lambda: ["9:16"], min_length=1, max_length=3)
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


class ChannelOut(BaseModel):
    """The identity kit. Inherited by every new project, which is what makes episode two
    look like episode one without the user configuring anything."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    language: str
    voice_profile_asset_id: uuid.UUID | None
    logo_asset_id: uuid.UUID | None
    identity: dict[str, object]


class ChannelEdit(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    language: str | None = Field(default=None, max_length=16)
    voice_profile_asset_id: uuid.UUID | None = None
    logo_asset_id: uuid.UUID | None = None
    #: Merged into the existing document rather than replacing it, so setting a palette does
    #: not silently drop the caption style.
    identity: dict[str, object] | None = None
    #: The video the change was made from, when it was made in its editor. The caption style
    #: is the channel's, but restyling a video's captions is working on that video, and Home
    #: orders by what was worked on last (`ProjectOut.edited_at`).
    from_project: uuid.UUID | None = None


class VoiceCloneIn(BaseModel):
    """Make the channel's voice from a recording it uploaded, with both promises ticked."""

    asset_id: uuid.UUID
    #: "This is my own voice, and I am the one recording it."
    own: bool
    #: "I won't use it to pass as someone else, or to say things I wouldn't say."
    honest: bool
    name: str | None = Field(default=None, max_length=60)


class VoiceCloneEdit(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class VoiceCloneOut(BaseModel):
    """The channel's own voice: what to choose it by, and what it costs to speak with."""

    #: Its name wherever a voice is chosen — `eleven:<id>`, a Premium voice.
    voice: str
    name: str
    created_at: str
    #: How long the recording it was made from was.
    seconds: float
    per_minute: int


class ProviderOut(BaseModel):
    """A sign-in provider, and whether this server can actually use it.

    `enabled` is false when no client id and secret are configured. The screen shows it
    anyway, greyed with a reason — a button that vanishes leaves someone wondering whether
    they misremembered which providers were on offer.
    """

    id: str
    name: str
    enabled: bool


class SignUp(BaseModel):
    """Create an account."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    display_name: str | None = Field(default=None, max_length=120)
    language: str = "en"


class SignIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class SessionOut(BaseModel):
    """Who you are, what you can spend, and the token to carry.

    Returned by sign-up and sign-in alike, so the client has one shape to handle and the two
    screens differ only in which endpoint they call.
    """

    #: Send as `Authorization: Bearer <token>`. Not the user id — that is a database key, and
    #: handing it out as the credential makes every log line a credential leak.
    token: str
    user_id: uuid.UUID
    email: str
    display_name: str | None
    channel_id: uuid.UUID
    language: str
    credits: int


class LinkedOut(BaseModel):
    """A sign-in provider joined to this account."""

    provider: str
    email: str | None


class AccountOut(BaseModel):
    """What the Account page shows about how you sign in, and what you may do."""

    email: str
    display_name: str | None
    #: False for an account made with Google or GitHub that never chose a password: it can set
    #: one without giving a current one.
    has_password: bool
    linked: list[LinkedOut]
    #: Providers this server can use that are not yet joined to the account.
    linkable: list[ProviderOut]
    is_admin: bool


class PasswordIn(BaseModel):
    #: Required when the account has a password; ignored when it has none yet.
    current: str | None = Field(default=None, max_length=200)
    new: str = Field(min_length=8, max_length=200)


class LinkOut(BaseModel):
    """Where to send the browser to join a provider to the signed-in account."""

    url: str


class DeleteAccountIn(BaseModel):
    """Typed, not clicked: the account's email, and its password when it has one."""

    email: str = Field(min_length=3, max_length=320)
    password: str | None = Field(default=None, max_length=200)


class GrantIn(BaseModel):
    """Credits given by an admin, by the account's email."""

    email: str = Field(min_length=3, max_length=320)
    amount: int = Field(gt=0, le=1_000_000)
    reason: str = Field(default="grant", min_length=1, max_length=80)


class GrantOut(BaseModel):
    email: str
    balance: int


class LedgerEntryOut(BaseModel):
    """One credit movement.

    The balance is folded from these and never stored, so this listing is not a report *about*
    the balance — it is the thing the balance is computed from. That is why a refund appears
    as its own row rather than as an adjustment to the reserve it discharges.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    amount: int
    reason: str | None
    created_at: datetime


class PostCopy(BaseModel):
    """The caption and tags for one platform.

    Per platform, not one blob reused three times: the length that works on TikTok reads as
    truncated on YouTube, and hashtag conventions differ enough to matter.
    """

    platform: str
    text: str
    hashtags: list[str]
    limit: int = Field(description="The platform's caption limit, so the UI can count down")


#: The camera moves Photo to video offers, by the name the Studio sends.
CameraMove = Literal["push_in", "pull_back", "pan", "orbit", "rise", "handheld"]


class PhotoVideoIn(BaseModel):
    """Photo to video: one photo, one camera move, a few seconds of motion."""

    photo_asset_id: uuid.UUID
    move: CameraMove = "push_in"
    #: Anything else that should move — "balloons drift slowly". Optional.
    prompt: str = Field(default="", max_length=400)
    #: Standard is the Studio's usual finish; premium is steadier with people and can run ten
    #: seconds. Ten seconds is premium only: the standard model holds at five.
    quality: Literal["standard", "premium"] = "standard"
    seconds: Literal[5, 10] = 5
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"


class ScriptVideoIn(BaseModel):
    """Video from a script: the creator's words, read as written, with a picture under each."""

    script: str = Field(min_length=1, max_length=8_000)
    look: Literal[
        "cinematic",
        "anime",
        "documentary",
        "old_film",
        "dark",
        "watercolour",
        "manga",
        "bright",
        "news",
    ] = "cinematic"
    #: A voice from `/projects/voices`; none means the language's default.
    voice_id: str | None = None
    aspect: Literal["9:16", "16:9"] = "9:16"


class ShopAdIn(BaseModel):
    """Shop ad: the product's photos, what it is, the offer — Lumina writes the words."""

    photo_asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=4)
    product: str = Field(min_length=1, max_length=120)
    offer: str = Field(default="", max_length=120)
    style: Literal["studio", "in_hand", "cinematic", "food"] = "studio"
    voice_id: str | None = None
    seconds: Literal[15, 30] = 15


class TalkingQuoteIn(BaseModel):
    words: str = Field(min_length=1, max_length=600)
    voice_id: str | None = None


class TalkingIn(BaseModel):
    """Talking avatar: a portrait reads the creator's words, lips in sync."""

    portrait_asset_id: uuid.UUID
    words: str = Field(min_length=1, max_length=600)
    voice_id: str
    aspect: Literal["9:16", "16:9"] = "9:16"
    #: That the face is the creator's own, or that they have its owner's permission. A face is
    #: not a stock picture: making someone say words they never said needs their say-so.
    consent: bool = False


class AskIn(BaseModel):
    text: str = Field(min_length=1, max_length=2_000)


class ImageIn(BaseModel):
    """AI image: a description, a style, a shape, and how many to choose from."""

    prompt: str = Field(min_length=1, max_length=600)
    style: Literal["photo", "anime", "watercolour", "old_film"] = "photo"
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"
    count: Literal[1, 2, 4] = 2


class ComicVideoIn(BaseModel):
    """Comic to video: pages in reading order, each becoming a narrated scene."""

    page_asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)
    #: `keep` moves the pages as drawn; the others redraw each page's main moment first.
    style: Literal["keep", "anime", "ghibli", "watercolour"] = "keep"
    voice_id: str | None = None
    aspect: Literal["9:16", "16:9"] = "9:16"


class LibraryIn(BaseModel):
    """A character or a place for the library — from words, or from the creator's photo."""

    kind: Literal["person", "place"]
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=600)
    look: Literal["photo", "anime", "manga", "watercolour"] = "photo"
    #: Their own photo: it is the face (or the place) as it is, and the other views are drawn
    #: from it. Without one, everything is drawn from `description`.
    photo_asset_id: uuid.UUID | None = None


class LibraryEdit(BaseModel):
    """Draw it again, from new words or a new photo, or only rename it."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=600)
    look: Literal["photo", "anime", "manga", "watercolour"] | None = None
    photo_asset_id: uuid.UUID | None = None
    redraw: bool = False


class LibraryItemOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    description: str
    look: str
    #: The pictures, in order — a person's face, side and full body; a place's one view —
    #: each null until drawn.
    views: list[uuid.UUID | None]
    #: `drawing` while any picture is being made, `failed` if one did not finish, else `ready`.
    state: str
    #: How many videos it is in.
    uses: int = 0


class LibraryPriceOut(BaseModel):
    price: int


class PagesOut(BaseModel):
    """A PDF or a comic archive, as one picture per page, in reading order."""

    page_asset_ids: list[uuid.UUID]
    #: Pages in the file beyond the ones kept — a long book is cut at `PAGES_MAX`.
    left_out: int = 0


class AdPriceOut(BaseModel):
    """What an ad of this length holds when its storyboard is drafted."""

    shots: int
    price: int


class EffectIn(BaseModel):
    """A trend tool. Which inputs it takes depends on the effect:

    - figure, anime, product_photo: `picture_asset_id`, redrawn.
    - face_swap: `picture_asset_id` (the scene) and `face_asset_id` (whose face goes in it).
    - dance: `picture_asset_id` (who dances) and `video_asset_id` (the moves to copy).
    - lipsync: `video_asset_id` and the `words` it will say, in `voice_id`.
    - glam, earth_zoom, old_photo, heart: `picture_asset_id`, made into five seconds of video.
    """

    effect: Literal[
        "figure",
        "anime",
        "product_photo",
        "face_swap",
        "dance",
        "lipsync",
        "glam",
        "earth_zoom",
        "old_photo",
        "heart",
    ]
    picture_asset_id: uuid.UUID | None = None
    face_asset_id: uuid.UUID | None = None
    video_asset_id: uuid.UUID | None = None
    words: str = Field(default="", max_length=600)
    voice_id: str | None = None
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"
    #: That the faces in it are the creator's own, or that they have permission to use them.
    consent: bool = False
    #: For a trend's five seconds of video.
    quality: VideoQuality = "standard"


class MagicIn(BaseModel):
    """A change to one scene in the editor. Which inputs it takes depends on the change:

    - restyle: `look`, the style the scene's picture is redrawn in.
    - face_swap: `face_asset_id`, whose face goes into the picture.
    - talk: nothing more — the scene says its own line, lips in sync.
    - dance: `video_asset_id`, the moves the picture copies.
    """

    effect: Literal["restyle", "face_swap", "talk", "dance"]
    look: Literal["anime", "manga", "old_film", "watercolour", "figure"] | None = None
    face_asset_id: uuid.UUID | None = None
    video_asset_id: uuid.UUID | None = None
    #: That the faces in it are the creator's own, or that they have permission to use them.
    consent: bool = False


class IdeaOut(BaseModel):
    """One suggestion for this video: a change to one scene, ready to be made."""

    scene_id: uuid.UUID
    effect: Literal["restyle", "talk", "move"]
    look: str | None = None
    title: str
    price: int


class ExplainerIn(BaseModel):
    """An explainer: a topic, researched and written into 3 or 4 lines over real footage."""

    topic: str = Field(min_length=2, max_length=300)
    #: The kind of explainer, which sets what the writer looks for and the music under it.
    pack: Literal["space", "how_made", "chemistry", "history", "generals", "dark_facts"] = "space"
    language: Literal["my", "en", "th", "ja", "ko", "zh"] | None = None
    voice_id: str | None = None
    aspect: Literal["9:16", "1:1", "16:9"] = "9:16"


class ExplainerPackOut(BaseModel):
    id: str
    name: str
    ideas: list[str]


class StoryIn(BaseModel):
    """A video of a kind — a horror story, the news, a recipe — written from the creator's idea,
    or made from words they already have (`script`, used as written)."""

    kind: Literal[
        "horror",
        "folk",
        "true",
        "motivation",
        "kids",
        "dhamma",
        "news",
        "explainer",
        "top5",
        "tutorial",
        "tips",
        "recipe",
        "promo",
    ]
    idea: str = Field(default="", max_length=600)
    script: str = Field(default="", max_length=8_000)
    look: Literal[
        "cinematic",
        "anime",
        "documentary",
        "old_film",
        "dark",
        "watercolour",
        "manga",
        "bright",
        "news",
    ] = "cinematic"
    #: The language Lumina writes it in, whatever language the idea was typed in. Unset: the
    #: idea's own. Words the creator wrote stay in theirs.
    language: Literal["my", "en", "th", "ja", "ko", "zh"] | None = None
    #: Characters and places from the library to draw the scenes they are in from.
    cast: list[uuid.UUID] = Field(default_factory=list, max_length=6)
    voice_id: str | None = None
    aspect: Literal["9:16", "16:9"] = "9:16"
    #: How long Lumina writes for, when it writes. Your own words run as long as they run.
    seconds: Literal[30, 60, 180] = 60


class ScriptQuoteIn(BaseModel):
    script: str = Field(min_length=1, max_length=8_000)
    #: The voice priced: narration is charged at its quality's rate.
    voice_id: str | None = None


class ScriptQuoteOut(BaseModel):
    """What a script becomes before it is made: its scenes, its running time, its price."""

    lines: int
    seconds: int
    #: Credits the storyboard draft will hold: the storyboard and its narration.
    price: int


class CreationOut(BaseModel):
    """A Generate tool's answer: what was started, where to watch it, and what it holds.

    `scene_id` is set when the tool makes one clip the Studio can show as soon as it lands;
    the storyboard tools leave it unset and the creator continues on the project instead.
    """

    project_id: uuid.UUID
    scene_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    #: Credits held for this, in credits (1 credit = 1 US cent).
    price: int
