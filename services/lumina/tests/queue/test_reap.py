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
