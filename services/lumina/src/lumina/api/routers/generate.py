"""Generate: the tools that make something new, rather than work on a video someone filmed.

Each tool is a project like any other — a plan and its scenes — so everything downstream
(the storyboard, the editor, export, Your videos, refunds) treats a generated clip exactly as
it treats the rest. What a tool adds is the shortcut: it writes the plan the creator would
otherwise have to build by hand, then starts the work it implies.
"""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

import structlog
from fastapi import APIRouter, HTTPException, status

from lumina.api.deps import AssetsDep, CurrentChannel, CurrentUser, Session
from lumina.api.routers.scenes import _queue_and_hold
from lumina.api.schemas import (
    AdPriceOut,
    AskIn,
    ComicVideoIn,
    CreationOut,
    ImageIn,
    PhotoVideoIn,
    ScriptQuoteIn,
    ScriptQuoteOut,
    ScriptVideoIn,
    ShopAdIn,
    StoryIn,
    TalkingIn,
    TalkingQuoteIn,
)
from lumina.db.models import Asset, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, Recipe, SceneState, Tier
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.languages import LanguagePack, detect, get_pack, split_sentences
from lumina.intelligence.pricing import (
    DRAFT,
    image_price,
    price_scene,
    restyle_price,
    talking_price,
    voice_at_draft,
)
from lumina.queue import Queue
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


def _script_price(timed: list[tuple[str, int]], voice: str | None) -> int:
    """What drafting this script holds: the storyboard's one price and the narration it speaks
    — the same two lines `price_plan` quotes when the storyboard is drafted."""
    total_ms = sum(ms for _, ms in timed)
    return int(DRAFT) + int(voice_at_draft(Recipe.EXPLAINER.value, total_ms, voice))


