"""Per-scene actions: edit, retime, reorder, regenerate, upgrade, revert.

The storyboard is the product, and its promise is that touching one card cannot disturb the
others. Every handler here takes exactly one scene's row lock and enqueues at most one job.
Nothing fans out; nothing rewrites the plan document.

Reordering is the one exception, and it is careful about it — see `move`.
"""

from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from lumina.api.deps import CurrentUser, Session, owned_plan, owned_scene
from lumina.api.schemas import (
    NameSourceAsk,
    NameSourceOut,
    NewScene,
    SceneEdit,
    SceneMove,
    SceneOut,
)
from lumina.db.models import Asset, Scene, User
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.plan import (
    DEFAULT_TIER,
    PREVIEW_TIERS,
    SceneState,
    Tier,
    assert_transition,
)
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers, translate
from lumina.intelligence.pricing import price_scene
from lumina.queue import Queue
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/scenes", tags=["scenes"])

log = structlog.get_logger(__name__)


@router.post("/plan/{plan_id}", response_model=SceneOut, status_code=status.HTTP_201_CREATED)
async def add_scene(
    plan_id: uuid.UUID, body: NewScene, session: Session, user: CurrentUser
) -> Scene:
    """Add a scene to a plan.

    The plan is a user-editable artifact, not hidden reasoning (invariant 5) — so the user
    gets to add a shot the planner did not think of, not merely edit the ones it wrote.

    Inserting reuses the same two-pass shuffle as `move`, and for the same reason: `index` is
    dense and unique per plan, so making room for a new row means every row after it moves,
    and assigning the final values directly would collide mid-statement.
    """
    plan = await owned_plan(session, plan_id, user)
    picture = await session.get(Asset, body.picture_asset_id) if body.picture_asset_id else None
    if body.picture_asset_id and (picture is None or picture.kind != AssetKind.IMAGE.value):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a photo")

    siblings = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index))
    )
    scene = Scene(
        plan_id=plan_id,
        index=len(siblings),  # provisional; the renumber below lands it
        prompt=body.prompt,
        script_line=body.script_line,
        caption=body.caption,
        duration_ms=body.duration_ms,
        source_start_ms=body.source_start_ms,
        source_asset_id=body.source_asset_id,
        tier=DEFAULT_TIER.value,
        state=SceneState.DRAFT.value,
        ref_asset_ids=[],
    )
    tool = (plan.content or {}).get("tool")
    if tool and picture is None and body.script_line.strip() and not body.prompt:
        #: A line added to a generated video is drawn like the lines it joins: what it shows
        #: written from what it says, in the look the video was made in.
        language = str((plan.content or {}).get("language") or "en")
        look = str((plan.content or {}).get("look") or "cinematic")
        written = await makers.picture_prompts([body.script_line.strip()], look, language)
        scene.prompt = written[0]
    if picture is not None:
        #: The creator's photo is the picture, as it is: ready, with nothing to draw — and the
        #: still that "Move" or a dance starts from.
        scene.tier = Tier.IMAGE_MOTION.value
        scene.state = SceneState.PREVIEW_READY.value
        scene.preview_asset_id = picture.id
        scene.ref_asset_ids = [str(picture.id)]
    session.add(scene)

    at = len(siblings) if body.index is None else min(body.index, len(siblings))
    ordered = [*siblings[:at], scene, *siblings[at:]]
    await _renumber(session, ordered)

    await session.commit()
    return scene


@router.delete("/{scene_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_scene(scene_id: uuid.UUID, session: Session, user: CurrentUser) -> None:
    """Remove a scene, and close the gap it leaves.

    Refuses the last one: a plan with no scenes cannot be rendered, and the storyboard would
    become an empty screen with no way back to a video.
    """
    scene = await owned_scene(session, scene_id, user)
    siblings = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == scene.plan_id).order_by(Scene.index)
        )
    )
    if len(siblings) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "a plan needs at least one scene")

    remaining = [s for s in siblings if s.id != scene.id]
    await session.delete(scene)
    await session.flush()
    await _renumber(session, remaining)
    await session.commit()


