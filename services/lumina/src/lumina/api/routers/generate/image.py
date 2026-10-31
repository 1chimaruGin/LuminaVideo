"""AI image: a picture from a description."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status

from lumina.api import holds
from lumina.api.deps import (
    CurrentChannel,
    CurrentUser,
    Session,
)
from lumina.api.routers.generate._shared import (
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
    CreationOut,
    ImageIn,
)
from lumina.db.models import Scene
from lumina.domain.jobs import Stage
from lumina.domain.plan import Aspect, SceneState, Tier
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.pricing import (
    image_price,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger
from lumina.state.projects import new_project


@router.get("/image/price", response_model=AdPriceOut)
async def image_price_of(count: int = 2, aspect: str = "9:16") -> AdPriceOut:
    if count not in (1, 2, 4) or aspect not in {a.value for a in Aspect}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "one, two or four pictures, in a shape")
    return AdPriceOut(shots=count, price=count * int(image_price(enabled(), Aspect(aspect))))


@router.post("/image", response_model=CreationOut, status_code=status.HTTP_202_ACCEPTED)
async def ai_image(
    body: ImageIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Pictures from a description: one still scene per picture, each queued with its own
    hold, so one that fails refunds itself and leaves the others."""
    each = image_price(enabled(), Aspect(body.aspect))
    price = body.count * int(each)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)
    project, plan = await new_project(
        session,
        channel.id,
        body.prompt,
        channel.language or "en",
        body.aspect,
        "ai_image",
    )
    prompt = f"{makers.IMAGE_STYLES[body.style]}. {body.prompt.strip()}"
    queue = Queue(session)
    first: uuid.UUID | None = None
    for i in range(body.count):
        scene = Scene(
            plan_id=plan.id,
            index=i,
            prompt=prompt,
            script_line="",
            caption="",
            duration_ms=3_000,
            tier=Tier.IMAGE_MOTION.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
        session.add(scene)
        await session.flush()
        first = first or scene.id
        # A fresh seed each, so four pictures of one description are four choices, and asking
        # again with the same words makes new ones rather than finding the last in the cache.
        job = await queue.enqueue(
            Stage.GENERATE,
            {"scene_id": str(scene.id), "user_id": str(user.id), "seed": uuid.uuid4().int % 10**9},
            project=project.id,
        )
        await ledger.reserve(user.id, each, job_id=job)
    await session.commit()
    log.info("generate.image", project=str(project.id), count=body.count, style=body.style)
    return CreationOut(project_id=project.id, scene_id=first, price=price)
