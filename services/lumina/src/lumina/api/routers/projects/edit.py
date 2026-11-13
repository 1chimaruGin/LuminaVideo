"""The edit of a project made from footage: its sequence, moments and joined clips."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.routers.projects._shared import (
    FOR_THIS_VIDEO,
    _plan,
    router,
)
from lumina.api.schemas import (
    ClipIn,
    MomentsIn,
    NewClip,
    PlanOut,
    ProjectOut,
    QuietOut,
    QuietSpan,
    SequenceIn,
    SequenceOut,
    VideoOut,
)
from lumina.db.models import (
    Asset,
    Channel,
    Job,
    Project,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain import sequence as edit
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import JobStatus, Stage
from lumina.domain.money import Cents
from lumina.domain.recipes import Phase, spec
from lumina.execution import pipeline, stages
from lumina.execution.compose import ffmpeg
from lumina.execution.stages import prepare, quiet
from lumina.execution.stages.phase import Ask
from lumina.intelligence import pricing
from lumina.queue import Queue


async def _sequence_out(session: AsyncSession, project: Project) -> SequenceOut:
    """The edit as the editor sees it: the clips, and every upload they can draw from."""
    cut = await stages.sequence_of(session, project)
    wanted = {c.asset_id for c in cut.clips}
    if project.source_asset_id is not None:
        wanted.add(project.source_asset_id)
    rows = (await session.scalars(select(Asset).where(Asset.id.in_(list(wanted))))).all()
    return SequenceOut(
        clips=[
            ClipIn(id=c.id, asset_id=c.asset_id, in_ms=c.in_ms, out_ms=c.out_ms) for c in cut.clips
        ],
        videos=[
            VideoOut(
                asset_id=a.id,
                duration_ms=a.duration_ms or 0,
                width=a.width,
                height=a.height,
                proxy_asset_id=(a.provenance or {}).get("proxy"),
            )
            for a in rows
        ],
        total_ms=cut.total_ms,
    )


async def _owned(session: AsyncSession, project_id: uuid.UUID, channel: Channel) -> Project:
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if not spec(project.recipe).plays_edit:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "editing the video is for projects made from your own footage — Subtitle, Dub and Clip",
        )
    return project


@router.get("/{project_id}/sequence", response_model=SequenceOut)
async def get_sequence(
    project_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> SequenceOut:
    """The edit: which stretches of which uploads make the video, in order."""
    return await _sequence_out(session, await _owned(session, project_id, channel))


@router.put("/{project_id}/sequence", response_model=SequenceOut)
async def set_sequence(
    project_id: uuid.UUID, body: SequenceIn, session: Session, channel: CurrentChannel
) -> SequenceOut:
    """Save the edit — trims, cuts, joins and order, as one list.

    Only uploads this project already draws from may appear: the project's own, and any joined
    with `POST /clips`, which is what gives a video its lines. Nothing a clip leaves out is
    deleted — its lines come back if the clip is widened again.
    """
    project = await _owned(session, project_id, channel)
    cut = await stages.sequence_of(session, project)
    allowed = {c.asset_id for c in cut.clips} | (
        {project.source_asset_id} if project.source_asset_id else set()
    )
    joined = {
        sc.source_asset_id
        for sc in await session.scalars(
            select(Scene).where(
                Scene.plan_id == project.current_plan_id, Scene.source_asset_id.is_not(None)
            )
        )
        if sc.source_asset_id is not None
    }
    allowed |= joined
    rows = (await session.scalars(select(Asset).where(Asset.id.in_(list(allowed))))).all()
    lengths = {a.id: a.duration_ms or 0 for a in rows}
    clips = [edit.Clip(c.id, c.asset_id, c.in_ms, c.out_ms) for c in body.clips]
    problem = edit.validate(clips, lengths)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)
    project.sequence = {"clips": [c.model_dump(mode="json") for c in body.clips]}
    await session.commit()
    return await _sequence_out(session, project)


@router.get("/{project_id}/quiet", response_model=QuietOut)
async def get_quiet(project_id: uuid.UUID, session: Session, channel: CurrentChannel) -> QuietOut:
    """Where the voice is silent inside its lines, per upload — the dead air the editor's
    clean-up offers to cut from a recap (`stages.quiet`).

    The windows are the ones the export silences the original under (`compose`): every line
    with a voice, merged where they touch, so the silence that runs from one line's end into
    the next line's start is one stretch. Outside them the original plays, and is not dead air.

    A track not yet measured is queued for it, and the answer is `finding` until it has been:
    the editor asks again. Queued from here, idempotently, rather than when the voice is made,
    so recaps voiced before this existed are measured the first time they are opened.
    """
    project = await _owned(session, project_id, channel)
    if not spec(project.recipe).speaks or project.current_plan_id is None:
        return QuietOut(state="ready")
    scenes = await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    #: Each upload's voice track and its lines' windows, as `compose` gathers them.
    track_of: dict[uuid.UUID, uuid.UUID] = {}
    windows: dict[uuid.UUID, list[tuple[int, int]]] = {}
    for sc in scenes:
        upload = sc.source_asset_id or project.source_asset_id
        if sc.vo_asset_id is None or sc.source_start_ms is None or upload is None:
            continue
        track_of.setdefault(upload, sc.vo_asset_id)
        windows.setdefault(upload, []).append(
            (sc.source_start_ms, sc.source_start_ms + sc.duration_ms)
        )

    spans: list[QuietSpan] = []
    state: Literal["ready", "finding", "failed"] = "ready"
    for upload, track_id in track_of.items():
        track = await session.get(Asset, track_id)
        if track is None:
            continue
        measured = (track.provenance or {}).get("quiet")
        if measured is None:
            job_id = await Queue(session).enqueue(
                Stage.QUIET, {"asset_id": str(track_id)}, project=project.id
            )
            job = await session.get(Job, job_id)
            if job is not None and JobStatus(job.status) is JobStatus.FAILED:
                state = "failed"
            elif state == "ready":
                state = "finding"
            continue
        merged = ffmpeg.spoken_windows(windows[upload])
        spans += [
            QuietSpan(asset_id=upload, start_ms=a, end_ms=b)
            for a, b in quiet.dead_air(measured, merged)
        ]
    await session.commit()
    return QuietOut(state=state, spans=spans if state == "ready" else [])


@router.put("/{project_id}/moments", response_model=PlanOut)
async def choose_moments(
    project_id: uuid.UUID, body: MomentsIn, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Make the clip of these moments, each named by where it starts.

    The edit is rebuilt from them — one clip a moment, in the order they were said — so any
    trimming done in the editor since is replaced; the Moments screen says so before it asks.
    The ranking was a suggestion, and this is the creator's answer to it.
    """
    project = await _owned(session, project_id, channel)
    if (
        not spec(project.recipe).finds_moments
        or project.current_plan_id is None
        or project.source_asset_id is None
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "only a clip is cut from its moments")
    row = await session.get(PlanRowModel, project.current_plan_id)
    moments = list((row.content.get("moments") if row is not None else None) or [])
    wanted = set(body.chosen)
    unknown = wanted - {int(m["start_ms"]) for m in moments}
    if row is None or unknown:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no moment starts at {', '.join(str(x) for x in sorted(unknown))} ms",
        )
    moments = [{**m, "chosen": int(m["start_ms"]) in wanted} for m in moments]
    #: Reassignment, not mutation: SQLAlchemy does not see in-place edits to a JSONB dict.
    row.content = {**row.content, "moments": moments}
    project.sequence = prepare.moment_edit(moments, project.source_asset_id)
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.post("/{project_id}/clips", response_model=ProjectOut, status_code=status.HTTP_202_ACCEPTED)
async def join_clip(
    project_id: uuid.UUID,
    body: NewClip,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
) -> ProjectOut:
    """Join another upload onto the end of the video, and give it its lines.

    Its speech is heard (or its subtitle file read) the same way the first upload's was, and the
    lines are added to the plan in its own time, marked as belonging to it — so the captions,
    the dub and the edit all treat each upload on its own clock.

    Answered at once: the listening and translating are the join phase, jobs (`stages.join`),
    and the Studio follows `phases.join` on the project, then reads the edit and the lines.
    """
    project = await _owned(session, project_id, channel)
    #: Joined, a whole video went into a Clip, and its dialogue was read out as a Recap.
    if not spec(project.recipe).joins:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Another video can be added to subtitles and dubs only."
        )
    asset = await session.get(Asset, body.asset_id)
    if asset is None or asset.kind != AssetKind.VIDEO.value or not asset.duration_ms:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a video")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    #: One at a time: a second join would supersede the first, and that upload would never
    #: arrive. The creator adds the next once this one is in.
    joining = pipeline.record_of(project, Phase.JOIN)
    if joining and joining.get("status") == pipeline.Status.RUNNING.value:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Another video is still being added. Add this one once that is in.",
        )
    transcript = (
        await session.get(Asset, body.transcript_asset_id) if body.transcript_asset_id else None
    )
    length = asset.duration_ms or 0
    #: Listening to the joined video, unless its subtitle file was given — see `pricing`.
    listen = pricing.listen_price(length) if transcript is None else Cents(0)
    #: The most its lines could cost to translate: once into each caption language the video
    #: is not heard in. Booked on what was translated.
    heard_in = project.heard_in or project.source_language or project.language
    into = [c for c in (list(project.caption_languages) or [project.language]) if c != heard_in]
    ceiling = sum(int(pricing.translate_price(length)) for _ in into)
    await holds.afford(session, user.id, int(listen) + ceiling, FOR_THIS_VIDEO)
    await pipeline.start(
        session,
        project,
        Ask(
            brief="",
            target_ms=length,
            language=project.language,
            source_asset_id=asset.id,
            transcript_asset_id=transcript.id if transcript else None,
        ),
        user_id=user.id,
        phase=Phase.JOIN,
        bill=pricing.Bill(fixed=((int(listen), "listen"),), translating=ceiling),
    )
    await session.commit()
    await session.refresh(project)
    return ProjectOut.model_validate(project)
