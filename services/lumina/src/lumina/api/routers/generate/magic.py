"""Editor magic: restyling, moving and keeping or undoing changes to one scene."""

from __future__ import annotations

import hashlib
import json
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import (
    CurrentUser,
    Session,
    my_asset,
    owned_project,
    owned_scene,
)
from lumina.api.routers.generate._shared import (
    _asset,
    _magic_price,
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
    IdeaOut,
    MagicIn,
    SceneOut,
)
from lumina.db.models import Asset, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState, Tier, assert_transition
from lumina.execution import speak
from lumina.intelligence import makers
from lumina.queue import Queue
from lumina.state.ledger import Ledger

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
    "figure": "Turn the person in this photo into a collectible action figure, standing inside "
    "clear plastic blister packaging on a printed cardboard backing, with a few small "
    "accessories beside them. Product photo, studio light. Keep their face recognisable.",
}
#: The changes that leave a picture, and those that make the scene a video.
PICTURE_MAGIC = {"restyle", "face_swap"}
VIDEO_MAGIC = {"talk"}


async def _scene_project(session: Session, scene: Scene) -> Project:
    project = await session.scalar(
        select(Project)
        .join(PlanRow, PlanRow.project_id == Project.id)
        .where(PlanRow.id == scene.plan_id)
    )
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such scene")
    return project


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
    clip = await my_asset(session, video, user)
    return AdPriceOut(
        shots=1, price=_magic_price(effect, scene, await _scene_project(session, scene), clip)
    )


@router.post("/magic/{scene_id}", response_model=SceneOut, status_code=status.HTTP_202_ACCEPTED)
async def magic(scene_id: uuid.UUID, body: MagicIn, session: Session, user: CurrentUser) -> Scene:
    """Change one scene of a video in the editor: restyle its picture, put a face in it, let
    or let it say its line. One job, one hold, like the Generate tools.

    The picture as it was is kept on the scene (`before_asset_id`) until the creator keeps
    the change or puts it back — and a second try starts from that picture, not from the
    first try. A change that leaves a picture replaces the scene's still; one that makes a
    video becomes its finished clip, over the still.
    """
    scene = await owned_scene(session, scene_id, user)
    project = await _scene_project(session, scene)
    e = body.effect
    if e in {"face_swap", "talk"} and not body.consent:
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
            await _asset(session, body.face_asset_id, AssetKind.IMAGE, "a photo of the face", user)
        )
    elif not (project.voice_id and speak.can_speak(project.language)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick a voice for this video first")

    price = _magic_price(e, scene, project, clip)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits for that", price, available)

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
