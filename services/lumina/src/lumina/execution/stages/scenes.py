"""What generating a scene attaches to it: the extra prompt, the credits it holds, the asset it
gets."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from lumina.db.models import LedgerEntry, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.plan import (
    SceneState,
)
from lumina.execution.stages._shared import (
    Ctx,
)


async def _extra(ctx: Ctx, scene: Scene, trend: Any) -> dict[str, str]:
    """What a job carries beside its prompt: a trend's first picture, the place a shot shows
    when it is Myanmar — so it goes to a model that draws a longyi as a longyi — and the
    quality the creator picked, Standard or Premium."""
    out: dict[str, str] = {}
    if trend is not None and trend.frame:
        out["frame"] = trend.frame
    if trend is not None and trend.local:
        out["local"] = trend.local
    plan = await ctx.session.get(PlanRow, scene.plan_id)
    content = (plan.content if plan else None) or {}
    if str(scene.id) in content.get("local_scenes", []):
        out["local"] = "my"
    if content.get("quality") == "premium":
        out["quality"] = "premium"
    return out


async def _held(ctx: Ctx, payload: dict[str, Any]) -> LedgerEntry | None:
    """The reservation already made for this job, if there is one.

    Matched on `job_id` and filtered to reserves that have not been discharged. Without the
    discharge filter a retry of an already-committed job would find the spent hold and try to
    commit it twice, which the single-discharge index rejects — correctly, but as a database
    error rather than as the "this was already paid for" that it actually is.
    """
    job_id = payload.get("job_id")
    if not job_id:
        return None

    discharged = select(LedgerEntry.reserve_entry_id).where(
        LedgerEntry.kind.in_(("commit", "refund")),
        LedgerEntry.reserve_entry_id.is_not(None),
    )
    found: LedgerEntry | None = await ctx.session.scalar(
        select(LedgerEntry).where(
            LedgerEntry.job_id == uuid.UUID(str(job_id)),
            LedgerEntry.kind == "reserve",
            LedgerEntry.id.not_in(discharged),
        )
    )
    return found


def _attach(scene: Scene, asset_id: uuid.UUID, preview: bool) -> None:
    """Point the scene at its new artifact.

    A final never overwrites a preview — both are kept, which is what makes revert possible.
    """
    if preview:
        scene.preview_asset_id = asset_id
        scene.state = SceneState.PREVIEW_READY.value
    else:
        scene.final_asset_id = asset_id
        scene.state = SceneState.FINAL.value
    scene.error = None
