"""Balance and quotes.

Reads the ledger; never mutates a balance. Every credit movement happens inside the stage
that caused it, so that the reservation and the work commit together.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from lumina.api.deps import CurrentUser, LedgerDep, Session, owned_project
from lumina.api.schemas import BalanceOut, LedgerEntryOut, QuoteOut, TariffOut
from lumina.db.models import LedgerEntry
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
) -> list[LedgerEntry]:
    """Every credit movement, newest first.

    Worth showing in full rather than as a net figure per day: a reserve that was refunded
    because a provider failed is a different story from one that was committed, and a user
    looking at their balance after a bad run needs to be able to see which happened.
    """
    rows = await session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.user_id == user.id)
        .order_by(LedgerEntry.created_at.desc())
        .limit(min(limit, 200))
    )
    return list(rows)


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
