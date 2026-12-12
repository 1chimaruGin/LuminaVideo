"""The spoken track: dub preview, voicing, caption display and the voice price."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session, my_asset, owned_project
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
    VoiceOverSayIn,
    VoicePriceOut,
)
from lumina.api.schemas.editing import MAX_VOICEOVERS, VoiceOver
from lumina.db.models import (
    Job,
    Project,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain import voice as voice_names
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import TERMINAL_STATUSES, JobStatus, Stage
from lumina.domain.ledger import InsufficientCreditError
from lumina.domain.money import Cents
from lumina.domain.recipes import Phase, spec
from lumina.domain.voice import Quality
from lumina.execution import dubtrack, pipeline, reading, speak, voiceovers
from lumina.execution.stages import speaking
from lumina.execution.stages.phase import Ask
from lumina.intelligence import pricing
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import (
    voice_at_draft,
    voice_price,
)
from lumina.platform import ai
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

    The speaking is a job (`stages.speaking.preview`): a dub is a request per line against a
    per-minute allowance, and a long one outlived the request or ran into the allowance part
    way through. It queues the job that puts the track together (`speaking.audition`, in the
    render pool). Until the track is made this answers 202 with whichever of the two is
    running — asked again, the same jobs, since their payload names these exact lines — and
    the client asks again. A job that failed for good is answered with its sentence and the
    speaking queued again, so the next ask is a fresh try.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")

    picked = voice or project.voice_id
    if not picked:
        raise HTTPException(status.HTTP_409_CONFLICT, "no voice chosen")
    own = await channels.own_voices(session, channel, project.language)
    if not speak.is_voice(project.language, picked, own=own):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {picked!r}")

    cues, _total = await speaking.preview_lines(session, project, upload)
    if not cues:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")

    key = dubtrack.fingerprint(
        cues,
        voice=picked,
        language=project.language,
        speed=dubtrack.speed_of(project),
        volume=dubtrack.volume_of(project),
        fill=dubtrack.fills(project),
    )
    track = await dubtrack.find(session, key)
    if track is not None:
        audio = await AssetStore(session).read(track.id)
        return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    queue = Queue(session)
    asked = {
        "project_id": str(project.id),
        "voice": picked,
        "upload": str(upload) if upload else None,
        "key": key,
    }
    spoken = await session.get_one(
        Job, await queue.enqueue(Stage.PREVIEW, asked, project=project.id)
    )
    #: Once the lines are spoken, the track is the audition's to make: that is the job to follow.
    job = spoken
    if JobStatus(spoken.status) is JobStatus.SUCCEEDED:
        job = await session.get_one(
            Job,
            await queue.enqueue(Stage.AUDITION, speaking.audition_of(asked), project=project.id),
        )
    #: Over for this job, yet there is no track: it failed, or it made one that has since been
    #: let go (`state.retention`). Either way the next ask starts again from the speaking — a
    #: fresh try, with its attempts back, since it is free and the creator asked again. From
    #: the speaking even when putting together failed, since a line it lacked is the speaking's
    #: to make; the speaking queues the audition again.
    stopped = JobStatus(job.status) in TERMINAL_STATUSES
    error = job.error
    if stopped:
        spoken.status, spoken.error, spoken.claimed_until = JobStatus.QUEUED.value, None, None
        spoken.attempts = 0
        await queue.notify(spoken.pool)
    await session.commit()
    if stopped and error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, error)
    #: `error` while queued is a passing failure being retried — a speech allowance that
    #: refills every minute — said so the wait is explained.
    return JSONResponse(
        {"job_id": str(job.id), "status": job.status, "error": error},
        status_code=status.HTTP_202_ACCEPTED,
        headers={"Cache-Control": "no-store"},
    )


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

    Its narration is the `speak` and `voice` stages', made beside the pictures when it was
    drawn; this queues the speaking again — a new job, not the draft's, which has finished —
    and holds what the draft's narration held. Lines already spoken in this voice come from
    the cache.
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
        Stage.SPEAK,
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
            if project.voice_id and ai.voice_quality(project.voice_id) is quality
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


#: Voice-overs being spoken at once on one project: a creator typing a few in a row is fine,
#: a script pasted line by line into dozens is a Voice studio reading.
SAYING_AT_ONCE = 3

#: What a piece's own fields are when the server set them — its sound, and the words, voice
#: and pace it says, or the job still saying them — never the editor's to change.
_SAID = ("asset_id", "duration_ms", "text", "voice", "speed", "job", "error")


@router.put("/{project_id}/dub-audio", response_model=PlanOut)
async def set_dub_audio(
    project_id: uuid.UUID, body: DubAudio, session: Session, channel: CurrentChannel
) -> PlanOut:
    """How the dub sits over the original sound: kept between lines or muted, faded or not —
    and the creator's voice-overs: where each is, how loud, whether it freezes the picture.

    Nothing is re-spoken — the voice is the same; only how it is mixed changes, in the
    preview at once and in the next export.

    A voice-over already on the mix keeps its sound and words as the server has them: a typed
    one being spoken may have been given its sound since the editor last looked, and the
    editor's copy of it must not take that away. A new piece is a sound of the creator's own —
    recorded or uploaded — measured here.
    """
    #: Locked: a voice-over being spoken (`voiceovers.say`) adds its sound to this same mix.
    project = await session.get(Project, project_id, with_for_update=True)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    if body.music is not None:
        #: Music is an uploaded sound file and nothing else: a video or a picture here would
        #: reach the render as an input ffmpeg cannot make music of.
        track = await my_asset(session, body.music.asset_id, channel)
        if track is None or track.kind != AssetKind.AUDIO.value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "music has to be an uploaded audio file"
            )
        #: Its length as measured, not as claimed — the timeline draws it.
        body.music.duration_ms = track.duration_ms or body.music.duration_ms
    stored = {p.id: p for p in DubAudio.of(project.dub_audio).voiceovers}
    pieces: list[VoiceOver] = []
    for piece in body.voiceovers:
        was = stored.get(piece.id)
        if was is not None:
            pieces.append(piece.model_copy(update={k: getattr(was, k) for k in _SAID}))
            continue
        #: The same rule as music: a sound file of the creator's own, measured here.
        said = await my_asset(session, piece.asset_id, channel)
        if said is None or said.kind != AssetKind.AUDIO.value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "a voice-over has to be a recorded or uploaded sound"
            )
        spoken = said.provenance or {}
        pieces.append(
            piece.model_copy(
                update={
                    "duration_ms": said.duration_ms or piece.duration_ms,
                    "text": str(spoken.get("said") or ""),
                    "voice": str(spoken.get("voice") or ""),
                    "speed": float(spoken.get("speed") or 1.0),
                    "job": "",
                    "error": "",
                }
            )
        )
    body.voiceovers = pieces
    project.dub_audio = body.model_dump(mode="json")
    project.texts = voiceovers.layers(project.texts, project.dub_audio)
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.post(
    "/{project_id}/voiceovers/say", response_model=PlanOut, status_code=status.HTTP_202_ACCEPTED
)
async def say_voiceover(
    project_id: uuid.UUID,
    body: VoiceOverSayIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
) -> PlanOut:
    """Typed words to be spoken as a voice-over, as a job: a new piece at `at_ms`, or the
    piece `id` names said again — its moment, level and name kept, its sound replaced once
    the new one is said.

    A job, as a Voice studio reading is: any voice a dub can be spoken in, Lumina's trained
    ones included, and one of those asleep takes minutes to wake. The piece is on the mix at
    once, marked with its job (`VoiceOver.job`); the editor shows it being spoken until the
    job puts its sound on it (`voiceovers.say`). Held now at its estimated length at the
    voice's rate, charged on its real length once said; nothing in a free voice.
    """
    project = await session.get(Project, project_id, with_for_update=True)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    language = project.language
    own = await channels.own_voices(session, channel, language)
    if not speak.is_voice(language, body.voice, own=own):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {body.voice!r}")
    text = body.text.strip()
    if not reading.sentences(text):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing in it to say")
    mix = DubAudio.of(project.dub_audio)
    again = next((p for p in mix.voiceovers if body.id is not None and p.id == body.id), None)
    if again is None and len(mix.voiceovers) >= MAX_VOICEOVERS:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "that is as many voice-overs as one video has"
        )
    if sum(1 for p in mix.voiceovers if p.job and p is not again) >= SAYING_AT_ONCE:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Wait for a voice-over to finish, then try again."
        )
    piece_id = again.id if again is not None else (body.id or uuid.uuid4().hex)
    job = await Queue(session).enqueue(
        Stage.VOICEOVER,
        {
            "project_id": str(project.id),
            "user_id": str(user.id),
            "piece_id": piece_id,
            "text": text,
            "voice": body.voice,
            "speed": body.speed,
        },
        project=project.id,
    )
    estimate_ms = int(len(text) / max(1.0, get_pack(language).typography.cps) * 1000 / body.speed)
    price = voice_price(estimate_ms, body.voice) if reading.per_minute(body.voice) else Cents(0)
    if int(price):
        try:
            await Ledger(session).reserve(user.id, price, job_id=job, reason="voice-over")
        except InsufficientCreditError as exc:
            raise holds.short_of_credits(
                "not enough credits to speak this", price, exc.available
            ) from exc
    asked = {"job": str(job), "error": "", "freeze": body.freeze, "show_text": body.show_text}
    if again is not None:
        mix.voiceovers = [
            p.model_copy(update=asked) if p.id == piece_id else p for p in mix.voiceovers
        ]
    else:
        mix.voiceovers = [
            *mix.voiceovers,
            VoiceOver(
                id=piece_id,
                at_ms=body.at_ms,
                name=text[:60],
                text=text,
                voice=body.voice,
                speed=body.speed,
                **asked,
            ),
        ]
    project.dub_audio = mix.model_dump(mode="json")
    await session.commit()
    log.info(
        "voiceover.asked",
        project=str(project.id),
        voice=body.voice,
        again=again is not None,
        held=int(price),
    )
    return await _plan(session, project.current_plan_id)
