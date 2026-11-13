"""Holding credits against work, for the routes that start it.

Invariant 4: credits are reserved before work starts. Every route that starts paid work asks
the same two things — can this balance pay, and is a hold already in place — and answers a
balance that cannot pay the same way, with the numbers, so the Studio can say how many credits
are missing rather than only that some are. These lived as private helpers in whichever router
wrote them first, and other routers imported them from there.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import LedgerEntry, Project, Scene, User
from lumina.db.models import Plan as PlanRow
from lumina.domain.jobs import Stage
from lumina.domain.recipes import spec
from lumina.execution.providers.enabled import enabled
from lumina.intelligence.pricing import price_scene, voice_price
from lumina.queue import Queue
from lumina.state.ledger import Ledger


def short_of_credits(message: str, needed: int, available: int) -> HTTPException:
    """The 402 a route answers with when the balance cannot pay for what was asked."""
    return HTTPException(
        status.HTTP_402_PAYMENT_REQUIRED,
        {
            "message": message,
            "needed": int(needed),
            "available": int(available),
            "short_by": int(needed) - int(available),
        },
    )


async def afford(session: AsyncSession, user_id: uuid.UUID, needed: int, message: str) -> None:
    """Refuse, with the numbers, before work the balance cannot pay for."""
    if int(needed) <= 0:
        return
    available, _, _ = await Ledger(session).balance(user_id)
    if needed > available:
        raise short_of_credits(message, needed, available)


async def held(session: AsyncSession, job_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these jobs already have credits held (or spent) against them."""
    if not job_ids:
        return set()
    rows = await session.scalars(
        select(LedgerEntry.job_id).where(
            LedgerEntry.kind == "reserve", LedgerEntry.job_id.in_(job_ids)
        )
    )
    return {r for r in rows if r is not None}


async def voice_job(queue: Queue, project: Project) -> uuid.UUID | None:
    """The draft's narration job, for the lanes that speak at draft time — the same job on
    every call, since enqueuing is idempotent. The job that speaks, which holds what it costs
    and queues the one that puts the track together (`stages.speak_lines`)."""
    if not spec(project.recipe).voices_at_draft:
        return None
    return await queue.enqueue(
        Stage.SPEAK,
        {"plan_id": str(project.current_plan_id), "language": project.language},
        project=project.id,
    )


async def hold_voice(
    session: AsyncSession, user_id: uuid.UUID, total_ms: int, voice: str | None
) -> LedgerEntry | None:
    """Hold the price of speaking `total_ms` in this voice, or refuse with the shortfall;
    nothing at all when there is nothing to speak.

    A voice is spoken in the request that asks for it, so it is charged in that request: held
    here, booked when the track exists, let go if it does not. `total_ms` is the speech that
    will actually be made (`dubtrack.unspoken_ms`), so placing lines already spoken is free.
    """
    if total_ms <= 0:
        return None
    price = voice_price(total_ms, voice)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user_id)
    if price > available:
        raise short_of_credits("not enough credits to voice this", price, available)
    #: No job to read it from: the voice is spoken in this request, so the hold says so.
    return await ledger.reserve(user_id, price, reason="speech")


async def queue_and_hold(session: AsyncSession, scene: Scene, user: User) -> uuid.UUID:
    """Queue one scene's generation and hold its credits, together.

    Both, or neither. Reserving without enqueuing holds money against work that will never
    run; enqueuing without reserving is invariant 4 — the failure the user then sees is a job
    that dies in a worker with nothing on screen to explain it.

    A fresh seed each time: without one the idempotency key is unchanged, the cache returns
    the same artifact, and "try again" becomes a button that visibly does nothing — which is
    worse than an error, because the user cannot tell it failed.
    """
    price = price_scene(enabled(), scene, await _language_of(session, scene))
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise short_of_credits("not enough credits for that", price, available)

    job_id = await Queue(session).enqueue(
        Stage.GENERATE,
        {"scene_id": str(scene.id), "user_id": str(user.id), "seed": uuid.uuid4().int % 10_000},
        # So the hold this takes can be found again if the project is deleted.
        project=await project_of(session, scene),
    )
    await ledger.reserve(user.id, price, job_id=job_id)
    return job_id


async def project_of(session: AsyncSession, scene: Scene) -> uuid.UUID | None:
    """Which project a scene belongs to, through its plan."""
    found: uuid.UUID | None = await session.scalar(
        select(PlanRow.project_id).where(PlanRow.id == scene.plan_id)
    )
    return found


async def _language_of(session: AsyncSession, scene: Scene) -> str:
    """The plan's language, for pricing.

    Fetched explicitly rather than through `scene.plan`. That relationship is lazy, and a lazy
    load in async SQLAlchemy raises `MissingGreenlet` rather than quietly issuing a query — so
    reaching through it here looked like a free attribute access and was a 500.
    """
    language: str | None = await session.scalar(
        select(PlanRow.content["language"].astext).where(PlanRow.id == scene.plan_id)
    )
    return language or "en"
