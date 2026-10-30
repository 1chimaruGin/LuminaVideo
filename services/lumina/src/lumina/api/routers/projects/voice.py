"""The spoken track: dub preview, voicing, caption display and the voice price."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable

from fastapi import HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session, owned_project
from lumina.api.routers.projects._shared import (
    _plan,
    log,
    router,
)
from lumina.api.schemas import (
    CaptionCoverIn,
    CaptionsShownIn,
    DubAudio,
    PlanOut,
    ProjectOut,
    VoicePriceOut,
)
from lumina.db.models import (
    Asset,
    Project,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain import voice as voice_names
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.recipes import Phase, spec
from lumina.domain.voice import Quality, quality_of
from lumina.execution import dubtrack, pipeline, speak
from lumina.execution.stages import speaking
from lumina.execution.stages.phase import Ask
from lumina.intelligence import pricing
from lumina.intelligence.pricing import (
    voice_at_draft,
    voice_price,
)
from lumina.queue import Queue
from lumina.state import channels
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger


@router.get("/{project_id}/dub-preview")
async def dub_preview(
    project_id: uuid.UUID,
    session: Session,
    channel: CurrentChannel,
    voice: str | None = None,
    upload: uuid.UUID | None = None,
) -> Response:
    """The opening of this dub, spoken, so it can be heard before it is paid for.

    The whole video, not an excerpt. It was capped at forty-five seconds to keep the cost of
    auditioning a voice small, and that was the wrong trade: the thing a creator needs to
    know is whether the dub holds up over the *whole* video — whether it drifts, whether a
    long line runs into the next one — and none of that is visible in the opening seconds.

    Which does mean a long video takes a while the first time each voice is heard. It is
    cached per voice and per line, so it is paid once, and switching back to a voice already
    heard is instant.

    Aligned to zero, so the browser can play it against the source video with no offset
    arithmetic: line four sits at line four's timestamp, and playing both from 0:00 keeps
    them together.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")

    picked = voice or project.voice_id
    if not picked:
        raise HTTPException(status.HTTP_409_CONFLICT, "no voice chosen")
    if not speak.is_voice(project.language, picked, own=channels.clone_name(channel)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {picked!r}")

    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    #: One upload's dub, in that upload's own time — the editor plays one upload at a time, and
    #: the render cuts each clip's slice of its own upload's track. Default: the project's own.
    if spec(project.recipe).keeps_whole_source:
        wanted = upload or project.source_asset_id
        scenes = [s for s in scenes if (s.source_asset_id or project.source_asset_id) == wanted]
    cues, total = await dubtrack.lines_of(session, project, scenes, upload)
    if not cues:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")

    #: Stored as an asset rather than held in memory, so the render can reuse the very track
    #: the creator auditioned instead of paying a second full allowance to synthesize the same
    #: words in the same voice. See `execution/dubtrack.py`.
    store = AssetStore(session)
    track = await _speak_dub(session, store, cues, voice=picked, project=project, total=total)

    await session.commit()
    audio = await store.read(track.id)

    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


async def _speak_dub(
    session: AsyncSession,
    store: AssetStore,
    cues: list[speak.Cue],
    *,
    voice: str,
    project: Project,
    total: int,
) -> Asset:
    """One upload's dub, made or reused, with its failures said in words a creator can act on."""
    track, _made = await _spoken(
        dubtrack.build(
            session,
            store,
            cues,
            voice=voice,
            language=project.language,
            total_ms=total,
            speed=dubtrack.speed_of(project),
            volume=dubtrack.volume_of(project),
        ),
        lines=len(cues),
    )
    return track


async def _spoken[T](call: Awaitable[T], *, lines: int) -> T:
    """Speech, with its failures said in words a creator can act on."""
    try:
        return await call
    except speak.NoVoiceError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except Exception as exc:
        #: A dub is one request per line against a per-minute allowance, so the usual failure
        #: here is not a bad voice — it is more lines than the key is permitted in a minute,
        #: and "try another voice" is advice that cannot possibly work.
        if speak.is_quota(exc):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"This key's speech quota ran out part way through {lines} lines. "
                f"It refills every minute — try again shortly, or raise the limit on the key.",
            ) from exc
        raise


