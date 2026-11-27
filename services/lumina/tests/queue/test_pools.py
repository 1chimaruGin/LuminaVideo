"""Which worker runs what: every chain step has a worker in its own pool, and listening is the
asr pool's — with the render pool still able to run a listening job queued to it before."""

from __future__ import annotations

from lumina.domain.jobs import STAGE_POOL, Pool, Stage
from lumina.workers import asr, light, render


def test_the_asr_pool_listens_and_does_nothing_else() -> None:
    """Listening to an upload, and taking its voices out of its sound for a dub: the two
    things a local model does to an upload."""
    assert set(asr.handlers()) == {Stage.AUDIO, Stage.SEPARATE}


def test_each_pool_runs_its_own_chain_steps() -> None:
    """A chain step queued to a pool with no handler for it would wait forever: each pool's
    steps are in that pool's worker."""
    workers = {
        Pool.LIGHT: light.handlers(),
        Pool.CPU_RENDER: render.handlers(),
        Pool.ASR: asr.handlers(),
    }
    for stage, pool in STAGE_POOL.items():
        if pool in workers:
            assert stage in workers[pool], (stage, pool)


def test_listening_queued_to_the_render_pool_before_the_asr_pool_is_still_run() -> None:
    """A job keeps the pool it was queued in: one waiting when this shipped, or retried after,
    is the render pool's to finish."""
    assert Stage.AUDIO in render.handlers()
    assert Stage.AUDIO not in light.handlers()
