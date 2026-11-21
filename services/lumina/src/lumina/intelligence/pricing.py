"""What a plan's scenes cost, in one place.

`/credits/quote` shows a number and `/projects/{id}/draft` reserves one. If those two are
computed by separate code they will eventually disagree, and the way a user finds out is
being quoted 36 and charged 41 — which is the single worst thing a product that sells credits
can do.

So both call this. It is the estimator's capability filter and cost sort, applied to the
scenes as they are stored, and it never has a side effect.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Asset, Project, Scene
from lumina.domain.money import ZERO, Cents
from lumina.domain.plan import Aspect, Tier
from lumina.domain.recipes import RecipeSpec, spec
from lumina.domain.voice import Quality
from lumina.execution.providers import GenJob, Modality, Provider
from lumina.intelligence.estimator import cheapest, scene_modality
from lumina.platform import ai

#: The tariff, in credits (1 credit = 1 US cent). The same numbers the pricing page and the
#: Studio show — "cost before every action" only means something if the number shown is the
#: one charged.
#:
#: How they were set, so the next change starts from the same arithmetic:
#:
#:   Fixed, per month: the server (~$35 with backups), the domain (~$1.20), object storage
#:   (~$2-5 in beta); Cloudflare Pages, DNS and e-mail are free. About $40.
#:   Variable, per minute of video: listening ~0.25¢ (Gemini audio), a translation ~0.1¢,
#:   speech ~1.5¢ (OpenAI, or Gemini for Burmese), render time and storage ~0.3¢. Planning
#:   with Claude Sonnet ~3¢ a video; picture matching and moment ranking under 1¢.
#:   Target: 3-7x the variable cost, which leaves ~75% gross margin to pay the fixed costs and
#:   the ~5% a payment provider will take once packs are sold.
#:
#: The first two minutes of every video are included — a short costs only its export, as it
#: always has — so a creator posting shorts pays what they did, and only long videos pay by
#: the minute. Every job still records what it actually cost; watch that when a provider
#: reprices.
INCLUDED_MS = 2 * 60_000  #: of every video, before anything is charged by the minute
LISTEN_PER_MINUTE = Cents(1)  #: hearing what was said: Subtitle, Dub, Clip's source
TRANSLATE_PER_MINUTE = Cents(1)  #: each subtitle language beyond the one spoken
#: Narration or dub, per started minute of speech, by the quality the creator chose
#: (`domain.voice`). About three times what each engine costs us — Gemini 3.8 Flash ≈$0.014,
#: ElevenLabs v4 Turbo ≈$0.04, v4 ≈$0.08 a minute — so every tier keeps the same margin and
#: the cheapest stays within reach of creators in Myanmar. Free costs us nothing, and the
#: creator nothing (Microsoft Edge's voices).
VOICE_PER_MINUTE: dict[Quality, Cents] = {
    Quality.FREE: Cents(0),
    Quality.BASIC: Cents(5),
    Quality.STANDARD: Cents(10),
    Quality.PREMIUM: Cents(20),
}
EXPORT = Cents(2)  #: one finished video, in one shape — the least an export costs
EXPORT_PER_MINUTE = Cents(1)  #: and per minute of it past the included two
FIND_MOMENTS = Cents(3)  #: Clip: reading a long video for the moments worth posting
WRITE_SCRIPT = Cents(3)  #: Narrate: splitting, filling out and picturing the script
#: Recap: a model reading the whole video, frames and all, and writing over every minute of
#: it. Charged from the first minute — unlike listening, the model's cost is real from the
#: first frame. Estimated at about $0.026 a minute on Claude Sonnet (twelve small stills,
#: the dialogue and notes in; notes and the recap out, Burmese being token-heavy), so this
#: keeps about the margin the other tasks keep. The voice is charged on top, by quality.
RECAP_PER_MINUTE = Cents(6)
#: Recap, watched: Gemini watching every minute, sound and all, on top of the recap's own
#: price. About 300 tokens a second of video at one frame a second — some $0.01 a minute on
#: Gemini Flash, a description per scene out — so this keeps the same margin.
RECAP_WATCH_PER_MINUTE = Cents(2)
DRAFT = Cents(6)  #: Generate: one scene drawn from its words, at the premium picture model
SCENE_FINISH = Cents(15)  #: Generate: one scene finished at a paid tier
#: Generate: one scene finished at the premium tier (MiniMax H3 on fal, ~40¢ for five seconds).
SCENE_FINISH_PREMIUM = Cents(60)
#: Generate: one picture from a description (FLUX schnell on fal, under a cent).
IMAGE = Cents(6)
#: Generate: one still redrawn from the creator's own picture — their product set in a scene,
#: a page recoloured (FLUX Kontext on fal, 4¢ an image).
RESTYLE = Cents(6)
MUSIC = Cents(6)  #: Generate: half a minute of music made for the video, looped under it
#: A Series episode, step by step: the facts looked up with search, the script written from
#: them, then its pictures, voice, music, subtitles and the render. Each held before its step
#: and refunded if it fails. About $0.45 of provider cost for a minute-long Short.
SERIES_RESEARCH = Cents(5)
SERIES_WRITE = Cents(5)
SERIES_MAKE = Cents(50)
#: The same with a person or a historic figure as "you": a portrait, then every picture of
#: them drawn from it — about ten pictures, each drawn from a reference.
SERIES_MAKE_CAST = Cents(80)
#: Made like a creator's sample (`intelligence.recipe`), priced from what each step cost in the
#: test that shaped it (`research/recipe`): reading a sample (Claude on ~80 frames and the
#: narration, Gemini hearing it) ~10c; a show's 2-4 cast sheets ~8c; a storyboard of ~20
#: pictures, each checked and some drawn again, ~45c; clips at 1.75c a second; the voices, music
#: and render ~10c, and each further language ~8c.
RECIPE_STUDY = Cents(10)
RECIPE_CAST = Cents(10)
RECIPE_BOARD = Cents(60)
#: An ad's shots (Create → Ads): five to eight of the creator's photo redrawn and checked.
AD_BOARD = Cents(30)
RECIPE_REDRAW = Cents(3)
#: Per second of moving video, held from the episode's length before the clips are made, by
#: the engine the creator picks on the storyboard: about half again what each costs us from
#: 16 Nov 2026 (HeyGen $0.02, H3 Max Turbo $0.04, H3 Max $0.08 a second, `providers.fal`).
RECIPE_ENGINE_PER_S: dict[str, Cents] = {
    "standard": Cents(3),
    "premium": Cents(6),
    "ultra": Cents(12),
}
RECIPE_ANIMATE_PER_S = RECIPE_ENGINE_PER_S["standard"]
RECIPE_MAKE = Cents(20)
RECIPE_LANGUAGE = Cents(15)
#: The Long Con (`execution.stages.longcon`): a storyboard of 40-50 pictures, each checked and
#: some drawn again (~$1.10), and three minutes of dialogue in six ElevenLabs voices with the
#: room's six-part score and the render (~$0.80).
LONG_CON_BOARD = Cents(150)
LONG_CON_MAKE = Cents(120)
#: No scene is ever priced below this multiple of what the cheapest provider charges us. The
#: tariff is set from the vendor's price on the day; when a vendor reprices, this keeps a
#: finished scene from quietly becoming one we pay the creator to make.
COST_FLOOR = 1.5


def beyond_included(ms: int) -> int:
    """Started minutes past the included two — what the per-minute prices are multiplied by."""
    return max(0, -(-(max(0, ms) - INCLUDED_MS) // 60_000))


def listen_price(ms: int) -> Cents:
    """Hearing `ms` of video: nothing for the first two minutes, then per started minute."""
    return Cents(beyond_included(ms) * int(LISTEN_PER_MINUTE))


def translate_price(ms: int) -> Cents:
    """One more subtitle language for `ms` of video, on the same terms as listening."""
    return Cents(beyond_included(ms) * int(TRANSLATE_PER_MINUTE))


def export_price(ms: int) -> Cents:
    """One shape of a finished video `ms` long: the minimum, plus each minute past two."""
    return Cents(int(EXPORT) + beyond_included(ms) * int(EXPORT_PER_MINUTE))


def recap_price(ms: int) -> Cents:
    """Writing a recap across `ms` of video: per started minute, never zero."""
    minutes = max(1, -(-max(0, ms) // 60_000))
    return Cents(minutes * int(RECAP_PER_MINUTE))


def recap_watch_price(ms: int) -> Cents:
    """Having a model watch `ms` of video for a recap: per started minute, never zero."""
    minutes = max(1, -(-max(0, ms) // 60_000))
    return Cents(minutes * int(RECAP_WATCH_PER_MINUTE))


def voice_price(total_ms: int, voice: str | None = None) -> Cents:
    """What narrating or dubbing `total_ms` of speech costs in this voice: per started minute,
    at the rate of the voice's quality — never zero, except in a Free voice."""
    minutes = max(1, -(-max(0, total_ms) // 60_000))
    return Cents(minutes * int(VOICE_PER_MINUTE[ai.voice_quality(voice)]))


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
    cost = provider_cost(providers, scene, language)
    tariff = SCENE_FINISH
    if Tier(scene.tier) is Tier.PREMIUM_VIDEO:
        #: Made in five-second or ten-second clips, and a ten is billed as two fives.
        tariff = Cents(SCENE_FINISH_PREMIUM * (2 if scene.duration_ms > 7_000 else 1))
    return Cents(max(int(tariff), math.ceil(int(cost) * COST_FLOOR)))


def image_price(providers: list[Provider], aspect: Aspect) -> Cents:
    """One picture from a description: the tariff, or more if the vendor has repriced."""
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.TEXT_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt="",
        language="",
        aspect=aspect,
    )
    cost = cheapest(providers, job)[1]
    return Cents(max(int(IMAGE), math.ceil(int(cost) * COST_FLOOR)))


def talking_price(providers: list[Provider], ms: int, voice: str | None) -> Cents:
    """A talking head `ms` long: the lip-sync above cost, and the line spoken in the voice."""
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.TALKING_HEAD,
        tier=Tier.MID_VIDEO,
        prompt="",
        language="",
        duration_ms=ms,
    )
    cost = cheapest(providers, job)[1]
    return Cents(math.ceil(int(cost) * COST_FLOOR) + int(voice_price(ms, voice)))


