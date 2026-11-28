"""SQLAlchemy models.

One deliberate split to note: a Plan's *authored* content lives in `plans.content` as JSONB,
but each scene's *mutable* state lives in its own row in `scenes`. Keeping scenes inside the
plan JSONB would make every per-scene update a read-modify-write of the whole document, and
two scenes finishing at the same moment would lose one of the two writes. Since the entire
product promise is "regenerating one card does not disturb the others" (invariant 5), scenes
get their own rows and their own row locks.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lumina.db.base import Base


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _pk()
    #: None for an account made with Telegram, which shares no address; joining Google or
    #: GitHub later fills it in with their verified one.
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)  # null for OAuth-only accounts
    display_name: Mapped[str | None] = mapped_column(String(120))
    #: The round picture on the Profile page and in the top bar; initials when there is none.
    avatar_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    locale: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    channels: Mapped[list[Channel]] = relationship(back_populates="user")


class Channel(Base, TimestampMixin):
    """The identity kit. Inherited by every new project — this is what makes episode 2 look
    like episode 1 without the user configuring anything."""

    __tablename__ = "channels"

    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)

    voice_profile_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    logo_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: palette, fonts, caption_style, intro/outro — one document, versioned with the channel.
    identity: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)

    user: Mapped[User] = relationship(back_populates="channels")


class OAuthIdentity(Base, TimestampMixin):
    """A provider account linked to a Lumina user.

    Keyed on (provider, subject) rather than on email, because the subject is the only thing a
    provider promises is stable. Someone who changes their Google address would otherwise come
    back as a stranger and get a second account — with a second welcome grant and none of
    their projects.
    """

    __tablename__ = "oauth_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_oauth_provider_subject"),)

    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    #: The provider's own id for this person. Opaque, and never an email.
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    #: What the address was when it was linked. Kept for support, never for matching.
    email: Mapped[str | None] = mapped_column(String(320))


class Asset(Base, TimestampMixin):
    """Content-addressed and immutable (invariant 3). `sha256` is the dedup key: the same
    prompt with the same refs and seed produces the same bytes and reuses this row instead
    of paying a provider again."""

    __tablename__ = "assets"
    __table_args__ = (UniqueConstraint("sha256", "kind", name="uq_assets_sha256_kind"),)

    id: Mapped[uuid.UUID] = _pk()
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime: Mapped[str] = mapped_column(String(120), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    #: Provenance: which provider made it, and any watermark that must survive composition.
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)


class AssetOwner(Base):
    """Which users may use a file (issue #27): written on upload, and filled in for files their
    projects, channel and series point at the first time they are asked about (`state.owners`).
    Its own table because one file row can be several people's (the sha256 dedupe)."""

    __tablename__ = "asset_owners"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Project(Base, TimestampMixin):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = _pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    recipe: Mapped[str] = mapped_column(String(32), nullable=False)
    #: The language of what comes *out* — captions, narration, the pack that renders them.
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    #: The language of what went *in*, where that differs. Null means "the same as `language`",
    #: which is every project that is not a translation. Kept apart from `language` because
    #: they drive different halves of the pipeline: the source picks the speech engine, the
    #: target picks the typography, the reading speed and the font.
    source_language: Mapped[str | None] = mapped_column(String(16))
    #: What the first upload was listened to as — "auto" or a language code — kept because
    #: `source_language` is overwritten with what "auto" detected. A joined video is listened to
    #: the same way, so it gets the same engine: given the detected Chinese, the pack picked
    #: Whisper for it, where the first video had been heard by Gemini, word-timed.
    heard_in: Mapped[str | None] = mapped_column(String(16))
    #: Which voice a dub is spoken in. None until the creator picks one — see the migration.
    voice_id: Mapped[str | None] = mapped_column(String(64))
    #: The file this project was made from, for the lanes that start from one. Null for the
    #: lanes that start from an idea — those have no footage, they generate every frame.
    source_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: Timed text the creator supplied — an SRT, a WebVTT track, or a plain script. When this
    #: is set nothing is transcribed: reading it is exact, free, and works with no speech
    #: engine installed. See `execution.subtitles`.
    transcript_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: Which caption tracks are burnt in, in the order they are stacked — primary first.
    #:
    #: Empty means "just `language`", which is every ordinary project. More than one is a
    #: bilingual subtitle: the same cue, at the same moment, in two or three languages at
    #: once. That is the normal way anime, lectures and language-learning clips are captioned,
    #: and it is one video rather than three because the timings are shared — which is the
    #: whole reason the translations live on the scene rather than in a plan of their own.
    caption_languages: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    #: The export shape the editor is on — the last one the creator picked. Null until they
    #: pick one, which the editor reads as "original": the upload as it was filmed.
    edit_shape: Mapped[str | None] = mapped_column(String(16))
    #: How a dub sits over the creator's own sound, `{original, fade}` — see
    #: `api.schemas.DubAudio`. Empty means the defaults: the original heard between lines,
    #: faded around each one.
    dub_audio: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    #: Who says "I" in a recap told in the first person — "female" or "male", as the writer
    #: read the lead — so the voice picker can say when a voice does not match. Null for any
    #: other narration, and when the story did not show it.
    narrator_gender: Mapped[str | None] = mapped_column(String(8))
    #: Where the picture sits inside each export shape, keyed by aspect: `{x, y, zoom}`.
    #: Missing means a centred fill, which is what every render did before this existed.
    framing: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    #: Text layers over the video, `{layers: [...]}` — as many as the creator adds, each with
    #: its own look, size, time window and a position per export shape.
    texts: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    #: Regions of the creator's footage to blur, `{regions: [...]}` — an old subtitle, a logo.
    #: On the source picture, so they cover the same thing in every export shape.
    blurs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    #: The edit, `{clips: [{id, asset_id, in_ms, out_ms}]}` — see `domain.sequence`. Empty is
    #: the whole upload, once.
    sequence: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    #: Points at the plan version the storyboard is currently showing.
    current_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("plans.id", use_alter=True, name="fk_projects_current_plan")
    )
    #: The recipe phases run as chains of jobs, step by step, keyed by phase — `prepare`,
    #: `voice`, `join` — see `execution.pipeline`. A phase with no record has nothing to wait
    #: for: every project made before the pipeline existed was prepared inside its request.
    phases: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class Plan(Base, TimestampMixin):
    """Versioned and user-editable, never hidden reasoning (invariant 5). Editing a plan
    creates a new version; old versions stay readable so a user can revert."""

    __tablename__ = "plans"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_plans_project_version"),)

    id: Mapped[uuid.UUID] = _pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The authored plan: title, summary, aspects. Validated by domain.plan.Plan on read.
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    #: Ordered so the API never has to sort, and never returns scenes in storage order.
    scenes: Mapped[list[Scene]] = relationship(
        back_populates="plan", order_by="Scene.index", cascade="all, delete-orphan"
    )


