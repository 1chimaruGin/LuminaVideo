"""Generate: the tools that make something new, rather than work on a video someone filmed.

Each tool is a project like any other — a plan and its scenes — so everything downstream
(the storyboard, the editor, export, Your videos, refunds) treats a generated clip exactly as
it treats the rest. What a tool adds is the shortcut: it writes the plan the creator would
otherwise have to build by hand, then starts the work it implies.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select

from lumina.api.deps import (
    AssetsDep,
    CurrentChannel,
    CurrentUser,
    Session,
    owned_project,
    owned_scene,
)
from lumina.api.routers import uploads
from lumina.api.routers.projects import _held as _jobs_held
from lumina.api.routers.projects import _voice_job
from lumina.api.routers.scenes import _queue_and_hold
from lumina.api.schemas import (
    AdPriceOut,
    AskIn,
    CastIn,
    ComicVideoIn,
    CreationOut,
    DrawIn,
    DrawQuoteOut,
    EffectIn,
    ExplainerIn,
    ExplainerPackOut,
    IdeaOut,
    ImageIn,
    MagicIn,
    MotionIn,
    MusicIn,
    MusicOut,
    PagesOut,
    PhotoVideoIn,
    SceneOut,
    ScriptQuoteIn,
    ScriptQuoteOut,
    ScriptVideoIn,
    ShopAdIn,
    StoryIn,
    TalkingIn,
    TalkingQuoteIn,
    VideoQuality,
)
from lumina.config import get_settings
from lumina.db.models import Asset, Channel, LibraryItem, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage, stages_for
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, Recipe, SceneState, Tier, assert_transition
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.execution.providers import GenJob, Modality
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import explainers, makers
from lumina.intelligence.cast import cast_prompt
from lumina.intelligence.estimator import cheapest
from lumina.intelligence.languages import LanguagePack, detect, get_pack, split_sentences
from lumina.intelligence.pricing import (
    COST_FLOOR,
    MUSIC,
    image_price,
    price_scene,
    restyle_price,
    talking_price,
    voice_at_draft,
    voice_price,
)
from lumina.intelligence.trends import TRENDS
from lumina.queue import Queue
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)


def _open() -> None:
    """Generate is paused unless `GENERATE_ENABLED` is set: every request under it is refused, so
    nothing reaches a paid model while it is off."""
    if not get_settings().generate_enabled:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Generate is paused for now")


router = APIRouter(prefix="/generate", tags=["generate"], dependencies=[Depends(_open)])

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


def _draw_each() -> int:
    """What one scene drawn from its words holds — `DRAFT`, or more if the picture model has
    been repriced; the same number `price_plan` puts on each scene."""
    return int(image_price(enabled(), Aspect.VERTICAL))


def _script_price(timed: list[tuple[str, int]], voice: str | None) -> int:
    """What drafting this script holds: a picture drawn for every line, and the narration
    that speaks them — the lines `price_plan` quotes when the storyboard is drafted."""
    total_ms = sum(ms for _, ms in timed)
    return len(timed) * _draw_each() + int(voice_at_draft(Recipe.EXPLAINER.value, total_ms, voice))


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


# ------------------------------------------------------------------------------- Shop ad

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
    drawn = 0 if style == "keep" else pages * int(restyle_price(enabled()))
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


#: The most pages a book or archive is split into. A comic video uses up to ten; the rest
#: are there to choose from.
PAGES_MAX = 60
_PAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


@router.post("/comic/pages", response_model=PagesOut, status_code=status.HTTP_201_CREATED)
async def comic_pages(
    file: Annotated[UploadFile, File()], session: Session, user: CurrentUser
) -> PagesOut:
    """A PDF, or a CBZ / ZIP of page images, split into one picture per page.

    The comic tool takes pictures; a chapter usually arrives as one file. Each page is kept
    as its own picture, in reading order, for the creator to pick from — nothing is drawn and
    nothing is charged.
    """
    name = (file.filename or "").lower()
    with tempfile.TemporaryDirectory(prefix="lumina-pages-") as tmp:
        src = Path(tmp) / "book"
        await uploads._spill(file, src, get_settings().max_upload_bytes)
        head = await asyncio.to_thread(_head, src)
        if head == b"%PDF" or name.endswith(".pdf"):
            pages, total = await _pdf_pages(src, Path(tmp))
        elif head[:2] == b"PK" or name.endswith((".cbz", ".zip")):
            pages, total = await asyncio.to_thread(_archive_pages, src, Path(tmp))
        else:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "upload a PDF, a CBZ or a ZIP of pages"
            )
        if not pages:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "there are no pages in that file")
        store = AssetStore(session)
        ids: list[uuid.UUID] = []
        for page in pages:
            mime = (
                "image/png"
                if page.suffix == ".png"
                else ("image/webp" if page.suffix == ".webp" else "image/jpeg")
            )
            asset = await store.put_path(page, kind=AssetKind.IMAGE, mime=mime)
            ids.append(asset.id)
    await session.commit()
    log.info("generate.comic.pages", user=str(user.id), pages=len(ids), total=total)
    return PagesOut(page_asset_ids=ids, left_out=max(0, total - len(ids)))


def _head(path: Path) -> bytes:
    with path.open("rb") as f:
        return f.read(4)


async def _pdf_pages(src: Path, tmp: Path) -> tuple[list[Path], int]:
    """Each page of a PDF as a JPEG about 1600 px on its long side, and how many there were."""
    info = await asyncio.create_subprocess_exec(
        "pdfinfo", str(src), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    out, _ = await info.communicate()
    total = next(
        (
            int(line.split()[-1])
            for line in out.decode(errors="ignore").splitlines()
            if line.startswith("Pages:")
        ),
        0,
    )
    if info.returncode != 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that PDF could not be opened")
    run = await asyncio.create_subprocess_exec(
        "pdftoppm",
        "-jpeg",
        "-jpegopt",
        "quality=88",
        "-scale-to",
        "1600",
        "-l",
        str(PAGES_MAX),
        str(src),
        str(tmp / "page"),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await run.communicate()
    if run.returncode != 0:
        log.warning("generate.comic.pdf_failed", error=err.decode(errors="ignore")[:300])
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that PDF could not be read")
    pages = sorted(
        await asyncio.to_thread(lambda: list(tmp.glob("page-*.jpg"))),
        key=lambda p: int(p.stem.rsplit("-", 1)[1]),
    )
    return pages, total or len(pages)


def _archive_pages(src: Path, tmp: Path) -> tuple[list[Path], int]:
    """The pictures in a CBZ or ZIP, in the order their names sort — the way readers read them."""
    try:
        book = zipfile.ZipFile(src)
    except zipfile.BadZipFile:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "that archive could not be opened"
        ) from None
    with book:
        names = sorted(
            (
                n
                for n in book.namelist()
                if n.lower().endswith(_PAGE_SUFFIXES) and not n.startswith("__MACOSX")
            ),
            key=_natural,
        )
        pages: list[Path] = []
        for i, n in enumerate(names[:PAGES_MAX]):
            target = tmp / f"page-{i:03d}{Path(n).suffix.lower()}"
            target.write_bytes(book.read(n))
            pages.append(target)
    return pages, len(names)


def _natural(name: str) -> list[object]:
    """`page2` before `page10`."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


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


