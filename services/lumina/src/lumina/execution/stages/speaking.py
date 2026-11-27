"""The voice phase: speaking a dub, a recap or a narration when the creator asks.

Two steps, each a job of the phase's chain (`execution.pipeline`, `Phase.VOICE`), both running
`speak` over the same lines: `SPEAK` has the lines said and stored, in the light pool, and
`VOICE` puts the track together from them, in the render pool (`dubtrack.Part`). It is what
`POST /projects/{id}/voice` used to do inside the request — and a dub is a request per line
against a per-minute allowance, so a long one routinely outlived the request or ran into the
allowance part way through. As a job it is retried when the allowance refills.

Speaking again after an edit re-speaks only what changed the audio; an unchanged upload's track
is reused, and a line already spoken in this voice comes from the cache — which is why a re-
placing (a subtitle dragged) speaks nothing and costs nothing.

`preview` is the same speech made so a voice can be heard before it is chosen: jobs of their
own, `Stage.PREVIEW` speaking and `Stage.AUDITION` putting together (`audition`), free, and
stored where the voice phase finds and reuses it.
"""

from __future__ import annotations

import asyncio
import copy
import json
import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db import sessionmaker_for
from lumina.db.models import Asset, Channel, Job, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import BACKGROUND, AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import TERMINAL_STATUSES, JobStatus, Stage
from lumina.domain.recipes import Phase, spec
from lumina.execution import dubtrack, separate
from lumina.execution import speak as speech
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.phase import Ask, Found
from lumina.intelligence import translate
from lumina.platform.ai.vendors import house, local
from lumina.queue import Queue
from lumina.state import channels
from lumina.transcript.lines import seen

log = structlog.get_logger(__name__)


#: Which half of the voice each step of the phase is.
_PARTS = {Stage.SPEAK: dubtrack.Part.SPEAK, Stage.VOICE: dubtrack.Part.BUILD}


async def run(ctx: Ctx, stage: Stage, project: Project, ask: Ask, found: Found) -> Found:
    """One step of the voice phase. The voice and the lines are the project's, so it asks for
    nothing and hands nothing on: each step reads them for itself."""
    if stage is Stage.SEPARATE:
        await keep_background(ctx, project)
        return found
    if stage not in _PARTS:
        raise ValueError(f"{stage.value} is not a voice step")
    await speak(ctx, project, _PARTS[stage])
    return found


async def background_job(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """`keep_background` queued on its own: the creator chose to keep the voiceless sound on
    a dub whose voice was made before there was one (`PUT /projects/{id}/dub-audio`)."""
    project = await ctx.session.get(Project, uuid.UUID(str(payload["project_id"])))
    if project is None:
        return {"skipped": "gone"}
    await keep_background(ctx, project)
    return {}


async def keep_background(ctx: Ctx, project: Project) -> None:
    """Each of the project's uploads with its voices taken out of its sound, once — kept as
    an audio asset named in the upload's provenance (`BACKGROUND`), for the export and the
    editor to play under the dub (`DubAudio.original` "background").

    Once per upload, not per project or per voice: an upload dubbed again, or used by another
    project, already has one. Nothing at all without the model (`SPLEETER_MODEL_DIR`), and
    nothing for an upload it fails on (logged): the dub then mutes the original under each
    line, as it always has, rather than the voice failing for want of it.

    Made ready, not chosen: a dub leaves its original as it is until the creator picks this
    (`DubAudio.original`), and then it plays at once rather than after a wait.
    """
    scenes = await lines_of(ctx.session, project)
    model: local.Spleeter | None = None
    for upload in dubtrack.uploads_of(project, scenes):
        asset = await ctx.session.get(Asset, upload) if upload is not None else None
        if asset is None:
            continue
        if (asset.provenance or {}).get(BACKGROUND):
            continue
        if model is None:
            model = await asyncio.to_thread(local.Spleeter.configured)
            if model is None:
                log.info("separate.off", project=str(project.id))
                return
        with tempfile.TemporaryDirectory(prefix="lumina-separate-") as tmp:
            video = await ctx.assets.save_to(asset.id, Path(tmp) / "upload")
            if not (await ffmpeg.probe(video)).has_audio:
                continue
            try:
                out = await separate.background_of(
                    video,
                    Path(tmp) / "background.m4a",
                    model.background,
                    rate=local.Spleeter.RATE,
                    seconds=local.Spleeter.SECONDS,
                )
            except RuntimeError as exc:
                #: The voice is what was asked for, and it does not need this: the upload is
                #: muted under each line instead, as with no model. Logged, never silent.
                log.warning(
                    "separate.failed", project=str(project.id), upload=str(asset.id), error=str(exc)
                )
                continue
            made = await ctx.assets.put_path(
                out,
                kind=AssetKind.AUDIO,
                mime="audio/mp4",
                duration_ms=await ffmpeg.probe_duration_ms(out),
            )
        made.provenance = {**(made.provenance or {}), "background_of": str(asset.id)}
        #: The upload's bytes are untouched (invariant 3); this names what was made from them.
        asset.provenance = {**(asset.provenance or {}), BACKGROUND: str(made.id)}
        log.info("separate.kept", project=str(project.id), upload=str(asset.id), asset=str(made.id))


async def finish(ctx: Ctx, project: Project, ask: Ask, found: Found) -> None:
    """Nothing after the voice: `speak` puts it on the lines itself."""


async def lines_of(session: AsyncSession, project: Project) -> list[Scene]:
    return list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )


