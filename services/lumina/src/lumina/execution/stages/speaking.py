"""The voice phase: speaking a dub, a recap or a narration when the creator asks.

One step, `speak`, run as a job of its own chain (`execution.pipeline`, `Phase.VOICE`). It is
what `POST /projects/{id}/voice` used to do inside the request — and a dub is a request per line
against a per-minute allowance, so a long one routinely outlived the request or ran into the
allowance part way through. As a job it is retried when the allowance refills.

Speaking again after an edit re-speaks only what changed the audio; an unchanged upload's track
is reused, and a line already spoken in this voice comes from the cache — which is why a re-
placing (a subtitle dragged) speaks nothing and costs nothing.

`preview` is the same speech made so a voice can be heard before it is chosen: a job of its
own (`Stage.PREVIEW`), free, and stored where the voice phase finds and reuses it.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Project, Scene
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.recipes import spec
from lumina.execution import dubtrack
from lumina.execution import speak as speech
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.phase import Ask, Found

log = structlog.get_logger(__name__)


async def run(ctx: Ctx, stage: Stage, project: Project, ask: Ask, found: Found) -> Found:
    """One step of the voice phase. It has only the one: the voice and the lines are the
    project's, so it asks for nothing and hands nothing on."""
    if stage is not Stage.VOICE:
        raise ValueError(f"{stage.value} is not a voice step")
    await speak(ctx, project)
    return found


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


async def speak(ctx: Ctx, project: Project) -> None:
    """Speak the subtitles as they are now, in the voice picked, and put it on the timeline."""
    session = ctx.session
    if not project.voice_id:
        raise StepFailedError("Choose a voice first.", status=409)
    scenes = await lines_of(session, project)
    if not scenes:
        raise StepFailedError("There is nothing to say yet.", status=409)

    if spec(project.recipe).timed_by_narration:
        #: The voice is the clock: speaking it again re-times every line to how long it now
        #: takes — a faster pace, a reworded line — and the pictures and captions follow.
        track, spans = await dubtrack.narration(session, ctx.assets, project, scenes)
        for scene, span in zip(sorted(scenes, key=lambda s: s.index), spans, strict=True):
            scene.duration_ms = span
            scene.source_start_ms = None
            scene.vo_asset_id = track.id
        log.info("voice.narrated", project=str(project.id), voice=project.voice_id)
        return

    for upload, group in dubtrack.uploads_of(project, scenes).items():
        cues, total = await dubtrack.lines_of(session, project, group, upload)
        track, _made = await dubtrack.build(
            session,
            ctx.assets,
            cues,
            voice=project.voice_id,
            language=project.language,
            total_ms=total,
            speed=dubtrack.speed_of(project),
            volume=dubtrack.volume_of(project),
        )
        for scene in group:
            scene.vo_asset_id = track.id
    log.info("voice.generated", project=str(project.id), voice=project.voice_id)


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
    """A dub spoken in a voice the creator is trying, so it can be heard before it is chosen.

    Stored as an asset under its fingerprint (`dubtrack.build`), which is how the preview route
    finds it once made — and how the voice phase reuses the very track the creator auditioned
    instead of paying a second full allowance for the same words in the same voice.
    """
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
    )
    log.info("voice.previewed", project=str(project.id), voice=payload["voice"], made=made)
    return {"asset_id": str(track.id), "made": made}
