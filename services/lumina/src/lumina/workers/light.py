"""`light` pool: planning, LLM calls, provider polling, ingest.

Small, always on. This pool is IO-bound — it waits on other people's APIs — so concurrency is
high and hardware is cheap. Never put ffmpeg or Chromium work here.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from lumina.db.base import sessionmaker_for
from lumina.domain.jobs import STAGE_POOL, Pool, Stage
from lumina.domain.recipes import RECIPES, Phase
from lumina.execution import pipeline, stages
from lumina.execution.providers.enabled import enabled
from lumina.execution.router import Router
from lumina.execution.stages import drop, quiet, speaking, split
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger
from lumina.workers.runner import Worker, serve


def providers() -> list[Any]:
    """Only what PROVIDERS_ENABLED names — the same list the routes price with."""
    return list(enabled())


#: Every step any recipe prepares, joins or adds caption languages with. Queued only by
#: `pipeline`, so each is a chain's step. (The voice's steps are queued by the draft too; see
#: `handlers`.)
def chain_steps(pool: Pool) -> frozenset[Stage]:
    """The steps of those phases that `pool` runs — listening's first half is the render
    pool's (`Stage.AUDIO`)."""
    return frozenset(
        stage
        for defined in RECIPES.values()
        for phase in (Phase.PREPARE, Phase.JOIN, Phase.TRACKS)
        for stage in defined.phases.get(phase, ())
        if STAGE_POOL[stage] is pool
    )


CHAIN_STEPS = chain_steps(Pool.LIGHT)

StageFn = Callable[[stages.Ctx, dict[str, Any]], Awaitable[dict[str, Any]]]


def stage_handler(fn: StageFn) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    """Give a stage its context, and hand it a session per job.

    A session per job rather than per worker: one poisoned job must not take the others'
    transaction down with it.
    """

    async def run(payload: dict[str, Any]) -> dict[str, Any]:
        async with sessionmaker_for()() as session:
            ctx = stages.Ctx(
                session=session,
                router=Router(providers=providers()),
                assets=AssetStore(session),
                ledger=Ledger(session),
            )
            result = await fn(ctx, payload)
            await session.commit()
            return result

    return run


def handlers() -> dict[Stage, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]]:
    """What this pool runs. Everything IO-bound: planning, transcription, ranking, ingest and
    provider polling."""
    return {
        Stage.INGEST: stage_handler(stages.ingest),
        # The steps of the prepare and join phases, each one job of a chain — see
        # `execution.pipeline`.
        **{s: stage_handler(pipeline.step) for s in CHAIN_STEPS},
        Stage.GENERATE: stage_handler(stages.generate),
        #: A voice's lines spoken — on request as a phase of its own, or for a drawn video as
        #: its draft's job. Put together in the render pool (`Stage.VOICE`).
        Stage.SPEAK: stage_handler(pipeline.handler_or(stages.speak_lines)),
        Stage.MUSIC: stage_handler(stages.music),
        Stage.PREVIEW: stage_handler(speaking.preview),
        #: Where a long upload can be cut: its keyframes, read from the container's packet
        #: flags with ffprobe — no decode, so it is ingest's kind of work, not the render
        #: pool's. See `stages.split`.
        Stage.SPLIT_SCAN: stage_handler(split.scan),
        #: Where a voice track is silent — numpy over its samples. See `stages.quiet`.
        Stage.QUIET: stage_handler(quiet.run),
        #: What a deleted project, split or account left behind — see `stages.drop`.
        Stage.DROP_FILES: stage_handler(drop.drop_files),
    }


async def main() -> None:
    await serve(Worker(Pool.LIGHT, handlers(), concurrency=32))


if __name__ == "__main__":
    asyncio.run(main())
