"""Generate: the tools that make something new, rather than work on a video someone filmed.

Each tool is a project like any other — a plan and its scenes — so everything downstream
(the storyboard, the editor, export, Your videos, refunds) treats a generated clip exactly as
it treats the rest. What a tool adds is the shortcut: it writes the plan the creator would
otherwise have to build by hand, then starts the work it implies.
"""

from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, HTTPException, status

from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.routers.scenes import _queue_and_hold
from lumina.api.schemas import (
    AdPriceOut,
    CreationOut,
    PhotoVideoIn,
    ScriptQuoteIn,
    ScriptQuoteOut,
    ScriptVideoIn,
    ShopAdIn,
)
from lumina.db.models import Asset, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.plan import Recipe, SceneState, Tier
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.languages import LanguagePack, detect, get_pack, split_sentences
from lumina.intelligence.pricing import (
    DRAFT,
    price_scene,
    restyle_price,
    voice_at_draft,
)
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/generate", tags=["generate"])

#: What each camera move asks the video model for. Plain direction, because these models
#: follow a short camera instruction far better than a paragraph about one.
MOVES: dict[str, str] = {
    "push_in": "Slow, smooth camera push in.",
    "pull_back": "Slow camera pull back, revealing more of the scene.",
    "pan": "Smooth camera pan across the scene.",
    "orbit": "The camera orbits slightly around the subject.",
    "rise": "The camera rises slowly upward.",
    "handheld": "Subtle handheld camera movement, natural and steady.",
}