#: About how long a written line is spoken — what a story of so many seconds is likely to
#: have as scenes, for the price shown before it is written.
LINE_MS = 5_000


def _story_price(seconds: int, voice: str | None) -> int:
    """About what a written video of `seconds` holds when drafted: a picture a line, and a
    voice for that long. An estimate until the story is written: the exact price is quoted
    again then, before anything is drawn."""
    lines = max(3, round(seconds * 1000 / LINE_MS))
    return lines * _draw_each() + int(voice_at_draft(Recipe.EXPLAINER.value, seconds * 1000, voice))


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

    #: Nothing is held here: the story is written (free), then shown with its cast and its
    #: exact price, and "Draw it" is what spends — refused there if the balance is short, with
    #: the story kept and the way to credits beside it.
    if body.script.strip():
        language, _, timed = _script(body.script, channel.language)
        price = _script_price(timed, body.voice_id)
    else:
        language = body.language or detect(body.idea) or channel.language or "en"
        pack = get_pack(language)
        budget = int(pack.typography.cps * body.seconds * 0.85)
        written = await makers.write_script(body.idea, body.kind, language, budget)
        _, _, timed = _script("\n".join(written), language)
        allowed = _minutes(body.seconds * 1000)
        while len(timed) > 2 and _minutes(sum(ms for _, ms in timed)) > allowed:
            del timed[-2]
        price = _script_price(timed, body.voice_id)

    members = await _members(session, channel.id, body.cast)
    project = await _script_project(
        session, channel.id, timed, language, body.look, body.aspect, body.voice_id, body.kind
    )
    #: Priced with the voice it will be spoken in — the one picked, or the one given it.
    price = _script_price(timed, project.voice_id)
    if members:
        price += await _cast_scenes(session, project, members)
    #: Whoever else recurs in the story is found now and drawn once at "Draw it", so the
    #: grandmother of scene two is the grandmother of scene ten without anyone being asked.
    #: Nothing is drawn until then: the story, its cast and its exact price are shown first.
    await _plan_cast(session, channel, project, [x for x, _ in timed], language, body.look, members)
    plan = await session.get(PlanRow, project.current_plan_id)
    if plan is not None:
        plan.content = {**(plan.content or {}), "await_draw": True}
        await session.commit()
    return CreationOut(project_id=project.id, price=price)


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


async def _cast_scenes(
    session: Session, project: Project, members: list[tuple[LibraryItem, uuid.UUID]]
) -> int:
    """Draw every scene a cast member is in from their picture: who is in which line is read
    from the script, and those scenes are redrawn from the person (or, with nobody, the place)
    — each priced as the restyle it is, in place of the drawing it would have been. Kept on
    the plan, so the editor can show who is where. Returns what that changes in the price."""
    plan = await session.get(PlanRow, project.current_plan_id)
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    presence = await makers.cast_in(
        [s.script_line for s in scenes],
        [(item.name, item.kind, item.description) for item, _ in members],
    )
    where: dict[str, list[str]] = {}
    drawn = 0
    for scene, present in zip(scenes, presence, strict=True):
        if not present:
            continue
        where[str(scene.id)] = [str(members[i][0].id) for i in present]
        #: Everyone in it, people before places, as many as a picture can be drawn from.
        order = sorted(present, key=lambda i: members[i][0].kind != "person")
        scene.ref_asset_ids = [str(members[i][1]) for i in order[:MAX_CAST_REFS]]
        scene.prompt = cast_prompt(scene.prompt)
        drawn += 1
    if plan is not None:
        plan.content = {
            **(plan.content or {}),
            "cast": [
                {"id": str(item.id), "name": item.name, "kind": item.kind, "face": str(face)}
                for item, face in members
            ],
            "cast_ids": [str(item.id) for item, _ in members],
            "cast_scenes": where,
        }
    await session.commit()
    log.info("generate.cast", project=str(project.id), members=len(members), scenes=drawn)
    return drawn * (int(restyle_price(enabled())) - _draw_each())


