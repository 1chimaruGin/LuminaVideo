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
    assert offender.error and "stopped several times" in offender.error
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


async def _export(session, *, attempts: int, lapsed: bool, hold: int = 7):
    """A user with a project, an export waiting on a compose job, and credits held for it."""
    from lumina.db.models import Channel, Plan, Project, Render, User
    from lumina.domain.money import Cents
    from lumina.state.ledger import Ledger

    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(channel_id=channel.id, title="T", recipe="subtitle", language="en")
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={})
    session.add(plan)
    await session.flush()
    render = Render(project_id=project.id, plan_id=plan.id, aspect="9:16", status="queued")
    session.add(render)
    await session.flush()
    job = _running(attempts=attempts, lapsed=lapsed)
    job.payload = {"render_id": str(render.id)}
    job.project_id = project.id
    session.add(job)
    await session.flush()
    ledger = Ledger(session)
    await ledger.grant(user.id, Cents(100))
    await ledger.reserve(user.id, Cents(hold), job_id=job.id)
    await session.commit()
    return user, render, job


def _worker(monkeypatch, handler):
    from lumina.domain.jobs import Pool, Stage
    from lumina.workers import runner
    from lumina.workers.runner import Worker

    engine = create_async_engine(DB or "")
    monkeypatch.setattr(
        runner, "sessionmaker_for", lambda: async_sessionmaker(engine, expire_on_commit=False)
    )
    return Worker(Pool.CPU_RENDER, {Stage.COMPOSE: handler}), engine


async def test_a_job_the_reaper_gives_up_on_hands_back_its_credits_and_fails_its_export(
    session, monkeypatch
) -> None:
    """Failed in SQL alone, a job that kept dying held its credits for ever and its export
    said "rendering" for ever. The reaper's failures now go through the same aftermath."""
    from lumina.state.ledger import Ledger

    user, render, job = await _export(session, attempts=MAX_ATTEMPTS, lapsed=True)
    worker, engine = _worker(monkeypatch, None)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        dead, _ = await Queue(s).reap()
        mine = [d for d in dead if d.id == job.id]
        assert mine, "the reaper says which jobs it failed"
        for d in mine:
            await worker._aftermath(s, d, "stopped")
        await s.commit()
    await engine.dispose()

    await session.refresh(render)
    available, reserved, _ = await Ledger(session).balance(user.id)
    assert render.status == "failed" and render.error
    assert reserved == 0 and available == 100, "the hold went back to the user"


async def test_a_passing_failure_is_tried_again_later_and_keeps_its_hold(
    session, monkeypatch
) -> None:
    """One 503 from a provider used to fail the export for good."""
    import httpx

    from lumina.domain.jobs import Stage
    from lumina.state.ledger import Ledger

    user, render, job = await _export(session, attempts=1, lapsed=False)

    async def flaky(payload: dict) -> dict:
        request = httpx.Request("POST", "https://provider.example/v1")
        raise httpx.HTTPStatusError(
            "503", request=request, response=httpx.Response(503, request=request)
        )

    worker, engine = _worker(monkeypatch, flaky)
    from types import SimpleNamespace

    await worker._run_one(
        SimpleNamespace(id=job.id, stage=Stage.COMPOSE, payload=job.payload, attempts=1)
    )
    await engine.dispose()

    await session.refresh(job)
    await session.refresh(render)
    _, reserved, _ = await Ledger(session).balance(user.id)
    assert job.status == "queued", "back in the queue for another try"
    assert job.run_after > datetime.now(UTC), "after a wait, not at once"
    assert render.status == "queued", "the export is still coming"
    assert reserved == 7, "the credits stay held for the retry"


async def test_a_final_failure_says_a_sentence_not_the_exception(session, monkeypatch) -> None:
    """ffmpeg's message carries temporary paths and filter graphs; the creator gets a
    sentence, the log gets the rest."""
    from types import SimpleNamespace

    from lumina.domain.jobs import Stage
    from lumina.execution.compose.ffmpeg import FfmpegError
    from lumina.state.ledger import Ledger

    user, render, job = await _export(session, attempts=1, lapsed=False)

    async def broken(payload: dict) -> dict:
        raise FfmpegError(["ffmpeg", "-i", "/tmp/lumina-compose-x/source.mp4"], "Invalid data")

    worker, engine = _worker(monkeypatch, broken)
    await worker._run_one(
        SimpleNamespace(id=job.id, stage=Stage.COMPOSE, payload=job.payload, attempts=1)
    )
    await engine.dispose()

    await session.refresh(job)
    await session.refresh(render)
    available, reserved, _ = await Ledger(session).balance(user.id)
    assert job.status == "failed"
    for said in (job.error, render.error):
        assert said and "could not be put together" in said
        assert "/tmp" not in said and "ffmpeg" not in said
    assert reserved == 0 and available == 100, "a failed export is not paid for"


async def test_a_live_job_keeps_its_lease(session) -> None:
    """The heartbeat: a long export is not mistaken for a dead worker."""
    job = _running(attempts=1, lapsed=False)
    job.claimed_until = datetime.now(UTC) + timedelta(seconds=5)
    session.add(job)
    await session.flush()

    await Queue(session).heartbeat([job.id])
    await session.refresh(job)
    assert job.claimed_until > datetime.now(UTC) + timedelta(minutes=10)
