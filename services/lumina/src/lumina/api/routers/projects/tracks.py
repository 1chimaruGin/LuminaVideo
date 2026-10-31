"""Translated subtitle tracks, and the channel glossary and names they keep."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, Response, status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.routers.projects._shared import (
    FOR_THIS_VIDEO,
    _plan,
    router,
)
from lumina.api.schemas import (
    PlanOut,
    ProjectOut,
    TracksIn,
)
from lumina.db.models import (
    Project,
)
from lumina.domain.errors import StepFailedError
from lumina.domain.recipes import Phase
from lumina.execution import pipeline
from lumina.execution.stages import tracks
from lumina.execution.stages.phase import Ask
from lumina.intelligence import pricing
from lumina.intelligence.languages import (
    UnsupportedLanguageError,
    get_pack,
    supported,
)

#: Answered 200 when every line already has the languages: nothing was started.
_AT_ONCE: dict[int | str, dict[str, Any]] = {
    status.HTTP_200_OK: {"model": ProjectOut, "description": "Nothing to translate; applied"}
}


@router.post(
    "/{project_id}/tracks/{language}",
    response_model=ProjectOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_AT_ONCE,
)
async def add_track(
    project_id: uuid.UUID,
    language: str,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
    response: Response,
    burn: bool = True,
) -> ProjectOut:
    """Caption this video in one more language.

    A bilingual subtitle is one video, not two: the cue appears at the same moment and lasts
    the same time, only the words differ. So a track is N translations hung off the scenes
    that already exist, and the timings are shared by construction — there is no second track
    that can drift out of sync with the first, because there is no second set of timings.

    Idempotent per language. Asking twice for a track that is already there answers 200 at
    once rather than paying to translate it again. Otherwise the translating is the tracks
    phase, a job (`stages.tracks`): answered 202, and the Studio follows `phases.tracks` on the
    project, then reads the lines.

    `burn=false` translates without putting the language on screen. That is for reading rather
    than publishing: a creator subtitling Chinese into Burmese cannot check the Burmese
    against a source they do not read, so the editor offers English beside it — a language
    they can check *against*, which is not a language they want burnt into the video.
    """
    _known(language)
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")
    _not_translating(project)

    shown: list[str] | None = None
    if burn:
        shown = list(project.caption_languages) or [project.language]
        if language not in shown:
            shown.append(language)
    return await _translate(session, project, user.id, [language], shown, response)


@router.put(
    "/{project_id}/tracks",
    response_model=ProjectOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_AT_ONCE,
)
async def set_tracks(
    project_id: uuid.UUID,
    body: TracksIn,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
    response: Response,
) -> ProjectOut:
    """Set every burnt-in language at once, in order, translating any that are new.

    One request for what the editor used to do as a remove and an add. Those raced: the remove
    was refused while it was the only track, and two removes in flight each wrote the list the
    other had not seen — so switching the subtitle language twice left three languages on the
    video. Here the whole list is written once, under a lock on the project: at once when every
    language already has its words (200), or by the tracks phase once they are translated (202).

    The main language — the first — cannot be dropped, only moved: another language can be put
    first, and then the old main is an ordinary track that can go.
    """
    languages = list(dict.fromkeys(code.strip() for code in body.languages if code.strip()))
    if not languages:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a video needs at least one language")
    for code in languages:
        _known(code)

    project = await session.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    )
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")
    _not_translating(project)

    main = (list(project.caption_languages) or [project.language])[0]
    if main not in languages:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"the main subtitle language ({main}) can't be removed — move another language "
            "first, then remove it",
        )
    return await _translate(session, project, user.id, languages, languages, response)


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
    _not_translating(project)

    tracks = [c for c in (project.caption_languages or [project.language]) if c != language]
    if not tracks:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "a video needs at least one caption track; add another before removing this one",
        )
    project.caption_languages = tracks
    await session.commit()
    return await _plan(session, project.current_plan_id)


def _known(language: str) -> None:
    try:
        get_pack(language)
    except UnsupportedLanguageError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no language pack for {language!r} yet — Lumina speaks {', '.join(supported())}",
        ) from None


def _not_translating(project: Project) -> None:
    """One change of languages at a time. The phase in flight puts its own list on screen when
    it finishes, so a change made meanwhile would be written over — refused rather than lost."""
    record = pipeline.record_of(project, Phase.TRACKS)
    if record and record.get("status") == pipeline.Status.RUNNING.value:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Still translating the subtitles. Change the languages once that is done.",
        )


async def _translate(
    session: Session,
    project: Project,
    user_id: uuid.UUID,
    languages: list[str],
    shown: list[str] | None,
    response: Response,
) -> ProjectOut:
    """Put the lines into `languages`, then `shown` on screen (None leaves it as it is).

    Priced on the lines that still need each language, checked here, held by the phase and
    booked on what it really translated. When none need anything there is nothing to wait
    for, and the languages go on screen now.
    """
    needed: list[str] = []
    ceiling = 0
    try:
        for code in languages:
            todo = await tracks.untranslated(session, project, code)
            if todo:
                needed.append(code)
                ceiling += int(pricing.translate_price(tracks.length_of(todo)))
    except StepFailedError as exc:
        raise HTTPException(exc.status, exc.message) from exc

    if not needed:
        if shown is not None:
            project.caption_languages = shown
        await session.commit()
        await session.refresh(project)
        response.status_code = status.HTTP_200_OK
        return ProjectOut.model_validate(project)

    await holds.afford(session, user_id, ceiling, FOR_THIS_VIDEO)
    await pipeline.start(
        session,
        project,
        Ask(
            brief="",
            target_ms=0,
            language=project.language,
            tracks=tuple(needed),
            caption_languages=tuple(shown) if shown is not None else None,
        ),
        user_id=user_id,
        phase=Phase.TRACKS,
        bill=pricing.Bill(translating=ceiling),
    )
    await session.commit()
    await session.refresh(project)
    return ProjectOut.model_validate(project)
