"""What finishing a scene costs the creator: the tariff, never below what it costs us."""

from __future__ import annotations

import uuid

from lumina.db.models import Scene
from lumina.domain.plan import SceneState, Tier
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.providers.fal import FalProvider
from lumina.intelligence.pricing import SCENE_FINISH, SCENE_FINISH_PREMIUM, price_scene


def scene(tier: Tier, ms: int = 5000) -> Scene:
    return Scene(
        id=uuid.uuid4(),
        plan_id=uuid.uuid4(),
        index=0,
        prompt="tea",
        script_line="",
        duration_ms=ms,
        tier=tier.value,
        state=SceneState.PREVIEW_READY.value,
        ref_asset_ids=[],
    )


def test_the_standard_finish_is_the_published_price() -> None:
    fal = [FalProvider(api_key="k")]
    assert price_scene(fal, scene(Tier.MID_VIDEO), "my") == SCENE_FINISH == 15


def test_the_premium_finish_is_priced_as_one() -> None:
    fal = [FalProvider(api_key="k")]
    assert price_scene(fal, scene(Tier.PREMIUM_VIDEO), "my") == SCENE_FINISH_PREMIUM == 60


def test_a_scene_is_never_priced_below_what_it_costs_us() -> None:
    """A vendor reprice must show up as a higher price, not as a loss on every scene."""
    pricey = FakeProvider(cost_per_second_cents=8)  # 40¢ for five seconds
    assert price_scene([pricey], scene(Tier.MID_VIDEO), "my") == 60
