"""Talking avatar: a presenter says the creator's words on camera."""

from __future__ import annotations

from fastapi import HTTPException, status

from lumina.api import holds
from lumina.api.deps import (
    CurrentChannel,
    CurrentUser,
    Session,
    usable_voice,
)
from lumina.api.routers.generate._shared import (
    _picture,
    _talking,
    log,
    router,
)
from lumina.api.schemas import (
    CreationOut,
    ScriptQuoteOut,
    TalkingIn,
    TalkingQuoteIn,
)
from lumina.db.models import Scene
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState, Tier
from lumina.execution import speak
from lumina.queue import Queue
from lumina.state.ledger import Ledger
from lumina.state.projects import new_project


@router.post("/talking/quote", response_model=ScriptQuoteOut)
async def talking_quote(body: TalkingQuoteIn, channel: CurrentChannel) -> ScriptQuoteOut:
    _, ms, price = _talking(body.words, channel.language, body.voice_id, body.language)
    return ScriptQuoteOut(lines=1, seconds=round(ms / 1000), price=price)


@router.post("/talking", response_model=CreationOut, status_code=status.HTTP_202_ACCEPTED)
async def talking_avatar(
    body: TalkingIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """A portrait says the creator's words. One scene: the words are spoken in the chosen
    voice, then the portrait is lip-synced to that speech — one job, one hold, so a failure
    anywhere refunds the whole of it."""
    if not body.consent:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "confirm this is you, or that you have permission"
        )
    portrait = await _picture(session, body.portrait_asset_id, user)
    language, ms, price = _talking(body.words, channel.language, body.voice_id, body.language)
    await usable_voice(session, channel, language, body.voice_id)
    if not speak.can_speak(language):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "there is no voice for this language yet")
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)

    project, plan = await new_project(
        session, channel.id, body.words, language, body.aspect, "talking_avatar"
    )
    project.voice_id = body.voice_id
    words = body.words.strip()
    scene = Scene(
        plan_id=plan.id,
        index=0,
        prompt="",
        script_line=words,
        caption=words,
        duration_ms=ms,
        tier=Tier.MID_VIDEO.value,
        state=SceneState.PREVIEW_READY.value,
        preview_asset_id=portrait.id,
        ref_asset_ids=[str(portrait.id)],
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
    log.info("generate.talking", project=str(project.id), ms=ms, price=price)
    return CreationOut(project_id=project.id, scene_id=scene.id, job_id=job_id, price=price)
