"""The prepare phase: the steps that turn a brief or an upload into a plan with scenes.

Which steps a recipe runs, in which order, is `domain.recipes` (`Phase.PREPARE`). Each step
here takes what the steps before it found — a `Source` — and returns what it adds; each runs
as one job of a chain (`execution.pipeline`), and the last is followed by `finish`. What was
asked for and what was found travel between jobs as JSON, so each has its own round trip.

The bodies are what `POST /projects` used to do inline, moved unchanged. The engines are called
through the `stages` package, as they were, so a test that replaces `stages.transcribe`
replaces it here too. A step that cannot go on raises `StepFailedError` with the sentence the
creator reads and the status it means.
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select

from lumina.db.models import Asset, Channel, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import SceneState
from lumina.domain.recipes import spec
from lumina.execution import stages, subtitles
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import Ctx
from lumina.execution.transcribe import AUTO
from lumina.intelligence import footage, recap, translate
from lumina.intelligence.languages import detect, detect_all, get_pack, split_sentences
from lumina.intelligence.moments import said
from lumina.state import channels
from lumina.state.assets import AssetStore
from lumina.transcript.lines import Segment

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Brief:
    """What the creator asked for: everything the steps need from the request that started
    them, and nothing that only the request knows."""

    brief: str
    target_ms: int
    language: str
    #: Whether the creator asked for that length, rather than the form's default.
    target_asked: bool = False
    keep_title: bool = False
    narrator: recap.Narrator = "third"
    look: recap.Look = "frames"
    source_asset_id: uuid.UUID | None = None
    transcript_asset_id: uuid.UUID | None = None
    #: Narrate's pictures and clips, in the order they were given.
    pool: tuple[uuid.UUID, ...] = ()
    #: Explainer's one picture, shown under every scene.
    picture: uuid.UUID | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            **{k: getattr(self, k) for k in _PLAIN_BRIEF},
            "source_asset_id": _str(self.source_asset_id),
            "transcript_asset_id": _str(self.transcript_asset_id),
            "pool": [str(i) for i in self.pool],
            "picture": _str(self.picture),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Brief:
        return cls(
            **{k: data[k] for k in _PLAIN_BRIEF if k in data},
            source_asset_id=_uuid(data.get("source_asset_id")),
            transcript_asset_id=_uuid(data.get("transcript_asset_id")),
            pool=tuple(uuid.UUID(i) for i in data.get("pool") or ()),
            picture=_uuid(data.get("picture")),
        )


#: The fields of a `Brief` that JSON carries as they are.
_PLAIN_BRIEF = ("brief", "target_ms", "language", "target_asked", "keep_title", "narrator", "look")


@dataclass(frozen=True, slots=True)
class Source:
    """What the steps so far found to plan from."""

    brief: str
    target_ms: int
    #: Only the Clip lane finds these; every other recipe writes its scenes rather than
    #: ranking them, so there is nothing to carry.
    moments: list[dict[str, Any]] = field(default_factory=list)
    #: The lines exactly as they were transcribed or read, for the lanes where the line
    #: boundaries are given rather than authored. Empty when the planner is free to write.
    lines: list[str] = field(default_factory=list)
    #: Where each planned scene sits inside the source video: (start, duration), in order.
    #: Empty for the lanes that generate their frames — those have no source to point into.
    #:
    #: The duration travels with it because for a transcribed lane it is measured, not chosen.
    #: Letting the planner set it from reading speed produced a two-second subtitle track for
    #: an eight-second video: correct arithmetic, wrong question.
    windows: list[tuple[int, int]] = field(default_factory=list)
    #: Each window's words as they were heard — `[text, start_ms, end_ms]` — parallel to
    #: `windows`, or empty when the lines were not heard word by word. See `Scene.words`.
    words: list[list[list[Any]]] = field(default_factory=list)
    #: Recap: whether a model actually watched the video. Charged on this, not on the choice:
    #: a watch that failed fell back to stills, and the creator did not get what it costs.
    watched: bool = False
    #: The transcript as heard, line by line with timings and words — what the steps after
    #: transcription (moments, a recap) work from.
    heard: list[dict[str, Any]] = field(default_factory=list)
    #: Which of the lines a model wrote, so the editor can mark them.
    grown: list[int] = field(default_factory=list)
    #: The plan the plan step made.
    plan_id: uuid.UUID | None = None
    #: Milliseconds of lines translated — what translation is charged on.
    translated_ms: int = 0
    #: The same, per caption language, where several were translated at once (a joined clip).
    tracks: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            **{k: getattr(self, k) for k in _PLAIN_SOURCE},
            "windows": [list(w) for w in self.windows],
            "plan_id": _str(self.plan_id),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Source:
        return cls(
            **{k: data[k] for k in _PLAIN_SOURCE if k in data},
            windows=[(int(a), int(b)) for a, b in data.get("windows") or []],
            plan_id=_uuid(data.get("plan_id")),
        )


_PLAIN_SOURCE = (
    "brief",
    "target_ms",
    "moments",
    "lines",
    "words",
    "watched",
    "heard",
    "grown",
    "translated_ms",
    "tracks",
)


def _str(value: uuid.UUID | None) -> str | None:
    return str(value) if value is not None else None


def _uuid(value: Any) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


async def run(ctx: Ctx, stage: Stage, project: Project, ask: Brief, source: Source) -> Source:
    """One step of the prepare phase."""
    match stage:
        case Stage.TRANSCRIBE:
            return await hear(ctx, project, ask, source)
        case Stage.ANALYZE:
            return await find_moments(ctx, project, ask, source)
        case Stage.WRITE:
            if spec(project.recipe).writes_over_source:
                return await write_recap(ctx, project, ask, source)
            return await write_script(project, ask, source)
        case Stage.PLAN:
            return await plan_from(ctx, project, ask, source)
        case Stage.PICTURES:
            return await lay_pictures(ctx, project, ask, source)
        case Stage.TRANSLATE:
            return await translate_plan(ctx, project, source)
    raise ValueError(f"{stage.value} is not a prepare step")


# --------------------------------------------------------------------------------- write


async def write_script(project: Project, ask: Brief, source: Source) -> Source:
    """Narrate's brief *is* the script, so it is split here rather than written by a model.

    Deliberately not sent to the planner. Asked to break a script into beats, a model also
    improves it — reorders a clause, tightens a phrase, corrects what it takes for a mistake —
    and on this lane the words belong to the creator. Splitting is arithmetic; rewriting is a
    decision nobody asked for.
    """
    #: The language is read off the script rather than asked for. Burmese is Burmese by
    #: codepoint, and the creator answered the question by typing.
    project.language = detect(ask.brief) or project.language

    pack = get_pack(project.language)
    written = split_sentences(ask.brief, pack)
    if not written:
        raise StepFailedError("there is no script to narrate", status=400)

    #: Fill the script out if it will not reach the length that was asked for.
    #:
    #: Length targets are a real constraint — they decide whether a video is a Short or
    #: carries a mid-roll — and a script a minute short of one is a video that misses it.
    #: The model is asked for another example or the next turn in the story, never for the
    #: same thing at greater length, and it reports which lines it added so they can be
    #: cut. Below eight seconds short, leave it alone: nobody notices, and a model asked
    #: for one more sentence writes filler.
    #:
    #: Only for a length the creator asked for. The Narrate form asks for none — it says
    #: "read word for word" — and the schema's one-minute default turned a four-line
    #: script into fifteen, eleven of them written by a model.
    grown: list[int] = []
    spoken_ms = sum(pack.caption_duration_ms(line) for line in written)
    short_by = ask.target_ms - spoken_ms
    if ask.target_asked and short_by > 8_000:
        written, added = await translate.expand(
            written, language=project.language, needed_seconds=round(short_by / 1000)
        )
        grown = sorted(added)
    return replace(source, lines=written, grown=grown)


async def write_recap(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    """A recap told across the whole video, planned as a dub's lines are: one per window.

    The scenes tile the video end to end (`intelligence.recap.slots`), so the recap runs
    from its first second to its last; each sentence is a line with its own window, written in
    the project's language. The video is fetched only when a model will look at it.

    The channel's "Keep as-is" list goes in as it goes into a translation: a recap is written
    rather than translated, so without it the names saved in earlier episodes were spelled
    however the model guessed.
    """
    asset = await _source_asset(ctx, ask)
    duration = asset.duration_ms or 0
    channel = await ctx.session.get(Channel, project.channel_id)
    keep = channels.glossary_of(channel) if channel else []
    names = channels.names_of(channel, project.language) if channel else {}
    looked: list[recap.Look | None] = []
    with tempfile.TemporaryDirectory(prefix="lumina-recap-") as tmp:
        video: Path | None = None
        if recap.writes():
            video = Path(tmp) / "source"
            await ctx.assets.save_to(asset.id, video)
        written = await recap.write(
            video,
            said(source.heard),
            duration_ms=duration,
            language=project.language,
            heard=project.heard_in or project.language,
            narrator=ask.narrator,
            look=ask.look,
            keep=keep,
            names=names,
            on_look=looked.append,
        )
    if not written:
        raise StepFailedError(
            "I could not find anything to say about that video. Try one that is longer, or "
            "that has speech in it."
        )
    #: Not a translation, though the video may be in another language: the recap is *written*
    #: in the project's language, so its `script_line` is what is spoken and burnt on, and the
    #: editor edits it as it edits an untranslated dub. Left set, the lines were translated
    #: again from what they already were.
    project.source_language = None
    #: The original sound is off until the creator asks for it under the voice: a recap talks
    #: over nearly all of the video, and dialogue under commentary is two people speaking at
    #: once.
    project.dub_audio = {"original": "off"}
    return replace(
        source,
        brief=" ".join(w.text for w in written),
        target_ms=duration,
        lines=[w.text for w in written],
        windows=[(w.start_ms, w.duration_ms) for w in written],
        watched="watch" in looked,
        #: Every line is ours, and the editor marks them so.
        grown=list(range(len(written))),
    )


# -------------------------------------------------------------------------------- listen


async def hear(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    """Turn an uploaded file into the lines its recipe is planned from.

    Returns the text to plan from and the target length, which for these lanes is measured
    rather than chosen — a subtitle track is exactly as long as the video is.
    """
    asset = await _source_asset(ctx, ask)
    # Both of these lanes cut and caption *frames*, so the source has to have some.
    #
    # Checked here rather than left to fail later, because it does not fail later: cutting an
    # audio-only file succeeds and produces a 0x0 MP4 — a video with no picture, delivered to
    # someone who cannot post it. A still is refused for the same reason from the other
    # direction: nothing to transcribe, no moments to rank.
    if asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
        what = "an image" if asset.kind == AssetKind.IMAGE.value else "a sound file"
        raise StepFailedError(
            f"That is {what}. Subtitles and Clip need a video — something with a picture in it.",
            status=400,
        )

    duration = asset.duration_ms or 0
    #: What was said, in the language it was said in. Distinct from `project.language`, which
    #: is what the captions come out as — the same for most projects, different for a
    #: translation, and they drive different halves of the pipeline.
    spoken = project.source_language or project.language
    project.heard_in = spoken

    try:
        heard = await stages.transcribe(
            ctx,
            {
                "asset_id": str(asset.id),
                "duration_ms": duration,
                "language": spoken,
                "transcript_asset_id": str(ask.transcript_asset_id)
                if ask.transcript_asset_id
                else None,
            },
        )
    except subtitles.UnreadableSubtitlesError as exc:
        raise StepFailedError(str(exc)) from exc

    lines = heard["lines"]
    if spec(project.recipe).writes_over_source:
        #: Before the "no speech" refusal: a recap is about what happens, and a video with no
        #: one talking in it — a match, a nature film — still has a story to tell.
        return replace(source, heard=lines)
    if not any(str(line["text"]).strip() for line in lines):
        # Refused, not worked around. Both of these lanes are *about* what was said, so a plan
        # made without it is not a worse plan — it is a different, meaningless one. The three
        # reasons need different answers, so they get different messages.
        if ask.transcript_asset_id:
            detail = "that subtitle file has no lines in it."
        elif heard.get("engine") != "even-split":
            detail = "I could not hear any speech in that video, so there is nothing to caption."
        else:
            detail = (
                "Reading speech from a video needs a speech-to-text engine, and none is set "
                "up on this server. Attach the video's subtitle file (.srt or .vtt) or its "
                "script instead, and I will use that."
            )
        raise StepFailedError(detail)

    # Deliberately *not* translated here. A scene's own `script_line` is the source language
    # — `stages.line_for` says so and every renderer relies on it — so translating before
    # planning stored Burmese where English belonged and threw the English away.
    #
    # Keeping it has a second, larger benefit: the creator sees what was actually heard before
    # anything is translated from it. A mishearing caught at that point costs one edit; the
    # same mishearing translated first is a fluent Burmese sentence about the wrong thing,
    # which nobody reviewing the Burmese can detect.
    if spec(project.recipe).finds_moments:
        return replace(source, heard=lines)
    # Subtitles: every line, in order, for exactly as long as the video runs.
    return replace(
        source,
        heard=lines,
        brief=" ".join(str(line["text"]) for line in lines),
        target_ms=duration or ask.target_ms,
        lines=[str(line["text"]) for line in lines],
        windows=[(int(x["start_ms"]), int(x["duration_ms"])) for x in lines],
        words=[list(x.get("words") or []) for x in lines],
    )


#: How far around a moment its lines are planned, so trimming it outwards keeps its captions.
MOMENT_MARGIN_MS = 10_000


async def find_moments(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    """Clip: the whole point is that most of the video is not worth posting. Ranking happens
    before planning so the plan covers the moments that survived, not the transcript."""
    asset = await _source_asset(ctx, ask)
    duration = asset.duration_ms or 0
    lines = source.heard
    target_ms = min(ask.target_ms, duration or ask.target_ms)
    found = await stages.analyze(
        ctx,
        {
            "lines": lines,
            "target_ms": target_ms,
            "language": project.heard_in or project.language,
            "duration_ms": duration,
        },
    )
    moments = found["moments"]
    if not moments:
        raise StepFailedError("nothing in that video looked worth cutting out")
    #: The clip as first cut: the best moments that fit the length asked for. The rest stay as
    #: candidates the creator can tick in on the Moments screen.
    chosen = choose(moments, target_ms)
    for m in moments:
        m["chosen"] = int(m["start_ms"]) in chosen

    #: Every line said in or near a moment, with its own timing — as Subtitle plans every line.
    #: A moment is several lines, and each is captioned when it is said rather than its first
    #: line held over the whole moment. "Near": a moment trimmed outwards a little in the editor
    #: still has its captions. The rest of a long video is not planned, or translated.
    near = [
        (int(m["start_ms"]) - MOMENT_MARGIN_MS, int(m["end_ms"]) + MOMENT_MARGIN_MS)
        for m in moments
    ]
    kept = [
        x
        for x in lines
        if str(x["text"]).strip()
        and any(
            int(x["start_ms"]) < b and int(x["start_ms"]) + int(x["duration_ms"]) > a
            for a, b in near
        )
    ]
    # Kept on the project so the plan can carry them: the Moments screen shows the ranking,
    # and recomputing it later would give a different answer than the one the plan was cut on.
    return replace(
        source,
        brief=" ".join(str(m["line"]) for m in moments if m["chosen"]),
        target_ms=target_ms,
        moments=moments,
        #: Given, not written, as Subtitle's lines are: one scene per line. Handed over as a
        #: brief, the planner split it again — on full stops when offline, so Burmese moments
        #: (which end in "။") came back as one scene and the plan failed.
        lines=[str(x["text"]) for x in kept],
        windows=[(int(x["start_ms"]), int(x["duration_ms"])) for x in kept],
        words=[list(x.get("words") or []) for x in kept],
    )


def choose(moments: list[dict[str, Any]], target_ms: int) -> set[int]:
    """The best moments, by score, while they fit in the clip's length — at least one. By their
    starts, which no two moments share: they never overlap."""
    out: set[int] = set()
    total = 0
    for m in sorted(moments, key=lambda m: -int(m["score"])):
        length = int(m["end_ms"]) - int(m["start_ms"])
        if out and total + length > target_ms:
            continue
        out.add(int(m["start_ms"]))
        total += length
    return out


def moment_edit(moments: list[dict[str, Any]], asset_id: uuid.UUID) -> dict[str, Any]:
    """The chosen moments as the project's edit: one clip each, in the order they were said."""
    picked = sorted((m for m in moments if m.get("chosen")), key=lambda m: int(m["start_ms"]))
    return {
        "clips": [
            {
                "id": f"m{i}",
                "asset_id": str(asset_id),
                "in_ms": int(m["start_ms"]),
                "out_ms": int(m["end_ms"]),
            }
            for i, m in enumerate(picked)
        ]
    }


