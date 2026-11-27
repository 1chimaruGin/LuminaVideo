"""`asr` pool: listening to an upload.

The first half of every recipe that starts from an upload (`Stage.AUDIO`): the video decoded
to 16 kHz mono with ffmpeg, where someone speaks found with numpy, and the recording cut for a
hosted engine — or heard right here when the engine runs on this machine (Paraformer, with
Qwen3-ASR writing the words). The second half, waiting on a hosted engine, is the light pool's
(`Stage.TRANSCRIBE`).

Its own pool because a local model is the heaviest thing the product runs: a 15-minute Chinese
upload is minutes of every core and up to 3.5 GB. In the render pool it held the one slot
exports wait on, and exports held it in turn. Here the two never wait for each other, the
models stay loaded in this process and nowhere else, and the pool can move to a server of its
own — with the database and the asset store in reach — by running this worker there instead.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from lumina.config import get_settings
from lumina.domain.jobs import Pool, Stage
from lumina.execution import pipeline
from lumina.execution.stages import speaking
from lumina.workers.light import chain_steps, stage_handler
from lumina.workers.runner import Worker, serve


def handlers() -> dict[Stage, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]]:
    """What this pool runs: the steps of a chain that are listening (`Stage.AUDIO`), and a
    dubbed upload's voices taken out of its sound — the voice phase's first step, or queued
    on its own when the creator asks to keep that sound (`speaking.background_job`)."""
    return {
        **{s: stage_handler(pipeline.step) for s in chain_steps(Pool.ASR)},
        Stage.SEPARATE: stage_handler(pipeline.handler_or(speaking.background_job)),
    }


async def main() -> None:
    #: One at a time unless `ASR_CONCURRENCY` says otherwise: a local model uses every core and,
    #: with Qwen3-ASR, gigabytes. A second slot is for a hosted engine's short decode not to
    #: wait behind a long upload being heard here — on a machine with the memory for both.
    settings = get_settings()
    await serve(
        Worker(
            Pool.ASR,
            handlers(),
            concurrency=settings.asr_concurrency,
            per_user=settings.asr_per_user,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
