"""The plan stage."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select

from lumina.db.models import Plan as PlanRow
from lumina.db.models import Project, Scene
from lumina.domain.plan import (
    Recipe,
    SceneState,
)
from lumina.execution.stages._shared import (
    Ctx,
    log,
)
from lumina.intelligence import planner


async def plan(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Brief -> a stored, versioned plan with its scenes.

    The plan is a user-editable artifact, not hidden reasoning (invariant 5), so it is
    persisted as rows the moment it exists: a `plans` row for the authored content and one
    `scenes` row each, so that regenerating scene four later takes a lock on scene four and
    nothing else.
    """
    project_id = uuid.UUID(payload["project_id"])
    project = await ctx.session.get(Project, project_id)
    if project is None:
        raise ValueError(f"project {project_id} is gone")

    drafted = await planner.plan(
        payload["brief"],
        recipe=Recipe(payload.get("recipe", project.recipe)),
        language=payload.get("language", project.language),
        target_ms=int(payload.get("target_ms", 60_000)),
        # Set only by the lanes whose lines are given rather than written. See planner.plan.
        lines=payload.get("lines"),
    )

    # A new version rather than an edit in place, so earlier versions stay readable and the
    # user can revert to the plan they already approved.
    highest = await ctx.session.scalar(
        select(func.max(PlanRow.version)).where(PlanRow.project_id == project_id)
    )
    row = PlanRow(
        project_id=project_id,
        version=(highest or 0) + 1,
        content={
            "title": drafted.title,
            "summary": drafted.summary,
            "recipe": drafted.recipe.value,
            "language": drafted.language,
            "aspects": [a.value for a in drafted.aspects],
            #: Indices of lines the planner added rather than the creator writing them.
            #: Carried on the plan so it survives a reload — see `written_by_us` in the API.
            "written_by_us": payload.get("written_by_us") or [],
        },
    )
    ctx.session.add(row)
    await ctx.session.flush()

    for s in drafted.scenes:
        ctx.session.add(
            Scene(
                plan_id=row.id,
                index=s.index,
                prompt=s.prompt,
                script_line=s.script_line,
                caption=s.caption,
                duration_ms=s.duration_ms,
                tier=s.tier.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    project.current_plan_id = row.id
    # The project takes the plan's name — unless the creator gave it one.
    #
    # Until it was planned all we had was the brief, so the title was its first 80 characters,
    # which for a lane whose whole input is a file meant projects listed as
    # "ch11_20260825_1600-1605.mp4". The planner writes a real short title, so it wins over a
    # filename. It does not win over a person: a typed name used to be overwritten by the
    # plan's, which on a transcribed lane is that video's first caption — so naming a video
    # did nothing, and the header showed a line of the transcript instead.
    if drafted.title.strip() and not payload.get("keep_title"):
        project.title = drafted.title.strip()[:80]
    await ctx.session.flush()

    log.info("stage.plan", plan=str(row.id), version=row.version, scenes=len(drafted.scenes))
    return {
        "plan_id": str(row.id),
        "version": row.version,
        "scenes": len(drafted.scenes),
        "title": drafted.title,
        "summary": drafted.summary,
    }
