"""Music made for a video."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status

from lumina.api import holds
from lumina.api.deps import (
    CurrentUser,
    Session,
    owned_project,
)
from lumina.api.routers.generate._shared import (
    _music_prompt,
    log,
    router,
)
from lumina.api.schemas import (
    MusicIn,
    MusicOut,
)
from lumina.config import get_settings
from lumina.domain.jobs import Stage
from lumina.intelligence.pricing import (
    MUSIC,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger


@router.get("/music/price", response_model=MusicOut)
async def music_price(user: CurrentUser) -> MusicOut:
    """What new music for a video holds."""
    return MusicOut(price=int(MUSIC))


@router.post("/music/{project_id}", response_model=MusicOut, status_code=status.HTTP_202_ACCEPTED)
async def make_music(
    project_id: uuid.UUID, body: MusicIn, session: Session, user: CurrentUser
) -> MusicOut:
    """New music made for a video, in place of the music it has — or under one with none.

    Each press is new music: the job carries its own token, so asking twice makes two
    tracks rather than finding the first one's job and answering with it.
    """
    project = await owned_project(session, project_id, user)
    if not get_settings().gemini_api_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "music is not set up here")
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if int(MUSIC) > available:
        raise holds.short_of_credits("not enough credits for music", MUSIC, available)
    job = await Queue(session).enqueue(
        Stage.MUSIC,
        {
            "project_id": str(project.id),
            "user_id": str(user.id),
            "prompt": await _music_prompt(session, project, body.mood),
            "replace": True,
            "token": uuid.uuid4().hex,
        },
        project=project.id,
    )
    await ledger.reserve(user.id, MUSIC, job_id=job)
    await session.commit()
    log.info("generate.music", project=str(project.id))
    return MusicOut(price=int(MUSIC))
