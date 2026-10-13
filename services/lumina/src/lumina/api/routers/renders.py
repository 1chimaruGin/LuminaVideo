"""Deliver: one storyboard out to 9:16, 1:1 and 16:9.

This is where `captions` and `compose` finally get enqueued. Until now nothing in the API
reached them, so the pipeline stopped after narration and the storyboard was as far as a
project could get.

One render row per aspect rather than one row with three files. They finish at different
times, any one of them can fail on its own, and the user downloads them individually — a
single row would have to invent a status that means "two of three".
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from lumina.api.deps import Session
from lumina.api.schemas import NewRender, RenderOut
from lumina.db.models import Asset, Channel, Project, Render, Scene
from lumina.domain import sequence as edit
from lumina.domain.jobs import Stage
from lumina.execution.compose import ffmpeg
from lumina.queue import Queue

router = APIRouter(prefix="/renders", tags=["renders"])


def _look_of(channel: Channel | None) -> dict[str, Any]:
    """The caption look the editor is showing: the channel's identity kit, defaults filled in
    exactly as the editor fills them."""
    identity = (channel.identity if channel is not None else None) or {}
    return {
        "style": str(identity.get("caption_style") or "pop"),
        "bottom": round(float(identity.get("caption_bottom") or 0.16), 3),
        "scale": round(float(identity.get("caption_scale") or 1.0), 2),
        "karaoke": identity.get("caption_karaoke") is not False,
        "typeface": str(identity.get("caption_typeface") or "sans"),
    }


async def fingerprint(session: Any, project: Project, aspect: str, look: dict[str, Any]) -> str:
    """Everything that decides what a render of this shape looks like, hashed.

    The project's framing for this shape, its text layers, blurs and edit; every line's words,
    timing and source; the caption languages; the caption look; the mark. Two renders with
    the same fingerprint are the same video — and a render whose fingerprint differs from the
    project's now was made before an edit.
    """
    channel = await session.get(Channel, project.channel_id)
    identity = (channel.identity if channel is not None else None) or {}
    source = await session.get(Asset, project.source_asset_id) if project.source_asset_id else None
    scenes = (
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    ).all()
    state = {
        "aspect": aspect,
        "plan": str(project.current_plan_id),
        #: Normalised to what each one *means*, not how it is stored: framing never touched and
        #: framing reset to the defaults are the same video, and must not read as an edit.
        "framing": dataclasses.asdict(ffmpeg.Framing.of((project.framing or {}).get(aspect))),
        "texts": (project.texts or {}).get("layers") or [],
        "blurs": (project.blurs or {}).get("regions") or [],
        "sequence": [
            [str(c.asset_id), c.in_ms, c.out_ms]
            for c in edit.Sequence.of(
                project.sequence, project.source_asset_id, source.duration_ms if source else None
            ).clips
        ],
        "languages": [project.language, project.source_language, *project.caption_languages],
        "voice": project.voice_id,
        "look": {
            "style": str(look.get("style") or "pop"),
            "bottom": round(float(look.get("bottom") or 0.16), 3),
            "scale": round(float(look.get("scale") or 1.0), 2),
            "karaoke": bool(look.get("karaoke", True)),
            "typeface": str(look.get("typeface") or "sans"),
        },
        "mark": [
            identity.get("watermark") or "lumina",
            str(channel.logo_asset_id) if channel else None,
        ],
        "lines": [
            [
                str(s.id),
                s.script_line,
                s.caption,
                s.translations,
                s.source_start_ms,
                s.duration_ms,
                str(s.source_asset_id) if s.source_asset_id else None,
                str(s.vo_asset_id) if s.vo_asset_id else None,
                str(s.final_asset_id or s.preview_asset_id or ""),
            ]
            for s in scenes
        ],
    }
    blob = json.dumps(state, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


@router.get("/project/{project_id}", response_model=list[RenderOut])
async def list_renders(project_id: uuid.UUID, session: Session) -> list[RenderOut]:
    """Every render, newest first, each marked `stale` when it was made before the project's
    latest edits — so the delivery screen offers to make it again instead of presenting an
    older video as the one in the editor."""
    rows = (
        await session.scalars(
            select(Render).where(Render.project_id == project_id).order_by(Render.created_at.desc())
        )
    ).all()
    project = await session.get(Project, project_id)
    if project is None:
        return [RenderOut.model_validate(r) for r in rows]
    channel = await session.get(Channel, project.channel_id)
    look = _look_of(channel)
    now: dict[str, str] = {}
    out: list[RenderOut] = []
    for r in rows:
        if r.aspect not in now:
            now[r.aspect] = await fingerprint(session, project, r.aspect, look)
        item = RenderOut.model_validate(r)
        #: A render with no fingerprint predates them, so nothing vouches for it.
        item.stale = r.status == "ready" and r.fingerprint != now[r.aspect]
        out.append(item)
    return out


@router.post("/project/{project_id}", response_model=list[RenderOut])
async def start_render(project_id: uuid.UUID, body: NewRender, session: Session) -> list[Render]:
    """Render the current plan to every requested aspect.

    Captions are rasterized once per aspect, not once per project: a caption laid out for a
    1080-wide vertical frame line-breaks differently at 1920 wide, and reusing the vertical
    states on the wide cut is how text ends up overhanging the frame.

    Both stages go on the render pool. Neither belongs near the light pool's event loop —
    one runs Chromium and the other runs ffmpeg, and either will stall thousands of in-flight
    provider polls if it lands there.
    """
    project = await session.get(Project, project_id)
    if project is None or project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")

    unknown = [a for a in body.aspects if a not in ffmpeg.ASPECTS]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown aspect(s): {', '.join(unknown)}")

    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "the plan has no scenes")

    # A scene that points into the project's source video has its picture already — it is
    # the footage. Only the lanes that generate frames can have a hole.
    missing = [
        s.index
        for s in scenes
        if not (s.final_asset_id or s.preview_asset_id)
        and not (project.source_asset_id is not None and s.source_start_ms is not None)
    ]
    if missing:
        # Refuse rather than render a video with holes in it. The user is told which scenes
        # are not ready, because "generate the draft first" is actionable and "compose
        # failed" is not.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"scene(s) {', '.join(str(i + 1) for i in sorted(missing))} have nothing to show yet",
        )

    plan_id = project.current_plan_id
    queue = Queue(session)
    out: list[Render] = []

    look = {
        "style": body.caption_style,
        "bottom": body.caption_bottom,
        "scale": body.caption_scale,
        "karaoke": body.caption_karaoke,
        "typeface": body.caption_typeface,
    }
    for aspect in body.aspects:
        render = Render(
            project_id=project_id,
            plan_id=plan_id,
            aspect=aspect,
            status="queued",
            fingerprint=await fingerprint(session, project, aspect, look),
        )
        session.add(render)
        await session.flush()

        # Only captions is enqueued. It chains to compose once the states exist — enqueuing
        # both here would race, and compose would claim its job and find nothing to burn in.
        await queue.enqueue(
            Stage.CAPTIONS,
            {
                "plan_id": str(plan_id),
                "aspect": aspect,
                "language": project.language,
                "style": body.caption_style,
                "caption_bottom": body.caption_bottom,
                "caption_scale": body.caption_scale,
                "caption_karaoke": body.caption_karaoke,
                "caption_typeface": body.caption_typeface,
                "render_id": str(render.id),
                #: This shape's framing as it stands now. Snapshotted into the job rather than
                #: read at compose time, so the render is the one that was asked for.
                "framing": (project.framing or {}).get(aspect),
                #: Snapshotted for the same reason: editing the title while this waits in the
                #: queue must not change a render that was already asked for.
                "texts": project.texts or {},
                "blurs": project.blurs or {},
                #: The edit, as it is now — the same reason as the framing.
                "sequence": project.sequence or {},
            },
            project=project.id,
        )
        out.append(render)

    # One commit for the rows and both enqueues. The co-commit is why the queue is in
    # Postgres: a render row without its job is a spinner that never resolves.
    await session.commit()
    return out


@router.get("/{render_id}", response_model=RenderOut)
async def get_render(render_id: uuid.UUID, session: Session) -> Render:
    render = await session.get(Render, render_id)
    if render is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such render")
    return render
