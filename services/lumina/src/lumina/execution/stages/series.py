"""A Series episode made in steps, each a job (`lumina.api.routers.series`). Every episode is
made in a recipe — a sample's, or a built-in format's like Could You Survive?
(`intelligence.formats`) — by `execution.stages.like`:

    research → write → board → animate → make → render (one a language)

`render` is the render pool's: Remotion drawing every frame in Chromium (`services/motion`); the
rest are the light pool's. A sample studied and a show's cast drawn are this stage's too.

A step that fails puts the episode back where it was before it, with the reason, in a session
of its own — the job's session is rolled back by the failure — so the creator sees what went
wrong and can ask again; the worker refunds the step's hold. With Autopilot on, a step that
succeeds queues the next (`execution.stages.autopilot`).

Could You Survive? episodes made before 6 Nov 2026 were made another way, with Stick drawn by
code over sketchbook pictures; their videos are kept, and only new ones are made.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

import structlog

from lumina.db.base import sessionmaker_for
from lumina.db.models import Episode
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.execution.compose import ffmpeg, fonts
from lumina.execution.stages import autopilot, like, longcon
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import survive

log = structlog.get_logger(__name__)

#: Where the compositions live: the repository's `services/motion`, or `LUMINA_MOTION_DIR`.
MOTION_DIR = Path(
    os.environ.get("LUMINA_MOTION_DIR") or Path(__file__).resolve().parents[5] / "motion"
)
#: A Short is about a minute; ten minutes of drawing means something is stuck.
RENDER_TIMEOUT_S = 600
#: Where a render leaves the episode, for its main language.
AFTER = {"render": "ready"}
#: What an episode made the old way is told when a step is asked of it.
OLD_WAY = (
    "This episode was made the old way and can only be watched. Make a new one like it to "
    "change it."
)


async def series(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """One light-pool step: a sample studied, a show's cast drawn, or an episode's step."""
    step = str(payload["step"])
    #: A sample studied, or a show's cast drawn: not an episode's step.
    if step == "study":
        return await like.study(ctx, payload)
    if step == "cast":
        return await like.cast(ctx, payload)
    episode = await ctx.session.get(Episode, uuid.UUID(str(payload["episode_id"])))
    if episode is None:
        return {"skipped": "gone"}
    try:
        if not like.made_like(episode):
            raise StepFailedError(OLD_WAY)
        if longcon.step_of(episode):
            out = await longcon.step(ctx, episode, step, payload)
        else:
            out = await like.step(ctx, episode, step, payload)
    except Exception as exc:
        await _went_wrong(episode.id, step, exc)
        if isinstance(exc, survive.SurviveError):
            raise StepFailedError(str(exc)) from exc
        raise
    episode.problem = None
    log.info("stage.series", episode=str(episode.id), step=step, state=episode.state)
    #: With Autopilot on, the next step, queued by itself; a slip there never fails this one.
    try:
        await autopilot.advance(ctx, episode, step, payload.get("user_id"))
    except Exception:
        log.warning("autopilot.failed", episode=str(episode.id), step=step, exc_info=True)
    return out


async def _went_wrong(episode_id: uuid.UUID, step: str, exc: Exception) -> None:
    """The episode put back before the step, with the reason — in a session that commits."""
    message = (
        str(exc)
        if isinstance(exc, (survive.SurviveError, StepFailedError))
        else ("Something went wrong while making this. Try again.")
    )
    async with sessionmaker_for()() as fresh:
        episode = await fresh.get(Episode, episode_id)
        if episode is not None:
            if like.made_like(episode):
                episode.state = like.BEFORE.get(step, "failed")
            episode.problem = message
            await fresh.commit()


# ----------------------------------------------------------------------- render


async def render(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Every frame drawn by the composition, from what `make` stored."""
    episode = await ctx.session.get(Episode, uuid.UUID(str(payload["episode_id"])))
    if episode is None:
        return {"skipped": "gone"}
    language = str(payload.get("language") or episode.language)
    try:
        asset = await _render(ctx, episode, language)
    except Exception as exc:
        #: Another language's version failing leaves the main one standing.
        if language == episode.language:
            await _went_wrong(episode.id, "render", exc)
        raise
    episode.versions = {**(episode.versions or {}), language: str(asset.id)}
    if language == episode.language:
        episode.video_asset_id = asset.id
        episode.state = AFTER["render"]
        episode.problem = None
        #: Its show's next episode waiting its turn, started; a slip there never fails this.
        if episode.show_id and payload.get("user_id"):
            try:
                async with ctx.session.begin_nested():
                    await autopilot.next_in_line(
                        ctx.session, episode.show_id, uuid.UUID(str(payload["user_id"]))
                    )
            except Exception:
                log.warning("autopilot.next_failed", episode=str(episode.id), exc_info=True)
    log.info("stage.episode", episode=str(episode.id), asset=str(asset.id))
    return {"asset_id": str(asset.id)}


async def _render(ctx: Ctx, episode: Episode, language: str = "") -> Any:
    if not (MOTION_DIR / "node_modules").exists():
        raise StepFailedError("The video renderer is not installed on this server.")
    node = shutil.which("node")
    if node is None:
        raise StepFailedError("The video renderer needs Node, which this server does not have.")
    with tempfile.TemporaryDirectory(prefix="lumina-episode-") as tmp:
        root = Path(tmp)
        files = root / "files"
        files.mkdir()
        if not like.made_like(episode):
            raise StepFailedError(OLD_WAY)
        if longcon.step_of(episode):
            names = longcon.file_names(episode)
            for name, data in longcon.written(episode).items():
                (files / name).write_text(json.dumps(data, ensure_ascii=False))
        else:
            names = like.file_names(episode, language)
        for name, asset_id in names.items():
            (files / name).parent.mkdir(parents=True, exist_ok=True)
            await ctx.assets.save_to(uuid.UUID(asset_id), files / name)
        given: dict[str, Any] = (
            longcon.props(episode) if longcon.step_of(episode) else like.props(episode, language)
        )
        #: An ad's fonts, from the faces the caption renderer has (`compose.fonts`): the same
        #: files the creator picked from, so the video draws what the picker showed.
        for font in given.get("font_files") or []:
            source = fonts.DIR / Path(font["file"]).name
            if not source.is_file():
                raise StepFailedError(
                    "A font for this video is missing on the server. Try again later."
                )
            (files / font["file"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, files / font["file"])
        props = root / "props.json"
        props.write_text(json.dumps(given))
        out = root / "episode.mp4"
        proc = await asyncio.create_subprocess_exec(
            node,
            str(MOTION_DIR / "render.mjs"),
            str(props),
            str(files),
            str(out),
            cwd=str(MOTION_DIR),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), RENDER_TIMEOUT_S)
        except TimeoutError:
            proc.kill()
            raise StepFailedError("Drawing the video took too long. Try again.") from None
        if proc.returncode != 0 or not out.exists():
            log.warning(
                "stage.episode.render_failed",
                episode=str(episode.id),
                error=stderr.decode(errors="ignore")[-800:],
            )
            raise StepFailedError("The video could not be drawn. Try again.")
        ms = await ffmpeg.probe_duration_ms(out)
        return await ctx.assets.put_path(
            out, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=ms
        )
