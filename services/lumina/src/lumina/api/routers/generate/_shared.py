"""What the submodules of this package share: the router, and the helpers more than one of
them uses."""

from __future__ import annotations

import math
import uuid
from typing import Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select

from lumina.api.deps import (
    Session,
)
from lumina.config import get_settings
from lumina.db.models import Asset, Channel, LibraryItem, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.plan import Aspect, Recipe, SceneState, Tier
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.providers import GenJob, Modality
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import explainers, makers
from lumina.intelligence.estimator import cheapest
from lumina.intelligence.languages import LanguagePack, detect, get_pack, split_sentences
from lumina.intelligence.pricing import (
    COST_FLOOR,
    image_price,
    price_scene,
    restyle_price,
    talking_price,
    voice_at_draft,
    voice_price,
)
from lumina.intelligence.trends import TRENDS
from lumina.state.projects import new_project

log = structlog.get_logger(__name__)


def _open() -> None:
    """Generate is paused unless `GENERATE_ENABLED` is set: every request under it is refused, so
    nothing reaches a paid model while it is off."""
    if not get_settings().generate_enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Generate is paused for now")


router = APIRouter(prefix="/generate", tags=["generate"], dependencies=[Depends(_open)])


async def _picture(session: Session, asset_id: uuid.UUID) -> Asset:
    found = await session.get(Asset, asset_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such upload")
    if found.kind != AssetKind.IMAGE.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a photo")
    return found


def _script(script: str, fallback: str) -> tuple[str, LanguagePack, list[tuple[str, int]]]:
    """A script read the way it will be made: its language, and each line with how long it
    stays on screen. One function, so the quote and the storyboard agree to the second."""
    language = detect(script) or fallback or "en"
    pack = get_pack(language)
    #: A line with no letter or digit in it ("...", "—") says nothing and would only be a
    #: silent scene. Burmese letters count: they are letters.
    lines = [x for x in split_sentences(script, pack) if any(c.isalnum() for c in x)]
    if not lines:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "there is no script to make into a video")
    return (
        language,
        pack,
        [(x, min(15_000, max(1_500, pack.caption_duration_ms(x)))) for x in lines],
    )


def _draw_each() -> int:
    """What one scene drawn from its words holds — `DRAFT`, or more if the picture model has
    been repriced; the same number `price_plan` puts on each scene."""
    return int(image_price(enabled(), Aspect.VERTICAL))


def _script_price(timed: list[tuple[str, int]], voice: str | None) -> int:
    """What drafting this script holds: a picture drawn for every line, and the narration
    that speaks them — the lines `price_plan` quotes when the storyboard is drafted."""
    total_ms = sum(ms for _, ms in timed)
    return len(timed) * _draw_each() + int(voice_at_draft(Recipe.EXPLAINER.value, total_ms, voice))


async def _script_project(
    session: Session,
    channel_id: uuid.UUID,
    timed: list[tuple[str, int]],
    language: str,
    look: str,
    aspect: str,
    voice: str | None,
    tool: str,
) -> Project:
    """A storyboard from timed lines: one draft scene per line, the picture written for it in
    the look chosen. The script tool and the writer both end here, so a story Lumina wrote
    and one the creator pasted become the same storyboard."""
    lines = [x for x, _ in timed]
    prompts = await makers.picture_prompts(lines, look, language)
    project, plan = await new_project(session, channel_id, lines[0], language, aspect, tool)
    #: A story is narrated: asked for before the voices had loaded, it gets the language's
    #: first voice rather than none — and a narration job that has nobody to speak it.
    project.voice_id = voice or next((v.id for v in speak.voices_for(language)), None)
    #: Kept, so a scene added later in the editor is drawn in the same look.
    plan.content = {**plan.content, "look": look}
    for i, ((line, ms), prompt) in enumerate(zip(timed, prompts, strict=True)):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt=prompt,
                script_line=line,
                caption=line,
                duration_ms=ms,
                tier=Tier.IMAGE_MOTION.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    await session.commit()
    log.info("generate.storyboard", project=str(project.id), tool=tool, scenes=len(lines))
    return project


#: Longest a talking head runs: long enough for an announcement, short enough that the
#: price, per second of lip-sync, stays one a small shop will pay.
TALKING_MAX_MS = 30_000


def _talking(
    words: str, fallback: str, voice: str | None, chosen: str | None = None
) -> tuple[str, int, int]:
    """Language, how long the words take to say, and what saying them on camera costs. The
    language is the creator's choice, or else read from the words."""
    language = chosen or detect(words) or fallback or "en"
    ms = max(1_500, get_pack(language).caption_duration_ms(words.strip()))
    if ms > TALKING_MAX_MS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "keep it to about thirty seconds of speech"
        )
    return language, ms, int(talking_price(enabled(), ms, voice))


