"""What the submodules of this package share: the router, and the helpers more than one of
them uses."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.base import sessionmaker_for
from lumina.db.models import Asset, Project, Render
from lumina.db.models import Plan as PlanRow
from lumina.domain.recipes import spec
from lumina.execution.compose import ffmpeg
from lumina.execution.router import Router
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)


@dataclass
class Ctx:
    """Everything a stage is allowed to touch."""

    session: AsyncSession
    router: Router
    assets: AssetStore
    ledger: Ledger


#: Deterministic palette for placeholder frames, taken from the design's scene gradients.
_PALETTE = [
    ("0x1b2a63", "0x070b1e"),
    ("0x5c3410", "0x120a04"),
    ("0x2a1f5e", "0x0a0718"),
    ("0x7a2f3c", "0x170609"),
    ("0x6b4a0d", "0x150e02"),
    ("0x0f2547", "0x04060f"),
]


PREPARE_PROGRESS = 10
ENCODE_PROGRESS = (15, 99)


def _progress(render_id: object, start: int, end: int) -> ffmpeg.Progress | None:
    """A reporter that writes a render's progress as a stage gets through its share.

    Its own session and its own commit: the stage's session commits only when the stage ends,
    and a number nobody can read until the render is finished is no progress bar. Only whole
    percents, only forwards, and never over a render that is already ready. A write that fails
    is logged and dropped — the progress bar is not worth a failed render.
    """
    if not render_id:
        return None
    rid = uuid.UUID(str(render_id))
    told = -1

    async def report(share: float) -> None:
        nonlocal told
        pct = start + int((end - start) * min(1.0, max(0.0, share)))
        if pct <= told:
            return
        told = pct
        try:
            async with sessionmaker_for()() as session:
                await session.execute(
                    update(Render)
                    .where(Render.id == rid, Render.status != "ready")
                    .values(progress=pct)
                )
                await session.commit()
        except Exception:
            log.warning("render.progress_failed", render_id=str(rid), progress=pct)

    return report


def _voice_of(project: Project | None) -> str | None:
    """Which voice this project is dubbed in, if its creator has chosen one.

    None is a real answer and not a default to paper over: nobody has said how the video
    should sound, so nothing should be spoken over it yet.
    """
    return project.voice_id if project is not None and project.voice_id else None


async def source_size(session: AsyncSession, project: Project | None) -> ffmpeg.Size | None:
    """The size of the footage a project was made from, as measured on upload — what an
    "original aspect ratio" export is shaped like. None for a project with no footage."""
    if project is None or project.source_asset_id is None:
        return None
    asset = await session.get(Asset, project.source_asset_id)
    if asset is None or not asset.width or not asset.height:
        return None
    return ffmpeg.Size(asset.width, asset.height)


async def export_size(
    session: AsyncSession, project: Project | None, aspect: str, short: int | None = None
) -> ffmpeg.Size | None:
    """The size an export of this shape comes out at — what the captions are drawn for, the
    video is encoded at, and the editor's caption preview lays out on; one answer for all.

    No bigger than shows the footage at its own size (`size_for`'s `shown`), on a lane where
    the footage is the picture. Not where an upload is a narration's background, or a
    generated video's: there the pictures are something else, and the upload's size says
    nothing about them. `short` is the creator's choice of a smaller one.
    """
    source = await source_size(session, project)
    footage = project is not None and spec(project.recipe).plays_edit
    return ffmpeg.size_for(aspect, source, short=short, shown=source if footage else None)


async def _plan_project(ctx: Ctx, plan_id: uuid.UUID) -> uuid.UUID | None:
    """Which project a plan belongs to. One column, so a scalar rather than a whole row."""
    found: uuid.UUID | None = await ctx.session.scalar(
        select(PlanRow.project_id).where(PlanRow.id == plan_id)
    )
    return found
