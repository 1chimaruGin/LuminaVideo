"""A project's plan: reading it, drafting it into scenes, choosing pictures, and deleting
the project."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session, owned_project
from lumina.api.routers.projects._shared import (
    _plan,
    _plan_content,
    log,
    router,
)
from lumina.api.schemas import (
    PictureIn,
    PlanOut,
    ProjectOut,
)
from lumina.db.models import (
    Job,
    LedgerEntry,
    Project,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.plan import (
    SceneState,
)
from lumina.domain.recipes import spec
from lumina.execution.providers.enabled import enabled
from lumina.intelligence.pricing import (
    price_plan,
    voice_price,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger
from lumina.state.retention import drop_later, files_of


@router.put("/{project_id}/scenes/{scene_id}/picture", response_model=PlanOut)
async def choose_picture(
    project_id: uuid.UUID,
    scene_id: uuid.UUID,
    body: PictureIn,
    session: Session,
    channel: CurrentChannel,
) -> PlanOut:
    """Put a different one of the narration's pictures under one line.

    Only a picture from this plan's own pool: the creator's uploads, or the backgrounds a
    footage-free narration was given. Anything else would be someone else's asset by id.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id or project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    row = await session.get(PlanRowModel, project.current_plan_id)
    pool = {str(x) for x in ((row.content if row else {}).get("pictures") or [])}
    if str(body.asset_id) not in pool:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that picture is not one of this video's")
    scene = await session.get(Scene, scene_id)
    if scene is None or scene.plan_id != project.current_plan_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such line")
    scene.preview_asset_id = body.asset_id
    scene.state = SceneState.PREVIEW_READY.value
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: uuid.UUID, session: Session, user: CurrentUser) -> ProjectOut:
    """One project, for following its preparation: the Studio asks until it is ready."""
    return ProjectOut.model_validate(await owned_project(session, project_id, user))


@router.get("/{project_id}/plan", response_model=PlanOut)
async def get_plan(project_id: uuid.UUID, session: Session, user: CurrentUser) -> PlanOut:
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    return await _plan(session, project.current_plan_id)


