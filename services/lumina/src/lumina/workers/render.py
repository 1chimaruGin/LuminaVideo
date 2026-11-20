"""`cpu-render` pool: ffmpeg composition and Chromium caption rasterization.

Cheap CPU, burst. Low concurrency — each job saturates cores. This is the pool whose hourly
cost decides margin, which is why it runs on dedicated hardware rather than a hyperscaler.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from lumina.config import get_settings
from lumina.domain.jobs import Pool, Stage
from lumina.execution import pipeline, stages
from lumina.execution.stages import combine, series, speaking, split
from lumina.workers.light import chain_steps, stage_handler
from lumina.workers.runner import Worker, serve


def handlers() -> dict[Stage, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]]:
    """What this pool runs. Everything CPU-bound that makes what is seen and heard: captions
    run Chromium; compose, the editor's copies, a voice's track and episodes run ffmpeg. None
    of it belongs anywhere near the light pool's event loop. Listening to an upload is the asr
    pool's (`workers.asr`)."""
    return {
        **{s: stage_handler(pipeline.step) for s in chain_steps(Pool.CPU_RENDER)},
        #: Listening, queued to this pool before it had its own: a job keeps the pool it was
        #: queued in, so one waiting when the asr pool arrived — or retried after — is still run.
        Stage.AUDIO: stage_handler(pipeline.step),
        Stage.CAPTIONS: stage_handler(stages.captions),
        Stage.COMPOSE: stage_handler(stages.compose),
        Stage.PROXY: stage_handler(stages.proxy),
        #: A voice put together from the lines the light pool spoke (`Stage.SPEAK`) — the
        #: voice phase's last step, or a drawn video's narration.
        Stage.VOICE: stage_handler(pipeline.handler_or(stages.voice)),
        Stage.AUDITION: stage_handler(speaking.audition),
        Stage.EPISODE: stage_handler(series.render),
        #: A long upload measured, then cut into episodes — see `stages.split`.
        Stage.SPLIT_SCAN: stage_handler(split.scan),
        Stage.SPLIT_CUT: stage_handler(split.cut),
        #: Several videos joined into one — see `stages.combine`.
        Stage.COMBINE: stage_handler(combine.run),
    }


async def main() -> None:
    #: One at a time unless `RENDER_CONCURRENCY` says otherwise. Each compose is a full-HD
    #: encode that already uses every core, so a second alongside it buys no speed — and two of
    #: them at once took the machine's memory (two shapes of a 7:24 video, ~5 GB each), which
    #: killed everything else running with it. A second slot is for two creators to each have
    #: something moving, not for speed: raise it only on a machine measured to hold two, with
    #: `FFMPEG_THREADS` at half its cores.
    settings = get_settings()
    await serve(
        Worker(
            Pool.CPU_RENDER,
            handlers(),
            concurrency=settings.render_concurrency,
            per_user=settings.render_per_user,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
