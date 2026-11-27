"""The prepare phase: the steps that turn a brief or an upload into a plan with scenes.

Which steps a recipe runs, in which order, is `domain.recipes` (`Phase.PREPARE`). Each step
here takes what was asked for and what the steps before it found — an `Ask` and a `Found`
(`stages.phase`) — and returns what it adds; each runs as one job of a chain
(`execution.pipeline`), and the last is followed by `finish`.

The bodies are what `POST /projects` used to do inline, moved unchanged. The engines are called
through the `stages` package, as they were, so a test that replaces `stages.transcribe`
replaces it here too. A step that cannot go on raises `StepFailedError` with the sentence the
creator reads and the status it means.
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from dataclasses import replace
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
from lumina.execution import compose, dubtrack, speak, stages, subtitles
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.phase import Ask, Found
from lumina.execution.transcribe import AUTO
from lumina.intelligence import footage, recap, translate, turns
from lumina.intelligence.languages import (
    LanguagePack,
    detect,
    detect_all,
    get_pack,
    split_sentences,
)
from lumina.intelligence.moments import said
from lumina.state import channels
from lumina.state.assets import AssetStore
from lumina.transcript.lines import Segment, at_sentences

log = structlog.get_logger(__name__)


async def run(ctx: Ctx, stage: Stage, project: Project, ask: Ask, source: Found) -> Found:
    """One step of the prepare phase."""
    match stage:
        case Stage.AUDIO:
            return await ready_audio(ctx, project, ask, source)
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
            return await translate_plan(ctx, project, ask, source)
    raise ValueError(f"{stage.value} is not a prepare step")


# --------------------------------------------------------------------------------- write


async def write_script(project: Project, ask: Ask, source: Found) -> Found:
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


async def write_recap(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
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
    leads: list[recap.Gender | None] = []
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
            #: Written to the pace of the voice that will say it, as far as it is known yet.
            #: A voice chosen later from another engine is still fitted by `speak.place`.
            speech=speak.engine_speaking(project.language, project.voice_id),
            on_lead=leads.append,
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
    #: Written for a voice faster than its own (`recap.PACE`), so spoken that fast — a speed
    #: the creator can still change on the voice's panel.
    if (pace := recap.PACE[ask.narrator]) != 1.0:
        project.dub_audio = {**project.dub_audio, "speed": pace}
    #: Only a first-person recap is spoken *as* someone; a storyteller can be any voice.
    project.narrator_gender = (leads[0] if leads else None) if ask.narrator == "first" else None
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


async def ready_audio(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
    """The upload's speech made ready to hear — decoded, measured and cut, in the asr pool
    (`stages.prepare_audio`) — for the step after to send to the engine that hears it."""
    asset = await _heard_from(ctx, ask)
    #: What was said, in the language it was said in. Distinct from `project.language`, which
    #: is what the captions come out as — the same for most projects, different for a
    #: translation, and they drive different halves of the pipeline.
    project.heard_in = project.source_language or project.language
    prepared = await stages.prepare_audio(ctx, _listen_payload(project, ask, asset))
    return replace(source, audio=prepared)


async def hear(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
    """Turn an uploaded file into the lines its recipe is planned from.

    Returns the text to plan from and the target length, which for these lanes is measured
    rather than chosen — a subtitle track is exactly as long as the video is.
    """
    asset = await _heard_from(ctx, ask)
    duration = asset.duration_ms or 0
    listen = _listen_payload(project, ask, asset)
    try:
        heard = await stages.transcribe(ctx, {**listen, "audio": source.audio})
    except subtitles.UnreadableSubtitlesError as exc:
        raise StepFailedError(str(exc)) from exc

    lines = heard["lines"]
    if not ask.transcript_asset_id:
        #: Two speakers heard as one line, with no pause between, are made two lines. Not a
        #: creator's own subtitle file: its lines are theirs.
        lines = await turns.split(lines, language=str(listen["language"]))
        if spec(project.recipe).merges_heard_lines:
            #: One sentence per piece: the translation joins pieces of a sentence back, and
            #: never past a sentence's end (`transcript.lines.at_sentences`).
            lines = at_sentences(lines, _pack_or_none(str(listen["language"])))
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


def _pack_or_none(code: str) -> LanguagePack | None:
    """The language heard in, where it is one Lumina has a pack for — not `auto`."""
    try:
        return get_pack(code)
    except KeyError:
        return None


#: How far around a moment its lines are planned, so trimming it outwards keeps its captions.
MOMENT_MARGIN_MS = 10_000


async def find_moments(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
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


async def plan_from(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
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
_BACKGROUND_DIR = Path(compose.__file__).parent / "backgrounds"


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


async def lay_pictures(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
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


async def translate_plan(ctx: Ctx, project: Project, ask: Ask, source: Found) -> Found:
    """Write the target-language track onto a fresh plan's scenes, when it is a translation.

    Where the recipe merges heard lines, pieces of one sentence are joined as they are
    translated, and their scenes become one (`_merged`) — before `finish` places the scenes
    on the video, in the same transaction, so the windows it places them by are the merged
    ones. Not for lines read from a subtitle file, whose breaks someone chose, nor for a file
    heard in `auto`, translated a language at a time and so not line after line.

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
        everything = len(planned)
        planned = [s for s in planned if not s.translations.get(project.language)]
        told = project.source_language
        #: Only a whole fresh track, line for line with the windows it was heard in.
        join = (
            spec(project.recipe).merges_heard_lines
            and ask.transcript_asset_id is None
            and told != AUTO
            and len(planned) == everything == len(source.windows)
        )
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
            names = channels.names_of(channel, project.language) if channel else {}
            #: Read here rather than inside the translation, so the names it found can be kept
            #: for the channel's next episode (below).
            story = await translate.story_of(
                [s.script_line for s in batch],
                source=code,
                target=project.language,
                title=project.title,
                names=names,
            )
            try:
                done = await translate.translate_segments(
                    [
                        Segment(text=s.script_line, start_ms=at, duration_ms=length)
                        for s, (at, length) in zip(batch, source.windows, strict=True)
                    ]
                    if join
                    else [
                        Segment(text=s.script_line, start_ms=0, duration_ms=s.duration_ms)
                        for s in batch
                    ],
                    source=code,
                    target=project.language,
                    keep=channels.glossary_of(channel) if channel else [],
                    names=names,
                    #: A dub's or a narration's lines are said in their time, a subtitle's
                    #: read in it — and a voice says more in a second than a reader reads.
                    spoken=spec(project.recipe).speaks,
                    join=join,
                    #: The lines a new speaker starts (`turns.split`), in step with the windows.
                    turns=(
                        [bool(x.get("turn")) for x in source.heard]
                        if join and len(source.heard) == len(batch)
                        else None
                    ),
                    title=project.title,
                    story=story,
                    #: The creator's words in full unless they asked for long lines to be
                    #: shortened; then fitted at the pace their voice speaks.
                    fit_at=dubtrack.speed_of(project) if dubtrack.fits_lines(project) else None,
                )
            except translate.TranslationUnavailableError as exc:
                raise StepFailedError(str(exc)) from exc
            if channel is not None and story is not None:
                #: Kept only once the translation that used them has worked: a failed one is
                #: asked again, and reads its own sheet.
                kept = await channels.remember_names(
                    session, channel, project.language, translate.names_found(story)
                )
                if kept:
                    log.info(
                        "translate.names_kept",
                        project=str(project.id),
                        language=project.language,
                        names=kept,
                    )
            for scene, line in zip(batch, done, strict=True):
                # Reassignment, not mutation: SQLAlchemy does not track in-place edits to a
                # JSONB dict, so updating the mapping in place would write nothing.
                if line.text:
                    scene.translations = {**scene.translations, project.language: line.text}
                translated += scene.duration_ms
            if join:
                source = await _merged(ctx, batch, [line.text for line in done], source)
    return replace(source, translated_ms=source.translated_ms + translated)


