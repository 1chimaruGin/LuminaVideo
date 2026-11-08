"""Create → Trends: one photo in, five seconds of a trend that is rising now, out.

The trends themselves are data (`intelligence.trends.TRENDS`), added and retired as they rise and
fade — a trend lasts one to three weeks. Each clip is one scene made by the premium video model
from the photo, the same job the old Generate tool used; this router is open while the rest of
Generate stays paused (`api.routers.generate._shared._open`).
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.routers.generate._shared import EFFECT_MAX_MS, _asset, _effect_ms, _effect_price
from lumina.api.schemas import CreationOut
from lumina.db.models import Scene
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, SceneState, Tier
from lumina.intelligence.trends import TRENDS
from lumina.queue import Queue
from lumina.state.ledger import Ledger
from lumina.state.projects import new_project

router = APIRouter(prefix="/trends", tags=["trends"])

#: Every trend clip is five seconds.
TREND_MS = 5_000
#: "Copy a trend" (8 Nov 2026, the creator's idea): they bring the trend video they want and
#: one photo, and Kling motion control makes the person in the photo do what the video does —
#: any trend, the week it rises, with no preset of ours. Up to ten seconds of their video.
MOVES = "moves"


class TrendOut(BaseModel):
    id: str
    name: str
    photos: int
    #: What the creator may say in their own words (the new outfit), and the default.
    asks: str
    price: int
    #: The creator also gives a video: the trend they want, whose moves the photo copies.
    #: Its price is then for the longest video taken; the clip runs as long as theirs.
    video: bool = False


class TrendIn(BaseModel):
    picture_asset_id: uuid.UUID
    #: The creator's word that the face in the photo is theirs, or that they may use it.
    consent: bool = False
    words: str = Field(default="", max_length=200)
    #: "Copy a trend": the trend's video, whose moves the photo copies.
    video_asset_id: uuid.UUID | None = None
    quality: Literal["standard", "premium"] = "standard"


@router.get("", response_model=list[TrendOut])
async def trends(user: CurrentUser) -> list[TrendOut]:
    return [
        TrendOut(id=t.id, name=t.name, photos=t.photos, asks=t.asks,
                 price=_effect_price(t.id, TREND_MS, None))
        for t in TRENDS.values()
    ] + [
        TrendOut(id=MOVES, name="Copy a trend", photos=1, asks="",
                 price=_effect_price(MOVES, EFFECT_MAX_MS[MOVES], None), video=True)
    ]  # fmt: skip


@router.post("/{trend_id}", response_model=CreationOut, status_code=status.HTTP_202_ACCEPTED)
async def make(
    trend_id: str, body: TrendIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """One trend clip: a project of one scene, made by one job under one hold."""
    if trend_id == MOVES:
        return await _moves(body, session, user, channel)
    trend = TRENDS.get(trend_id)
    if trend is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such trend")
    if not body.consent:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "confirm the faces are yours, or that you have permission"
        )
    photo = await _asset(session, body.picture_asset_id, AssetKind.IMAGE, "a photo")
    price = _effect_price(trend.id, TREND_MS, None, body.quality)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)
    language = channel.language or "en"
    project, plan = await new_project(
        session, channel.id, trend.name, language, Aspect.VERTICAL, trend.id
    )
    plan.content = {**plan.content, "quality": body.quality}
    scene = Scene(
        plan_id=plan.id,
        index=0,
        prompt=trend.prompt_for(body.words),
        #: The creator's own words (the new outfit), for the clip's last picture.
        script_line=" ".join(body.words.split())[:200],
        caption="",
        duration_ms=TREND_MS,
        tier=Tier.PREMIUM_VIDEO.value,
        state=SceneState.PREVIEW_READY.value,
        preview_asset_id=photo.id,
        ref_asset_ids=[str(photo.id)],
    )
    session.add(scene)
    await session.flush()
    job_id = await Queue(session).enqueue(
        Stage.GENERATE,
        {"scene_id": str(scene.id), "user_id": str(user.id), "language": language},
        project=project.id,
    )
    await ledger.reserve(user.id, Cents(price), job_id=job_id)
    await session.commit()
    return CreationOut(project_id=project.id, scene_id=scene.id, job_id=job_id, price=price)


async def _moves(
    body: TrendIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """ "Copy a trend": the photo does what the creator's trend video does, as long as it runs
    (up to ten seconds), by motion control — one scene, one job, one hold."""
    if not body.consent:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "confirm the faces are yours, or that you have permission"
        )
    who = await _asset(session, body.picture_asset_id, AssetKind.IMAGE, "a photo")
    moves = await _asset(session, body.video_asset_id, AssetKind.VIDEO, "the trend video")
    language = channel.language or "en"
    ms = _effect_ms(MOVES, moves, "", language)
    price = _effect_price(MOVES, ms, None)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)
    project, plan = await new_project(
        session, channel.id, "Copy a trend", language, Aspect.VERTICAL, MOVES
    )
    scene = Scene(
        plan_id=plan.id,
        index=0,
        prompt="",
        script_line="",
        caption="",
        duration_ms=ms,
        tier=Tier.MID_VIDEO.value,
        state=SceneState.PREVIEW_READY.value,
        preview_asset_id=who.id,
        ref_asset_ids=[str(who.id), str(moves.id)],
    )
    session.add(scene)
    await session.flush()
    job_id = await Queue(session).enqueue(
        Stage.GENERATE,
        {"scene_id": str(scene.id), "user_id": str(user.id), "language": language},
        project=project.id,
    )
    await ledger.reserve(user.id, Cents(price), job_id=job_id)
    await session.commit()
    return CreationOut(project_id=project.id, scene_id=scene.id, job_id=job_id, price=price)
