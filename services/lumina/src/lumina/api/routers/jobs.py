"""What is running, and what happened.

`design-brief.md`: jobs take minutes and the app must survive a closed tab. That makes this
less a debug view than a real screen — it is how someone who came back an hour later finds out
whether their video is ready, and why it is not.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import and_, or_, select
from sqlalchemy.sql.elements import ColumnElement

from lumina.api import holds
from lumina.api.deps import CurrentUser, Session, owned_project
from lumina.api.schemas import JobOut
from lumina.db.models import Channel, Job, LedgerEntry, Plan, Project, Render, Scene, User
from lumina.domain.jobs import JobStatus, Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState
from lumina.execution import pipeline
from lumina.queue import Queue
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
async def list_jobs(
    session: Session,
    user: CurrentUser,
    project_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1)] = 50,
) -> list[Job]:
    """Recent jobs, newest first: the signed-in user's, optionally one project's.

    Unscoped this used to be every job in the system — every account's errors and payloads to
    anyone signed in. The queue has no owner column, so ownership is the project the job
    belongs to, directly or through its scene, the same thing every other route checks.
    """
    stmt = select(Job).where(_theirs(user)).order_by(Job.created_at.desc()).limit(min(limit, 200))
    if project_id is not None:
        await owned_project(session, project_id, user)
        # A job belongs to a project either directly or through the scene it operates on.
        scene_ids = (
            select(Scene.id)
            .join(Plan, Plan.id == Scene.plan_id)
            .where(Plan.project_id == project_id)
        )
        stmt = stmt.where(or_(Job.project_id == project_id, Job.scene_id.in_(scene_ids)))
    rows = await session.scalars(stmt)
    return list(rows)


@router.get("/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, session: Session, user: CurrentUser) -> Job:
    return await _job(session, job_id, user)


@router.post("/{job_id}/retry", response_model=JobOut)
async def retry(job_id: uuid.UUID, session: Session, user: CurrentUser) -> Job:
    """Put a failed job back on the queue.

    Only from `failed`. A running job is either alive or about to be reaped by its expired
    lease, and requeuing it by hand would run the same work twice — which for a paid stage
    means paying for it twice.
    """
    job = await _job(session, job_id, user)
    if job.stage == Stage.SERIES.value:
        #: A Series step is asked for again from its episode, which checks the step can run
        #: and marks it working; here it could run beside a step already asked for again.
        raise HTTPException(status.HTTP_409_CONFLICT, "Try a Series step again from its episode.")
    if JobStatus(job.status) is not JobStatus.FAILED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Only a failed job can be tried again; this one is {job.status}.",
        )

    #: The failure refunded what the job held, so the retry holds it again — or it runs for
    #: free. The same 402 as anywhere else when the balance no longer covers it.
    owed = await _refunded(session, job)
    if owed:
        ledger = Ledger(session)
        available, _, _ = await ledger.balance(user.id)
        if owed > available:
            raise holds.short_of_credits("not enough credits to try that again", owed, available)
        await ledger.reserve(user.id, Cents(owed), job_id=job.id)

    #: What the failure marked, unmarked: the export goes back to waiting and the card to
    #: working, so the screen shows the retry rather than the old failure.
    render_id = (job.payload or {}).get("render_id")
    if render_id:
        render = await session.get(Render, uuid.UUID(str(render_id)))
        if render is not None and render.status == "failed":
            render.status, render.error = "queued", None
    scene_id = (job.payload or {}).get("scene_id")
    if scene_id:
        scene = await session.get(Scene, uuid.UUID(str(scene_id)))
        if scene is not None and scene.state == SceneState.FAILED.value:
            scene.error = None
    if pipeline.is_step(job.payload or {}):
        await pipeline.resumed(session, job.payload)

    job.status = JobStatus.QUEUED.value
    job.error = None
    job.claimed_until = None
    await session.commit()

    # Wake a worker. Without the notify the job still runs, but not until the idle poll
    # comes round, which makes the retry button feel broken for several seconds.
    await Queue(session).notify(job.pool)
    await session.commit()
    return job


def _theirs(user: User) -> ColumnElement[bool]:
    """Jobs on this user's projects, directly or through one of their scenes — and jobs on no
    project at all (the Voice studio's music) that were asked for by this user."""
    projects = (
        select(Project.id)
        .join(Channel, Channel.id == Project.channel_id)
        .where(Channel.user_id == user.id)
    )
    scenes = (
        select(Scene.id).join(Plan, Plan.id == Scene.plan_id).where(Plan.project_id.in_(projects))
    )
    own = and_(
        Job.project_id.is_(None),
        Job.scene_id.is_(None),
        Job.payload["user_id"].astext == str(user.id),
    )
    return or_(Job.project_id.in_(projects), Job.scene_id.in_(scenes), own)


async def _job(session: Session, job_id: uuid.UUID, user: User) -> Job:
    """The job, if it is this user's. Someone else's is answered as no job at all."""
    job = await session.scalar(select(Job).where(Job.id == job_id, _theirs(user)))
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such job")
    return job


async def _refunded(session: Session, job: Job) -> int:
    """What this job's last failure handed back.

    A failure refunds every hold the job had open, in one transaction — and Postgres stamps
    every row of a transaction with the same `now()`. So the refunds at the job's latest
    refund time are exactly the last failure's, however many retries came before it.
    """
    held = select(LedgerEntry.id).where(LedgerEntry.job_id == job.id, LedgerEntry.kind == "reserve")
    refunds = (
        await session.execute(
            select(LedgerEntry.amount, LedgerEntry.created_at).where(
                LedgerEntry.kind == "refund", LedgerEntry.reserve_entry_id.in_(held)
            )
        )
    ).all()
    if not refunds:
        return 0
    last = max(at for _, at in refunds)
    return sum(int(amount) for amount, at in refunds if at == last)