async def _merged(ctx: Ctx, scenes: list[Scene], said: list[str], source: Found) -> Found:
    """Make each run of joined lines one scene: the first of them, saying all of their words
    and lasting from the first's start to the last's end. `said` is the translation per scene,
    "" for a scene joined into the one before. The lines, windows and words the steps found
    are merged the same way, so `finish` places one scene per window as it always has.

    The joined scenes are deleted: nothing points at them yet — the plan was made by the step
    before, in this phase — and the rest are numbered again from 0.
    """
    runs: list[list[int]] = []
    for i, text in enumerate(said):
        if text or not runs:
            runs.append([i])
        else:
            runs[-1].append(i)
    if len(runs) == len(scenes):
        return source
    session = ctx.session
    for run in runs:
        head = scenes[run[0]]
        joined = [scenes[i] for i in run[1:]]
        if not joined:
            continue
        head.script_line = " ".join(s.script_line for s in (head, *joined))
        captions = [s.caption for s in (head, *joined) if s.caption]
        head.caption = " ".join(captions) if captions else head.caption
        for scene in joined:
            await session.delete(scene)
    await session.flush()
    #: Two passes: `(plan_id, index)` is unique, and a scene moved straight to its new number
    #: can land on one not yet moved off it.
    kept = [scenes[run[0]] for run in runs]
    for n, scene in enumerate(kept):
        scene.index = -1 - n
    await session.flush()
    for n, scene in enumerate(kept):
        scene.index = n
    await session.flush()

    def ends(run: list[int]) -> tuple[int, int]:
        start, _ = source.windows[run[0]]
        last, length = source.windows[run[-1]]
        return start, last + length - start

    log.info("translate.lines_joined", lines=len(scenes), kept=len(runs))
    return replace(
        source,
        windows=[ends(run) for run in runs],
        lines=(
            [" ".join(source.lines[i] for i in run) for run in runs]
            if len(source.lines) == len(scenes)
            else source.lines
        ),
        words=(
            [[w for i in run for w in source.words[i]] for run in runs]
            if len(source.words) == len(scenes)
            else source.words
        ),
    )


