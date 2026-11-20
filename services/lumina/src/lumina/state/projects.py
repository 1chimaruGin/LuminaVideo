"""Project rows with rules: making one outside the planner, one still waiting for its video,
and throwing one away."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Job, LedgerEntry, Project
from lumina.db.models import Plan as PlanRow
from lumina.domain.plan import Recipe
from lumina.domain.recipes import spec
from lumina.state.ledger import Ledger
from lumina.state.retention import drop_later, files_of

log = structlog.get_logger(__name__)

#: What a creator is told when work that shows the picture is asked for before it is there.
AWAITING_VIDEO = (
    "The video is still uploading. Its subtitles are being made; this works once it is up."
)

#: How long a project started from its sound waits for its video before it is thrown away.
#: The upload that would have brought it died with its tab; the creator was told on the
#: project's page to choose the file again, and a day is long enough to come back.
VIDEO_WAIT = timedelta(days=1)


def awaiting_video(project: Project) -> bool:
    """Started from its sound while the video was still uploading (`RecipeSpec.hears_ahead`),
    and the video not attached yet: nothing that shows or renders the picture can run."""
    return spec(project.recipe).hears_ahead and project.source_asset_id is None


def exports_in_browser(project: Project) -> bool:
    """Whether this project's export can be made in the creator's browser: its picture is
    their footage, cut and framed (`compose.export_plan`). A narration's or a generated
    video's pictures are drawn and moved on the server, and are exported there."""
    return spec(project.recipe).plays_edit and project.source_asset_id is not None


async def remove(session: AsyncSession, project: Project) -> int:
    """Throw a project away, with what it held and the files only it used. Does NOT commit.

    The plans, scenes, renders and jobs go with it — they are cascades. The **ledger does
    not**: a spend does not stop having happened because the thing it paid for was deleted.
    But a hold is released only by a `commit` or `refund` against its job, and once the job is
    cascaded away nothing ever could — so every outstanding hold is refunded first.

    Its files go by a job queued with the delete (`retention.drop_unused`), which keeps any
    something else still uses: they are content-addressed and shared. Returns the number of
    holds refunded.
    """
    #: Collected while the rows that name them still exist.
    files = await files_of(session, project_ids=[project.id])
    discharged = select(LedgerEntry.reserve_entry_id).where(
        LedgerEntry.kind.in_(("commit", "refund")),
        LedgerEntry.reserve_entry_id.is_not(None),
    )
    mine = select(Job.id).where(Job.project_id == project.id)
    held = list(
        await session.scalars(
            select(LedgerEntry).where(
                LedgerEntry.job_id.in_(mine),
                LedgerEntry.kind == "reserve",
                LedgerEntry.id.not_in(discharged),
            )
        )
    )
    for entry in held:
        await Ledger(session).refund(entry, "project_deleted")
    await session.delete(project)
    await drop_later(session, files, why="project")
    log.info("project.delete", project=str(project.id), refunded=len(held), files=len(files))
    return len(held)


async def never_got_video(session: AsyncSession, now: datetime | None = None) -> list[Project]:
    """Projects started from their sound whose video never arrived within `VIDEO_WAIT`."""
    cutoff = (now or datetime.now(UTC)) - VIDEO_WAIT
    waiting = [r.value for r in Recipe if spec(r.value).hears_ahead]
    rows = await session.scalars(
        select(Project).where(
            Project.recipe.in_(waiting),
            Project.source_asset_id.is_(None),
            Project.created_at < cutoff,
        )
    )
    return [p for p in rows if awaiting_video(p)]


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