# ------------------------------------------------------------------------------ Trends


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


async def _asset(session: Session, asset_id: uuid.UUID | None, kind: AssetKind, what: str) -> Asset:
    found = await session.get(Asset, asset_id) if asset_id else None
    if found is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"add {what}")
    if found.kind != kind.value and not (kind is AssetKind.VIDEO and found.kind == "clip"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"that is not {what}")
    return found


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
            trend.prompt,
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
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to make this",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )
    project, plan = await _project(session, channel.id, EFFECT_TITLES[e], language, body.aspect, e)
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


# ------------------------------------------------------------------------- Editor magic

#: How a restyle redraws a scene's picture, by look. The composition is kept: it is the same
#: scene, said over the same words, only drawn another way.
RESTYLES: dict[str, str] = {
    "anime": "Redraw this picture as a vivid full-colour anime illustration with warm, Studio "
    "Ghibli light. Keep the same people, faces, clothes, poses and composition.",
    "manga": "Redraw this picture as a black-and-white manga panel: clean ink lines, screentone "
    "shading, strong contrast. Keep the same people, poses and composition.",
    "old_film": "Make this picture look like a photograph on old film from the 1960s: faded warm "
    "colour, soft grain, a gentle vignette. Keep everything in it the same.",
    "watercolour": "Repaint this picture as a soft watercolour painting on textured paper, with "
    "loose washes of colour. Keep the same people, poses and composition.",
    "figure": EDITS["figure"],
}
#: The changes that leave a picture, and those that make the scene a video.
PICTURE_MAGIC = {"restyle", "face_swap"}
VIDEO_MAGIC = {"talk", "dance"}


async def _scene_project(session: Session, scene: Scene) -> Project:
    project = await session.scalar(
        select(Project)
        .join(PlanRow, PlanRow.project_id == Project.id)
        .where(PlanRow.id == scene.plan_id)
    )
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such scene")
    return project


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


@router.get("/magic/{scene_id}/price", response_model=AdPriceOut)
async def magic_price(
    scene_id: uuid.UUID,
    effect: str,
    session: Session,
    user: CurrentUser,
    video: uuid.UUID | None = None,
) -> AdPriceOut:
    """What a change to this scene will hold, from the same inputs it will be made from."""
    scene = await owned_scene(session, scene_id, user)
    clip = await session.get(Asset, video) if video else None
    return AdPriceOut(
        shots=1, price=_magic_price(effect, scene, await _scene_project(session, scene), clip)
    )


@router.post("/magic/{scene_id}", response_model=SceneOut, status_code=status.HTTP_202_ACCEPTED)
async def magic(scene_id: uuid.UUID, body: MagicIn, session: Session, user: CurrentUser) -> Scene:
    """Change one scene of a video in the editor: restyle its picture, put a face in it, let
    it say its line, or make it dance. One job, one hold, like the Generate tools.

    The picture as it was is kept on the scene (`before_asset_id`) until the creator keeps
    the change or puts it back — and a second try starts from that picture, not from the
    first try. A change that leaves a picture replaces the scene's still; one that makes a
    video becomes its finished clip, over the still.
    """
    scene = await owned_scene(session, scene_id, user)
    project = await _scene_project(session, scene)
    e = body.effect
    if e in NEEDS_CONSENT | {"talk"} and not body.consent:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "confirm the faces are yours, or that you have permission"
        )
    if scene.state in (SceneState.PREVIEWING.value, SceneState.UPGRADING.value):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This scene is still being made. Wait a moment."
        )
    before_id = scene.before_asset_id or scene.preview_asset_id
    still = await session.get(Asset, before_id) if before_id else None
    if still is None or still.kind != AssetKind.IMAGE.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "This scene has no picture to change yet.")
    if e in PICTURE_MAGIC and scene.final_asset_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This scene moves now. Go back to its picture to change it."
        )

    refs, prompt, label = [still], "", str(e)
    clip: Asset | None = None
    if e == "restyle":
        if body.look is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick a look")
        prompt, label = RESTYLES[body.look], f"restyle:{body.look}"
    elif e == "face_swap":
        refs.append(
            await _asset(session, body.face_asset_id, AssetKind.IMAGE, "a photo of the face")
        )
    elif e == "dance":
        clip = await _asset(session, body.video_asset_id, AssetKind.VIDEO, "the dance video")
        refs.append(clip)
    elif not (project.voice_id and speak.can_speak(project.language)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick a voice for this video first")

    price = _magic_price(e, scene, project, clip)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits for that",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )

    picture = e in PICTURE_MAGIC
    scene.before_asset_id = still.id
    scene.magic = label
    scene.tier = (Tier.IMAGE_MOTION if picture else Tier.MID_VIDEO).value
    target = SceneState.PREVIEWING if picture else SceneState.UPGRADING
    if scene.state != target.value:
        try:
            assert_transition(SceneState(scene.state), target)
        except ValueError:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "This scene is in the middle of another change."
            ) from None
    scene.state = target.value
    scene.error = None
    job_id = await Queue(session).enqueue(
        Stage.GENERATE,
        {
            "scene_id": str(scene.id),
            "user_id": str(user.id),
            "language": project.language,
            "seed": uuid.uuid4().int % 10_000,
            "magic": {"effect": e, "refs": [str(a.id) for a in refs], "prompt": prompt},
        },
        project=project.id,
    )
    await ledger.reserve(user.id, Cents(price), job_id=job_id)
    await session.commit()
    log.info("generate.magic", scene=str(scene.id), effect=label, price=price)
    return scene