# -------------------------------------------------------------------------------- finish


async def finish(ctx: Ctx, project: Project, ask: Ask, source: Found) -> None:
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

    if spec(project.recipe).writes_over_source and ask.narrator in recap.UNCAPTIONED:
        #: Heard, not read — see `recap.UNCAPTIONED`.
        row = await session.get(PlanRow, plan_id)
        if row is not None:
            row.content = {**row.content, "captions": False}

    if source.moments and project.source_asset_id is not None:
        #: Clip, as first cut: the chosen moments are the project's edit — the same sequence
        #: Subtitle and Dub are trimmed with, so the clip is edited the same way and rendered
        #: through the same path, every line captioned where it lands in it.
        project.sequence = moment_edit(source.moments, project.source_asset_id)


async def place_windows(ctx: Ctx, plan_id: uuid.UUID, source: Found) -> None:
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


def plan_of(source: Found) -> uuid.UUID:
    """The plan the plan step made; asking before it has run is a recipe out of order."""
    if source.plan_id is None:
        raise RuntimeError("a step that needs the plan ran before the plan step")
    return source.plan_id


async def _source_asset(ctx: Ctx, ask: Ask) -> Asset:
    asset = await ctx.session.get(Asset, ask.source_asset_id) if ask.source_asset_id else None
    if asset is None:
        raise StepFailedError("no such upload", status=404)
    return asset


async def _video(ctx: Ctx, ask: Ask) -> Asset:
    """The upload a listening recipe is made from, refused unless it is a video.

    These lanes cut and caption *frames*, so the source has to have some — checked at the
    start rather than left to fail later, because it does not fail later: cutting an
    audio-only file succeeds and produces a 0x0 MP4 — a video with no picture, delivered to
    someone who cannot post it. A still is refused for the same reason from the other
    direction: nothing to transcribe, no moments to rank.
    """
    asset = await _source_asset(ctx, ask)
    if asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
        what = "an image" if asset.kind == AssetKind.IMAGE.value else "a sound file"
        raise StepFailedError(
            f"That is {what}. Subtitles and Clip need a video — something with a picture in it.",
            status=400,
        )
    return asset


async def _heard_from(ctx: Ctx, ask: Ask) -> Asset:
    """What listening hears: the video, checked to be one — or, on a task that started from
    the sound while its video was still uploading (`RecipeSpec.hears_ahead`), that sound."""
    if ask.source_asset_id is None and ask.listen_asset_id is not None:
        sound = await ctx.session.get(Asset, ask.listen_asset_id)
        if sound is None:
            raise StepFailedError("no such upload", status=404)
        return sound
    return await _video(ctx, ask)


def _listen_payload(project: Project, ask: Ask, asset: Asset) -> dict[str, Any]:
    """What both halves of listening are told: the upload, its length, the language it is
    spoken in (`Project.heard_in`), the creator's subtitle file, if they gave one, and the
    sound the browser took out of the video, if it did."""
    return {
        "asset_id": str(asset.id),
        "duration_ms": asset.duration_ms or 0,
        "language": project.heard_in or project.source_language or project.language,
        "transcript_asset_id": str(ask.transcript_asset_id) if ask.transcript_asset_id else None,
        "listen_asset_id": str(ask.listen_asset_id) if ask.listen_asset_id else None,
    }