async def _members(
    session: Session, channel_id: uuid.UUID, ids: list[uuid.UUID]
) -> list[tuple[LibraryItem, uuid.UUID]]:
    """The library items picked for a video, each with the picture its scenes are drawn from —
    a person's face, a place's view. One still being drawn cannot be used yet."""
    out: list[tuple[LibraryItem, uuid.UUID]] = []
    for item_id in ids:
        item = await session.get(LibraryItem, item_id)
        if item is None or item.channel_id != channel_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such character or place")
        face = await session.scalar(
            select(Scene.preview_asset_id)
            .join(PlanRow, PlanRow.id == Scene.plan_id)
            .where(
                PlanRow.project_id == item.project_id,
                Scene.index == 0,
                Scene.state == SceneState.PREVIEW_READY.value,
            )
        )
        if face is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{item.name} is still being drawn. Wait a moment."
            )
        out.append((item, face))
    return out


#: How the picture effects redraw a photo.
EDITS: dict[str, str] = {
    "figure": "Turn the person in this photo into a collectible action figure, standing inside "
    "clear plastic blister packaging on a printed cardboard backing, with a few small "
    "accessories beside them. Product photo, studio light. Keep their face recognisable.",
    "anime": "Redraw this photo as a vivid full-colour anime illustration with warm, Studio "
    "Ghibli light. Keep the same person, their face, clothes and pose.",
    "product_photo": "Place this product on a clean, premium studio backdrop with soft light "
    "and a gentle shadow, a professional product photo. Keep the product, its shape, colours, "
    "label and text exactly as they are.",
}
#: The least each is sold for: a face swap costs us a tenth of a cent, but is still work.
EFFECT_FLOOR = {"face_swap": 4, "dance": 30, "lipsync": 10}
#: The longest video each takes.
EFFECT_MAX_MS = {"dance": 10_000, "lipsync": 30_000}
NEEDS_CONSENT = {"face_swap", "dance", "lipsync", *TRENDS}
#: The least a trend clip is sold for, whatever the model costs that day.
TREND_FLOOR = 30


def _effect_price(effect: str, ms: int, voice: str | None, quality: str = "standard") -> int:
    """What an effect holds: above what it costs us, never below its floor, and for lip sync
    the words spoken too. A trend at the quality picked — or on Gemini, when it is one only
    Gemini dresses right."""
    if effect in EDITS:
        return int(restyle_price(enabled()))
    if effect in TRENDS:
        job = GenJob(
            scene_id=uuid.uuid4(),  # type: ignore[arg-type]
            modality=Modality.IMAGE_TO_VIDEO,
            tier=Tier.PREMIUM_VIDEO,
            prompt="",
            language="",
            duration_ms=ms,
            ref_urls=("a",) * TRENDS[effect].photos,
            extra=_made(quality, TRENDS[effect].local),
        )
        return max(TREND_FLOOR, math.ceil(int(cheapest(enabled(), job)[1]) * COST_FLOOR))
    modality, tier = {
        "face_swap": (Modality.FACE_SWAP, Tier.IMAGE_MOTION),
        "dance": (Modality.MOTION_TRANSFER, Tier.MID_VIDEO),
        "lipsync": (Modality.LIP_SYNC, Tier.MID_VIDEO),
    }[effect]
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=modality,
        tier=tier,
        prompt="",
        language="",
        duration_ms=ms,
        ref_urls=("a", "b"),
    )
    cost = int(cheapest(enabled(), job)[1])
    price = max(EFFECT_FLOOR[effect], math.ceil(cost * COST_FLOOR))
    if effect == "lipsync":
        price += int(voice_price(ms, voice))
    return price


def _effect_ms(effect: str, video: Asset | None, words: str, language: str) -> int:
    """How long an effect runs — the one rule the price and the job both use."""
    if effect == "dance":
        return min(EFFECT_MAX_MS["dance"], max(1_000, (video.duration_ms if video else 0) or 5_000))
    if effect == "lipsync":
        return max(1_500, get_pack(language).caption_duration_ms(words.strip()))
    return 5_000


async def _asset(session: Session, asset_id: uuid.UUID | None, kind: AssetKind, what: str) -> Asset:
    found = await session.get(Asset, asset_id) if asset_id else None
    if found is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"add {what}")
    if found.kind != kind.value and not (kind is AssetKind.VIDEO and found.kind == "clip"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"that is not {what}")
    return found