class Scene(Base, TimestampMixin):
    """Own row, own lock. See the module docstring."""

    __tablename__ = "scenes"
    __table_args__ = (
        UniqueConstraint("plan_id", "index", name="uq_scenes_plan_index"),
        CheckConstraint("duration_ms > 0", name="ck_scenes_duration_positive"),
    )

    id: Mapped[uuid.UUID] = _pk()
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    index: Mapped[int] = mapped_column(Integer, nullable=False)

    plan: Mapped[Plan] = relationship(back_populates="scenes")

    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    script_line: Mapped[str] = mapped_column(Text, nullable=False)
    caption: Mapped[str | None] = mapped_column(Text)
    #: The same line in other languages, keyed by BCP-47 tag: `{"my": "...", "ja": "..."}`.
    #:
    #: On the scene rather than in a parallel plan because a translation is the same cue said
    #: differently — it appears at the same moment, for the same length, and re-timing it
    #: would put it out of sync with the speech it translates. One row, one moment, N texts.
    translations: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)

    #: Where in the project's source video this scene is, for the lanes that keep footage.
    #: Null means "there is no source" — the scene's picture is generated instead. Kept per
    #: scene rather than derived from the running duration because a clip's moments are not
    #: contiguous: two moments forty minutes apart are scenes one and two.
    source_start_ms: Mapped[int | None] = mapped_column(Integer)
    #: Which upload `source_start_ms` is in, now that a project can join several. Null is the
    #: project's own `source_asset_id` — every scene made before joining existed.
    source_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: The words as they were said, each `[text, start_ms, end_ms]` on the source's clock —
    #: what the editor cuts by when a creator deletes words from the transcript. Only for a
    #: line that was heard by an engine that times words; empty for one that was read from a
    #: file, written, or typed. Never rewritten when the line's text is edited: they are what
    #: was said, and the line is what is shown.
    words: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )

    tier: Mapped[str] = mapped_column(String(24), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text)

    # Separate columns on purpose: a final NEVER overwrites a preview, so the user can revert.
    preview_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    final_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    vo_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    ref_asset_ids: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    #: The picture as it was before the last change made in the editor — a restyle, a face swap,
    #: a lip sync — kept until the creator keeps the change or puts this back. `magic` names
    #: the change, for the comparison's label. Both null when nothing is waiting on a decision.
    before_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    magic: Mapped[str | None] = mapped_column(String(40))