@router.post("/script/quote", response_model=ScriptQuoteOut)
async def script_quote(body: ScriptQuoteIn, channel: CurrentChannel) -> ScriptQuoteOut:
    """What a script will cost and how long it runs, before anything is made. Free, and no
    model is asked anything: it is the sentence split and the reading pace."""
    _, _, timed = _script(body.script, channel.language)
    return ScriptQuoteOut(
        lines=len(timed),
        seconds=round(sum(ms for _, ms in timed) / 1000),
        price=_script_price(timed, body.voice_id),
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
    price = _script_price(timed, body.voice_id)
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
    project = await _script_project(
        session, channel.id, timed, language, body.look, body.aspect, body.voice_id, "script_video"
    )
    return CreationOut(project_id=project.id, price=price)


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
    project, plan = await _project(session, channel_id, lines[0], language, aspect, tool)
    project.voice_id = voice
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


# ------------------------------------------------------------------------------- Shop ad

#: The longest an ad's line stays on screen. Ads move: a shot held longer than this reads as
#: a slideshow, and it keeps a 30-second ad's narration inside its first minute of voice.
AD_SHOT_MAX_MS = 6_000


def _ad_price(seconds: int, voice: str | None) -> tuple[int, int]:
    """Shots, and what drafting them holds: the storyboard, each product shot redrawn, and
    the narration — the three lines `price_plan` quotes when the storyboard is drafted."""
    shots = makers.AD_LINES[seconds]
    price = (
        int(DRAFT)
        + shots * int(restyle_price(enabled()))
        + int(voice_at_draft(Recipe.EXPLAINER.value, shots * AD_SHOT_MAX_MS, voice))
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
    photos = [await _picture(session, pid) for pid in body.photo_asset_ids]
    shots, price = _ad_price(body.seconds, body.voice_id)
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


# ------------------------------------------------------------------------- Comic to video

#: Longest a page stays on screen. Ten pages at most, so a comic's narration always fits its
#: first minute of voice, which is what the price shown before the click assumes.
PAGE_MAX_MS = 6_000


def _comic_price(pages: int, style: str, voice: str | None) -> int:
    """What drafting a comic holds: each page redrawn (unless kept as drawn) with the
    storyboard's one price, and the narration — the lines `price_plan` quotes at draft."""
    drawn = 0 if style == "keep" else int(DRAFT) + pages * int(restyle_price(enabled()))
    return drawn + int(voice_at_draft(Recipe.EXPLAINER.value, pages * PAGE_MAX_MS, voice))


@router.get("/comic/price", response_model=AdPriceOut)
async def comic_price(pages: int = 1, style: str = "keep", voice: str | None = None) -> AdPriceOut:
    if not 1 <= pages <= 10:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a comic is one to ten pages")
    return AdPriceOut(shots=pages, price=_comic_price(pages, style, voice))


@router.post("/comic", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def comic_video(
    body: ComicVideoIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
    assets: AssetsDep,
) -> CreationOut:
    """Comic pages become narrated scenes, in reading order.

    Lumina reads each page and writes the narrator's line for it; the creator lands on the
    storyboard to check the words and pictures, then moves the pages they want moving.
    Restyled, each page is redrawn when the storyboard is drafted, for `price`. Kept as
    drawn, a page *is* its scene's picture, so there is nothing to draft: the narration is
    queued and its `price` held here.
    """
    pages = [await _picture(session, pid) for pid in body.page_asset_ids]
    price = _comic_price(len(pages), body.style, body.voice_id)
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
    #: Big enough to read a speech bubble, small enough not to be paid for twice over.
    with tempfile.TemporaryDirectory(prefix="lumina-comic-") as tmp:
        small: list[bytes] = []
        for i, page in enumerate(pages):
            src = await assets.save_to(page.id, Path(tmp) / f"{i}")
            out = await ffmpeg.thumbnail(src, Path(tmp) / f"{i}.jpg", longest=1024)
            small.append(out.read_bytes())
    budget = int(pack.typography.cps * PAGE_MAX_MS / 1000)
    lines = await makers.comic_lines(small, language, budget)

    keep = body.style == "keep"
    project, plan = await _project(
        session, channel.id, "Comic to video", language, body.aspect, "comic_video"
    )
    project.voice_id = body.voice_id
    for i, (page, line) in enumerate(zip(pages, lines, strict=True)):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="" if keep else makers.comic_redraw(body.style),
                script_line=line,
                caption=line,
                duration_ms=min(PAGE_MAX_MS, max(1_500, pack.caption_duration_ms(line))),
                tier=Tier.IMAGE_MOTION.value,
                state=(SceneState.PREVIEW_READY if keep else SceneState.DRAFT).value,
                preview_asset_id=page.id if keep else None,
                ref_asset_ids=[str(page.id)],
            )
        )
    if keep:
        # Nothing to draw, so the storyboard's draft has nothing to start: the narration is
        # queued and held here instead, together, as the draft would have.
        await session.flush()
        voice_job = await Queue(session).enqueue(
            Stage.VOICE,
            {"plan_id": str(plan.id), "language": language},
            project=project.id,
        )
        await Ledger(session).reserve(user.id, Cents(price), job_id=voice_job)
    await session.commit()
    log.info("generate.comic", project=str(project.id), pages=len(pages), style=body.style)
    return CreationOut(project_id=project.id, price=price)


# ------------------------------------------------------------------------------ AI image


@router.get("/image/price", response_model=AdPriceOut)
async def image_price_of(count: int = 2, aspect: str = "9:16") -> AdPriceOut:
    if count not in (1, 2, 4) or aspect not in {a.value for a in Aspect}:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "one, two or four pictures, in a shape")
    return AdPriceOut(shots=count, price=count * int(image_price(enabled(), Aspect(aspect))))