@router.post("/{project_id}/draft", status_code=status.HTTP_202_ACCEPTED)
async def draft(project_id: uuid.UUID, session: Session, user: CurrentUser) -> dict[str, object]:
    """Queue the whole preview tier: a picture per scene, then narration.

    **Credits are reserved here, not in the worker.** That is invariant 4, and the reason it
    says "at plan approval, not at submit" is this exact endpoint: reserving inside `generate`
    let a user queue a hundred scenes against a balance covering ten, and discover it only
    when the jobs failed one by one with nothing on screen to explain why.

    Reserved per scene rather than as one lump, so a scene that fails refunds its own hold and
    leaves the others alone — the same principle as per-scene regeneration.

    The reservations, the scene transitions and the enqueues all commit together. That
    co-commit is the entire reason the queue lives in Postgres: a reserve without its job is
    money held against work that will never run.
    """
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    #: A story is drawn by "Draw it", which draws its cast first and its scenes from them.
    #: Drafted before that — or its waiting scenes drafted after — they were drawn from their
    #: words, and the cast never reached them.
    content = (await _plan_content(session, project.current_plan_id)) or {}
    if content.get("await_draw"):
        raise HTTPException(status.HTTP_409_CONFLICT, "press Draw it to draw this story")
    waiting = set((content.get("waiting") or {}).keys())

    scenes = [
        sc
        for sc in await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
        if str(sc.id) not in waiting
    ]
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "the plan has no scenes")

    # Only what this recipe actually runs. Subtitles never draws a frame and never narrates —
    # queueing those anyway would charge for work whose output is thrown away, and would
    # leave the storyboard waiting on jobs that have nothing to do.
    defined = spec(project.recipe)
    runs = defined.steps
    queue = Queue(session)
    ledger = Ledger(session)
    ids: list[uuid.UUID] = []

    if defined.draws:
        # Only the scenes that still need a picture.
        #
        # Enqueuing is idempotent, so re-drafting returns the jobs that already ran — but the
        # reservation is not, and holding credits against a finished job leaks them: nothing
        # will ever discharge that hold, because the work is not going to run again. Drafting
        # twice used to cost the user the whole quote a second time, permanently.
        todo = [s for s in scenes if not (s.preview_asset_id or s.final_asset_id)]
        if not todo:
            await session.commit()
            return {
                "queued": 0,
                "job_ids": [],
                "stages": [s.value for s in runs],
                "note": "every scene already has a picture",
            }

        quote = await price_plan(
            session,
            enabled(),
            project.current_plan_id,
            project.language,
            project.recipe,
        )
        # Enqueued first, held second. Enqueuing is idempotent, so drafting a storyboard that
        # is still being drawn — the Studio opening on it, a second tab, a double tap — hands
        # back the jobs already running; holding again against those charged the same
        # storyboard twice. Only a job with no hold yet is priced and held.
        jobs = {
            scene.id: await queue.enqueue(
                Stage.GENERATE,
                {"scene_id": str(scene.id), "user_id": str(user.id)},
                project=project.id,
            )
            for scene in todo
        }
        held = await holds.held(session, list(jobs.values()))
        fresh = [s for s in todo if jobs[s.id] not in held]
        voice_job = await holds.voice_job(queue, project)
        voice_due = voice_job is not None and voice_job not in await holds.held(
            session, [voice_job]
        )
        # Priced for the whole plan, charged for what is actually being made — the scenes
        # still needing a picture, and the narration the draft will speak.
        priced = dict(quote.lines)
        wanted = Cents(
            sum(int(priced[s.id]) for s in fresh) + (int(quote.voice) if voice_due else 0)
        )
        available, _, _ = await ledger.balance(user.id)
        if wanted > available:
            # Refused before anything is queued, and the client is told the shortfall so it
            # can say "you need 12 more" rather than "something went wrong".
            raise holds.short_of_credits("not enough credits to draft this", wanted, available)

        for scene in fresh:
            # Tied to the job, so `generate` finds this hold instead of taking a second one.
            await ledger.reserve(user.id, priced[scene.id], job_id=jobs[scene.id])
        ids.extend(jobs.values())

    #: Not a dub: its voice is generated when the creator asks, once the subtitles are final
    #: and a voice is picked. Here, at the start, it had neither and kept the original audio.
    if defined.voices_at_draft:
        #: Narration is priced by the minute of speech, held against the job that speaks it.
        spoken = voice_price(sum(s.duration_ms for s in scenes), project.voice_id)
        available, _, _ = await ledger.balance(user.id)
        if spoken > available:
            raise holds.short_of_credits("not enough credits to narrate this", spoken, available)
        voice_job = await holds.voice_job(queue, project)
        assert voice_job is not None
        if voice_job not in await holds.held(session, [voice_job]):
            await ledger.reserve(user.id, spoken, job_id=voice_job)
        ids.append(voice_job)

    await session.commit()
    return {
        "queued": len(ids),
        "job_ids": [str(i) for i in ids],
        "stages": [s.value for s in runs],
    }


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, session: Session, channel: CurrentChannel) -> None:
    """Throw a project away.

    The plans, scenes, renders and jobs go with it — they are cascades, and none of them mean
    anything without the project. The **ledger does not**: it is the record of what was
    charged, and a spend does not stop having happened because the thing it paid for was
    deleted. Those rows keep their entries and lose only their `job_id`.

    Which leaves one thing that has to be done by hand. A reservation is a hold that is
    released by a later `commit` or `refund` against the job that made it — and once the job
    is cascaded away nothing can ever discharge it, so the credits would be held against the
    creator for good, on a project that no longer exists. Every outstanding hold is refunded
    first, and recorded as such.

    Its files go too — the upload, the exports, the voices, the pictures, what each step handed
    the next — except any something else still uses. They are content-addressed and shared:
    the upload behind a deleted project may well be behind two others, or be an episode of a
    split, and those are kept (`retention.drop_unused`). Left behind, they were the largest
    thing stored and nothing would ever find them again: once the project row is gone, not
    even deleting the account can see them.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    #: Collected while the rows that name them still exist.
    files = await files_of(session, project_ids=[project_id])

    discharged = select(LedgerEntry.reserve_entry_id).where(
        LedgerEntry.kind.in_(("commit", "refund")),
        LedgerEntry.reserve_entry_id.is_not(None),
    )
    mine = select(Job.id).where(Job.project_id == project_id)
    held = list(
        await session.scalars(
            select(LedgerEntry).where(
                LedgerEntry.job_id.in_(mine),
                LedgerEntry.kind == "reserve",
                LedgerEntry.id.not_in(discharged),
            )
        )
    )
    for entry in held:
        await Ledger(session).refund(entry, "project_deleted")

    await session.delete(project)
    #: Freed by a job, queued with the delete: checking a long dub's thousand files against
    #: every row that could name them takes too long to hold the request for.
    await drop_later(session, files, why="project")
    await session.commit()
    log.info("project.delete", project=str(project_id), refunded=len(held), files=len(files))