class LibraryItem(Base, TimestampMixin):
    """A character or a place of the creator's, kept to be drawn the same in every video.

    Its pictures — a person's face, side and full body; a place's one view — are drawn as the
    scenes of a project of its own (`project_id`), through the same queue, holds and providers
    as everything else. That project is the item's workshop, never listed among the videos.
    """

    __tablename__ = "library_items"

    id: Mapped[uuid.UUID] = _pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: `person` or `place`.
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    #: Who or what it is, in the creator's words — what the pictures were drawn from.
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: How it is drawn: one of the looks (`photo`, `anime`, `manga`, `watercolour`).
    look: Mapped[str] = mapped_column(String(24), nullable=False, default="photo")
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    #: A person's @name (`domain.handles`): typed in a story, it puts them in. One per channel,
    #: without case. Null for a place.
    handle: Mapped[str | None] = mapped_column(String(40))
    #: The voice a person speaks in when a video gives each character their own; null until
    #: the creator picks one. Checked against the video's language when it is used.
    voice: Mapped[str | None] = mapped_column(String(120))


class Sample(Base, TimestampMixin):
    """A video a creator loves, read as a recipe (`intelligence.recipe`): what kind of story it
    tells, its beats, pace, look, roles and narration — never its content. A show made from it
    copies the recipe, so the sample can go and the show keeps working."""

    __tablename__ = "samples"

    id: Mapped[uuid.UUID] = _pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    video_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: The file's name as it was uploaded, to show the creator which one it was.
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    #: studying, ready, failed.
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="studying")
    recipe: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    #: A dozen of its shots, as `[{"asset_id": ..., "at": seconds}]`, to show beside the recipe.
    strip: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    problem: Mapped[str | None] = mapped_column(Text)


class Show(Base, TimestampMixin):
    """A Series show: named once, with its format, who "you" is, its look, its voice and its
    languages. Every episode made in it starts from these; the creator brings only the topic."""

    __tablename__ = "shows"

    id: Mapped[uuid.UUID] = _pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    #: Which format: `survive`, `story` (built in) or `recipe` (made like a sample).
    format: Mapped[str] = mapped_column(String(24), nullable=False)
    #: Who "you" is (`intelligence.survive.Character`), and the look it gives the pictures.
    character: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    look: Mapped[str] = mapped_column(String(16), nullable=False, default="sketch")
    #: How its episodes are told: the language, the line under it, the voice.
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    subtitles: Mapped[str | None] = mapped_column(String(16))
    voice: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: Made like a sample (format `recipe`): the sample it came from, the recipe as the creator
    #: left it, its roles (`[{"id", "title", "line", "when": "every"|"topic", "description",
    #: "sheet": asset id, "ref": asset id}]`), the other languages every episode is also made
    #: in, how much of it moves (`all`, `key`, `stills`) and how long an episode runs.
    sample_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("samples.id", ondelete="SET NULL")
    )
    recipe: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    roles: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    also: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    motion: Mapped[str] = mapped_column(String(8), nullable=False, default="all")
    seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60)