@router.post("/image", response_model=CreationOut, status_code=status.HTTP_202_ACCEPTED)
async def ai_image(
    body: ImageIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Pictures from a description: one still scene per picture, each queued with its own
    hold, so one that fails refunds itself and leaves the others."""
    each = image_price(enabled(), Aspect(body.aspect))
    price = body.count * int(each)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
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
    project, plan = await _project(
        session,
        channel.id,
        body.prompt,
        channel.language or "en",
        body.aspect,
        "ai_image",
    )
    prompt = f"{makers.IMAGE_STYLES[body.style]}. {body.prompt.strip()}"
    queue = Queue(session)
    first: uuid.UUID | None = None
    for i in range(body.count):
        scene = Scene(
            plan_id=plan.id,
            index=i,
            prompt=prompt,
            script_line="",
            caption="",
            duration_ms=3_000,
            tier=Tier.IMAGE_MOTION.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
        session.add(scene)
        await session.flush()
        first = first or scene.id
        # A fresh seed each, so four pictures of one description are four choices, and asking
        # again with the same words makes new ones rather than finding the last in the cache.
        job = await queue.enqueue(
            Stage.GENERATE,
            {"scene_id": str(scene.id), "user_id": str(user.id), "seed": uuid.uuid4().int % 10**9},
            project=project.id,
        )
        await ledger.reserve(user.id, each, job_id=job)
    await session.commit()
    log.info("generate.image", project=str(project.id), count=body.count, style=body.style)
    return CreationOut(project_id=project.id, scene_id=first, price=price)


# ------------------------------------------------------------------------- Talking avatar

#: Longest a talking head runs: long enough for an announcement, short enough that the
#: price, per second of lip-sync, stays one a small shop will pay.
TALKING_MAX_MS = 30_000


def _talking(words: str, fallback: str, voice: str | None) -> tuple[str, int, int]:
    """Language, how long the words take to say, and what saying them on camera costs."""
    language = detect(words) or fallback or "en"
    ms = max(1_500, get_pack(language).caption_duration_ms(words.strip()))
    if ms > TALKING_MAX_MS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "keep it to about thirty seconds of speech"
        )
    return language, ms, int(talking_price(enabled(), ms, voice))


@router.post("/talking/quote", response_model=ScriptQuoteOut)
async def talking_quote(body: TalkingQuoteIn, channel: CurrentChannel) -> ScriptQuoteOut:
    _, ms, price = _talking(body.words, channel.language, body.voice_id)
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
    portrait = await _picture(session, body.portrait_asset_id)
    language, ms, price = _talking(body.words, channel.language, body.voice_id)
    if not speak.can_speak(language):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "there is no voice for this language yet")
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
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

    project, plan = await _project(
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


# ------------------------------------------------------------------------------ Ask Lumina


@router.post("/ask", response_model=makers.ToolAsked)
async def ask(body: AskIn, channel: CurrentChannel) -> makers.ToolAsked:
    """What the creator asked for, as one tool set up to make it. Free and changes nothing:
    the tool opens filled in, and they see its price and press Generate themselves."""
    language = detect(body.text) or channel.language or "en"
    asked = await makers.ask(body.text.strip(), language)
    log.info("generate.ask", tool=asked.tool)
    return asked


# ----------------------------------------------------------------------- Stories, news, how-to


def _story_price(seconds: int, voice: str | None) -> int:
    """What a written video of `seconds` holds when drafted: the storyboard and a voice for
    that long. The writer is kept inside the same started minute, so this is never short."""
    return int(DRAFT) + int(voice_at_draft(Recipe.EXPLAINER.value, seconds * 1000, voice))


def _minutes(ms: int) -> int:
    return max(1, -(-ms // 60_000))


@router.get("/story/price", response_model=ScriptQuoteOut)
async def story_price(seconds: int = 60, voice: str | None = None) -> ScriptQuoteOut:
    if seconds not in (30, 60, 180):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "30 seconds, 1 minute or 3 minutes")
    return ScriptQuoteOut(lines=0, seconds=seconds, price=_story_price(seconds, voice))


@router.post("/story", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def story_video(
    body: StoryIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """A video of a kind — a horror story, today's news, a recipe — written from an idea, or
    made from the creator's own words. Either way it lands on the storyboard like a script.

    The balance is checked before anything is written, so a short one spends no model time.
    A written script is held inside the length that was priced: if the writer runs over into
    another minute of voice, lines are taken from before the ending until it fits.
    """
    if not (body.idea.strip() or body.script.strip()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "give an idea, or your own words")
    quoted = _story_price(body.seconds, body.voice_id)
    available, _, _ = await Ledger(session).balance(user.id)
    if quoted > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to make this",
                "needed": quoted,
                "available": int(available),
                "short_by": quoted - int(available),
            },
        )

    if body.script.strip():
        language, _, timed = _script(body.script, channel.language)
        price = _script_price(timed, body.voice_id)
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
    else:
        language = detect(body.idea) or channel.language or "en"
        pack = get_pack(language)
        budget = int(pack.typography.cps * body.seconds * 0.85)
        written = await makers.write_script(body.idea, body.kind, language, budget)
        _, _, timed = _script("\n".join(written), language)
        allowed = _minutes(body.seconds * 1000)
        while len(timed) > 2 and _minutes(sum(ms for _, ms in timed)) > allowed:
            del timed[-2]
        price = _script_price(timed, body.voice_id)

    project = await _script_project(
        session, channel.id, timed, language, body.look, body.aspect, body.voice_id, body.kind
    )
    return CreationOut(project_id=project.id, price=price)