@router.post("/magic/{scene_id}/keep", response_model=SceneOut)
async def keep_magic(scene_id: uuid.UUID, session: Session, user: CurrentUser) -> Scene:
    """Keep the change: the picture from before it is let go."""
    scene = await owned_scene(session, scene_id, user)
    scene.before_asset_id, scene.magic = None, None
    await session.commit()
    return scene


@router.post("/magic/{scene_id}/undo", response_model=SceneOut)
async def undo_magic(scene_id: uuid.UUID, session: Session, user: CurrentUser) -> Scene:
    """Put the picture from before the change back. What the change cost is not returned —
    it was made — which the editor says before it is pressed."""
    scene = await owned_scene(session, scene_id, user)
    if scene.before_asset_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "there is no change to undo")
    if scene.state in (SceneState.PREVIEWING.value, SceneState.UPGRADING.value):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This scene is still being made. Wait a moment."
        )
    if (scene.magic or "").split(":")[0] in VIDEO_MAGIC:
        scene.final_asset_id = None
    else:
        scene.preview_asset_id = scene.before_asset_id
    scene.tier = Tier.IMAGE_MOTION.value
    scene.state = SceneState.PREVIEW_READY.value
    scene.error = None
    scene.before_asset_id, scene.magic = None, None
    await session.commit()
    return scene


@router.get("/ideas/{project_id}", response_model=list[IdeaOut])
async def ideas(project_id: uuid.UUID, session: Session, user: CurrentUser) -> list[IdeaOut]:
    """Up to three changes that would lift this video, each ready to be made in one press.

    Written once per set of lines and kept on the plan, so opening the editor again asks
    nobody anything; changing the words asks again. Only scenes that are still pictures with
    nothing pending are offered, and a line is offered speaking only when there is a voice.
    """
    project = await owned_project(session, project_id, user)
    row = await session.get(PlanRow, project.current_plan_id) if project.current_plan_id else None
    if row is None:
        return []
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == row.id).order_by(Scene.index))
    )
    if not scenes or any(s.source_start_ms is not None for s in scenes):
        return []
    lines = [(s.script_line, s.prompt) for s in scenes]
    key = hashlib.sha256(json.dumps(lines).encode()).hexdigest()[:16]
    kept = (row.content or {}).get("ideas") or {}
    if kept.get("key") == key:
        picked = [makers.Idea.model_validate(i) for i in kept.get("ideas") or []]
    else:
        picked = await makers.ideas(lines, project.language)
        row.content = {
            **(row.content or {}),
            "ideas": {"key": key, "ideas": [i.model_dump() for i in picked]},
        }
        await session.commit()

    out: list[IdeaOut] = []
    for idea in picked:
        scene = scenes[idea.scene] if idea.scene < len(scenes) else None
        if (
            scene is None
            or scene.state != SceneState.PREVIEW_READY.value
            or scene.final_asset_id is not None
            or scene.before_asset_id is not None
            or (idea.effect == "talk" and not project.voice_id)
        ):
            continue
        out.append(
            IdeaOut(
                scene_id=scene.id,
                effect=idea.effect,
                look=idea.look,
                title=idea.title,
                price=_magic_price(idea.effect, scene, project, None),
            )
        )
    return out


# ------------------------------------------------------------------------- Animate it all


async def _stills(session: Session, project: Project) -> list[Scene]:
    """The scenes still pictures that could move: drawn, idle, and not moving already."""
    if project.current_plan_id is None:
        return []
    rows = await session.scalars(
        select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
    )
    out: list[Scene] = []
    for scene in rows:
        if scene.state != SceneState.PREVIEW_READY.value or scene.final_asset_id is not None:
            continue
        still = await session.get(Asset, scene.preview_asset_id) if scene.preview_asset_id else None
        if still is not None and still.kind == AssetKind.IMAGE.value:
            out.append(scene)
    return out


@router.get("/animate/{project_id}/price", response_model=AdPriceOut)
async def animate_price(project_id: uuid.UUID, session: Session, user: CurrentUser) -> AdPriceOut:
    """What moving every still scene would hold — each priced as its own Move."""
    project = await owned_project(session, project_id, user)
    stills = await _stills(session, project)
    return AdPriceOut(
        shots=len(stills), price=sum(_magic_price("move", x, project, None) for x in stills)
    )


@router.post(
    "/animate/{project_id}", response_model=AdPriceOut, status_code=status.HTTP_202_ACCEPTED
)
async def animate(project_id: uuid.UUID, session: Session, user: CurrentUser) -> AdPriceOut:
    """Move every still scene at once: one job and one hold per scene, as Move makes them, and
    refused whole — before anything is queued — when the balance does not cover them all."""
    project = await owned_project(session, project_id, user)
    stills = await _stills(session, project)
    price = sum(_magic_price("move", x, project, None) for x in stills)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to move every scene",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )
    for scene in stills:
        scene.tier = Tier.MID_VIDEO.value
        scene.before_asset_id, scene.magic = None, None
        await session.flush()
        await _queue_and_hold(session, scene, user)
        #: Working from the moment it is asked for, not from when a worker reaches it.
        scene.state = SceneState.UPGRADING.value
    await session.commit()
    log.info("generate.animate", project=str(project.id), scenes=len(stills), price=price)
    return AdPriceOut(shots=len(stills), price=price)