def restyle_price(providers: list[Provider], aspect: Aspect = Aspect.VERTICAL) -> Cents:
    """One still redrawn from a reference: the tariff, or more if the vendor has repriced."""
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt="",
        language="",
        aspect=aspect,
    )
    cost = cheapest(providers, job)[1]
    return Cents(max(int(RESTYLE), math.ceil(int(cost) * COST_FLOOR)))


def provider_cost(providers: list[Provider], scene: Scene, language: str) -> Cents:
    """What the cheapest capable provider would charge *us* for this scene."""
    tier = Tier(scene.tier)
    job = GenJob(
        scene_id=scene.id,  # type: ignore[arg-type]
        modality=scene_modality(tier, bool(scene.ref_asset_ids)),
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
    if not spec(recipe).draws:
        return Quote(lines=[(s.id, Cents(0)) for s in scenes])
    #: Each scene still needing a picture is its own line: drawn from its words, or redrawn
    #: from a picture (the creator's own, or one of their cast's). Scenes already drawn cost
    #: nothing again, so re-drafting a half-made storyboard holds only for what is left. Each
    #: scene must still have a provider able to draw it.
    for s in scenes:
        provider_cost(providers, s, language)
    todo = [s for s in scenes if not (s.preview_asset_id or s.final_asset_id)]
    redrawn = {
        s.id for s in todo if s.ref_asset_ids and Tier(s.tier) in (Tier.STOCK, Tier.IMAGE_MOTION)
    }
    draw = image_price(providers, Aspect.VERTICAL) if todo else Cents(0)
    restyle = restyle_price(providers) if redrawn else Cents(0)

    def line(s: Scene) -> Cents:
        if s not in todo:
            return Cents(0)
        return restyle if s.id in redrawn else draw

    return Quote(
        lines=[(s.id, line(s)) for s in scenes],
        voice=voice_at_draft(recipe, sum(s.duration_ms for s in scenes)) if todo else Cents(0),
    )


def voice_at_draft(recipe: str, total_ms: int, voice: str | None = None) -> Cents:
    """What the draft's own narration costs — zero for lanes that voice only when asked."""
    if not spec(recipe).voices_at_draft:
        return Cents(0)
    return voice_price(total_ms, voice)


async def finished_ms(session: AsyncSession, project: Project, scenes: list[Scene]) -> int:
    """How long the finished video is — what an export is priced on.

    The edit, if it has one; the whole upload, for the lanes that hand it back whole;
    otherwise its lines end to end. One function, so the price the Studio shows on the Export
    button is the price the export holds.
    """
    clips = (project.sequence or {}).get("clips") or []
    if clips:
        return sum(max(0, int(c["out_ms"]) - int(c["in_ms"])) for c in clips)
    if spec(project.recipe).keeps_whole_source and project.source_asset_id:
        source = await session.get(Asset, project.source_asset_id)
        if source is not None and source.duration_ms:
            return int(source.duration_ms)
    return sum(s.duration_ms for s in scenes)


#: How the variable parts of a phase read in the credit history — as they did when each phase
#: ran inside its request.
WATCH = "watch video"
TRANSLATE = "translate"


@dataclass(frozen=True, slots=True)
class Bill:
    """What a phase costs (`execution.pipeline`): held when it starts, booked when it has
    worked."""

    #: Booked in full once the phase has worked: listening, finding moments, writing, a voice.
    fixed: tuple[tuple[int, str], ...] = ()
    #: Recap's watching: held, and booked only if a model really watched — a watch that
    #: failed fell back to stills, and the creator did not get what it costs.
    watching: int = 0
    #: The most translation can cost. Booked on what was actually translated and never more
    #: than this: work that nothing was held for is not charged for.
    translating: int = 0

    def held(self) -> list[tuple[Cents, str]]:
        out = [*self.fixed, (self.watching, WATCH), (self.translating, TRANSLATE)]
        return [(Cents(amount), reason) for amount, reason in out if amount > 0]

    def owed(
        self, *, watched: bool, translated_ms: int, tracks: dict[str, int]
    ) -> list[tuple[Cents, str]]:
        """What the phase did, booked: watching only if it happened, translation on what was
        translated — one line, or one per caption language — within what was held for it."""
        out = [*self.fixed, (self.watching if watched else 0, WATCH)]
        translated = [(int(translate_price(translated_ms)), TRANSLATE)] + [
            (int(translate_price(ms)), f"{TRANSLATE} {code}") for code, ms in sorted(tracks.items())
        ]
        left = self.translating
        for price, reason in translated:
            out.append((min(price, left), reason))
            left -= min(price, left)
        return [(Cents(amount), reason) for amount, reason in out if amount > 0]

    def to_json(self) -> dict[str, Any]:
        return {
            "fixed": [list(item) for item in self.fixed],
            "watching": self.watching,
            "translating": self.translating,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Bill:
        return cls(
            fixed=tuple((int(a), str(r)) for a, r in data.get("fixed") or []),
            watching=int(data.get("watching") or 0),
            translating=int(data.get("translating") or 0),
        )


def preparing(
    recipe: RecipeSpec,
    *,
    listened_ms: int | None,
    transcript_given: bool,
    watch: bool,
    translating: bool,
    target_ms: int,
) -> Bill:
    """What making a project costs, from what the recipe does and what it was given.

    `listened_ms` is the upload's length on a lane that listens to one, and None otherwise. A
    subtitle file given with it is read, not listened to, so listening is free. A recap is
    written in its own language rather than translated, so it holds nothing for translation.
    The translation hold is the most it could cost — the whole video, or the length asked for.
    """
    fixed: list[tuple[int, str]] = []
    watching = 0
    length = target_ms
    if recipe.reads_script:
        fixed.append((int(WRITE_SCRIPT), "write script"))
    if recipe.listens and listened_ms is not None:
        length = listened_ms
        if not transcript_given:
            fixed.append((int(listen_price(length)), "listen"))
        if recipe.finds_moments:
            fixed.append((int(FIND_MOMENTS), "find moments"))
        if recipe.writes_over_source:
            fixed.append((int(recap_price(length)), "write recap"))
            if watch:
                watching = int(recap_watch_price(length))
    translates = translating and not recipe.writes_over_source
    return Bill(
        fixed=tuple(fixed),
        watching=watching,
        translating=int(translate_price(length)) if translates else 0,
    )