def _magic_price(effect: str, scene: Scene, project: Project, video: Asset | None) -> int:
    """What a change to one scene holds — the same rules as the Generate tool it comes from."""
    if effect == "restyle":
        return int(restyle_price(enabled()))
    if effect in ("face_swap", "dance"):
        return _effect_price(effect, _effect_ms(effect, video, "", ""), None)
    if effect == "talk":
        return _talking(scene.script_line, project.language, project.voice_id)[2]
    if effect == "move":
        moving = Scene(
            prompt=scene.prompt, duration_ms=scene.duration_ms, tier=Tier.MID_VIDEO.value
        )
        return int(price_scene(enabled(), moving, project.language))
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "no such change")


#: How many of a scene's cast it is drawn from: past three, the model blends them.
MAX_CAST_REFS = 3


async def _plan_cast(
    session: Session,
    channel: Channel,
    project: Project,
    lines: list[str],
    language: str,
    look: str,
    picked: list[tuple[LibraryItem, uuid.UUID]],
) -> None:
    """Find who recurs in a story and set them up to be drawn once: a library item each —
    the creator's own, when one is named the same — with the scenes they are in. Kept on the
    plan as `cast_plan` until "Draw it"; nothing is drawn or charged here."""
    found = await makers.find_cast(lines, language)
    already = {item.name.strip().lower() for item, _ in picked}
    found = [m for m in found if m.name.strip().lower() not in already]
    if not found:
        return
    plan = await session.get(PlanRow, project.current_plan_id)
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    presence = await makers.cast_in(
        [sc.script_line for sc in scenes], [(m.name, m.kind, m.description) for m in found]
    )
    entries: list[dict[str, Any]] = []
    for i, member in enumerate(found):
        mine = [str(sc.id) for sc, present in zip(scenes, presence, strict=True) if i in present]
        if not mine:
            continue
        item = await session.scalar(
            select(LibraryItem).where(
                LibraryItem.channel_id == channel.id,
                func.lower(LibraryItem.name) == member.name.strip().lower(),
            )
        )
        if item is None:
            item = await _new_item(session, channel.id, member, look, language)
        entries.append({"item_id": str(item.id), "scene_ids": mine})
    if plan is not None and entries:
        plan.content = {**(plan.content or {}), "cast_plan": entries}
    await session.commit()
    log.info("generate.cast.found", project=str(project.id), members=len(entries))


async def _new_item(
    session: Session, channel_id: uuid.UUID, member: makers.CastMember, look: str, language: str
) -> LibraryItem:
    """A library item for someone the story needs, with one picture to draw — in the video's
    own look, so a character of a children's story is drawn as one."""
    workshop, plan = await new_project(
        session, channel_id, member.name, language, "9:16", "library"
    )
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt=await makers.reference_prompt(member.description, member.kind, look),
            script_line="",
            caption="",
            duration_ms=4_000,
            tier=Tier.IMAGE_MOTION.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    item = LibraryItem(
        channel_id=channel_id,
        kind=member.kind,
        name=member.name.strip()[:60],
        description=member.description.strip(),
        look=look,
        project_id=workshop.id,
    )
    session.add(item)
    await session.flush()
    return item


async def _music_prompt(session: Session, project: Project, mood: str = "") -> str:
    plan = await session.get(PlanRow, project.current_plan_id)
    content = (plan.content if plan else None) or {}
    if mood.strip():
        return music_mod.from_mood(mood)
    if content.get("pack") in explainers.PACKS:
        return music_mod.from_mood(explainers.PACKS[content["pack"]].mood)
    return music_mod.prompt_for(content.get("tool"), content.get("look"))


def _made(quality: str, local: str = "") -> dict[str, str]:
    """What a priced job carries, so the price is the one of the model that will make it."""
    out = {"quality": quality} if quality == "premium" else {}
    return {**out, "local": local} if local else out


def _shot_price(quality: str = "standard", local: bool = False) -> int:
    """One five-second shot of real moving footage from its words: above its cost, as a trend
    clip is — at the quality picked, or on Gemini for a shot of Myanmar people."""
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.TEXT_TO_VIDEO,
        tier=Tier.PREMIUM_VIDEO,
        prompt="",
        language="",
        duration_ms=5_000,
        extra=_made(quality, "my" if local else ""),
    )
    return max(TREND_FLOOR, math.ceil(int(cheapest(enabled(), job)[1]) * COST_FLOOR))
