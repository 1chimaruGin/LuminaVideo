"""Jobs whose worker died — killed for memory, a crash, a deploy — are not lost.

Nothing used to call `reap_expired`, so a compose interrupted when the machine ran out of
memory stayed "running" for ever, and the render waiting on it with it.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.db.models import Job
from lumina.queue.queue import MAX_ATTEMPTS, Queue

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def session():
    engine = create_async_engine(DB or "")
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
        await s.rollback()
    await engine.dispose()


def _running(attempts: int, lapsed: bool) -> Job:
    now = datetime.now(UTC)
    return Job(
        stage="compose",
        pool="cpu-render",
        payload={},
        idempotency_key=f"test:{uuid.uuid4().hex}",
        status="running",
        attempts=attempts,
        claimed_until=now - timedelta(minutes=1) if lapsed else now + timedelta(minutes=10),
        run_after=now,
    )


async def test_a_lapsed_job_returns_to_the_queue_and_a_repeat_offender_fails(session) -> None:
    victim = _running(attempts=1, lapsed=True)
    offender = _running(attempts=MAX_ATTEMPTS, lapsed=True)
    working = _running(attempts=1, lapsed=False)
    session.add_all([victim, offender, working])
    await session.flush()

    await Queue(session).reap_expired()
    for job in (victim, offender, working):
        await session.refresh(job)

    assert victim.status == "queued", "a worker died; the work did not"
    assert offender.status == "failed", "it killed its worker every time — stop retrying it"
    assert offender.error and "died" in offender.error
    assert working.status == "running", "still inside its lease: left alone"


async def test_a_job_handed_back_is_runnable_at_once_and_not_counted(session) -> None:
    """A deploy stopping a worker is an interruption, not an attempt."""
    job = _running(attempts=1, lapsed=False)
    session.add(job)
    await session.flush()

    await Queue(session).hand_back(job.id)
    await session.refresh(job)

    assert job.status == "queued" and job.claimed_until is None
    assert job.attempts == 0, "the interrupted attempt is given back"
    assert job.run_after <= datetime.now(UTC), "runnable now, not after the lease"


async def test_stopping_a_worker_hands_its_running_job_back(session, monkeypatch) -> None:
    """Cancelled mid-stage — what SIGTERM does now — the job returns to the queue instead of
    staying "running" for the rest of its fifteen-minute lease."""
    import asyncio
    from types import SimpleNamespace

    from lumina.domain.jobs import Pool, Stage
    from lumina.workers.runner import Worker

    job = _running(attempts=1, lapsed=False)
    session.add(job)
    await session.commit()

    started = asyncio.Event()

    async def slow(payload: dict) -> dict:
        started.set()
        await asyncio.sleep(60)
        return {}

    #: Its own engine, on this test's event loop: the app's cached one may belong to another
    #: test's loop, and a session from it cannot be used here.
    from lumina.workers import runner

    engine = create_async_engine(DB or "")
    monkeypatch.setattr(
        runner, "sessionmaker_for", lambda: async_sessionmaker(engine, expire_on_commit=False)
    )
    worker = Worker(Pool.CPU_RENDER, {Stage.COMPOSE: slow})
    task = asyncio.create_task(
        worker._run_one(SimpleNamespace(id=job.id, stage=Stage.COMPOSE, payload={}))
    )
    worker._inflight.add(task)
    await asyncio.wait_for(started.wait(), timeout=5)
    worker.request_stop()
    await asyncio.gather(task, return_exceptions=True)

    await engine.dispose()
    await session.refresh(job)
    assert job.status == "queued", "handed back, not left running and not failed"
    assert job.attempts == 0
