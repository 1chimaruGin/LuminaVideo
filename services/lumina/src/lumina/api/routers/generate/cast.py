"""The cast in the editor: who appears in which scene, and how they move."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import (
    CurrentUser,
    Session,
    owned_project,
)
from lumina.api.routers.generate._shared import (
    _members,
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
    CastIn,
    MotionIn,
)
from lumina.db.models import LibraryItem, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState, Tier
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.cast import cast_prompt
from lumina.intelligence.pricing import (
    restyle_price,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger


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
        raise holds.short_of_credits("not enough credits to draw those scenes", price, available)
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
