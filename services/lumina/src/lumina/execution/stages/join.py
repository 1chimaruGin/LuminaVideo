"""The join phase: another upload added onto the end of a subtitled or dubbed video.

Its speech is heard (or its subtitle file read) the same way the first upload's was, its lines
are laid on the plan in its own time and marked as belonging to it — so the captions, the dub
and the edit all treat each upload on its own clock — and they are translated into every caption
language the video has. Then the upload goes on the end of the edit (`finish`).

Each step is one job of a chain (`execution.pipeline`, `Phase.JOIN`); the bodies are what
`POST /projects/{id}/clips` used to do inside the request.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Asset, Channel, Job, Project, Scene
from lumina.domain import sequence as edit
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import SceneState
from lumina.execution import stages, subtitles
from lumina.execution.stages import tracks
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.phase import Ask, Found


async def run(ctx: Ctx, stage: Stage, project: Project, ask: Ask, found: Found) -> Found:
    """One step of the join phase."""
    match stage:
        case Stage.AUDIO:
            return await ready_audio(ctx, project, ask, found)
        case Stage.TRANSCRIBE:
            return await hear(ctx, project, ask, found)
        case Stage.PLAN:
            return await lay(ctx, project, ask, found)
        case Stage.TRANSLATE:
            #: Laid again first if they are not there: a join that failed for good took its
            #: lines back off the plan (`abandon`), and its retry carries on from this step.
            await lay(ctx, project, ask, found)
            return await translate(ctx, project, found)
    raise ValueError(f"{stage.value} is not a join step")


async def ready_audio(ctx: Ctx, project: Project, ask: Ask, found: Found) -> Found:
    """The new upload's speech made ready to hear, in the render pool, as the first upload's
    was (`stages.prepare_audio`)."""
    prepared = await stages.prepare_audio(ctx, await _listen_payload(ctx, project, ask))
    return replace(found, audio=prepared)


async def hear(ctx: Ctx, project: Project, ask: Ask, found: Found) -> Found:
    try:
        heard = await stages.transcribe(
            ctx, {**await _listen_payload(ctx, project, ask), "audio": found.audio}
        )
    except subtitles.UnreadableSubtitlesError as exc:
        raise StepFailedError(str(exc)) from exc
    return replace(found, heard=[x for x in heard["lines"] if str(x["text"]).strip()])


async def _listen_payload(ctx: Ctx, project: Project, ask: Ask) -> dict[str, Any]:
    """What both halves of listening to the new upload are told."""
    asset = await ctx.session.get(Asset, ask.source_asset_id) if ask.source_asset_id else None
    if asset is None:
        raise StepFailedError("no such upload", status=404)
    return {
        "asset_id": str(asset.id),
        "duration_ms": asset.duration_ms,
        #: Listened to as the first upload was — see `Project.heard_in`. Projects from before
        #: it was kept fall back to the language that was heard.
        "language": project.heard_in or project.source_language or project.language,
        "transcript_asset_id": str(ask.transcript_asset_id) if ask.transcript_asset_id else None,
    }


async def lay(ctx: Ctx, project: Project, ask: Ask, found: Found) -> Found:
    """The new upload's lines, added to the plan after the ones already there — unless this
    upload's lines are there already.

    An upload has one set of lines, in its own time, whichever clips of the edit play it. A
    join that failed after this step left its lines on the plan, and adding the same video
    again laid them a second time: every line twice, each caption on top of its twin, and the
    export's captions drifting later with every pair until the last ones fell off the end. The
    lines already there are kept rather than replaced — they may have been corrected, or
    translated, since — and the translate step after this fills in whatever they lack.
    """
    session = ctx.session
    existing = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    if any((s.source_asset_id or project.source_asset_id) == ask.source_asset_id for s in existing):
        return found
    template = existing[0] if existing else None
    start_index = max((s.index for s in existing), default=-1) + 1
    for i, line in enumerate(found.heard):
        text = str(line["text"]).strip()
        session.add(
            Scene(
                plan_id=project.current_plan_id,
                index=start_index + i,
                prompt="",
                script_line=text,
                caption=text,
                duration_ms=int(line["duration_ms"]),
                source_start_ms=int(line["start_ms"]),
                source_asset_id=ask.source_asset_id,
                #: As the first upload's lines keep theirs, for cutting by word in the editor.
                words=list(line.get("words") or []),
                tier=template.tier if template else "stock",
                state=template.state if template else SceneState.DRAFT.value,
                ref_asset_ids=[],
                #: Set here, not left to the column default: that only applies on insert, so
                #: until then this is None and translations cannot be merged into it.
                translations={},
            )
        )
    #: Written now: the app's sessions do not autoflush, and translating finds the lines by
    #: querying for them, so unwritten ones would be skipped without a word.
    await session.flush()
    return found


async def translate(ctx: Ctx, project: Project, found: Found) -> Found:
    """A translated project shows its lines translated; the new ones too, in every caption
    language the video has, not just the main one — and each line from the language it is
    actually in, since the joined video need not be in the first one's."""
    if not found.heard:
        return found
    channel = await ctx.session.get(Channel, project.channel_id)
    done: dict[str, int] = {}
    for code in list(project.caption_languages) or [project.language]:
        todo = await tracks.untranslated(ctx.session, project, code)
        done[code] = await tracks.translate_into(channel, code, todo)
    return replace(found, tracks=done)


async def finish(ctx: Ctx, project: Project, ask: Ask, found: Found) -> None:
    """The new upload, whole, on the end of the edit."""
    asset = await ctx.session.get(Asset, ask.source_asset_id) if ask.source_asset_id else None
    if asset is None:
        raise StepFailedError("no such upload", status=404)
    cut = await stages.sequence_of(ctx.session, project)
    clips = [
        {"id": c.id, "asset_id": str(c.asset_id), "in_ms": c.in_ms, "out_ms": c.out_ms}
        for c in cut.clips
    ]
    clips.append(
        {
            "id": uuid.uuid4().hex[:10],
            "asset_id": str(asset.id),
            "in_ms": 0,
            "out_ms": asset.duration_ms,
        }
    )
    project.sequence = {"clips": clips}


async def abandon(session: AsyncSession, project: Project, ask: Ask) -> None:
    """A join that failed for good: its lines come back off the plan.

    They were laid before the step that failed, and with the video never put on the edit they
    were lines for a video that is not there — listed in the editor, and laid a second time
    when the creator added the video again. Not when the video is in the edit already (joined
    before, and joined again) or is the project's own upload: those lines are the video's, not
    this attempt's. A retry of the failed step lays them again (`run`).
    """
    upload = ask.source_asset_id
    if upload is None or upload == project.source_asset_id or project.current_plan_id is None:
        return
    playing = edit.Sequence.of(project.sequence, project.source_asset_id, None).clips
    if any(c.asset_id == upload for c in playing):
        return
    await session.execute(
        delete(Scene).where(
            Scene.plan_id == project.current_plan_id,
            Scene.source_asset_id == upload,
            #: Nothing has been queued for these lines; were anything to have been, it keeps
            #: its line rather than failing the failure.
            Scene.id.not_in(select(Job.scene_id).where(Job.scene_id.is_not(None))),
        )
    )
