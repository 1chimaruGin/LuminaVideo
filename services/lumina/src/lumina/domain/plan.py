"""The Plan is a user-editable artifact, not hidden reasoning (invariant 5).

The data model exists to make "regenerate scene 4 without touching 1-3" trivial. Every scene
carries its own state and its own assets; nothing about a scene is stored on the plan.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from lumina.domain.ids import AssetId, PlanId, SceneId

#: Recipes and every fact about them are defined once, in `domain.recipes` — ask
#: `spec(recipe)`. The name stays importable from here because much of the code has always
#: imported it from this module.
from lumina.domain.recipes import Recipe as Recipe


class Tier(StrEnum):
    """Routing tier. Drives cost by roughly 60x — see the cost model in DEVELOPMENT.md."""

    STOCK = "stock"  # existing footage + TTS + captions
    IMAGE_MOTION = "image_motion"  # DEFAULT: stills + programmatic motion
    BUDGET_VIDEO = "budget_video"
    MID_VIDEO = "mid_video"
    PREMIUM_VIDEO = "premium_video"  # metered upsell, chosen per scene


#: The tier every scene starts at. Premium generation is never implicit.
DEFAULT_TIER = Tier.IMAGE_MOTION

#: Tiers that count as a "preview". Anything above is a paid upgrade.
PREVIEW_TIERS = frozenset({Tier.STOCK, Tier.IMAGE_MOTION})


class SceneState(StrEnum):
    DRAFT = "draft"
    PREVIEWING = "previewing"
    PREVIEW_READY = "preview_ready"
    UPGRADING = "upgrading"
    FINAL = "final"
    FAILED = "failed"


#: Legal transitions. A failed upgrade returns to PREVIEW_READY rather than FAILED: the
#: preview asset still exists, so the user can still watch their video while we retry.
SCENE_TRANSITIONS: dict[SceneState, frozenset[SceneState]] = {
    SceneState.DRAFT: frozenset({SceneState.PREVIEWING}),
    SceneState.PREVIEWING: frozenset({SceneState.PREVIEW_READY, SceneState.FAILED}),
    SceneState.PREVIEW_READY: frozenset({SceneState.PREVIEWING, SceneState.UPGRADING}),
    SceneState.UPGRADING: frozenset({SceneState.FINAL, SceneState.PREVIEW_READY}),
    SceneState.FINAL: frozenset({SceneState.UPGRADING, SceneState.PREVIEWING}),
    SceneState.FAILED: frozenset({SceneState.PREVIEWING, SceneState.UPGRADING}),
}


class IllegalTransitionError(ValueError):
    def __init__(self, frm: SceneState, to: SceneState) -> None:
        super().__init__(f"scene cannot move {frm.value} -> {to.value}")
        self.frm = frm
        self.to = to


def assert_transition(frm: SceneState, to: SceneState) -> None:
    if to not in SCENE_TRANSITIONS[frm]:
        raise IllegalTransitionError(frm, to)


class Scene(BaseModel):
    """One shot.

    `preview_asset_id` and `final_asset_id` are separate fields on purpose. A final never
    overwrites a preview — keeping both is what makes "revert" possible.
    """

    id: SceneId
    index: int = Field(ge=0)

    prompt: str
    script_line: str
    duration_ms: int = Field(gt=0, le=60_000)
    ref_asset_ids: list[AssetId] = Field(default_factory=list)

    tier: Tier = DEFAULT_TIER
    state: SceneState = SceneState.DRAFT

    preview_asset_id: AssetId | None = None
    final_asset_id: AssetId | None = None
    vo_asset_id: AssetId | None = None
    caption: str | None = None

    #: Set when generation fails, cleared on the next successful attempt.
    error: str | None = None

    @property
    def visible_asset_id(self) -> AssetId | None:
        """What the player shows: the final if we have one, else the preview."""
        return self.final_asset_id or self.preview_asset_id

    @property
    def is_upgradable(self) -> bool:
        return self.state is SceneState.PREVIEW_READY and self.tier in PREVIEW_TIERS


class Aspect(StrEnum):
    VERTICAL = "9:16"
    SQUARE = "1:1"
    WIDE = "16:9"


class Plan(BaseModel):
    """Typed and versioned. Stored as JSONB, validated by this model on read and write."""

    id: PlanId
    version: int = Field(ge=1)
    recipe: Recipe
    language: str = Field(description="BCP-47 tag; selects the LanguagePack")
    title: str
    summary: str = Field(description="The one plain sentence shown on the Recipe screen")
    aspects: list[Aspect] = Field(default_factory=lambda: [Aspect.VERTICAL])
    scenes: list[Scene]

    @model_validator(mode="after")
    def _scene_indices_are_dense(self) -> Plan:
        expected = list(range(len(self.scenes)))
        actual = [s.index for s in self.scenes]
        if actual != expected:
            raise ValueError(f"scene indices must be dense and ordered, got {actual}")
        return self

    @property
    def duration_ms(self) -> int:
        return sum(s.duration_ms for s in self.scenes)

    def scene(self, scene_id: SceneId) -> Scene:
        for s in self.scenes:
            if s.id == scene_id:
                return s
        raise KeyError(scene_id)
