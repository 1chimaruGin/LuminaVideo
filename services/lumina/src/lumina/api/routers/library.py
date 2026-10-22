"""The creator's library: characters and places, drawn once and used in any video.

A person is three pictures — face, side, full body — and a place is one. They are drawn as the
scenes of a project of the item's own, so they go through the same queue, holds and providers
as every other picture. A person's face is drawn first (or is the creator's photo); once it is
there, the other two are drawn *from* it, so all three are one face. That second step is
queued by the generate stage when the face lands — see `stages.queue_library_views`.
"""

from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.routers.generate import _project
from lumina.api.schemas import LibraryEdit, LibraryIn, LibraryItemOut, LibraryPriceOut
from lumina.db.models import Asset, LibraryItem, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, SceneState, Tier
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.pricing import image_price, restyle_price
from lumina.queue import Queue
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/library", tags=["library"])
log = structlog.get_logger(__name__)

#: The views a person is drawn in after the face, each from the face itself.
VIEWS = [
    "The same person, with exactly the same face, hair, skin and clothes, seen in side profile "
    "facing left, plain dark studio background, soft light, character reference photo",
    "The same person, with exactly the same face, hair, skin and clothes, full body standing, "
    "head to feet, plain dark studio background, soft light, character reference photo",
]


def _price(kind: str, from_photo: bool) -> int:
    """What drawing an item holds: the face or view from words, and a person's two views."""
    first = 0 if from_photo else int(image_price(enabled(), Aspect.VERTICAL))
    views = 2 * int(restyle_price(enabled())) if kind == "person" else 0
    return first + views