# ------------------------------------------------------------------------- Cast in the editor


def _idle(scene: Scene) -> bool:
    """Neither being made nor already moving — a scene a cast change may draw again."""
    busy = (SceneState.PREVIEWING.value, SceneState.UPGRADING.value)
    return scene.state not in busy and scene.final_asset_id is None


async def _cast_work(
    session: Session, project: Project, item: LibraryItem, mode: str
) -> tuple[list[Scene], uuid.UUID, list[str]]:
    """The scenes a cast change would draw, the picture it draws them from, and every scene
    the item is in afterwards. Scenes that move already, or are being made, are left alone."""
    ((_, face),) = await _members(session, project.channel_id, [item.id])
    plan = await session.get(PlanRow, project.current_plan_id)
    content = (plan.content if plan else None) or {}
    where: dict[str, list[str]] = content.get("cast_scenes") or {}
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    old = next((m["face"] for m in content.get("cast") or [] if m["id"] == str(item.id)), None)
    if mode == "refresh":
        mine = [sc for sc in scenes if str(item.id) in where.get(str(sc.id), [])]
        todo = [sc for sc in mine if _idle(sc) and sc.ref_asset_ids == ([old] if old else [])]
        return todo, face, [str(sc.id) for sc in mine]
    presence = await makers.cast_in(
        [sc.script_line for sc in scenes], [(item.name, item.kind, item.description)]
    )
    mine = [sc for sc, p in zip(scenes, presence, strict=True) if p]
    todo = [sc for sc in mine if _idle(sc) and not sc.ref_asset_ids]
    return todo, face, [str(sc.id) for sc in mine]


@router.get("/cast/{project_id}/price", response_model=AdPriceOut)
async def cast_price(
    project_id: uuid.UUID,
    item: uuid.UUID,
    mode: str,
    session: Session,
    user: CurrentUser,
) -> AdPriceOut:
    """How many scenes a cast change would draw, and what that holds."""
    project = await owned_project(session, project_id, user)
    found = await session.get(LibraryItem, item)
    if found is None or found.channel_id != project.channel_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such character or place")
    todo, _, _ = await _cast_work(session, project, found, mode)
    return AdPriceOut(shots=len(todo), price=len(todo) * int(restyle_price(enabled())))


@router.post("/cast/{project_id}", response_model=AdPriceOut, status_code=status.HTTP_202_ACCEPTED)
async def cast(
    project_id: uuid.UUID, body: CastIn, session: Session, user: CurrentUser
) -> AdPriceOut:
    """Draw a library character's or place's scenes from their picture: the ones they newly
    appear in (`add`), or the ones already drawn from an older picture of them (`refresh`).
    One job and one hold per scene, refused whole when the balance cannot cover them all."""
    project = await owned_project(session, project_id, user)
    item = await session.get(LibraryItem, body.item_id)
    if item is None or item.channel_id != project.channel_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such character or place")
    todo, face, mine = await _cast_work(session, project, item, body.mode)
    each = int(restyle_price(enabled()))
    price = len(todo) * each
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to draw those scenes",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )
    queue, ledger = Queue(session), Ledger(session)
    for scene in todo:
        scene.ref_asset_ids = [str(face)]
        scene.prompt = cast_prompt(scene.prompt)
        scene.tier = Tier.IMAGE_MOTION.value
        scene.before_asset_id, scene.magic, scene.error = None, None, None
        scene.state = SceneState.PREVIEWING.value
        await session.flush()
        job = await queue.enqueue(
            Stage.GENERATE,
            {
                "scene_id": str(scene.id),
                "user_id": str(user.id),
                "language": project.language,
                "seed": uuid.uuid4().int % 10_000,
            },
            project=project.id,
        )
        await ledger.reserve(user.id, Cents(each), job_id=job)
    plan = await session.get(PlanRow, project.current_plan_id)
    if plan is not None:
        content = plan.content or {}
        members = [m for m in content.get("cast") or [] if m["id"] != str(item.id)]
        members.append(
            {"id": str(item.id), "name": item.name, "kind": item.kind, "face": str(face)}
        )
        where = {
            k: [x for x in v if x != str(item.id)]
            for k, v in (content.get("cast_scenes") or {}).items()
        }
        for sid in mine:
            where.setdefault(sid, []).append(str(item.id))
        plan.content = {
            **content,
            "cast": members,
            "cast_ids": [m["id"] for m in members],
            "cast_scenes": {k: v for k, v in where.items() if v},
        }
    await session.commit()
    log.info("generate.cast.apply", project=str(project.id), mode=body.mode, scenes=len(todo))
    return AdPriceOut(shots=len(todo), price=price)


@router.put("/motion/{project_id}", response_model=MotionIn)
async def set_motion(
    project_id: uuid.UUID, body: MotionIn, session: Session, user: CurrentUser
) -> MotionIn:
    """How the scenes move (a slow push, or held still) and meet (a cut, or a fade through
    black). Free: the export reads it when it is made."""
    project = await owned_project(session, project_id, user)
    plan = await session.get(PlanRow, project.current_plan_id) if project.current_plan_id else None
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such video")
    plan.content = {**(plan.content or {}), "motion": body.model_dump()}
    await session.commit()
    return body


