"""Comic to video: comic or manga pages become narrated scenes."""

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import HTTPException, status

from lumina.api import holds
from lumina.api.deps import (
    AssetsDep,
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
    ComicVideoIn,
    CreationOut,
)
from lumina.db.models import Scene
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import Recipe, SceneState, Tier
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import (
    restyle_price,
    voice_at_draft,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger
from lumina.state.projects import new_project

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
    pages = [await _picture(session, pid, user) for pid in body.page_asset_ids]
    price = _comic_price(len(pages), body.style, body.voice_id)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits to make this", price, available)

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
    await usable_voice(session, channel, language, body.voice_id)
    project, plan = await new_project(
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
            Stage.SPEAK,
            {"plan_id": str(plan.id), "language": language},
            project=project.id,
        )
        await Ledger(session).reserve(user.id, Cents(price), job_id=voice_job)
    await session.commit()
    log.info("generate.comic", project=str(project.id), pages=len(pages), style=body.style)
    return CreationOut(project_id=project.id, price=price)