# ---------------------------------------------------------------------------------- plan


async def plan_from(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    """The plan and its scenes, from the lines the steps before found or the brief."""
    out = await stages.plan(
        ctx,
        {
            "project_id": str(project.id),
            "brief": source.brief,
            "recipe": project.recipe,
            #: What was asked for, not what Narrate read off its script: the plan has always
            #: been made in the language the form named.
            "language": ask.language,
            #: A name the creator typed is theirs. The plan writes one for projects that have
            #: none, and it must not overrule one that does.
            "keep_title": ask.keep_title,
            "target_ms": source.target_ms,
            #: Subtitling's lines come from the file or the speech engine and are
            #: authoritative — see planner.plan. Every other lane writes its own.
            "lines": source.lines or None,
            #: Which of those lines the model wrote, so the editor can mark them. An
            #: expansion the creator cannot tell apart from their own writing is a tool
            #: quietly changing what they meant to say.
            "written_by_us": source.grown,
        },
    )
    return replace(source, plan_id=uuid.UUID(out["plan_id"]))


# ------------------------------------------------------------------------------ pictures


#: The backgrounds a narration without footage is set on. Shipped with the code, stored as
#: ordinary image assets on first use — content-addressed, so every project shares four rows.
BACKGROUNDS = ("night", "dusk", "aurora", "ember")
_BACKGROUND_DIR = Path(ffmpeg.__file__).parent / "backgrounds"


async def backgrounds(store: AssetStore) -> list[Asset]:
    out = []
    for name in BACKGROUNDS:
        data = await asyncio.to_thread((_BACKGROUND_DIR / f"{name}.jpg").read_bytes)
        out.append(
            await store.put_bytes(
                data, kind=AssetKind.IMAGE, mime="image/jpeg", width=1080, height=1920
            )
        )
    return out


async def stills(store: AssetStore, pool: list[Asset]) -> list[bytes]:
    """One small JPEG per picture or clip, for the matcher to look at."""

    async def one(asset: Asset) -> bytes:
        with tempfile.TemporaryDirectory(prefix="lumina-still-") as tmp:
            src = Path(tmp) / "source"
            await store.save_to(asset.id, src)
            at = min(1_000, (asset.duration_ms or 0) // 2) if asset.kind == "video" else 0
            out = await ffmpeg.thumbnail(src, Path(tmp) / "still.jpg", at_ms=at)
            return await asyncio.to_thread(out.read_bytes)

    return list(await asyncio.gather(*(one(a) for a in pool)))


async def lay_pictures(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    """Give every line of a narration a picture.

    Matched, not dealt in order: the model is shown a still of each picture and the script,
    and says which suits which line (`intelligence/footage.py`). Laid in upload order, the
    beach landed under the line about the city. Without footage, every line goes on one
    background and the other three are offered in the picker.

    The pool is kept on the plan, so the editor can offer exactly these pictures when the
    creator wants a different one under a line.
    """
    plan_id = plan_of(source)
    session = ctx.session
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index))
    )
    if not scenes:
        return source
    pool = [found for i in ask.pool if (found := await session.get(Asset, i)) is not None]
    if pool:
        try:
            shown = await stills(ctx.assets, pool)
            picks = await footage.match([s.script_line for s in scenes], shown)
        except Exception as exc:  # a still that will not decode must not lose the project
            log.warning("narrate.match_skipped", error=str(exc)[:200])
            picks = footage.in_order(len(scenes), len(pool))
    else:
        pool = await backgrounds(ctx.assets)
        picks = [0] * len(scenes)
    for scene, i in zip(scenes, picks, strict=True):
        scene.preview_asset_id = pool[i].id
        scene.state = SceneState.PREVIEW_READY.value
    row = await session.get(PlanRow, plan_id)
    if row is not None:
        row.content = {**row.content, "pictures": [str(a.id) for a in pool]}
    await session.flush()
    return source


