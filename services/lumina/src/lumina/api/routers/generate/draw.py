"""Draw it: a story's pictures, cast references and music, priced and made together."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Query, status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import (
    CurrentUser,
    Session,
    owned_project,
)
from lumina.api.routers.generate._shared import (
    MAX_CAST_REFS,
    _music_prompt,
    _shot_price,
    log,
    router,
)
from lumina.api.schemas import (
    DrawIn,
    DrawQuoteOut,
    VideoQuality,
)
from lumina.config import get_settings
from lumina.db.models import LibraryItem, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, SceneState, Tier
from lumina.execution.providers.enabled import enabled
from lumina.intelligence.cast import cast_prompt
from lumina.intelligence.pricing import (
    MUSIC,
    image_price,
    restyle_price,
    voice_at_draft,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger

#: When a scene queued to wait for its cast member's picture would run on its own: never.
#: It is released the moment the picture lands — see `stages.release_cast_scenes`.
WAIT = datetime(2100, 1, 1, tzinfo=UTC)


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
        raise holds.short_of_credits("not enough credits to draw this", quote.total, available)
    queue = Queue(session)
    draw_each = Cents(int(image_price(enabled(), Aspect.VERTICAL)))
    restyle_each = Cents(int(restyle_price(enabled())))

    async def hold(job: uuid.UUID, price: Cents) -> None:
        if job not in await holds.held(session, [job]):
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

    voice_job = await holds.voice_job(queue, project)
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