async def owed_ms(session: AsyncSession, project: Project, scenes: Sequence[Scene]) -> int:
    """How much speech speaking now would make — what the voice is charged on. Lines already
    spoken in this voice and at this pace are not counted."""
    if spec(project.recipe).timed_by_narration:
        return await dubtrack.unspoken_ms(session, project, scenes, None)
    return sum(
        [
            await dubtrack.unspoken_ms(session, project, group, upload)
            for upload, group in dubtrack.uploads_of(project, scenes).items()
        ]
    )


#: Where the voice phase's record keeps how far its speaking has got (`pipeline.progress`).
SAID = "said"
#: How long a progress write waits on the project's row before it gives up. It is written
#: from beside the step's own transaction, and must never be what holds the step up.
_TELL_WAIT = "2s"


def _telling(project_id: uuid.UUID) -> speech.Said:
    """A reporter that writes how many lines have been spoken, of how many, onto the voice
    phase's record as they go — a hundred lines is minutes, and "Speaking 134 lines…" for all
    of it says nothing about whether it is moving.

    Its own session and commit, as an export's progress is (`stages._shared._progress`): the
    step's commits only when it ends. Only into a voice record that is there, set in place so
    nothing else on it is touched; the step's own write at its end takes it off
    (`pipeline.step`). A write that fails is logged, and no more are tried this run — a count
    is not worth a dub, nor a wait on every line of one.
    """
    stopped = False

    async def tell(done: int, of: int) -> None:
        nonlocal stopped
        if stopped:
            return
        try:
            async with sessionmaker_for()() as session:
                await session.execute(sql(f"SET LOCAL lock_timeout = '{_TELL_WAIT}'"))
                await session.execute(
                    sql(
                        "UPDATE projects SET phases = jsonb_set(phases, :path, "
                        "CAST(:said AS jsonb)) WHERE id = :id AND phases -> :phase IS NOT NULL"
                    ),
                    {
                        "path": [Phase.VOICE.value, SAID],
                        "said": json.dumps({"done": done, "of": of}),
                        "id": project_id,
                        "phase": Phase.VOICE.value,
                    },
                )
                await session.commit()
        except Exception:
            stopped = True
            log.warning("voice.progress_failed", project=str(project_id), done=done, of=of)

    return tell


