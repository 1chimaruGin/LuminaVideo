"""Projects: making one, what it is and where its phases are, and what can be chosen for it —
recipes, voices, languages."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from lumina.api.schemas.editing import BlursIn, FramingIn, StickersIn, TextsIn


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
    #: What was spoken, when it differs from `language`; null when it is the same, or found
    #: by listening. On the project rather than only the plan: while a video is being listened
    #: to there is no plan yet, and the page said "English" for a Chinese video into Burmese.
    source_language: str | None = None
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
    #: What made it, for a project Generate or Create started ("explainer", "talking_avatar");
    #: none for a lane's own projects.
    tool: str | None = None
    #: A one-clip video's finished clip — a talking avatar — which is the whole of it:
    #: there is nothing to edit and no export to wait for.
    clip_asset_id: uuid.UUID | None = None
    #: Which kind of one-clip video it is — "avatar" — so a list can name it and open
    #: it where it is watched; none for every other project.
    clip: Literal["avatar"] | None = None
    #: Which voice this dub is spoken in, so reopening the project shows the choice that was
    #: made rather than an unanswered picker.
    voice_id: str | None = None
    #: Who says "I" in a first-person recap, so the picker can say when a voice does not
    #: match. Null for every other narration, and when the story did not show it.
    narrator_gender: Literal["female", "male"] | None = None
    #: Where the picture sits in each export shape, keyed by aspect. A shape that is missing
    #: is a centred fill.
    framing: dict[str, FramingIn] = Field(default_factory=dict)
    #: Text layers, shared by every shape.
    texts: TextsIn = Field(default_factory=TextsIn)
    #: Stickers over the video, shared by every shape like the text layers.
    stickers: StickersIn = Field(default_factory=StickersIn)
    #: Regions of the footage to blur.
    blurs: BlursIn = Field(default_factory=BlursIn)
    #: The phases run as chains of jobs — `prepare` (transcribing, planning, translating),
    #: `voice` (a voice asked for), `join` (another upload added), `tracks` (caption languages
    #: added) — each as far as it has got.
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
    #: While it runs, how far its step is through the work it counts — lines spoken, of how
    #: many to speak — where the step counts at all.
    done: int | None = None
    of: int | None = None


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
    #: Free, Basic, Standard or Premium — which decides the engine and the price
    #: (`domain.voice`).
    quality: Literal["free", "basic", "standard", "premium"] = "basic"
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
    #: The video's sound, taken out in the browser as 16 kHz mono WAV and uploaded first.
    #: Heard instead of decoding the video on the server; and, on a task that only needs the
    #: sound (`RecipeSpec.hears_ahead`), enough to start with no `source_asset_id` at all —
    #: the video follows when its upload finishes (`PUT /projects/{id}/source`).
    listen_asset_id: uuid.UUID | None = None
    #: Recap only: who tells it — a storyteller in the third person, the main character in the
    #: first, a storyteller acting the scenes out, fast ("retell"), or one narrator voicing
    #: every character's own lines ("voiced"). Ignored by every other lane.
    narrator: Literal["third", "first", "retell", "voiced"] = "third"
    #: Recap only: how the video is looked at — stills from across each scene, or watched
    #: whole by a model, sound and all, which costs more. Ignored by every other lane.
    look: Literal["frames", "watch"] = "frames"


class VoicePriceOut(BaseModel):
    """What one video's voice costs at each quality, in credits."""

    #: Always nothing — said so the picker's Free card reads like the others.
    free: int = 0
    basic: int
    standard: int
    premium: int


class RecipeOut(BaseModel):
    """One lane, described for a menu the user never has to read.

    `stages` is included because the storyboard draws the pipeline from it — showing only the
    steps this recipe runs is what makes the five lanes visibly different rather than five
    labels on one progress bar.
    """

    id: str
    stages: list[str]
    needs_source: bool
    #: It can start from the video's sound while the video is still uploading
    #: (`RecipeSpec.hears_ahead`).
    hears_ahead: bool = False


class SourceIn(BaseModel):
    """The video a project started from its sound alone, now that its upload has finished."""

    asset_id: uuid.UUID