# ------------------------------------------------------------------------- Draw it

#: How many of a scene's cast it is drawn from: past three, the model blends them.
MAX_CAST_REFS = 3

#: When a scene queued to wait for its cast member's picture would run on its own: never.
#: It is released the moment the picture lands — see `stages.release_cast_scenes`.
WAIT = datetime(2100, 1, 1, tzinfo=UTC)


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
    workshop, plan = await _project(session, channel_id, member.name, language, "9:16", "library")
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


async def _face_scene(session: Session, item: LibraryItem) -> Scene | None:
    found: Scene | None = await session.scalar(
        select(Scene)
        .join(PlanRow, PlanRow.id == Scene.plan_id)
        .where(PlanRow.project_id == item.project_id, Scene.index == 0)
    )
    return found


async def _draw_plan(
    session: Session, project: Project, skip: list[uuid.UUID]
) -> tuple[list[Scene], list[tuple[LibraryItem, Scene, list[Scene]]]]:
    """What "Draw it" draws: every scene, and the cast members kept — each with their face
    scene and the scenes they are in. A scene two members share is in both lists: it is drawn
    from both pictures."""
    plan = await session.get(PlanRow, project.current_plan_id)
    content = (plan.content if plan else None) or {}
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    by_id = {str(sc.id): sc for sc in scenes}
    cast: list[tuple[LibraryItem, Scene, list[Scene]]] = []
    for m in content.get("cast_plan") or []:
        item_id = uuid.UUID(str(m["item_id"]))
        if item_id in skip:
            continue
        item = await session.get(LibraryItem, item_id)
        face = await _face_scene(session, item) if item else None
        if item is None or face is None:
            continue
        mine = [
            by_id[sid]
            for sid in m.get("scene_ids") or []
            if sid in by_id and not by_id[sid].ref_asset_ids
        ]
        if mine:
            cast.append((item, face, mine))
    return scenes, cast


def _draw_quote(
    project: Project,
    scenes: list[Scene],
    cast: list[tuple[LibraryItem, Scene, list[Scene]]],
    quality: str = "standard",
    local: frozenset[str] = frozenset(),
) -> DrawQuoteOut:
    draw = int(image_price(enabled(), Aspect.VERTICAL))
    restyle = int(restyle_price(enabled()))
    in_cast = {sc.id for _, _, mine in cast for sc in mine}
    undrawn = [face for _, face, _ in cast if face.state != SceneState.PREVIEW_READY.value]
    todo = [sc for sc in scenes if not (sc.preview_asset_id or sc.final_asset_id)]
    moving = [sc for sc in todo if Tier(sc.tier) is Tier.PREMIUM_VIDEO and not sc.ref_asset_ids]
    plain = [
        sc for sc in todo if sc.id not in in_cast and not sc.ref_asset_ids and sc not in moving
    ]
    redrawn = [sc for sc in todo if sc.ref_asset_ids]
    voice = int(
        voice_at_draft(project.recipe, sum(sc.duration_ms for sc in scenes), project.voice_id)
    )
    cast_scenes = len(in_cast) + len(redrawn)
    tune = int(MUSIC) if _makes_music(project) else 0
    shots = sum(_shot_price(quality, str(sc.id) in local) for sc in moving)
    total = len(plain) * draw + len(undrawn) * draw + cast_scenes * restyle + shots + voice + tune
    return DrawQuoteOut(
        shots=len(moving),
        scenes=len(plain),
        cast=len(undrawn),
        cast_scenes=cast_scenes,
        voice=voice,
        music=tune,
        total=total,
    )


async def _local(session: Session, project: Project) -> frozenset[str]:
    """The scenes that show Myanmar people — made on Gemini, and priced as it is."""
    plan = await session.get(PlanRow, project.current_plan_id)
    return frozenset(((plan.content if plan else None) or {}).get("local_scenes") or [])


def _makes_music(project: Project) -> bool:
    """Whether "Draw it" makes music too: a video without any, where Lyria can be asked."""
    return bool(get_settings().gemini_api_key) and not (project.dub_audio or {}).get("music")


async def _music_prompt(session: Session, project: Project, mood: str = "") -> str:
    plan = await session.get(PlanRow, project.current_plan_id)
    content = (plan.content if plan else None) or {}
    if mood.strip():
        return music_mod.from_mood(mood)
    if content.get("pack") in explainers.PACKS:
        return music_mod.from_mood(explainers.PACKS[content["pack"]].mood)
    return music_mod.prompt_for(content.get("tool"), content.get("look"))


@router.get("/draw/{project_id}/price", response_model=DrawQuoteOut)
async def draw_price(
    project_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    skip: Annotated[list[uuid.UUID] | None, Query()] = None,
    quality: VideoQuality = "standard",
) -> DrawQuoteOut:
    """What drawing the story will hold — the same sum "Draw it" holds."""
    project = await owned_project(session, project_id, user)
    scenes, cast = await _draw_plan(session, project, skip or [])
    return _draw_quote(project, scenes, cast, quality, await _local(session, project))