async def speak(ctx: Ctx, project: Project, part: dubtrack.Part) -> None:
    """Speak the subtitles as they are now, in the voice picked, and put it on the timeline —
    the half of that `part` names."""
    session = ctx.session
    if not project.voice_id:
        raise StepFailedError("Choose a voice first.", status=409)
    #: A trained voice is a real person's, spoken only for the accounts allowed it — checked
    #: again here, where it is spoken, whatever route the project came in by.
    if project.voice_id.startswith(f"{house.PREFIX}:"):
        channel = await session.get(Channel, project.channel_id)
        own = await channels.own_voices(session, channel, project.language) if channel else []
        if project.voice_id not in own:
            raise StepFailedError(
                "That voice is not available to this account. Choose another.", status=409
            )
    scenes = await lines_of(session, project)
    if not scenes:
        raise StepFailedError("There is nothing to say yet.", status=409)

    if spec(project.recipe).timed_by_narration:
        if part is dubtrack.Part.SPEAK:
            await dubtrack.say_narration(session, ctx.assets, project, scenes)
            return
        #: The voice is the clock: speaking it again re-times every line to how long it now
        #: takes — a faster pace, a reworded line — and the pictures and captions follow.
        track, spans = await dubtrack.narration(session, ctx.assets, project, scenes)
        for scene, span in zip(sorted(scenes, key=lambda s: s.index), spans, strict=True):
            scene.duration_ms = span
            scene.source_start_ms = None
            scene.vo_asset_id = track.id
        log.info("voice.narrated", project=str(project.id), voice=project.voice_id)
        return

    told = _telling(project.id)
    for upload, group in dubtrack.uploads_of(project, scenes).items():
        cues, total = await dubtrack.lines_of(session, project, group, upload)
        if part is dubtrack.Part.SPEAK:
            for round_ in range(FIT_ROUNDS + 1):
                await dubtrack.say(
                    session,
                    ctx.assets,
                    cues,
                    voice=project.voice_id,
                    language=project.language,
                    speed=dubtrack.speed_of(project),
                    volume=dubtrack.volume_of(project),
                    fill=dubtrack.fills(project),
                    on_said=told,
                )
                #: The creator's words, as written, unless they asked for long ones to be
                #: shortened as the voice is made.
                if (
                    round_ == FIT_ROUNDS
                    or dubtrack.fills(project)
                    or not dubtrack.fits_lines(project)
                ):
                    break
                if not await shorten_long(ctx, project, group):
                    break
                cues, total = await dubtrack.lines_of(session, project, group, upload)
            continue
        track, _made = await dubtrack.build(
            session,
            ctx.assets,
            cues,
            voice=project.voice_id,
            language=project.language,
            total_ms=total,
            speed=dubtrack.speed_of(project),
            volume=dubtrack.volume_of(project),
            fill=dubtrack.fills(project),
        )
        for scene in group:
            scene.vo_asset_id = track.id
        placed = None if dubtrack.fills(project) else dubtrack.spans_of(track, len(cues))
        if placed is not None:
            moved = await dubtrack.follow(session, group, cues, placed)
            log.info("voice.captions_follow", project=str(project.id), lines=len(cues), moved=moved)
    log.info("voice.generated", project=str(project.id), voice=project.voice_id, part=part.value)


#: How many times a dub's long lines are shortened and spoken again before the voice is put
#: together, where the creator turned that on (`DubAudio.fit_lines`). One round fits nearly
#: all; the second catches a line the model shortened too little. Past that — or with it off —
#: a line runs on and the next one waits for it (`speak.layout`).
FIT_ROUNDS = 2

#: How far past its room a line may run and be left as it is: starting it a little early and
#: holding the next line back a breath covers this much without anyone noticing.
OVER_MS = 300

#: The plan's record of what fitting the pace changed, which "Reset pace" puts back
#: (`api.routers.projects.timing.reset_timing`). Shared with "Fix the pace": shortening a
#: line for the voice is the same change, and the creator undoes it the same way.
PACE_UNDO = "pace_undo"


def remember_shortened(
    undo: dict[str, Any], scene: Scene, field: str, old: str, new: str
) -> dict[str, Any]:
    """Note one line's words shortened for the voice in the "Reset pace" record.

    In the record's own shape — per line, before and after — so Reset pace puts the words
    back, and leaves alone a line retyped since. The first wording is kept across rounds and
    voices: a line shortened twice is put back to what it said before either. Its timing is
    left as the record has it; the voice moves lines (`dubtrack.follow`), and that is not
    something Reset pace undoes.
    """
    sid = str(scene.id)
    timing = {"start": scene.source_start_ms, "duration": scene.duration_ms}
    entry = undo.get(sid)
    if entry is None:
        undo[sid] = {
            "before": {**timing, "text": {field: old}},
            "after": {**timing, "text": {field: new}},
        }
        return undo
    before_text = entry["before"].setdefault("text", {})
    after_text = entry["after"].setdefault("text", {})
    #: Retyped by hand since the last fix: that is what the creator would expect back.
    if field not in before_text or after_text.get(field) != old:
        before_text[field] = old
    after_text[field] = new
    return undo


async def shorten_long(ctx: Ctx, project: Project, group: Sequence[Scene]) -> int:
    """Reword the dub's lines too long to be said in their room at the project's one pace,
    to the share of their letters that fits; say how many changed.

    Measured on the voice's own speech, so the length asked for is what this voice will
    take, not a guess from a speaking rate. The new words go on the line itself: the caption
    says what the voice says. The words they replace are kept for "Reset pace"
    (`remember_shortened`). An engine too busy to answer leaves the lines as they are — the
    voice is still made, with the long ones running on — and is logged, not hidden.
    """
    measured = await dubtrack.said(ctx.session, ctx.assets, project, group)
    over = [m for m in measured if m.room_ms > 0 and m.said_ms > m.room_ms + OVER_MS]
    if not over:
        return 0
    #: Exactly the room the line has, to the moment the next one is said: shortened only as
    #: far as it must be to fit there, never further — a line cut well under its room lost
    #: words for nothing (26 November). A few letters over is taken up when it is placed
    #: (`speak.layout`).
    budgets = [max(1, int(seen(m.text) * m.room_ms / m.said_ms)) for m in over]
    #: A batch the engine stays too busy for comes back as it was (`translate.condense`);
    #: the next round asks for those lines again.
    shorter = await translate.condense([m.text for m in over], budgets, language=project.language)
    source = project.source_language or project.language
    field = "caption" if project.language == source else f"translations.{project.language}"
    plan = await ctx.session.get(PlanRow, group[0].plan_id) if group else None
    undo = copy.deepcopy((plan.content or {}).get(PACE_UNDO) or {}) if plan is not None else {}
    changed = 0
    for m, new in zip(over, shorter, strict=True):
        if not new or new == m.text:
            continue
        if project.language == source:
            m.scene.caption = new
        else:
            m.scene.translations = {**m.scene.translations, project.language: new}
        remember_shortened(undo, m.scene, field, m.text, new)
        changed += 1
    if plan is not None and changed:
        plan.content = {**(plan.content or {}), PACE_UNDO: undo}
    await ctx.session.flush()
    log.info("voice.shortened", project=str(project.id), over=len(over), shortened=changed)
    return changed