class Episode(Base, TimestampMixin):
    """One episode of a Series format, made in checked steps (`lumina.series`).

    Topic, then a fact sheet the creator checks, then a script they check, then its pictures,
    voice and music, then the video. Each step is a job; what it made is kept here — the facts
    as text the creator may edit, the script (`film`) as the shots the composition draws, the
    files by name — so a step can be run again without the ones before it.
    """

    __tablename__ = "episodes"

    id: Mapped[uuid.UUID] = _pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: The show it is an episode of; none for one made on its own.
    show_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("shows.id", ondelete="SET NULL"), index=True
    )
    #: Which format: `survive`, `story` (built in) or `recipe` (made like a sample).
    format: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    #: The language it is narrated in, and the one under it (none: no subtitles).
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    subtitles: Mapped[str | None] = mapped_column(String(16))
    voice: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: Who "you" is (`intelligence.survive.Character`), and the look every picture is drawn in.
    character: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    look: Mapped[str] = mapped_column(String(16), nullable=False, default="sketch")
    #: Where it is: researching, facts, writing, script, making, rendering, ready, failed.
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="researching")
    facts: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sources: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    film: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    #: What was made for it, by name: `{"plateau": "<asset id>", "voice": ..., "music": ...}`.
    files: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    #: The timed beats and everything else the composition is given (`motion/src/Survive.tsx`).
    timing: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    video_asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: Why the last step did not finish, in words for the creator.
    problem: Mapped[str | None] = mapped_column(Text)
    #: The same episode in its show's other languages: `{"en": "<video asset id>", ...}`.
    versions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)


