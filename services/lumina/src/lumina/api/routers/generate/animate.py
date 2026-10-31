"""Animate it all: every still scene of a video made to move."""

from __future__ import annotations

import uuid

from fastapi import status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import (
    CurrentUser,
    Session,
    owned_project,
)
from lumina.api.routers.generate._shared import (
    _magic_price,
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
)
from lumina.db.models import Asset, Project, Scene
from lumina.domain.assets import AssetKind
from lumina.domain.plan import SceneState, Tier
from lumina.state.ledger import Ledger


async def _stills(session: Session, project: Project) -> list[Scene]:
    """The scenes still pictures that could move: drawn, idle, and not moving already."""
    if project.current_plan_id is None:
        return []
    rows = await session.scalars(
        select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
    )
    out: list[Scene] = []
    for scene in rows:
        if scene.state != SceneState.PREVIEW_READY.value or scene.final_asset_id is not None:
            continue
        still = await session.get(Asset, scene.preview_asset_id) if scene.preview_asset_id else None
        if still is not None and still.kind == AssetKind.IMAGE.value:
            out.append(scene)
    return out


@router.get("/animate/{project_id}/price", response_model=AdPriceOut)
async def animate_price(project_id: uuid.UUID, session: Session, user: CurrentUser) -> AdPriceOut:
    """What moving every still scene would hold — each priced as its own Move."""
    project = await owned_project(session, project_id, user)
    stills = await _stills(session, project)
    return AdPriceOut(
        shots=len(stills), price=sum(_magic_price("move", x, project, None) for x in stills)
    )


@router.post(
    "/animate/{project_id}", response_model=AdPriceOut, status_code=status.HTTP_202_ACCEPTED
)
async def animate(project_id: uuid.UUID, session: Session, user: CurrentUser) -> AdPriceOut:
    """Move every still scene at once: one job and one hold per scene, as Move makes them, and
    refused whole — before anything is queued — when the balance does not cover them all."""
    project = await owned_project(session, project_id, user)
    stills = await _stills(session, project)
    price = sum(_magic_price("move", x, project, None) for x in stills)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to move every scene", price, available)
    for scene in stills:
        scene.tier = Tier.MID_VIDEO.value
        scene.before_asset_id, scene.magic = None, None
        await session.flush()
        await holds.queue_and_hold(session, scene, user)
        #: Working from the moment it is asked for, not from when a worker reaches it.
        scene.state = SceneState.UPGRADING.value
    await session.commit()
    log.info("generate.animate", project=str(project.id), scenes=len(stills), price=price)
    return AdPriceOut(shots=len(stills), price=price)
