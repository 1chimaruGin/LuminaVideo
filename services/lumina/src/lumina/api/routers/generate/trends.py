"""Trend clips and effects made from one photo."""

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
    EDITS,
    EFFECT_FLOOR,
    EFFECT_MAX_MS,
    NEEDS_CONSENT,
    _asset,
    _effect_ms,
    _effect_price,
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
    CreationOut,
    EffectIn,
    VideoQuality,
)
from lumina.db.models import Asset, Scene
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState, Tier
from lumina.execution import speak
from lumina.intelligence.languages import detect
from lumina.intelligence.trends import TRENDS
from lumina.queue import Queue
from lumina.state.ledger import Ledger
from lumina.state.projects import new_project


@router.get("/effect/price", response_model=AdPriceOut)
async def effect_price(
    effect: str,
    session: Session,
    channel: CurrentChannel,
    video: uuid.UUID | None = None,
    words: str = "",
    voice: str | None = None,
    quality: VideoQuality = "standard",
) -> AdPriceOut:
    """What an effect will hold, from the same inputs it will be made from."""
    if effect not in {*EDITS, *EFFECT_FLOOR, *TRENDS}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "no such effect")
    clip = await session.get(Asset, video) if video else None
    language = detect(words) or channel.language or "my"
    ms = _effect_ms(effect, clip, words, language)
    return AdPriceOut(shots=1, price=_effect_price(effect, ms, voice, quality))


@router.post("/effect", response_model=CreationOut, status_code=status.HTTP_202_ACCEPTED)
async def effect(
    body: EffectIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """A trend: one scene, made by one job under one hold, like Photo to video.

    Pictures (an action figure, an anime redraw, a studio product shot, a face swap) land as
    the scene's still and can then be moved; videos (a dance, a lip sync) land finished.
    """
    e = body.effect
    if e in NEEDS_CONSENT and not body.consent:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "confirm the faces are yours, or that you have permission"
        )
    language = channel.language or "my"
    refs: list[Asset] = []
    ms, tier, state, preview, prompt, words = (
        5_000,
        Tier.IMAGE_MOTION,
        SceneState.DRAFT,
        None,
        "",
        "",
    )
    if e in TRENDS:
        trend = TRENDS[e]
        refs = [await _asset(session, body.picture_asset_id, AssetKind.IMAGE, "a photo")]
        if trend.photos > 1:
            refs.append(
                await _asset(session, body.face_asset_id, AssetKind.IMAGE, "the second photo")
            )
        #: Five seconds of real-looking video from the photo, by the premium video model.
        tier, state, preview, prompt = (
            Tier.PREMIUM_VIDEO,
            SceneState.PREVIEW_READY,
            refs[0].id,
            trend.prompt_for(body.words),
        )
    elif e in EDITS:
        refs = [await _asset(session, body.picture_asset_id, AssetKind.IMAGE, "a photo")]
        prompt = EDITS[e]
    elif e == "face_swap":
        refs = [
            await _asset(session, body.picture_asset_id, AssetKind.IMAGE, "the picture"),
            await _asset(session, body.face_asset_id, AssetKind.IMAGE, "a photo of the face"),
        ]
    elif e == "dance":
        who = await _asset(session, body.picture_asset_id, AssetKind.IMAGE, "a photo")
        moves = await _asset(session, body.video_asset_id, AssetKind.VIDEO, "the dance video")
        ms = _effect_ms(e, moves, "", language)
        refs, tier, state, preview = [who, moves], Tier.MID_VIDEO, SceneState.PREVIEW_READY, who.id
    else:  # lipsync
        video = await _asset(session, body.video_asset_id, AssetKind.VIDEO, "a video")
        words = body.words.strip()
        if not words:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "write what they say")
        language = detect(words) or language
        if not speak.can_speak(language):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "there is no voice for this language yet"
            )
        ms = _effect_ms(e, None, words, language)
        if ms > EFFECT_MAX_MS["lipsync"]:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "keep it to about thirty seconds")
        refs, tier, state = [video], Tier.MID_VIDEO, SceneState.PREVIEW_READY

    price = _effect_price(e, ms, body.voice_id, body.quality)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)
    project, plan = await new_project(
        session, channel.id, EFFECT_TITLES[e], language, body.aspect, e
    )
    project.voice_id = body.voice_id
    plan.content = {**plan.content, "quality": body.quality}
    scene = Scene(
        plan_id=plan.id,
        index=0,
        prompt=prompt,
        script_line=words,
        caption=words,
        duration_ms=ms,
        tier=tier.value,
        state=state.value,
        preview_asset_id=preview,
        ref_asset_ids=[str(a.id) for a in refs],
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
    log.info("generate.effect", project=str(project.id), effect=e, price=price)
    return CreationOut(project_id=project.id, scene_id=scene.id, job_id=job_id, price=price)


EFFECT_TITLES = {
    **{t.id: t.name for t in TRENDS.values()},
    "figure": "Action figure",
    "anime": "Anime edit",
    "product_photo": "Product photo",
    "face_swap": "Face swap",
    "dance": "Photo dance",
    "lipsync": "Lip sync",
}
