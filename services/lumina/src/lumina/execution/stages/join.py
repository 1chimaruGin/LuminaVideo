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

from sqlalchemy import select

from lumina.db.models import Asset, Channel, Project, Scene
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import SceneState
from lumina.execution import stages, subtitles
from lumina.execution.stages import tracks
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.prepare import Brief, Source


async def run(ctx: Ctx, stage: Stage, project: Project, ask: Brief, source: Source) -> Source:
    """One step of the join phase."""
    match stage:
        case Stage.TRANSCRIBE:
            return await hear(ctx, project, ask, source)
        case Stage.PLAN:
            return await lay(ctx, project, ask, source)
        case Stage.TRANSLATE:
            return await translate(ctx, project, source)
    raise ValueError(f"{stage.value} is not a join step")


async def hear(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    asset = await ctx.session.get(Asset, ask.source_asset_id) if ask.source_asset_id else None
    if asset is None:
        raise StepFailedError("no such upload", status=404)
    #: Listened to as the first upload was — see `Project.heard_in`. Projects from before it
    #: was kept fall back to the language that was heard.
    heard_in = project.heard_in or project.source_language or project.language
    try:
        heard = await stages.transcribe(
            ctx,
            {
                "asset_id": str(asset.id),
                "duration_ms": asset.duration_ms,
                "language": heard_in,
                "transcript_asset_id": str(ask.transcript_asset_id)
                if ask.transcript_asset_id
                else None,
            },
        )
    except subtitles.UnreadableSubtitlesError as exc:
        raise StepFailedError(str(exc)) from exc
    return replace(source, heard=[x for x in heard["lines"] if str(x["text"]).strip()])


async def lay(ctx: Ctx, project: Project, ask: Brief, source: Source) -> Source:
    """The new upload's lines, added to the plan after the ones already there."""
    session = ctx.session
    existing = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    template = existing[0] if existing else None
    start_index = max((s.index for s in existing), default=-1) + 1
    for i, line in enumerate(source.heard):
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
    return source


async def translate(ctx: Ctx, project: Project, source: Source) -> Source:
    """A translated project shows its lines translated; the new ones too, in every caption
    language the video has, not just the main one — and each line from the language it is
    actually in, since the joined video need not be in the first one's."""
    if not source.heard:
        return source
    channel = await ctx.session.get(Channel, project.channel_id)
    done: dict[str, int] = {}
    for code in list(project.caption_languages) or [project.language]:
        todo = await tracks.untranslated(ctx.session, project, code)
        done[code] = await tracks.translate_into(channel, code, todo)
    return replace(source, tracks=done)


async def finish(ctx: Ctx, project: Project, ask: Brief, source: Source) -> None:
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