@router.get("/price", response_model=LibraryPriceOut)
async def price(kind: str = "person", photo: bool = False) -> LibraryPriceOut:
    if kind not in ("person", "place"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a person or a place")
    return LibraryPriceOut(price=_price(kind, photo))


async def _out(session: Session, item: LibraryItem) -> LibraryItemOut:
    scenes = list(
        await session.scalars(
            select(Scene)
            .join(PlanRow, PlanRow.id == Scene.plan_id)
            .where(PlanRow.project_id == item.project_id)
            .order_by(Scene.index)
        )
    )
    states = {s.state for s in scenes}
    state = (
        "failed"
        if SceneState.FAILED.value in states
        else "drawing"
        if states - {SceneState.PREVIEW_READY.value}
        else "ready"
    )
    uses = await session.scalar(
        select(func.count())
        .select_from(PlanRow)
        .where(PlanRow.content["cast_ids"].astext.contains(str(item.id)))
    )
    return LibraryItemOut(
        id=item.id,
        kind=item.kind,
        name=item.name,
        description=item.description,
        look=item.look,
        views=[
            s.preview_asset_id if s.state == SceneState.PREVIEW_READY.value else None
            for s in scenes
        ],
        state=state,
        uses=int(uses or 0),
    )


async def _owned(session: Session, item_id: uuid.UUID, channel: CurrentChannel) -> LibraryItem:
    item = await session.get(LibraryItem, item_id)
    if item is None or item.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such character or place")
    return item


async def _photo(session: Session, asset_id: uuid.UUID | None) -> Asset | None:
    if asset_id is None:
        return None
    found = await session.get(Asset, asset_id)
    if found is None or found.kind != AssetKind.IMAGE.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a photo")
    return found


async def _afford(session: Session, user_id: uuid.UUID, price: int) -> None:
    available, _, _ = await Ledger(session).balance(user_id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to draw this",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )


async def _draw(
    session: Session, item: LibraryItem, user_id: uuid.UUID, photo: Asset | None, language: str
) -> None:
    """(Re)draw an item's pictures: its first from words or the photo as it is, and a person's
    two views from that — now if the photo is the face, else once the face lands."""
    scenes = list(
        await session.scalars(
            select(Scene)
            .join(PlanRow, PlanRow.id == Scene.plan_id)
            .where(PlanRow.project_id == item.project_id)
            .order_by(Scene.index)
        )
    )
    first, views = scenes[0], scenes[1:]
    queue, ledger = Queue(session), Ledger(session)
    for view in views:
        view.state, view.preview_asset_id, view.ref_asset_ids, view.error = (
            SceneState.DRAFT.value,
            None,
            [],
            None,
        )
    if photo is not None:
        first.preview_asset_id, first.ref_asset_ids = photo.id, [str(photo.id)]
        first.state, first.error = SceneState.PREVIEW_READY.value, None
        for view in views:
            view.ref_asset_ids = [str(photo.id)]
    else:
        first.prompt = await makers.reference_prompt(item.description, item.kind, item.look)
        first.ref_asset_ids, first.error = [], None
        first.state = SceneState.PREVIEWING.value
    await session.flush()
    todo = views if photo is not None else [first]
    for scene in todo:
        if scene is not first:
            scene.state = SceneState.PREVIEWING.value
        cost = (
            int(restyle_price(enabled()))
            if scene.ref_asset_ids
            else int(image_price(enabled(), Aspect.VERTICAL))
        )
        job = await queue.enqueue(
            Stage.GENERATE,
            {
                "scene_id": str(scene.id),
                "user_id": str(user_id),
                "language": language,
                "seed": uuid.uuid4().int % 10_000,
            },
            project=item.project_id,
        )
        await ledger.reserve(user_id, Cents(cost), job_id=job)


@router.get("", response_model=list[LibraryItemOut])
async def list_items(session: Session, channel: CurrentChannel) -> list[LibraryItemOut]:
    items = await session.scalars(
        select(LibraryItem)
        .where(LibraryItem.channel_id == channel.id)
        .order_by(LibraryItem.created_at.desc())
    )
    return [await _out(session, item) for item in items]


@router.post("", response_model=LibraryItemOut, status_code=status.HTTP_202_ACCEPTED)
async def create(
    body: LibraryIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> LibraryItemOut:
    """Make a character or a place, and start drawing its pictures."""
    photo = await _photo(session, body.photo_asset_id)
    if photo is None and not body.description.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "describe them, or add a photo")
    await _afford(session, user.id, _price(body.kind, photo is not None))
    language = channel.language or "my"
    project, plan = await _project(session, channel.id, body.name, language, "9:16", "library")
    count = 3 if body.kind == "person" else 1
    for i in range(count):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt=VIEWS[i - 1] if i else "",
                script_line="",
                caption="",
                duration_ms=4_000,
                tier=Tier.IMAGE_MOTION.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    item = LibraryItem(
        channel_id=channel.id,
        kind=body.kind,
        name=body.name.strip(),
        description=body.description.strip(),
        look=body.look,
        project_id=project.id,
    )
    session.add(item)
    await session.flush()
    await _draw(session, item, user.id, photo, language)
    await session.commit()
    log.info("library.create", item=str(item.id), kind=item.kind, photo=photo is not None)
    return await _out(session, item)


@router.patch("/{item_id}", response_model=LibraryItemOut)
async def edit(
    item_id: uuid.UUID,
    body: LibraryEdit,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
) -> LibraryItemOut:
    """Rename it, or draw it again — from new words, a new look, or the creator's photo."""
    item = await _owned(session, item_id, channel)
    if body.name is not None:
        item.name = body.name.strip()
    if body.description is not None:
        item.description = body.description.strip()
    if body.look is not None:
        item.look = body.look
    photo = await _photo(session, body.photo_asset_id)
    if body.redraw or photo is not None:
        await _afford(session, user.id, _price(item.kind, photo is not None))
        await _draw(session, item, user.id, photo, channel.language or "my")
    await session.commit()
    return await _out(session, item)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(item_id: uuid.UUID, session: Session, channel: CurrentChannel) -> None:
    """Take it out of the library. Videos already made with it keep their pictures."""
    item = await _owned(session, item_id, channel)
    workshop = await session.get(Project, item.project_id)
    await session.delete(item)
    if workshop is not None:
        await session.delete(workshop)
    await session.commit()
