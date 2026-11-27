"""A plan and its scenes: lines, moments, pictures, a story's cast, and their edits."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lumina.api.schemas.editing import CaptionCover, DubAudio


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
    #: Its export can be made in the creator's browser — footage only (`target: "browser"`).
    exports_in_browser: bool = False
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
    #: The scenes those lines are on, in order, so the editor can say which lines they are.
    #: A line said twice with the same words is listed twice and counted once above.
    voice_unspoken_lines: list[uuid.UUID] = Field(default_factory=list)
    #: The lines the voice made could not say to the end — ended early so the line after is not
    #: held back further (`speak.MOST_LATE_MS`), or by the end of the video — in order, so the
    #: editor can list them to shorten or retime. Empty until a voice is made.
    voice_cut_lines: list[uuid.UUID] = Field(default_factory=list)
    #: How long the voice takes to say each of those lines, in milliseconds, by scene: the
    #: time to give a line for it to be said whole.
    voice_cut_needs: dict[uuid.UUID, int] = Field(default_factory=dict)
    #: How far "Shift all" has moved the track in total, so the editor can offer to reset it.
    shifted_ms: int = 0
    #: How the dub sits over the original sound. Defaults on every lane; only a dub reads it.
    dub_audio: DubAudio = Field(default_factory=lambda: DubAudio())
    #: Each upload's sound with its voices taken out, by upload id — what the editor plays
    #: under the dub when `dub_audio.original` is "background". An upload missing here has
    #: none yet: it is made with the voice, and only where the model is set up.
    backgrounds: dict[str, uuid.UUID] = Field(default_factory=dict)
    #: Whether this dub can keep its upload's sound with the voices taken out: a lane that
    #: dubs an upload, on a server with the model set up. What offers the choice.
    separates: bool = False
    #: What the captions come out as.
    language: str = "en"
    #: What was actually spoken, when that differs. `None` means the project is not a
    #: translation — the scene's own `script_line` is already the language being written.
    #:
    #: The editor needs both to say anything useful about a line: a scene carries the source
    #: text and a map of translations, and without knowing which language the source *is*,
    #: "show me the original" has no answer.
    source_language: str | None = None


class LineEdit(BaseModel):
    """One caption's new words."""

    scene_id: uuid.UUID
    text: str = Field(max_length=2_000)


class LinesIn(BaseModel):
    """Many captions rewritten at once — a find-and-replace, or undoing one."""

    lines: list[LineEdit] = Field(min_length=1, max_length=5_000)


class LinesOut(BaseModel):
    changed: int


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