@router.post(
    "/draw/{project_id}", response_model=DrawQuoteOut, status_code=status.HTTP_202_ACCEPTED
)
async def draw(
    project_id: uuid.UUID, body: DrawIn, session: Session, user: CurrentUser
) -> DrawQuoteOut:
    """Draw the story: its cast once each, every scene, and the voice — one hold per job, all
    taken now, and refused whole if the balance does not cover them.

    A scene with a cast member waits for that member's picture: it is queued to run never,
    with its credits held, and released the moment the picture lands — so it is drawn *from*
    the picture, and the member is the same in every scene. Members left out are drawn from
    words like everyone else.
    """
    project = await owned_project(session, project_id, user)
    scenes, cast = await _draw_plan(session, project, body.skip)
    local = await _local(session, project)
    quote = _draw_quote(project, scenes, cast, body.quality, local)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if quote.total > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to draw this",
                "needed": quote.total,
                "available": int(available),
                "short_by": quote.total - int(available),
            },
        )
    queue = Queue(session)
    draw_each = Cents(int(image_price(enabled(), Aspect.VERTICAL)))
    restyle_each = Cents(int(restyle_price(enabled())))

    async def hold(job: uuid.UUID, price: Cents) -> None:
        if job not in await _jobs_held(session, [job]):
            await ledger.reserve(user.id, price, job_id=job)

    def drawn(face: Scene) -> bool:
        return face.state == SceneState.PREVIEW_READY.value and bool(face.preview_asset_id)

    members: list[dict[str, Any]] = []
    where: dict[str, list[str]] = {}
    in_scene: dict[uuid.UUID, list[tuple[LibraryItem, Scene]]] = {}
    for item, face, mine in cast:
        members.append(
            {
                "id": str(item.id),
                "name": item.name,
                "kind": item.kind,
                "face": str(face.preview_asset_id) if drawn(face) else None,
            }
        )
        for sc in mine:
            where.setdefault(str(sc.id), []).append(str(item.id))
            in_scene.setdefault(sc.id, []).append((item, face))
        if drawn(face):
            continue
        #: Each member still to be drawn is drawn once, first.
        face.state = SceneState.PREVIEWING.value
        await session.flush()
        face_job = await queue.enqueue(
            Stage.GENERATE,
            {
                "scene_id": str(face.id),
                "user_id": str(user.id),
                "language": project.language,
                "seed": uuid.uuid4().int % 10_000,
            },
            project=item.project_id,
        )
        await hold(face_job, draw_each)

    #: Each scene with someone in it: drawn now from the pictures there are, or queued to wait
    #: for the ones still being drawn — with its credits held either way.
    in_cast = set(in_scene)
    by_id = {sc.id: sc for sc in scenes}
    waiting: dict[str, dict[str, Any]] = {}
    notes: dict[uuid.UUID, list[dict[str, str]]] = {}
    for scene_id, present in in_scene.items():
        sc = by_id[scene_id]
        present = present[:MAX_CAST_REFS]
        sc.ref_asset_ids = [str(face.preview_asset_id) for _, face in present if drawn(face)]
        pending = [(item, face) for item, face in present if not drawn(face)]
        if not pending:
            sc.prompt = cast_prompt(sc.prompt)
            await session.flush()
            job = await queue.enqueue(
                Stage.GENERATE,
                {"scene_id": str(sc.id), "user_id": str(user.id)},
                project=project.id,
            )
            await hold(job, restyle_each)
            continue
        #: Shown as being drawn from now: it is, as soon as its people are.
        sc.state = SceneState.PREVIEWING.value
        await session.flush()
        job = await queue.enqueue(
            Stage.GENERATE,
            {"scene_id": str(sc.id), "user_id": str(user.id)},
            run_after=WAIT,
            project=project.id,
        )
        await hold(job, restyle_each)
        waiting[str(sc.id)] = {"job": str(job), "items": [str(item.id) for item, _ in pending]}
        for item, face in pending:
            notes.setdefault(face.plan_id, []).append(
                {
                    "plan_id": str(project.current_plan_id),
                    "scene_id": str(sc.id),
                    "item_id": str(item.id),
                }
            )
    for workshop_id, then in notes.items():
        workshop = await session.get(PlanRow, workshop_id)
        if workshop is not None:
            earlier = list((workshop.content or {}).get("then") or [])
            workshop.content = {**(workshop.content or {}), "then": [*earlier, *then]}

    for sc in scenes:
        if sc.id in in_cast or sc.preview_asset_id or sc.final_asset_id:
            continue
        job = await queue.enqueue(
            Stage.GENERATE, {"scene_id": str(sc.id), "user_id": str(user.id)}, project=project.id
        )
        if sc.ref_asset_ids:
            await hold(job, restyle_each)
        elif Tier(sc.tier) is Tier.PREMIUM_VIDEO:
            await hold(job, Cents(_shot_price(body.quality, str(sc.id) in local)))
        else:
            await hold(job, draw_each)

    runs = stages_for(project.recipe)
    voice_job = await _voice_job(queue, project, runs)
    if voice_job is not None and quote.voice:
        await hold(voice_job, Cents(quote.voice))
    if quote.music:
        music_job = await queue.enqueue(
            Stage.MUSIC,
            {
                "project_id": str(project.id),
                "user_id": str(user.id),
                "prompt": await _music_prompt(session, project),
            },
            project=project.id,
        )
        await hold(music_job, MUSIC)

    plan = await session.get(PlanRow, project.current_plan_id)
    if plan is not None:
        content = {k: v for k, v in (plan.content or {}).items() if k != "cast_plan"}
        content["quality"] = body.quality
        kept = [m for m in content.get("cast") or [] if m["id"] not in {x["id"] for x in members}]
        plan.content = {
            **content,
            "cast": kept + members,
            "cast_ids": [m["id"] for m in kept + members],
            "cast_scenes": {**(content.get("cast_scenes") or {}), **where},
            "waiting": {**(content.get("waiting") or {}), **waiting},
            "await_draw": False,
        }
    await session.commit()
    log.info("generate.draw", project=str(project.id), cast=len(cast), price=quote.total)
    return quote