async def _picture(session: Session, asset_id: uuid.UUID) -> Asset:
    found = await session.get(Asset, asset_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such upload")
    if found.kind != AssetKind.IMAGE.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a photo")
    return found


@router.post("/photo-video", response_model=CreationOut, status_code=status.HTTP_202_ACCEPTED)
async def photo_video(
    body: PhotoVideoIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Bring a photo to life with a camera move.

    One scene whose picture *is* the photo, finished at the standard video tier — the same
    upgrade the storyboard's "finish this scene" buys, priced, held and queued by the same
    code, so the two can never disagree about what a finished scene costs.
    """
    photo = await _picture(session, body.photo_asset_id)
    premium = body.quality == "premium"
    if body.seconds == 10 and not premium:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "ten seconds is premium quality")
    project = Project(
        channel_id=channel.id,
        title="Photo to video",
        recipe=Recipe.EXPLAINER.value,
        language=channel.language or "en",
    )
    session.add(project)
    await session.flush()

    plan = PlanRow(
        project_id=project.id,
        version=1,
        content={
            "title": project.title,
            "summary": "",
            "recipe": project.recipe,
            "language": project.language,
            "aspects": [body.aspect],
            "tool": "photo_video",
        },
    )
    session.add(plan)
    await session.flush()
    project.current_plan_id = plan.id

    scene = Scene(
        plan_id=plan.id,
        index=0,
        prompt=" ".join(p for p in (MOVES[body.move], body.prompt.strip()) if p),
        script_line="",
        caption="",
        duration_ms=body.seconds * 1000,
        tier=(Tier.PREMIUM_VIDEO if premium else Tier.MID_VIDEO).value,
        state=SceneState.PREVIEW_READY.value,
        preview_asset_id=photo.id,
        ref_asset_ids=[str(photo.id)],
    )
    session.add(scene)
    await session.flush()

    price = price_scene(enabled(), scene, project.language)
    job_id = await _queue_and_hold(session, scene, user)
    await session.commit()
    log.info("generate.photo_video", project=str(project.id), move=body.move, price=int(price))
    return CreationOut(project_id=project.id, scene_id=scene.id, job_id=job_id, price=int(price))


async def _project(
    session: Session, channel_id: uuid.UUID, title: str, language: str, aspect: str, tool: str
) -> tuple[Project, PlanRow]:
    """A Generate project and its first plan, as the planner would have written them."""
    project = Project(
        channel_id=channel_id,
        title=title[:80],
        recipe=Recipe.EXPLAINER.value,
        language=language,
    )
    session.add(project)
    await session.flush()
    plan = PlanRow(
        project_id=project.id,
        version=1,
        content={
            "title": project.title,
            "summary": "",
            "recipe": project.recipe,
            "language": language,
            "aspects": [aspect],
            "tool": tool,
        },
    )
    session.add(plan)
    await session.flush()
    project.current_plan_id = plan.id
    return project, plan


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


def _script_price(timed: list[tuple[str, int]]) -> int:
    """What drafting this script holds: the storyboard's one price and the narration it speaks
    — the same two lines `price_plan` quotes when the storyboard is drafted."""
    total_ms = sum(ms for _, ms in timed)
    return int(DRAFT) + int(voice_at_draft(Recipe.EXPLAINER.value, total_ms))


@router.post("/script/quote", response_model=ScriptQuoteOut)
async def script_quote(body: ScriptQuoteIn, channel: CurrentChannel) -> ScriptQuoteOut:
    """What a script will cost and how long it runs, before anything is made. Free, and no
    model is asked anything: it is the sentence split and the reading pace."""
    _, _, timed = _script(body.script, channel.language)
    return ScriptQuoteOut(
        lines=len(timed),
        seconds=round(sum(ms for _, ms in timed) / 1000),
        price=_script_price(timed),
    )


@router.post("/script", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def script_video(
    body: ScriptVideoIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Video from a script: one scene per sentence, the creator's words untouched.

    Nothing is charged here and nothing is drawn yet: the creator lands on the storyboard,
    sees the scenes their script became, and drafts them there. `price` is what that draft
    will hold — the storyboard and its narration — so the Studio can say it before the click.
    Only the pictures are written for them — one per line, in the look they chose.
    """
    language, _, timed = _script(body.script, channel.language)
    price = _script_price(timed)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        # Refused before the project exists, so a short balance leaves nothing behind to
        # clutter Your videos — the creator tops up and makes it from the same page.
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to make this",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )
    lines = [x for x, _ in timed]
    prompts = await makers.picture_prompts(lines, body.look, language)

    project, plan = await _project(
        session, channel.id, lines[0], language, body.aspect, "script_video"
    )
    project.voice_id = body.voice_id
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
    log.info("generate.script", project=str(project.id), scenes=len(lines), look=body.look)
    return CreationOut(project_id=project.id, price=price)


# ------------------------------------------------------------------------------- Shop ad

#: The longest an ad's line stays on screen. Ads move: a shot held longer than this reads as
#: a slideshow, and it keeps a 30-second ad's narration inside its first minute of voice.
AD_SHOT_MAX_MS = 6_000


def _ad_price(seconds: int) -> tuple[int, int]:
    """Shots, and what drafting them holds: the storyboard, each product shot redrawn, and
    the narration — the three lines `price_plan` quotes when the storyboard is drafted."""
    shots = makers.AD_LINES[seconds]
    price = (
        int(DRAFT)
        + shots * int(restyle_price(enabled()))
        + int(voice_at_draft(Recipe.EXPLAINER.value, shots * AD_SHOT_MAX_MS))
    )
    return shots, price


@router.get("/ad/price", response_model=AdPriceOut)
async def ad_price(seconds: int = 15) -> AdPriceOut:
    if seconds not in makers.AD_LINES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "an ad is 15 or 30 seconds")
    shots, price = _ad_price(seconds)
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
    photos = [await _picture(session, pid) for pid in body.photo_asset_ids]
    shots, price = _ad_price(body.seconds)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to make this",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )

    language = channel.language or "my"
    pack = get_pack(language)
    #: What can be read aloud in one shot's share of the ad, at the language's own pace.
    budget = int(pack.typography.cps * body.seconds / shots)
    lines = await makers.ad_lines(body.product, body.offer, language, body.seconds, budget)
    project, plan = await _project(session, channel.id, body.product, language, "9:16", "shop_ad")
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
