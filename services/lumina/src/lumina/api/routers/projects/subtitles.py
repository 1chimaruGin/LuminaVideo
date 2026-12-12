"""Subtitle files for download."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import HTTPException, Query, Response, status
from sqlalchemy import select

from lumina.api.deps import CurrentChannel, Session
from lumina.api.routers.assets import attachment
from lumina.api.routers.projects._shared import (
    router,
)
from lumina.db.models import (
    Asset,
    Project,
    Scene,
)
from lumina.domain import sequence as edit
from lumina.domain.recipes import spec
from lumina.execution import stages, subtitles
from lumina.execution.compose import captions as captions_mod
from lumina.intelligence.languages import get_pack

#: How each subtitle format goes out: its type, and the extension it is saved with.
_SUBTITLE_FORMATS: dict[str, tuple[str, str]] = {
    "srt": ("application/x-subrip; charset=utf-8", ".srt"),
    "vtt": ("text/vtt; charset=utf-8", ".vtt"),
    "txt": ("text/plain; charset=utf-8", ".txt"),
}


@router.get("/{project_id}/subtitles")
async def download_subtitles(
    project_id: uuid.UUID,
    session: Session,
    channel: CurrentChannel,
    format: Literal["srt", "vtt", "txt"] = "srt",
    language: str | None = None,
    rows: int = Query(default=2, ge=1, le=2),
) -> Response:
    """The words as a file — SRT, VTT, or plain text — in one language, timed to the video.

    Timed to the *finished* video, not the upload: trimmed, cut and joined, a line lands
    where it plays in the export, and a line in a part cut away is not in the file. So the
    file goes next to the exported video on any platform and lines up with it. One language
    per file, because that is what platforms take; any burnt-in language, or the one spoken.

    `rows=1` writes each line as one-row pieces (`captions.one_row`), cut where a reader
    pauses and timed by their words. A row here is the script's reading norm (`line_chars`),
    not the export's caption box: the player draws the file at its own size, and a file cut
    to a phone's 9:16 box would flicker on a television.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")

    tracks = list(project.caption_languages) or [project.language]
    heard = project.source_language or project.language
    offered = list(dict.fromkeys([*tracks, heard]))
    wanted = language or tracks[0]
    if wanted not in offered:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no subtitles in {wanted!r} — this video has {', '.join(offered)}",
        )

    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    lines: list[subtitles.Line] = []
    if spec(project.recipe).plays_edit and project.source_asset_id is not None:
        #: The footage, edited as the creator edited it — or, for Clip, as the moments cut it:
        #: each line goes where its stretch of its upload lands — clipped at a cut, gone if cut
        #: away, twice if used twice.
        source = await session.get(Asset, project.source_asset_id)
        cut = edit.Sequence.of(
            project.sequence, project.source_asset_id, source.duration_ms if source else None
        )
        for scene in scenes:
            if scene.source_start_ms is None:
                continue
            text = stages.line_for(scene, wanted, heard)
            upload = scene.source_asset_id or project.source_asset_id
            end = scene.source_start_ms + scene.duration_ms
            for start_ms, end_ms in cut.place(upload, scene.source_start_ms, end):
                lines.append(subtitles.Line(text, start_ms, end_ms))
    else:
        #: The video is made of its lines, one after another — Narrate, Explainer.
        at = 0
        for scene in scenes:
            lines.append(
                subtitles.Line(stages.line_for(scene, wanted, heard), at, at + scene.duration_ms)
            )
            at += scene.duration_ms

    if rows == 1:
        pack = get_pack(wanted)
        lines = [
            subtitles.Line(text, start_ms, end_ms)
            for line in lines
            for text, start_ms, end_ms in captions_mod.row_text(
                line.text, line.start_ms, line.end_ms, pack
            )
        ]

    written = {"srt": subtitles.to_srt, "vtt": subtitles.to_vtt, "txt": subtitles.to_txt}[format]
    media, suffix = _SUBTITLE_FORMATS[format]
    return Response(
        written(lines).encode("utf-8"),
        media_type=media,
        headers={
            "content-disposition": attachment(f"{project.title} {wanted}", suffix, "subtitles"),
            "cache-control": "no-store",
        },
    )
