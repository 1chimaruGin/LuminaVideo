"""Balance and quotes.

Reads the ledger; never mutates a balance. Every credit movement happens inside the stage
that caused it, so that the reservation and the work commit together.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import case, func, select

from lumina.api.deps import CurrentUser, LedgerDep, Session, owned_project
from lumina.api.schemas import BalanceOut, LedgerEntryOut, MonthOut, QuoteOut, TariffOut
from lumina.db.models import Episode, Job, LedgerEntry, Project, Sample, Show
from lumina.domain.ledger import EntryKind
from lumina.domain.voice import Quality
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import pricing, recap
from lumina.intelligence.pricing import price_plan

router = APIRouter(prefix="/credits", tags=["credits"])


@router.get("", response_model=BalanceOut)
async def balance(user: CurrentUser, ledger: LedgerDep) -> BalanceOut:
    available, reserved, committed = await ledger.balance(user.id)
    return BalanceOut(available=int(available), reserved=int(reserved), committed=int(committed))


@router.get("/tariff", response_model=TariffOut)
async def tariff() -> TariffOut:
    """What everything costs. Public: it is the pricing page."""
    return TariffOut(
        included_minutes=pricing.INCLUDED_MS // 60_000,
        listen_per_minute=int(pricing.LISTEN_PER_MINUTE),
        translate_per_minute=int(pricing.TRANSLATE_PER_MINUTE),
        voice_per_minute=int(pricing.VOICE_PER_MINUTE[Quality.BASIC]),
        voice_standard_per_minute=int(pricing.VOICE_PER_MINUTE[Quality.STANDARD]),
        voice_premium_per_minute=int(pricing.VOICE_PER_MINUTE[Quality.PREMIUM]),
        export_minimum=int(pricing.EXPORT),
        export_per_minute=int(pricing.EXPORT_PER_MINUTE),
        find_moments=int(pricing.FIND_MOMENTS),
        write_script=int(pricing.WRITE_SCRIPT),
        recap_per_minute=int(pricing.RECAP_PER_MINUTE),
        recap_watch_per_minute=int(pricing.RECAP_WATCH_PER_MINUTE),
        can_watch=recap.can_watch(),
        draft=int(pricing.DRAFT),
        scene_finish=int(pricing.SCENE_FINISH),
        scene_finish_premium=int(pricing.SCENE_FINISH_PREMIUM),
        restyle=int(pricing.restyle_price(enabled())),
    )


@router.get("/history", response_model=list[LedgerEntryOut])
async def history(
    session: Session, user: CurrentUser, limit: Annotated[int, Query(ge=1)] = 50
) -> list[LedgerEntryOut]:
    """Every credit movement, newest first, each with what it was for.

    Worth showing in full rather than as a net figure per day: a reserve that was refunded
    because a provider failed is a different story from one that was committed, and a user
    looking at their balance after a bad run needs to be able to see which happened.
    """
    rows = list(
        await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.user_id == user.id)
            .order_by(LedgerEntry.created_at.desc())
            .limit(min(limit, 200))
        )
    )
    return await _described(session, rows)


@router.get("/month", response_model=MonthOut)
async def month(session: Session, user: CurrentUser, since: datetime) -> MonthOut:
    """Used and received since `since`, over every entry — not only the page of history shown.

    The Studio sends the start of the month where the creator is, so "this month" is theirs.
    """
    used, received = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (LedgerEntry.kind == EntryKind.RESERVE, LedgerEntry.amount),
                            (LedgerEntry.kind == EntryKind.REFUND, -LedgerEntry.amount),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case((LedgerEntry.kind == EntryKind.GRANT, LedgerEntry.amount), else_=0)
                    ),
                    0,
                ),
            ).where(LedgerEntry.user_id == user.id, LedgerEntry.created_at >= since)
        )
    ).one()
    return MonthOut(used=max(0, int(used)), received=int(received))


def _step(job: Job) -> str:
    """`series.board` for a Series step, else the stage: what the Studio words the row by."""
    if job.stage == "series":
        return f"series.{(job.payload or {}).get('step') or ''}"
    return job.stage


async def _described(session: Session, rows: list[LedgerEntry]) -> list[LedgerEntryOut]:
    """Each entry with what the work was and which video it was for, read from its job.

    A commit or a refund carries the hold it settles; the hold carries the job. Batched: one
    query per kind of thing named, however long the page.
    """
    unsettled = {r.reserve_entry_id for r in rows if r.reserve_entry_id and not r.job_id}
    holds: dict[uuid.UUID, LedgerEntry] = (
        {
            h.id: h
            for h in await session.scalars(select(LedgerEntry).where(LedgerEntry.id.in_(unsettled)))
        }
        if unsettled
        else {}
    )

    def job_of(r: LedgerEntry) -> uuid.UUID | None:
        if r.job_id:
            return r.job_id
        hold = holds.get(r.reserve_entry_id) if r.reserve_entry_id else None
        return hold.job_id if hold else None

    wanted = {j for r in rows if (j := job_of(r))}
    jobs: dict[uuid.UUID, Job] = (
        {j.id: j for j in await session.scalars(select(Job).where(Job.id.in_(wanted)))}
        if wanted
        else {}
    )

    def ids(key: str) -> set[uuid.UUID]:
        found: set[uuid.UUID] = set()
        for j in jobs.values():
            raw = (j.payload or {}).get(key)
            if raw:
                try:
                    found.add(uuid.UUID(str(raw)))
                except ValueError:
                    continue
        return found

    async def names(column: Any, key: Any, among: set[uuid.UUID]) -> dict[str, str]:
        if not among:
            return {}
        got = await session.execute(select(key, column).where(key.in_(among)))
        return {str(k): v for k, v in got.all() if v}

    episodes = await names(
        func.coalesce(func.nullif(Episode.title, ""), Episode.topic), Episode.id, ids("episode_id")
    )
    shows = await names(Show.name, Show.id, ids("show_id"))
    samples = await names(Sample.name, Sample.id, ids("sample_id"))
    projects = await names(
        Project.title, Project.id, {j.project_id for j in jobs.values() if j.project_id}
    )

    out: list[LedgerEntryOut] = []
    for r in rows:
        job = jobs.get(jid) if (jid := job_of(r)) else None
        about: str | None = None
        if job is not None:
            pay = job.payload or {}
            about = (
                episodes.get(str(pay.get("episode_id")))
                or shows.get(str(pay.get("show_id")))
                or samples.get(str(pay.get("sample_id")))
                or (projects.get(str(job.project_id)) if job.project_id else None)
            )
        out.append(
            LedgerEntryOut(
                id=r.id,
                kind=r.kind,
                amount=r.amount,
                reason=r.reason,
                created_at=r.created_at,
                step=_step(job) if job is not None else None,
                about=about,
            )
        )
    return out


@router.get("/quote/{project_id}", response_model=QuoteOut)
async def quote(project_id: uuid.UUID, session: Session, user: CurrentUser) -> QuoteOut:
    """What this plan costs at its current tiers, before anything runs.

    The same function the draft reserves against. If these were computed separately they would
    eventually disagree, and the way a user finds that out is being quoted 36 and charged 41 —
    the single worst thing a product that sells credits can do.

    Uses the estimator rather than the router: it answers "what would this cost" without
    consulting provider health or capacity and without committing to anyone. Pricing a plan
    must never have a side effect.
    """
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")

    priced = await price_plan(
        session,
        enabled(),
        project.current_plan_id,
        project.language,
        project.recipe,
    )
    return QuoteOut(credits=int(priced.total), per_scene=priced.per_scene)