# ----------------------------------------------------------------------------- translate


async def translate_plan(ctx: Ctx, project: Project, source: Source) -> Source:
    """Write the target-language track onto a fresh plan's scenes, when it is a translation.

    Records how much was translated, in milliseconds of lines — what translation is charged on.
    """
    plan_id = plan_of(source)
    session = ctx.session
    translated = 0
    # The target track, once the scenes exist to hang it on. After planning rather than before
    # so the transcript survives in `script_line`, and written into `translations` — the same
    # place `POST /projects/{id}/tracks/{lang}` writes, so a track added later and one made
    # here are indistinguishable to everything downstream.
    if project.source_language and project.source_language != project.language:
        channel = await session.get(Channel, project.channel_id)
        planned = list(
            await session.scalars(
                select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index)
            )
        )
        # What each line is actually in. Asked per line rather than once for the file because
        # `auto` exists precisely for the file that changes language part way through — a
        # Japanese video with an English song over it is two languages, and translating the
        # song as though it were Japanese is how it comes out as nonsense.
        #: Lines that already carry the target track — carried over from the cut before a
        #: re-cut — are not translated again.
        planned = [s for s in planned if not s.translations.get(project.language)]
        told = project.source_language
        spoken_in = (
            [code or told for code in detect_all(s.script_line for s in planned)]
            if told == AUTO
            else [told] * len(planned)
        )
        if planned and told == AUTO:
            # Record what was heard, so everything downstream has a real language to work
            # with. The commonest wins: it drives the font and the "Original" label, both of
            # which need one answer even when the audio had several.
            heard = [code for code in spoken_in if code]
            project.source_language = max(set(heard), key=heard.count) if heard else None

        # One call per source language, so a mixed file is several small translations rather
        # than one that has been lied to about what it is reading.
        for code in sorted({c for c in spoken_in if c and c != project.language}):
            batch = [s for s, c in zip(planned, spoken_in, strict=True) if c == code]
            try:
                done = await translate.translate_segments(
                    [
                        Segment(text=s.script_line, start_ms=0, duration_ms=s.duration_ms)
                        for s in batch
                    ],
                    source=code,
                    target=project.language,
                    keep=channels.glossary_of(channel) if channel else [],
                    names=channels.names_of(channel, project.language) if channel else {},
                )
            except translate.TranslationUnavailableError as exc:
                raise StepFailedError(str(exc)) from exc
            for scene, line in zip(batch, done, strict=True):
                # Reassignment, not mutation: SQLAlchemy does not track in-place edits to a
                # JSONB dict, so updating the mapping in place would write nothing.
                scene.translations = {**scene.translations, project.language: line.text}
                translated += scene.duration_ms
    return replace(source, translated_ms=source.translated_ms + translated)