class Split(Base, TimestampMixin):
    """A long upload cut into episodes, each its own video to download or start a project from.

    A row of its own rather than a project: nothing is heard, written or voiced — the upload is
    only measured (`pauses`, `keyframes`) and cut — and an upload has no owner of its own, so
    this row is what says whose the episodes are. See `domain.split` and `stages.split`.
    """

    __tablename__ = "splits"

    id: Mapped[uuid.UUID] = _pk()
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assets.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    #: `scanning`, `ready`, `cutting`, `done` or `failed` — see `domain.split.SplitState`.
    state: Mapped[str] = mapped_column(
        String(12), nullable=False, default="scanning", server_default="scanning"
    )
    #: Quiet stretches between speech, `[start_ms, end_ms]`: where a cut lands well.
    pauses: Mapped[list[list[int]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    #: The video's keyframes in ms: the only places a cut can fall without re-encoding.
    keyframes: Mapped[list[int]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    #: `{name, start_ms, end_ms, asset_id}` in order; `asset_id` null until that one is cut.
    episodes: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    #: The sound's loudness along the video, 0 to 100, for drawing it under the cuts
    #: (`stages.split.loudness`). Empty for a video with no sound, and for older splits.
    loudness: Mapped[list[int]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    #: What went wrong, in words for the creator, when `state` is `failed`.
    error: Mapped[str | None] = mapped_column(Text)


class Job(Base, TimestampMixin):
    """One execution of one stage. Also the queue table — see lumina.queue."""

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_claimable", "pool", "status", "run_after"),
        Index("ix_jobs_lease", "status", "claimed_until"),
    )

    id: Mapped[uuid.UUID] = _pk()
    stage: Mapped[str] = mapped_column(String(24), nullable=False)
    pool: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")

    #: Enqueuing identical work twice is a no-op. This constraint is invariant 3.
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False, unique=True)

    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    scene_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scenes.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )

    # COGS telemetry. The monthly reconciliation against provider invoices is a query on
    # these three columns; estimator drift is a chart, not a guess.
    provider: Mapped[str | None] = mapped_column(String(48))
    provider_ref: Mapped[str | None] = mapped_column(String(200))
    estimated_cents: Mapped[int | None] = mapped_column(Integer)
    actual_cents: Mapped[int | None] = mapped_column(Integer)


class LedgerEntry(Base):
    """Double-entry. The balance is derived by folding these, never stored as a column."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_ledger_amount_non_negative"),
        CheckConstraint(
            "(kind = 'grant') OR (reserve_entry_id IS NOT NULL) OR (kind = 'reserve')",
            name="ck_ledger_discharge_references_reserve",
        ),
        # A reserve is discharged exactly once: one COMMIT or one REFUND, never both.
        Index(
            "uq_ledger_single_discharge",
            "reserve_entry_id",
            unique=True,
            postgresql_where=text("kind IN ('commit', 'refund')"),
        ),
        Index("ix_ledger_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    reserve_entry_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger_entries.id"))
    reason: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Render(Base, TimestampMixin):
    """One delivered file. A single storyboard produces 9:16, 1:1 and 16:9 — three rows."""

    __tablename__ = "renders"

    id: Mapped[uuid.UUID] = _pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id"), nullable=False)
    aspect: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("assets.id"))
    #: What this render was made from — framing, text, blurs, the edit, every line, the
    #: caption look, the mark — hashed. Compared with the project as it is now, so a file made
    #: before the latest edits is shown as out of date rather than as the video.
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    #: How far along it is, 0 to 100, written by the workers as they go; None until one starts.
    progress: Mapped[int | None] = mapped_column(Integer)
    #: Why it failed, in a sentence for the creator; None unless it did.
    error: Mapped[str | None] = mapped_column(String(500))


class Payment(Base, TimestampMixin):
    """A credit pack paid for by hand: by KBZPay (#35) in kyat, or by USDT or USDC from outside
    Myanmar. The creator pays our account, sends the receipt (and, for crypto, the transaction's
    id), and the team confirms or rejects it in Telegram. Confirmed, its credits are one
    ordinary grant in the ledger."""

    __tablename__ = "payments"
    __table_args__ = (
        # One receipt pays once: the same picture sent again is refused unless it was rejected
        # (pictures are stored by their content, so the same file is the same asset).
        Index(
            "uq_payments_receipt_live",
            "receipt_asset_id",
            unique=True,
            postgresql_where=text("state <> 'rejected'"),
        ),
        # And a crypto transaction pays once, by its id.
        Index(
            "uq_payments_txid_live",
            "txid",
            unique=True,
            postgresql_where=text("state <> 'rejected' AND txid IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pack: Mapped[str] = mapped_column(String(16), nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    #: `kbzpay` or `crypto`.
    method: Mapped[str] = mapped_column(String(16), nullable=False, default="kbzpay")
    #: What was paid: kyat by KBZPay, US cents in a stablecoin.
    kyat: Mapped[int | None] = mapped_column(Integer)
    usd_cents: Mapped[int | None] = mapped_column(Integer)
    #: Crypto: which coin, on which network, and the transaction's id when the creator gave it.
    coin: Mapped[str | None] = mapped_column(String(8))
    network: Mapped[str | None] = mapped_column(String(40))
    txid: Mapped[str | None] = mapped_column(String(120))
    receipt_asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assets.id"), nullable=False)
    #: waiting, confirmed, rejected.
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="waiting")
    #: Why it was rejected: missing, amount or unclear.
    reason: Mapped[str | None] = mapped_column(String(16))
    #: Who in the team decided, by their Telegram name, and when.
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: The group message with the buttons, edited once it is decided.
    message_id: Mapped[int | None] = mapped_column(BigInteger)


class TelegramLogin(Base, TimestampMixin):
    """One "Continue with Telegram": the browser that asked, the bot's question in Telegram, and
    the answer.

    The `code` travels in the t.me link, so anyone who sees the link knows it — all it lets
    them do is have the bot ask. Only the browser that asked holds the secret behind
    `secret_hash`, and only it collects the session once the person presses Yes in Telegram.
    """

    __tablename__ = "telegram_logins"

    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The account that asked to join Telegram, from Profile; None when signing in.
    link_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    #: waiting (link made), asked (the bot asked in Telegram), approved, denied, used.
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="waiting")
    #: Who opened the link in Telegram: their id, which is also their chat with the bot.
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    telegram_name: Mapped[str | None] = mapped_column(String(160))
    #: The bot's question, edited once it is answered.
    message_id: Mapped[int | None] = mapped_column(BigInteger)