async def preview_lines(
    session: AsyncSession, project: Project, upload: uuid.UUID | None
) -> tuple[list[speech.Cue], int]:
    """The lines a preview of one upload's dub says, and how long that track runs.

    One upload's, in that upload's own time — the editor plays one upload at a time, and the
    render cuts each clip's slice of its own upload's track. Default: the project's own.
    """
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    if spec(project.recipe).keeps_whole_source:
        wanted = upload or project.source_asset_id
        scenes = [s for s in scenes if (s.source_asset_id or project.source_asset_id) == wanted]
    return await dubtrack.lines_of(session, project, scenes, upload)


async def preview(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """A dub spoken in a voice the creator is trying, so it can be heard before it is chosen:
    its lines said and stored, then `audition` queued to put them together.

    Stored as an asset under its fingerprint (`dubtrack.build`), which is how the preview route
    finds it once made — and how the voice phase reuses the very track the creator auditioned
    instead of paying a second full allowance for the same words in the same voice.
    """
    project = await ctx.session.get(Project, uuid.UUID(str(payload["project_id"])))
    if project is None or project.current_plan_id is None:
        return {"skipped": True}
    upload = uuid.UUID(str(payload["upload"])) if payload.get("upload") else None
    cues, _total = await preview_lines(ctx.session, project, upload)
    if not cues:
        raise StepFailedError("There is nothing to say yet.", status=409)
    spoken = await dubtrack.say(
        ctx.session,
        ctx.assets,
        cues,
        voice=str(payload["voice"]),
        language=project.language,
        speed=dubtrack.speed_of(project),
        volume=dubtrack.volume_of(project),
        fill=dubtrack.fills(project),
    )
    queue = Queue(ctx.session)
    job_id = await queue.enqueue(Stage.AUDITION, audition_of(payload), project=project.id)
    #: Queued again if it already ran: this preview is being made again, because the track
    #: it put together is gone or it failed — and an enqueue finds the job, it does not rerun it.
    job = await ctx.session.get_one(Job, job_id)
    if JobStatus(job.status) in TERMINAL_STATUSES:
        job.status, job.error, job.claimed_until = JobStatus.QUEUED.value, None, None
        job.attempts = 0
        await queue.notify(job.pool)
    log.info("voice.preview_spoken", project=str(project.id), voice=payload["voice"], spoken=spoken)
    return {"spoken": spoken, "audition": str(job_id)}


def audition_of(payload: dict[str, Any]) -> dict[str, Any]:
    """The `audition` job a preview's job queues: the same ask, so one preview is one of each."""
    return {k: payload[k] for k in ("project_id", "voice", "upload", "key") if k in payload}


async def audition(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """The preview's track put together from the lines `preview` stored — the render pool's
    half of it."""
    project = await ctx.session.get(Project, uuid.UUID(str(payload["project_id"])))
    if project is None or project.current_plan_id is None:
        return {"skipped": True}
    upload = uuid.UUID(str(payload["upload"])) if payload.get("upload") else None
    cues, total = await preview_lines(ctx.session, project, upload)
    if not cues:
        raise StepFailedError("There is nothing to say yet.", status=409)
    track, made = await dubtrack.build(
        ctx.session,
        ctx.assets,
        cues,
        voice=str(payload["voice"]),
        language=project.language,
        total_ms=total,
        speed=dubtrack.speed_of(project),
        volume=dubtrack.volume_of(project),
        fill=dubtrack.fills(project),
    )
    log.info("voice.previewed", project=str(project.id), voice=payload["voice"], made=made)
    return {"asset_id": str(track.id), "made": made}