# -------------------------------------------------------------------------------- finish


async def finish(ctx: Ctx, project: Project, ask: Brief, source: Source) -> None:
    """Put the plan in place once its steps have run: the picture under every scene, each
    scene at its window in the source, and a clip's first cut."""
    plan_id = plan_of(source)
    session = ctx.session
    if ask.picture is not None:
        # Every scene shows it. One picture with motion, narration and captions over it is
        # what "make a video from this image" means in every tool that offers it — and it
        # means the draft has nothing to generate, so it costs nothing.
        for scene in await session.scalars(
            select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index)
        ):
            scene.preview_asset_id = ask.picture
            scene.state = SceneState.PREVIEW_READY.value

    await place_windows(ctx, plan_id, source)

    if source.moments and project.source_asset_id is not None:
        #: Clip, as first cut: the chosen moments are the project's edit — the same sequence
        #: Subtitle and Dub are trimmed with, so the clip is edited the same way and rendered
        #: through the same path, every line captioned where it lands in it.
        project.sequence = moment_edit(source.moments, project.source_asset_id)


async def place_windows(ctx: Ctx, plan_id: uuid.UUID, source: Source) -> None:
    """Point each scene at its place in the source footage, and keep a clip's moments."""
    session = ctx.session
    if source.moments:
        row = await session.get(PlanRow, plan_id)
        if row is not None:
            # Reassignment, not mutation: SQLAlchemy does not track in-place edits to a JSONB
            # dict, so appending to it would update the object and write nothing.
            row.content = {**row.content, "moments": source.moments}

    if source.windows:
        # Point each scene at its place in the source, and take its length from there too.
        # Zipped rather than indexed by position: the planner may return fewer scenes than
        # there were lines, and a mismatch would cut the wrong part of the video rather than
        # fail loudly.
        planned = list(
            await session.scalars(
                select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index)
            )
        )
        # `strict` on purpose. These pair a line with the moment it was said, and a length
        # mismatch means they have come apart — which is exactly what happened when the
        # planner re-derived the cue boundaries: eleven scenes for twelve cues, and every
        # caption after the merge drawn at the wrong moment. Truncating silently is the one
        # behaviour that cannot be allowed here.
        if len(planned) != len(source.windows):
            log.error("plan.lines_mismatch", planned=len(planned), lines=len(source.windows))
            raise StepFailedError("The lines came back out of step with the video. Try again.", 502)
        heard = source.words if len(source.words) == len(planned) else [[] for _ in planned]
        for scene, (at, length), words in zip(planned, source.windows, heard, strict=True):
            scene.source_start_ms = at
            scene.duration_ms = max(1, length)
            scene.words = words


def plan_of(source: Source) -> uuid.UUID:
    """The plan the plan step made; asking before it has run is a recipe out of order."""
    if source.plan_id is None:
        raise RuntimeError("a step that needs the plan ran before the plan step")
    return source.plan_id


async def _source_asset(ctx: Ctx, ask: Brief) -> Asset:
    asset = await ctx.session.get(Asset, ask.source_asset_id) if ask.source_asset_id else None
    if asset is None:
        raise StepFailedError("no such upload", status=404)
    return asset
