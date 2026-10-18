"""What a plan's scenes cost, in one place.

`/credits/quote` shows a number and `/projects/{id}/draft` reserves one. If those two are
computed by separate code they will eventually disagree, and the way a user finds out is
being quoted 36 and charged 41 — which is the single worst thing a product that sells credits
can do.

So both call this. It is the estimator's capability filter and cost sort, applied to the
scenes as they are stored, and it never has a side effect.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Scene
from lumina.domain.jobs import Stage, stages_for
from lumina.domain.money import ZERO, Cents
from lumina.domain.plan import VOICED_ON_REQUEST, Recipe, Tier
from lumina.execution.providers import GenJob, Provider
from lumina.intelligence.estimator import SCENE_MODALITY, cheapest

#: The tariff. Flat per step, in credits (cents), and the same numbers the pricing page
#: shows — "cost before every action" only means something if the number is the one that
#: was promised. Set from cost-of-goods times roughly three and rounded; every job still
#: records what it actually cost (`actual_cents`), which is what to watch when a provider
#: reprices.
DRAFT = Cents(4)  #: the whole storyboard, drafted cheaply, once
SCENE_FINISH = Cents(15)  #: one scene finished at a paid tier
EXPORT = Cents(2)  #: one finished video, in one shape
VOICE_PER_MINUTE = Cents(10)  #: narration or dub, per started minute of speech


def voice_price(total_ms: int) -> Cents:
    """What narrating or dubbing `total_ms` of speech costs: per started minute, never zero."""
    minutes = max(1, -(-max(0, total_ms) // 60_000))
    return Cents(minutes * int(VOICE_PER_MINUTE))


@dataclass(frozen=True, slots=True)
class Quote:
    """What a plan costs at its current tiers."""

    #: (scene id, cents), in scene order. Per scene rather than a total alone because the
    #: reservation is made per scene — a failure refunds one scene's hold, not the whole plan.
    lines: list[tuple[uuid.UUID, Cents]]
    #: The narration a draft will speak, for the lanes that speak at draft time. Held against
    #: the voice job rather than a scene, so it is its own line.
    voice: Cents = ZERO

    @property
    def total(self) -> Cents:
        return Cents(sum(int(c) for _, c in self.lines) + int(self.voice))

    @property
    def per_scene(self) -> list[int]:
        return [int(c) for _, c in self.lines]


def price_scene(providers: list[Provider], scene: Scene, language: str) -> Cents:
    """What finishing this one scene costs the creator: the tariff, not the provider's price.

    The provider's estimate is still computed and must still find a capable provider — a
    scene nobody can make is refused here, before any money moves — but what is charged is
    the flat scene price the page promises.
    """
    provider_cost(providers, scene, language)
    return SCENE_FINISH


def provider_cost(providers: list[Provider], scene: Scene, language: str) -> Cents:
    """What the cheapest capable provider would charge *us* for this scene."""
    tier = Tier(scene.tier)
    job = GenJob(
        scene_id=scene.id,  # type: ignore[arg-type]
        modality=SCENE_MODALITY[tier],
        tier=tier,
        prompt=scene.prompt,
        language=language,
        duration_ms=scene.duration_ms,
    )
    return cheapest(providers, job)[1]


async def price_plan(
    session: AsyncSession,
    providers: list[Provider],
    plan_id: uuid.UUID,
    language: str,
    recipe: str = "explainer",
) -> Quote:
    """Price every scene in a plan, in order.

    A lane that does not generate costs nothing per scene. Subtitles and Clip keep the
    creator's own footage — no frame is drawn, no provider is called — so pricing their scenes
    as though one would be quotes ten credits for work that costs zero and never runs.

    That is not a rounding error in a product whose whole promise is "cost before every
    action": the Recipe screen would tell someone their subtitle job costs ten, and the ledger
    would then hold nothing, and the two would never agree.
    """
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index))
    )
    if Stage.GENERATE not in stages_for(recipe):
        return Quote(lines=[(s.id, Cents(0)) for s in scenes])
    #: The draft is one price for the whole storyboard, carried by the first scene that still
    #: needs a picture, so re-drafting after some scenes are made charges nothing again. Each
    #: scene must still have a provider able to draw it.
    for s in scenes:
        provider_cost(providers, s, language)
    first = next((s.id for s in scenes if not (s.preview_asset_id or s.final_asset_id)), None)
    return Quote(
        lines=[(s.id, DRAFT if s.id == first else Cents(0)) for s in scenes],
        voice=voice_at_draft(recipe, sum(s.duration_ms for s in scenes)) if first else Cents(0),
    )


def voice_at_draft(recipe: str, total_ms: int) -> Cents:
    """What the draft's own narration costs — zero for lanes that voice only when asked."""
    if Stage.VOICE not in stages_for(recipe) or Recipe(recipe) in VOICED_ON_REQUEST:
        return Cents(0)
    return voice_price(total_ms)
