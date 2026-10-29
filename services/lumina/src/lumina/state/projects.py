"""Making project rows outside the planner."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Plan as PlanRow
from lumina.db.models import Project
from lumina.domain.plan import Recipe


async def new_project(
    session: AsyncSession,
    channel_id: uuid.UUID,
    title: str,
    language: str,
    aspect: str,
    tool: str,
) -> tuple[Project, PlanRow]:
    """A Generate project and its first plan, as the planner would have written them."""
    project = Project(
        channel_id=channel_id,
        title=title[:80],
        recipe=Recipe.EXPLAINER.value,
        language=language,
    )
    session.add(project)
    await session.flush()
    plan = PlanRow(
        project_id=project.id,
        version=1,
        content={
            "title": project.title,
            "summary": "",
            "recipe": project.recipe,
            "language": language,
            "aspects": [aspect],
            "tool": tool,
        },
    )
    session.add(plan)
    await session.flush()
    project.current_plan_id = plan.id
    return project, plan