async def _renumber(session: Session, ordered: list[Scene]) -> None:
    """Assign dense indices without ever colliding with a row that still holds one.

    Two passes with a flush between: negative indices cannot collide with the final values,
    so every intermediate state satisfies the unique constraint. Assigning the final numbers
    directly trips it mid-statement.
    """
    for i, s in enumerate(ordered):
        s.index = -(i + 1)
    await session.flush()
    for i, s in enumerate(ordered):
        s.index = i
    await session.flush()


@router.get("/{scene_id}", response_model=SceneOut)
async def get_scene(scene_id: uuid.UUID, session: Session, user: CurrentUser) -> Scene:
    return await owned_scene(session, scene_id, user)


@router.patch("/{scene_id}", response_model=SceneOut)
async def edit_scene(
    scene_id: uuid.UUID, body: SceneEdit, session: Session, user: CurrentUser
) -> Scene:
    """Change one scene's authored content.

    Only the fields present in the body move. A partial update rather than a replace means
    editing a prompt cannot silently revert a narration line, which matters because the
    storyboard is edited field by field while jobs are landing on the same rows.
    """
    scene = await owned_scene(session, scene_id, user)
    patch = body.model_dump(exclude_none=True)

    # Merged, not assigned — and reassigned rather than mutated, because SQLAlchemy does not
    # track an in-place edit to a JSONB dict and the write would be silently dropped.
    edited = patch.pop("translations", None)
    if edited:
        scene.translations = {**scene.translations, **edited}

    for field, value in patch.items():
        setattr(scene, field, value)
    await session.commit()
    return scene


@router.post("/{scene_id}/name-source", response_model=NameSourceOut)
async def name_source(
    scene_id: uuid.UUID, body: NameSourceAsk, session: Session, user: CurrentUser
) -> NameSourceOut:
    """Find, in this line's original, the name the creator picked in a translation of it.

    So a name can be saved for later episodes from the line the creator is actually reading.
    The scene's own text is the original — every other language lives in `translations`.
    """
    scene = await owned_scene(session, scene_id, user)
    term = await translate.source_of(body.spelled, original=scene.script_line, translated=body.line)
    return NameSourceOut(term=term)


@router.post("/plan/{plan_id}/shift", response_model=list[SceneOut])
async def shift(
    plan_id: uuid.UUID, session: Session, user: CurrentUser, by_ms: int = 0
) -> list[Scene]:
    """Move every cue in the plan by the same amount.

    The single most common thing wrong with a subtitle file: the whole track is a second or
    two out, because it was made for a different cut or a version with a different intro. The
    fix is one number applied to every line, and doing it a line at a time is absurd on a
    forty-cue track — which is why every serious subtitle editor has this and it is the first
    thing a creator reaches for.

    Clamped at zero rather than refused: dragging the track earlier than the video starts is a
    reasonable thing to attempt, and the answer is that the first cue lands at the beginning,
    not that the whole operation fails.
    """
    plan = await owned_plan(session, plan_id, user)
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index))
    )
    if not scenes:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such plan")

    #: What "Reset" puts back: each line's start before the first shift, and where the shifts
    #: since have put it. Kept per line rather than as a total because the clamp at zero makes
    #: a total wrong — a line stopped at 0:00 does not come back by the full amount.
    record = dict((plan.content or {}).get("shift") or {})
    before = dict(record.get("before") or {})
    after = dict(record.get("after") or {})
    for scene in scenes:
        if scene.source_start_ms is not None:
            sid = str(scene.id)
            #: A line retimed by hand since the last shift starts its record again from there.
            if sid not in before or after.get(sid) != scene.source_start_ms:
                before[sid] = scene.source_start_ms
            scene.source_start_ms = max(0, scene.source_start_ms + by_ms)
            after[sid] = scene.source_start_ms
    by = int(record.get("by") or 0) + by_ms
    plan.content = {
        **(plan.content or {}),
        "shift": {"by": by, "before": before, "after": after} if by else {},
    }
    await session.commit()
    return scenes


