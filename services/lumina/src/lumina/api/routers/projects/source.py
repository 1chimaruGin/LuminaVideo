"""A project's video, attached after the project started from the video's sound.

A Subtitle or a Dub only needs the sound to be made (`RecipeSpec.hears_ahead`), so the Studio
takes the sound out in the browser, sends it first, and starts the project from it while the
video — twenty times the size — is still on its way up. When the video's upload finishes it is
attached here. Until then nothing that shows or renders the picture runs
(`state.projects.awaiting_video`); if the tab that was uploading it is closed, the project's
page asks for the file again, and this is how it comes back.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status

from lumina.api.deps import CurrentChannel, Session
from lumina.api.routers.projects._shared import SOUND_SLACK_MS, log, router
from lumina.api.schemas import ProjectOut, SourceIn
from lumina.db.models import Asset, Project
from lumina.domain.assets import AssetKind
from lumina.domain.recipes import Phase, spec
from lumina.execution import pipeline
from lumina.execution.stages.phase import Ask


@router.put("/{project_id}/source", response_model=ProjectOut)
async def attach_source(
    project_id: uuid.UUID, body: SourceIn, session: Session, channel: CurrentChannel
) -> ProjectOut:
    """Attach the video a project was started without, once its upload has finished.

    Checked against the sound the project was made from: the same length, give or take what
    two decoders disagree by (`SOUND_SLACK_MS`). Another video's lines would be laid on this
    one at the wrong moments. Asked again with the same video, nothing changes.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if not spec(project.recipe).hears_ahead:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "this project's video was given when it was made"
        )
    if project.source_asset_id is not None:
        if project.source_asset_id == body.asset_id:
            return ProjectOut.model_validate(project)
        raise HTTPException(status.HTTP_409_CONFLICT, "this project already has its video")

    asset = await session.get(Asset, body.asset_id)
    if asset is None or asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a video")
    record = pipeline.record_of(project, Phase.PREPARE)
    sound_id = Ask.from_json(record["ask"]).listen_asset_id if record else None
    sound = await session.get(Asset, sound_id) if sound_id else None
    if (
        sound is not None
        and sound.duration_ms
        and asset.duration_ms
        and abs(sound.duration_ms - asset.duration_ms) > SOUND_SLACK_MS
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"that is not the same video: it runs {_clock(asset.duration_ms)}, and the "
            f"one this was made from {_clock(sound.duration_ms)}",
        )

    project.source_asset_id = asset.id
    await session.commit()
    await session.refresh(project)
    log.info("project.source_attached", project=str(project.id), asset=str(asset.id))
    return ProjectOut.model_validate(project)


def _clock(ms: int) -> str:
    """A length as a person reads it: 7:43, or 1:02:05."""
    s = round(ms / 1000)
    h, m = divmod(s // 60, 60)
    return f"{h}:{m:02d}:{s % 60:02d}" if h else f"{m}:{s % 60:02d}"
