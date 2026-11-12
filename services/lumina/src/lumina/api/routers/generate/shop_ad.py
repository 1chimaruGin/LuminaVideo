"""Shop ad: product photos become a short spoken ad."""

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
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
    CreationOut,
    ShopAdIn,
)
from lumina.db.models import Scene
from lumina.domain.plan import Recipe, SceneState, Tier
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import (
    restyle_price,
    voice_at_draft,
)
from lumina.state.ledger import Ledger
from lumina.state.projects import new_project

#: The longest an ad's line stays on screen. Ads move: a shot held longer than this reads as
#: a slideshow, and it keeps a 30-second ad's narration inside its first minute of voice.
AD_SHOT_MAX_MS = 6_000


def _ad_price(seconds: int, voice: str | None) -> tuple[int, int]:
    """Shots, and what drafting them holds: the storyboard, each product shot redrawn, and
    the narration — the three lines `price_plan` quotes when the storyboard is drafted."""
    shots = makers.AD_LINES[seconds]
    price = shots * int(restyle_price(enabled())) + int(
        voice_at_draft(Recipe.EXPLAINER.value, shots * AD_SHOT_MAX_MS, voice)
    )
    return shots, price


@router.get("/ad/price", response_model=AdPriceOut)
async def ad_price(seconds: int = 15, voice: str | None = None) -> AdPriceOut:
    if seconds not in makers.AD_LINES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "an ad is 15 or 30 seconds")
    shots, price = _ad_price(seconds, voice)
    return AdPriceOut(shots=shots, price=price)


@router.post("/ad", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def shop_ad(
    body: ShopAdIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """A shop's ad from its product photos: Lumina writes the lines, one shot per line, and
    each shot is the creator's own product redrawn in the style they chose.

    Like a script, it lands on the storyboard: nothing is drawn until it is drafted there,
    for `price`, and each shot can be checked before any is paid for as motion.
    """
    photos = [await _picture(session, pid, user) for pid in body.photo_asset_ids]
    shots, price = _ad_price(body.seconds, body.voice_id)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)

    language = channel.language or "my"
    await usable_voice(session, channel, language, body.voice_id)
    pack = get_pack(language)
    #: What can be read aloud in one shot's share of the ad, at the language's own pace.
    budget = int(pack.typography.cps * body.seconds / shots)
    lines = await makers.ad_lines(body.product, body.offer, language, body.seconds, budget)
    project, plan = await new_project(
        session, channel.id, body.product, language, "9:16", "shop_ad"
    )
    project.voice_id = body.voice_id
    for i, line in enumerate(lines[:shots]):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt=makers.ad_shot(body.style, i),
                script_line=line,
                caption=line,
                duration_ms=min(AD_SHOT_MAX_MS, max(1_500, pack.caption_duration_ms(line))),
                tier=Tier.IMAGE_MOTION.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[str(photos[i % len(photos)].id)],
            )
        )
    await session.commit()
    log.info("generate.ad", project=str(project.id), shots=shots, style=body.style)
    return CreationOut(project_id=project.id, price=price)
