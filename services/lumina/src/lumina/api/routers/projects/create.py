"""Making a project: from a brief, a script, or the creator's own footage."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session, usable_voice
from lumina.api.routers.projects._shared import (
    FOR_THIS_VIDEO,
    SOUND_SLACK_MS,
    log,
    router,
)
from lumina.api.schemas import (
    NewProject,
    ProjectOut,
)
from lumina.db.models import (
    Asset,
    Project,
)
from lumina.domain.assets import AssetKind
from lumina.domain.plan import Recipe
from lumina.domain.recipes import spec
from lumina.execution import pipeline
from lumina.execution.stages.phase import Ask
from lumina.execution.transcribe import AUTO
from lumina.intelligence import pricing, recap
from lumina.intelligence.languages import (
    UnsupportedLanguageError,
    detect,
    get_pack,
    split_sentences,
    supported,
)


async def _next_name(session: AsyncSession, channel_id: uuid.UUID) -> str:
    """The day and minute it was made — "1016-0056" — numbered "1016-0056(1)" when taken.

    The day alone ("1016") was the name once, but every video added that day shared it
    and was told apart only by "(1)", "(2)"; the minute makes the name say which one it is.
    """
    base = datetime.now().astimezone().strftime("%m%d-%H%M")
    taken = set(
        await session.scalars(
            select(Project.title).where(
                Project.channel_id == channel_id, Project.title.startswith(base)
            )
        )
    )
    if base not in taken:
        return base
    n = 1
    while f"{base}({n})" in taken:
        n += 1
    return f"{base}({n})"


@router.post("", response_model=ProjectOut, status_code=status.HTTP_202_ACCEPTED)
async def create_project(
    body: NewProject, session: Session, user: CurrentUser, channel: CurrentChannel
) -> ProjectOut:
    """Start a project, and start preparing it.

    The route checks what was asked for and what it will cost, holds that, and queues the
    recipe's prepare steps (`domain.recipes`) as a chain of jobs (`execution.pipeline`). It
    answers at once: transcribing an hour of video, writing a recap or translating it takes
    minutes and fails in bursts, which a request cannot survive and a job retries. The Studio
    follows `preparation` on `GET /projects/{id}` and opens the plan once it is ready; a step
    that cannot go on leaves its sentence there, with the job to try again.

    The lanes that start from a file plan from its transcript rather than from the brief.
    Without that, "subtitle this video" would be planned as though the brief were the script,
    and the captions would be a summary of the video instead of what was said in it.
    """
    try:
        recipe = Recipe(body.recipe)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown recipe {body.recipe}") from None
    #: What this recipe does — `domain.recipes`, never a branch on its name.
    defined = spec(recipe.value)

    #: Narrate takes a *list* of pictures, so either field satisfies it. Checking only the
    #: singular one refused a project that had supplied thirty images and no `source_asset_id`.
    #: Narrate is the exception (`source_optional`): with no footage its lines go on a styled
    #: background, so a creator with a script and nothing filmed still gets a video.
    #: A task that only needs the sound starts from it while the video is still uploading
    #: (`RecipeSpec.hears_ahead`); the video is attached when it arrives.
    from_sound = (
        body.listen_asset_id is not None and defined.hears_ahead and body.source_asset_id is None
    )
    if (
        defined.requires_source
        and body.source_asset_id is None
        and not body.source_asset_ids
        and not from_sound
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{recipe.value} works on a file you upload; POST it to /uploads first",
        )

    # Both languages must have a pack before anything is stored: the target picks the
    # typography and the font, and a project planned into a language nothing can render is a
    # project that fails at the last stage, after the creator has paid for it.
    #: "Work it out from the audio" is a legal answer for what was *spoken* and for nothing
    #: else: there is no pack for it by design, because a file may be in two languages and the
    #: answer comes back in the transcript rather than being chosen here. What comes *out* is
    #: always a decision, so the target is still required to name a real language.
    for code in (body.language, None if body.source_language == AUTO else body.source_language):
        if code is None:
            continue
        try:
            get_pack(code)
        except UnsupportedLanguageError:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"no language pack for {code!r} yet — Lumina speaks {', '.join(supported())}",
            ) from None

    #: A video that was added rather than written is named by when it was made — the day and
    #: minute, "1016-0056", then "1016-0056(1)" — not after its first line of speech. A transcript's
    #: opening words are rarely what anyone calls their video, and on a translation they are
    #: in a language the creator may not read. The creator renames it from the header.
    numbered = defined.needs_source and not body.title
    await usable_voice(session, channel, body.language, body.voice_id)
    project = Project(
        channel_id=channel.id,
        title=(body.title or (await _next_name(session, channel.id) if numbered else body.brief))[
            :80
        ],
        recipe=recipe.value,
        language=body.language,
        # Stored only when it says something: "the same as the target" and "not answered" are
        # the same fact, and keeping one representation of it means nothing downstream has to
        # compare two strings to find out whether this is a translation.
        source_language=(body.source_language if body.source_language != body.language else None),
        source_asset_id=body.source_asset_id,
        transcript_asset_id=body.transcript_asset_id,
        #: Only meaningful on a lane that speaks. Checked above as one this account may use; a
        #: voice that goes away later is caught where it is used.
        voice_id=body.voice_id,
        #: A clip is cut out of a long video to be posted as a short, so it starts vertical.
        #: Every other lane starts in the shape it was filmed in.
        edit_shape=defined.shape,
        #: The pace its voice starts at, where its lane has one of its own (`voice_speed`).
        dub_audio={"speed": defined.voice_speed} if defined.voice_speed != 1.0 else None,
    )
    session.add(project)
    await session.flush()

    picture: uuid.UUID | None = None
    #: The upload's length, on a lane that listens to one: what listening and the most
    #: translation are priced on (`pricing.preparing`).
    listened_ms: int | None = None
    #: Checked here, where it costs nothing, rather than after the work has been queued.
    if defined.reads_script and not split_sentences(
        body.brief, get_pack(detect(body.brief) or body.language)
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "there is no script to narrate")

    transcript: Asset | None = None
    if body.transcript_asset_id is not None:
        transcript = await session.get(Asset, body.transcript_asset_id)
        if transcript is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such subtitle file")
        if transcript.kind != AssetKind.TEXT.value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "that is not a subtitle file. Attach an .srt, a .vtt, or a plain text script.",
            )
        if not defined.needs_source:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"{recipe.value} writes its own script, so there is nothing to read a "
                "subtitle file against. Subtitle and Clip take one.",
            )

    #: The picture pool for a narrated video, in the order it was given.
    #:
    #: `source_asset_id` stays the single-file field every other lane uses; this is the list
    #: that makes a *sequence* possible. A lane that changes visual every few seconds cannot
    #: express itself through one foreign key.
    pool: list[Asset] = []
    if defined.lays_pictures and body.source_asset_ids:
        for asset_id in body.source_asset_ids:
            found = await session.get(Asset, asset_id)
            if found is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"no such upload {asset_id}")
            if found.kind not in (AssetKind.IMAGE.value, AssetKind.VIDEO.value):
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Narrate shows pictures and clips. That file is neither.",
                )
            pool.append(found)
        project.source_asset_id = pool[0].id

    if body.source_asset_id is not None:
        asset = await session.get(Asset, body.source_asset_id)
        if asset is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such upload")

        if defined.needs_source and not defined.listens:
            #: A bed, not a subject. Narrate takes a file and must never listen to it.
            #:
            #: Taking a source alone once sent it down the transcribing path with every
            #: other source lane, so uploading footage to narrate over *replaced the creator's
            #: script with the footage's own transcript* — 58 lines of someone else's video,
            #: under a heading saying "the script so far". There is nothing to hear here: the
            #: speech is the output, and the words are already in the box.
            #:
            #: The only question worth asking of a bed is whether it has a picture at all — an
            #: audio file loops into a video with no image. Its length decides nothing here,
            #: because the script sets the length.
            if asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
                what = "an image" if asset.kind == AssetKind.IMAGE.value else "a sound file"
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"That is {what}. Narrate plays footage under your script, so it needs a "
                    "video.",
                )
        elif defined.listens:
            # The transcribing lanes cut and caption *frames*, so the source has to have some
            # — checked again by the step, and here so the creator hears it at once.
            if asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
                what = "an image" if asset.kind == AssetKind.IMAGE.value else "a sound file"
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"That is {what}. Subtitles and Clip need a video — something with a "
                    "picture in it.",
                )
            listened_ms = asset.duration_ms or 0
            #: Refused rather than quietly looked at in stills: the creator chose, and would be
            #: charged for, something this server cannot do.
            if defined.writes_over_source and body.look == "watch" and not recap.can_watch():
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Watching the video needs Gemini, and it is not set up on this "
                    "server. Choose stills instead.",
                )
        elif asset.kind == AssetKind.IMAGE.value:
            # A picture to build the video out of. The script still comes from what was typed
            # — the image is the *subject*, not the words — and composition already knows how
            # to animate a still, so this needs nothing new downstream.
            picture = asset.id
        else:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"{recipe.value} builds a video from words and pictures, not from footage. "
                "Try Clip or Subtitle for a video you already have.",
            )

    #: The video's sound, taken out in the browser. Heard instead of decoding the video; on
    #: its own, what a task that only needs the sound starts from.
    listen: Asset | None = None
    if body.listen_asset_id is not None and defined.listens:
        listen = await session.get(Asset, body.listen_asset_id)
        if listen is None or listen.kind != AssetKind.AUDIO.value or not listen.duration_ms:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "the video's sound did not upload properly. Choose the video again.",
            )
        if listened_ms is None:
            listened_ms = listen.duration_ms
        elif abs(listen.duration_ms - listened_ms) > SOUND_SLACK_MS:
            #: Not this video's sound — another file's, or cut short. Listening decodes the
            #: video itself instead, as it did before the browser took the sound out.
            log.warning("project.sound_mismatch", sound_ms=listen.duration_ms, video_ms=listened_ms)
            listen = None

    ask = Ask(
        brief=body.brief,
        target_ms=body.target_ms,
        language=body.language,
        target_asked="target_ms" in body.model_fields_set,
        #: A name the creator typed is theirs. The plan writes one for projects that have
        #: none, and it must not overrule one that does.
        keep_title=bool(body.title) or numbered,
        narrator=body.narrator,
        look=body.look,
        source_asset_id=body.source_asset_id,
        transcript_asset_id=body.transcript_asset_id,
        listen_asset_id=listen.id if listen is not None else None,
        pool=tuple(a.id for a in pool),
        picture=picture,
    )
    #: Held before the first step runs and booked once the last has worked, so a short
    #: balance is refused, not half-used.
    held = pricing.preparing(
        defined,
        listened_ms=listened_ms,
        transcript_given=transcript is not None,
        watch=body.look == "watch",
        translating=bool(body.source_language) and body.source_language != body.language,
        target_ms=body.target_ms,
    )
    await holds.afford(session, user.id, sum(int(a) for a, _ in held.held()), FOR_THIS_VIDEO)
    await pipeline.start(session, project, ask, user_id=user.id, bill=held)
    await session.commit()
    await session.refresh(project)
    return ProjectOut.model_validate(project)