# ------------------------------------------------------------------------- music


@router.get("/music/price", response_model=MusicOut)
async def music_price(user: CurrentUser) -> MusicOut:
    """What new music for a video holds."""
    return MusicOut(price=int(MUSIC))


@router.post("/music/{project_id}", response_model=MusicOut, status_code=status.HTTP_202_ACCEPTED)
async def make_music(
    project_id: uuid.UUID, body: MusicIn, session: Session, user: CurrentUser
) -> MusicOut:
    """New music made for a video, in place of the music it has — or under one with none.

    Each press is new music: the job carries its own token, so asking twice makes two
    tracks rather than finding the first one's job and answering with it.
    """
    project = await owned_project(session, project_id, user)
    if not get_settings().gemini_api_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "music is not set up here")
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if int(MUSIC) > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits for music",
                "needed": int(MUSIC),
                "available": int(available),
                "short_by": int(MUSIC) - int(available),
            },
        )
    job = await Queue(session).enqueue(
        Stage.MUSIC,
        {
            "project_id": str(project.id),
            "user_id": str(user.id),
            "prompt": await _music_prompt(session, project, body.mood),
            "replace": True,
            "token": uuid.uuid4().hex,
        },
        project=project.id,
    )
    await ledger.reserve(user.id, MUSIC, job_id=job)
    await session.commit()
    log.info("generate.music", project=str(project.id))
    return MusicOut(price=int(MUSIC))


# ------------------------------------------------------------------------- explainers

#: How many shots an explainer is priced at before it is written: three or four lines.
EXPLAINER_SHOTS = 4
#: How long each explainer shot is made: one line's worth, and what its price assumes.
SHOT_MS = 5_000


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


def _narrator(language: str) -> str | None:
    """An explainer's voice when none is picked: the informative one, where the language has
    it, else the first."""
    voices = [v.id for v in speak.voices_for(language)]
    return "Charon" if "Charon" in voices else next(iter(voices), None)


@router.get("/explainer/packs", response_model=list[ExplainerPackOut])
async def explainer_packs(user: CurrentUser) -> list[ExplainerPackOut]:
    """The kinds of explainer, each with ideas to tap."""
    return [
        ExplainerPackOut(id=p.id, name=p.name, ideas=list(p.ideas))
        for p in explainers.PACKS.values()
    ]


@router.get("/explainer/price", response_model=AdPriceOut)
async def explainer_price(
    channel: CurrentChannel,
    language: str | None = None,
    voice: str | None = None,
    quality: VideoQuality = "standard",
) -> AdPriceOut:
    """About what an explainer costs before it is written — four shots, the voice, music. The
    exact sum is shown with the lines, before anything is made."""
    lang = language or channel.language or "my"
    voice_cost = int(voice_at_draft(Recipe.EXPLAINER.value, 20_000, voice or _narrator(lang)))
    tune = int(MUSIC) if get_settings().gemini_api_key else 0
    return AdPriceOut(
        shots=EXPLAINER_SHOTS,
        price=EXPLAINER_SHOTS * _shot_price(quality) + voice_cost + tune,
    )


@router.post("/explainer", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def explainer(
    body: ExplainerIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Research a topic, write it into three or four lines with a shot under each, and set it
    up to be made: nothing is spent until "Make it" on the screen that shows the lines, the
    sources and the exact price."""
    language = body.language or channel.language or "my"
    try:
        written = await explainers.write(body.topic.strip(), body.pack, language)
    except explainers.ExplainerError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    if written.refused or not written.lines:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{written.refused or 'That topic is not one Lumina explains.'} Try science, nature, "
            f"or history before {explainers.BEFORE_YEAR}.",
        )
    project, plan = await _project(
        session, channel.id, written.title, language, body.aspect, "explainer"
    )
    project.voice_id = body.voice_id or _narrator(language)
    plan.content = {
        **plan.content,
        "look": "cinematic",
        "pack": body.pack,
        "topic": body.topic.strip(),
        "sources": written.sources,
        "await_draw": True,
    }
    scenes: list[Scene] = []
    for i, line in enumerate(written.lines):
        scenes.append(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt=line.shot,
                script_line=line.say,
                caption=line.say,
                #: One five-second shot. The voice then times the scene to its line, and the
                #: shot is slowed a little to fit (`ffmpeg.shot`). Not the reading estimate:
                #: past seven seconds the shot would be made at ten, and cost twice the price.
                duration_ms=SHOT_MS,
                tier=Tier.PREMIUM_VIDEO.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    session.add_all(scenes)
    await session.flush()
    #: Shots of Myanmar go to a model that dresses people as Burmese — see `stages._extra`.
    plan.content = {
        **plan.content,
        "local_scenes": [
            str(sc.id) for sc, line in zip(scenes, written.lines, strict=True) if line.local
        ],
    }
    await session.commit()
    log.info(
        "generate.explainer", project=str(project.id), pack=body.pack, lines=len(written.lines)
    )
    return CreationOut(
        project_id=project.id,
        price=sum(_shot_price(local=line.local) for line in written.lines),
    )