@router.post("/{project_id}/voice", response_model=ProjectOut, status_code=status.HTTP_202_ACCEPTED)
async def generate_voice(
    project_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> ProjectOut:
    """Speak the subtitles as they are now, in the voice picked, and put it on the timeline.

    The dub's own step, taken when the creator says so: the captions come first and are
    corrected, then this, then the voice is played against the picture, then the export —
    which carries exactly this track. Generating again after an edit re-speaks only what
    changed the audio; an unchanged upload's track is reused, not paid for twice.

    Answered at once: the speaking is the voice phase, a job (`stages.speaking`), and the
    Studio follows `phases.voice` on the project. Asked again while it runs, the newer request
    wins — it is what the subtitles say now.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if not spec(project.recipe).voice_editable:
        if project.current_plan_id is not None and spec(project.recipe).speaks:
            await _revoice(session, project, channel.user_id)
            return ProjectOut.model_validate(project)
        raise HTTPException(
            status.HTTP_409_CONFLICT, "only a dub or a narration has a voice to generate"
        )
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    if not project.voice_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "choose a voice first")

    scenes = await speaking.lines_of(session, project)
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")

    #: Charged on the speech made, not the track's length: a re-placing — a subtitle dragged,
    #: which the editor follows by itself — speaks nothing and costs nothing.
    owed = await speaking.owed_ms(session, project, scenes)
    price = voice_price(owed, project.voice_id) if owed > 0 else Cents(0)
    await holds.afford(session, channel.user_id, price, "not enough credits to voice this")
    await pipeline.start(
        session,
        project,
        #: Nothing to ask: the voice and the lines are the project's (`speaking.run`).
        Ask(brief="", target_ms=0, language=project.language),
        user_id=channel.user_id,
        phase=Phase.VOICE,
        bill=pricing.Bill(fixed=((int(price), "voice"),)),
    )
    await session.commit()
    await session.refresh(project)
    log.info("voice.started", project=str(project_id), voice=project.voice_id, owed_ms=owed)
    return ProjectOut.model_validate(project)


async def _revoice(session: Session, project: Project, user_id: uuid.UUID) -> None:
    """Speak a generated video again, in the voice now picked or at the pace now set.

    Its narration is the `voice` stage's, made beside the pictures when it was drawn; this
    queues that stage again — a new job, not the draft's, which has finished — and holds
    what the draft's narration held. Lines already spoken in this voice come from the cache.
    """
    plan_id = project.current_plan_id
    if not project.voice_id or plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "choose a voice first")
    scenes = list(await session.scalars(select(Scene).where(Scene.plan_id == plan_id)))
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")
    price = int(
        voice_at_draft(project.recipe, sum(s.duration_ms for s in scenes), project.voice_id)
    )
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user_id)
    if price > available:
        raise holds.short_of_credits("not enough credits for the voice", price, available)
    job = await Queue(session).enqueue(
        Stage.VOICE,
        {
            "plan_id": str(project.current_plan_id),
            "language": project.language,
            "token": uuid.uuid4().hex,
        },
        project=project.id,
    )
    if price:
        await ledger.reserve(user_id, Cents(price), job_id=job)
    await session.commit()
    await session.refresh(project)
    log.info("voice.requeued", project=str(project.id), voice=project.voice_id, price=price)


@router.put("/{project_id}/captions", response_model=PlanOut)
async def show_captions(
    project_id: uuid.UUID, body: CaptionsShownIn, session: Session, user: CurrentUser
) -> PlanOut:
    """Subtitles on or off for this video. Off keeps every line and its timing — the voice and
    the scenes are made from them — and only stops them being drawn on the picture, so
    turning them on again brings them back as they were."""
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan = await session.get(PlanRowModel, project.current_plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan.content = {**(plan.content or {}), "captions": body.shown}
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.put("/{project_id}/caption-cover", response_model=PlanOut)
async def cover_captions(
    project_id: uuid.UUID, body: CaptionCoverIn, session: Session, user: CurrentUser
) -> PlanOut:
    """Hide the subtitles the footage came with: the picture behind the caption box blurred,
    soft, medium or hard, for the whole video — or not at all. The creator moves the captions
    onto the old ones; the blur goes where they go."""
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan = await session.get(PlanRowModel, project.current_plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan.content = {**(plan.content or {}), "caption_cover": body.cover}
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.get("/{project_id}/voice-price", response_model=VoicePriceOut)
async def voice_price_of(
    project_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> VoicePriceOut:
    """What generating this video's voice costs at each quality, before anything is spoken.

    Worked out the way the charge is taken — on the speech still to be made — so the price
    beside the button is the price paid, and "Generate again" after one reworded line quotes
    one line.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if not spec(project.recipe).voice_editable or project.current_plan_id is None:
        return VoicePriceOut(basic=0, standard=0, premium=0)
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    narrated = spec(project.recipe).timed_by_narration
    groups = [(None, scenes)] if narrated else list(dubtrack.uploads_of(project, scenes).items())

    async def at(quality: Quality) -> int:
        """The speech this quality would make, charged as `generate_voice` charges it: the
        project's own voice where it is this quality — lines it already spoke are free — and
        otherwise all of it, since a voice of another quality has spoken nothing yet."""
        current = (
            project.voice_id
            if project.voice_id and quality_of(project.voice_id) is quality
            else None
        )
        asked = current or (
            "quote:basic" if quality is Quality.BASIC else voice_names.named("quote", quality)
        )
        total = 0
        for upload, group in groups:
            owed = await dubtrack.unspoken_ms(session, project, group, upload, voice=asked)
            if owed > 0:
                total += int(voice_price(owed, asked))
        return total

    return VoicePriceOut(
        basic=await at(Quality.BASIC),
        standard=await at(Quality.STANDARD),
        premium=await at(Quality.PREMIUM),
    )


@router.put("/{project_id}/dub-audio", response_model=PlanOut)
async def set_dub_audio(
    project_id: uuid.UUID, body: DubAudio, session: Session, channel: CurrentChannel
) -> PlanOut:
    """How the dub sits over the original sound: kept between lines or muted, faded or not.

    Nothing is re-spoken — the voice is the same; only how it is mixed changes, in the
    preview at once and in the next export.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    if body.music is not None:
        #: Music is an uploaded sound file and nothing else: a video or a picture here would
        #: reach the render as an input ffmpeg cannot make music of.
        track = await session.get(Asset, body.music.asset_id)
        if track is None or track.kind != AssetKind.AUDIO.value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "music has to be an uploaded audio file"
            )
        #: Its length as measured, not as claimed — the timeline draws it.
        body.music.duration_ms = track.duration_ms or body.music.duration_ms
    project.dub_audio = body.model_dump(mode="json")
    await session.commit()
    return await _plan(session, project.current_plan_id)
