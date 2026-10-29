"""Translated subtitle tracks, and the channel glossary and names they keep."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select

from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.routers.projects._shared import (
    _plan,
    _translate_into,
    router,
)
from lumina.api.schemas import (
    PlanOut,
    TracksIn,
)
from lumina.db.models import (
    Project,
)
from lumina.intelligence.languages import (
    UnsupportedLanguageError,
    get_pack,
    supported,
)


@router.post("/{project_id}/tracks/{language}", response_model=PlanOut)
async def add_track(
    project_id: uuid.UUID,
    language: str,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
    burn: bool = True,
) -> PlanOut:
    """Caption this video in one more language.

    A bilingual subtitle is one video, not two: the cue appears at the same moment and lasts
    the same time, only the words differ. So a track is N translations hung off the scenes
    that already exist, and the timings are shared by construction — there is no second track
    that can drift out of sync with the first, because there is no second set of timings.

    Idempotent per language. Asking twice for a track that is already there returns the plan
    unchanged rather than paying to translate it again.

    `burn=false` translates without putting the language on screen. That is for reading rather
    than publishing: a creator subtitling Chinese into Burmese cannot check the Burmese
    against a source they do not read, so the editor offers English beside it — a language
    they can check *against*, which is not a language they want burnt into the video.
    """
    try:
        get_pack(language)
    except UnsupportedLanguageError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no language pack for {language!r} yet — Lumina speaks {', '.join(supported())}",
        ) from None

    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")

    await _translate_into(session, project, channel, language, user.id)

    tracks = list(project.caption_languages) or [project.language]
    if burn and language not in tracks:
        tracks.append(language)
    project.caption_languages = tracks
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.put("/{project_id}/tracks", response_model=PlanOut)
async def set_tracks(
    project_id: uuid.UUID,
    body: TracksIn,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
) -> PlanOut:
    """Set every burnt-in language at once, in order, translating any that are new.

    One request for what the editor used to do as a remove and an add. Those raced: the remove
    was refused while it was the only track, and two removes in flight each wrote the list the
    other had not seen — so switching the subtitle language twice left three languages on the
    video. Here the whole list is written once, under a lock on the project.

    The main language — the first — cannot be dropped, only moved: another language can be put
    first, and then the old main is an ordinary track that can go.
    """
    languages = list(dict.fromkeys(code.strip() for code in body.languages if code.strip()))
    if not languages:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a video needs at least one language")
    for code in languages:
        try:
            get_pack(code)
        except UnsupportedLanguageError:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"no language pack for {code!r} yet — Lumina speaks {', '.join(supported())}",
            ) from None

    project = await session.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    )
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")

    main = (list(project.caption_languages) or [project.language])[0]
    if main not in languages:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"the main subtitle language ({main}) can't be removed — move another language "
            "first, then remove it",
        )

    for code in languages:
        await _translate_into(session, project, channel, code, user.id)
    project.caption_languages = languages
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.delete("/{project_id}/tracks/{language}", response_model=PlanOut)
async def drop_track(
    project_id: uuid.UUID, language: str, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Stop burning in one language. The translations are kept — turning a track back on
    should not cost a second translation of the same lines."""
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")

    tracks = [c for c in (project.caption_languages or [project.language]) if c != language]
    if not tracks:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "a video needs at least one caption track; add another before removing this one",
        )
    project.caption_languages = tracks
    await session.commit()
    return await _plan(session, project.current_plan_id)