@router.post("/plan/{plan_id}/shift/reset", response_model=list[SceneOut])
async def reset_shift(plan_id: uuid.UUID, session: Session, user: CurrentUser) -> list[Scene]:
    """Take every "Shift all" back: each line where it was before the first one.

    Only the lines still where the shifts left them — one retimed by hand since is the
    creator's decision, and resetting the track is not a reason to undo it.
    """
    plan = await owned_plan(session, plan_id, user)
    record = (plan.content or {}).get("shift") or {}
    before, after = record.get("before") or {}, record.get("after") or {}
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index))
    )
    for scene in scenes:
        sid = str(scene.id)
        if sid in before and scene.source_start_ms == after.get(sid):
            scene.source_start_ms = int(before[sid])
    plan.content = {**(plan.content or {}), "shift": {}}
    await session.commit()
    return scenes


@router.post("/{scene_id}/regenerate", status_code=status.HTTP_202_ACCEPTED)
async def regenerate(
    scene_id: uuid.UUID, session: Session, user: CurrentUser, tier: str | None = None
) -> dict[str, str]:
    """Redo one scene, optionally at a higher tier.

    A fresh seed on every call. Without one the idempotency key is unchanged, the cache hit
    returns the same artifact, and "regenerate" becomes a button that visibly does nothing —
    which is worse than an error, because the user cannot tell it failed.
    """
    scene = await owned_scene(session, scene_id, user)

    if tier is not None:
        try:
            scene.tier = Tier(tier).value
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown tier {tier}") from None

    upgrading = Tier(scene.tier) not in PREVIEW_TIERS
    target = SceneState.UPGRADING if upgrading else SceneState.PREVIEWING
    _assert(scene, target)
    #: A new take is a decision about the change the editor was waiting on: it is replaced.
    scene.before_asset_id, scene.magic = None, None

    job_id = await _queue_and_hold(session, scene, user)
    await session.commit()
    return {"job_id": str(job_id)}


@router.post("/{scene_id}/upgrade", status_code=status.HTTP_202_ACCEPTED)
async def upgrade(
    scene_id: uuid.UUID, session: Session, user: CurrentUser, tier: str = "mid_video"
) -> dict[str, str]:
    """Promote one preview to real video generation.

    The upsell, and the mechanic the whole preview-first cost architecture exists to enable.
    Per scene on purpose: a creator upgrades the two shots that carry the video and leaves the
    other ten as stills, which is the difference between a $25 video and a $3 one.
    """
    scene = await owned_scene(session, scene_id, user)
    try:
        target_tier = Tier(tier)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown tier {tier}") from None

    if target_tier in PREVIEW_TIERS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{tier} is a preview tier; use regenerate to redo a preview",
        )

    _assert(scene, SceneState.UPGRADING)
    scene.tier = target_tier.value
    #: Moving the picture keeps whatever change it shows.
    scene.before_asset_id, scene.magic = None, None
    await session.flush()  # so the hold is priced at the tier being bought, not the old one

    job_id = await _queue_and_hold(session, scene, user)
    await session.commit()
    return {"job_id": str(job_id)}


@router.post("/{scene_id}/revert", response_model=SceneOut)
async def revert(scene_id: uuid.UUID, session: Session, user: CurrentUser) -> Scene:
    """Go back to the preview.

    Possible at all because a final never overwrote the preview — both assets are still on the
    row. This drops the final and returns the scene to the state it was in before the upgrade,
    which is why an upgrade the user dislikes is a recoverable mistake rather than a purchase
    they are stuck with.
    """
    scene = await owned_scene(session, scene_id, user)
    if scene.preview_asset_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "no preview to go back to")
    if scene.final_asset_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to revert")

    scene.final_asset_id = None
    scene.tier = Tier.IMAGE_MOTION.value
    scene.state = SceneState.PREVIEW_READY.value
    scene.error = None
    await session.commit()
    return scene


