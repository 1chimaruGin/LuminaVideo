"""A project's settings: its voice, lane, name, framing and edit shape."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status

from lumina.api.deps import CurrentChannel, Session
from lumina.api.routers.projects._shared import (
    _plan,
    log,
    router,
)
from lumina.api.schemas import (
    FramingIn,
    PlanOut,
    ProjectOut,
    ProjectRename,
)
from lumina.db.models import (
    Asset,
    Project,
)
from lumina.domain.assets import AssetKind
from lumina.domain.plan import Recipe
from lumina.domain.recipes import spec
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.state import channels


@router.put("/{project_id}/voice/{voice_id}", response_model=ProjectOut)
async def choose_voice(
    project_id: uuid.UUID,
    voice_id: str,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Which voice this dub is spoken in.

    Its own endpoint rather than a general project PATCH because it is the only field a
    creator changes after the project exists, and because changing it means something: the
    dub they are auditioning is now a different dub. A `PATCH {…}` that could also rename the
    project would make that indistinguishable from a typo fix in the request log.

    `-` clears it, which is how the picker deselects.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")

    if voice_id != "-" and not speak.is_voice(
        project.language,
        voice_id,
        own=await channels.own_voices(session, channel, project.language),
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no voice {voice_id!r} for {project.language}",
        )
    project.voice_id = None if voice_id == "-" else voice_id
    #: Committed, not merely flushed. `get_session` hands out a session the endpoint owns and
    #: does not commit for it, so a flush alone made this endpoint *return* the new voice and
    #: then roll it back: the picker showed the choice, the next read showed the old one, and
    #: the render would have used the old one too.
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/lane/{recipe}", response_model=PlanOut)
async def switch_lane(
    project_id: uuid.UUID, recipe: str, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Make a subtitled video a dub, or a dub a subtitled video again.

    Only between those two (`RecipeSpec.switchable`): a dub is the subtitle with a voice speaking
    its lines, so everything the creator did — the words, their timing, the edit, the look —
    carries over untouched. Becoming a dub adds the voice tools; the voice is chosen and
    generated there, as on any dub. Going back keeps the voice on the lines, unused — the
    export is the original sound (`stages.compose` speaks only on a lane that speaks) — so
    adding it again does not pay for it twice.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    try:
        wanted = Recipe(recipe)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no lane {recipe!r}") from None
    if not (spec(project.recipe).switchable and spec(wanted.value).switchable):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "only a subtitled video and a dub can become each other"
        )
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    #: Back to a lane with no voice, the original sound is the whole soundtrack again, so it
    #: goes back to full: a level set to sit under the voice (30%, say) made the subtitled video
    #: near silent. The music and everything else stay as they were.
    if spec(project.recipe).speaks and not spec(wanted.value).speaks:
        project.dub_audio = {**(project.dub_audio or {}), "volume": 1.0}
    #: Becoming a lane whose voice starts at its own pace, at that pace — unless the creator
    #: set one already, as a dub before going back to subtitles.
    starts_at = spec(wanted.value).voice_speed
    if starts_at != 1.0 and "speed" not in (project.dub_audio or {}):
        project.dub_audio = {**(project.dub_audio or {}), "speed": starts_at}
    project.recipe = wanted.value
    await session.commit()
    log.info("project.lane", project=str(project_id), recipe=wanted.value)
    return await _plan(session, project.current_plan_id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def rename_project(
    project_id: uuid.UUID, body: ProjectRename, session: Session, channel: CurrentChannel
) -> ProjectOut:
    """Call the video something else. Its name only: nothing is re-planned or re-rendered."""
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    project.title = body.title
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/framing/{aspect}", response_model=ProjectOut)
async def set_framing(
    project_id: uuid.UUID,
    aspect: str,
    body: FramingIn,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Move or magnify the picture inside one export shape.

    Per shape, because the crop is a different crop in each: putting a face in the middle of
    a 9:16 export says nothing about where it belongs in a 16:9 one. Sending the default
    (centred, zoom 1) is how the editor resets it.

    Takes effect on the next render; one already requested keeps the framing it was asked for.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if aspect not in ffmpeg.SHAPES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no export shape {aspect!r} — try one of {', '.join(ffmpeg.SHAPES)}",
        )

    #: A side panel's or the background's picture is one of the uploads, and a picture rather
    #: than any file.
    for picture in (body.top_image, body.bottom_image, body.background_image):
        if picture is not None:
            asset = await session.get(Asset, picture)
            if asset is None or asset.kind != AssetKind.IMAGE.value:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a picture")

    # A new dict rather than an in-place edit: SQLAlchemy does not see a mutation inside a
    # JSONB value, so changing a key of the loaded dict would never be written. As JSON, so
    # the pictures' ids are stored as the strings JSONB holds.
    project.framing = {**(project.framing or {}), aspect: body.model_dump(mode="json")}
    # Committed, for the same reason `choose_voice` commits: the session is not committed for
    # the endpoint, and a flush alone returns the new value and then rolls it back.
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/shape/{aspect}", response_model=ProjectOut)
async def set_edit_shape(
    project_id: uuid.UUID, aspect: str, session: Session, channel: CurrentChannel
) -> ProjectOut:
    """Keep the export shape the editor is on, so the project reopens in it.

    Picked once, kept: "original" is where a new upload starts, not where every visit does.
    Nothing is rendered; the shape is only what the editor previews and offers to export.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if aspect not in ffmpeg.SHAPES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no export shape {aspect!r} — try one of {', '.join(ffmpeg.SHAPES)}",
        )
    project.edit_shape = aspect
    await session.commit()
    return ProjectOut.model_validate(project)
