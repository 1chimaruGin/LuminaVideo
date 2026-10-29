"""Bookkeeping for library items and the cast: whose pictures wait on whose."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Plan as PlanRow
from lumina.db.models import Scene
from lumina.domain.jobs import Stage
from lumina.domain.plan import (
    SceneState,
)
from lumina.execution.stages._shared import (
    Ctx,
    _plan_project,
    log,
)
from lumina.intelligence.cast import cast_prompt
from lumina.intelligence.pricing import restyle_price
from lumina.queue import Queue


async def queue_library_views(
    ctx: Ctx, face: Scene, asset_id: uuid.UUID, payload: dict[str, Any]
) -> None:
    """A library person's face has landed: draw their side and full-body views from it.

    Queued here, the moment the face exists, so the three pictures are one person — the views
    are redrawn *from* the face, never imagined beside it. Each is its own job under its own
    hold, priced as the restyle it is; the creator was quoted all three when they asked.
    """
    views = list(
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == face.plan_id, Scene.index > 0)
            .order_by(Scene.index)
        )
    )
    if not views:
        return
    queue = Queue(ctx.session)
    price = restyle_price(list(ctx.router.providers))
    user_id = uuid.UUID(str(payload["user_id"]))
    for view in views:
        view.ref_asset_ids = [str(asset_id)]
        view.preview_asset_id, view.error = None, None
        view.state = SceneState.PREVIEWING.value
        await ctx.session.flush()
        job = await queue.enqueue(
            Stage.GENERATE,
            {
                "scene_id": str(view.id),
                "user_id": str(user_id),
                "language": payload.get("language", "en"),
                "seed": uuid.uuid4().int % 10_000,
            },
            project=await _plan_project(ctx, face.plan_id),
        )
        await ctx.ledger.reserve(user_id, price, job_id=job)
    log.info("stage.library.views", face=str(face.id), views=len(views))


async def release_cast_scenes(ctx: Ctx, face: Scene, asset_id: uuid.UUID) -> None:
    """A cast member's picture has landed: the scenes waiting for it take it as a reference."""
    await cast_settled(ctx.session, face, asset_id)


async def cast_settled(session: AsyncSession, face: Scene, asset_id: uuid.UUID | None) -> None:
    """A cast member's picture is settled — drawn (`asset_id`), or failed for good (None).

    "Draw it" queued each scene with someone in it to wait (`run_after` far off), credits
    held, and wrote down on the story's plan whom each one waits for (`waiting`); each member's
    own picture keeps a note of the scenes (`then`). A drawn picture joins each scene's
    references. A scene is released once nobody it waits for is still being drawn — with
    every picture that made it, or, if they all failed, from its words — so one character's
    failure never strands a scene.
    """
    workshop = await session.get(PlanRow, face.plan_id)
    then = list(((workshop.content if workshop else None) or {}).get("then") or [])
    if workshop is None or not then:
        return
    queue = Queue(session)
    item_id = str(then[0].get("item_id") or "")
    released = 0
    stories: set[uuid.UUID] = set()
    for note in then:
        target = await session.get(Scene, uuid.UUID(str(note["scene_id"])))
        story = await session.get(PlanRow, uuid.UUID(str(note["plan_id"])))
        if target is None or story is None:
            continue
        stories.add(story.id)
        waiting = dict((story.content or {}).get("waiting") or {})
        entry = waiting.get(str(target.id))
        if entry is None:
            continue
        if asset_id is not None:
            refs = list(target.ref_asset_ids or [])
            target.ref_asset_ids = [*refs, str(asset_id)] if str(asset_id) not in refs else refs
        rest = [i for i in entry["items"] if i != str(note["item_id"])]
        if rest:
            waiting[str(target.id)] = {**entry, "items": rest}
        else:
            waiting.pop(str(target.id))
            if target.ref_asset_ids:
                target.prompt = cast_prompt(target.prompt)
            target.state = SceneState.PREVIEWING.value
            await queue.release(uuid.UUID(str(entry["job"])))
            released += 1
        story.content = {**(story.content or {}), "waiting": waiting}
    if asset_id is not None:
        for story_id in stories:
            story = await session.get(PlanRow, story_id)
            if story is None:
                continue
            members = [
                {**m, "face": str(asset_id)} if m["id"] == item_id else m
                for m in (story.content or {}).get("cast") or []
            ]
            story.content = {**(story.content or {}), "cast": members}
    workshop.content = {**workshop.content, "then": []}
    log.info("stage.cast.settled", face=str(face.id), drawn=asset_id is not None, released=released)