@router.post("/{scene_id}/move", response_model=list[SceneOut])
async def move(
    scene_id: uuid.UUID, body: SceneMove, session: Session, user: CurrentUser
) -> list[Scene]:
    """Reorder the storyboard.

    The one handler that touches more than one row, because `index` is dense and unique per
    plan — moving a scene necessarily shifts its neighbours.

    Done in two passes with a flush between them. Assigning the final indices directly would
    momentarily collide with a row that still holds the target index, and the unique constraint
    fires mid-statement; parking the moved scene outside the range first keeps every
    intermediate state legal.
    """
    scene = await owned_scene(session, scene_id, user)
    siblings = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == scene.plan_id).order_by(Scene.index)
        )
    )

    target = min(body.index, len(siblings) - 1)
    if target == scene.index:
        return siblings

    ordered = [s for s in siblings if s.id != scene.id]
    ordered.insert(target, scene)

    await _renumber(session, ordered)
    await session.commit()
    return ordered


async def _queue_and_hold(session: Session, scene: Scene, user: User) -> uuid.UUID:
    """Queue one scene's generation and hold its credits, together.

    Both, or neither. Reserving without enqueuing holds money against work that will never
    run; enqueuing without reserving is invariant 4 — the failure the user then sees is a job
    that dies in a worker with nothing on screen to explain it.

    A fresh seed each time: without one the idempotency key is unchanged, the cache returns
    the same artifact, and "try again" becomes a button that visibly does nothing — which is
    worse than an error, because the user cannot tell it failed.
    """
    price = price_scene(enabled(), scene, await _language_of(session, scene))
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits for that",
                "needed": int(price),
                "available": int(available),
                "short_by": int(price) - int(available),
            },
        )

    job_id = await Queue(session).enqueue(
        Stage.GENERATE,
        {"scene_id": str(scene.id), "user_id": str(user.id), "seed": uuid.uuid4().int % 10_000},
        # So the hold this takes can be found again if the project is deleted.
        project=await _project_of(session, scene),
    )
    await ledger.reserve(user.id, price, job_id=job_id)
    return job_id


async def _project_of(session: Session, scene: Scene) -> uuid.UUID | None:
    """Which project a scene belongs to, through its plan."""
    found: uuid.UUID | None = await session.scalar(
        select(PlanRow.project_id).where(PlanRow.id == scene.plan_id)
    )
    return found


async def _language_of(session: Session, scene: Scene) -> str:
    """The plan's language, for pricing.

    Fetched explicitly rather than through `scene.plan`. That relationship is lazy, and a lazy
    load in async SQLAlchemy raises `MissingGreenlet` rather than quietly issuing a query — so
    reaching through it here looked like a free attribute access and was a 500.
    """
    language: str | None = await session.scalar(
        select(PlanRow.content["language"].astext).where(PlanRow.id == scene.plan_id)
    )
    return language or "en"


def _assert(scene: Scene, target: SceneState) -> None:
    """Reject an illegal transition as a conflict rather than a server error.

    409 and not 400: the request was well-formed, the scene was simply not in a state where
    it made sense — usually because a job the client did not know about landed first.
    """
    try:
        assert_transition(SceneState(scene.state), target)
    except ValueError:
        #: "scene cannot move draft -> upgrading" is the reason, for the log; the creator needs
        #: to know it is a timing clash that a moment's wait resolves.
        log.info("scene.transition_refused", scene=str(scene.id), state=scene.state, to=target)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This line is in the middle of another change. Wait a moment and try again.",
        ) from None
