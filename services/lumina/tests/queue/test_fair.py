"""Creators are served in turns, not oldest first.

Oldest first meant one creator's ten exports went ahead of everyone who asked a minute later,
and the render pool runs one job at a time — so a second creator's first export, or even the
first step of their subtitles, waited for all ten.

The jobs here are queued for the GPU pool, which nothing else in the suite uses, so a claim
sees only what each test queued.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from lumina.db.models import Channel, Job, Project, User
from lumina.domain.jobs import BACKGROUND_STAGES, Pool, Stage
from lumina.queue.queue import Queue

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

POOL = Pool.GPU


@pytest.fixture
async def engine():
    made = create_async_engine(DB or "")
    yield made
    await made.dispose()


@pytest.fixture
async def session(engine):
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
        await s.rollback()


async def _users(session: AsyncSession, n: int) -> list[uuid.UUID]:
    users = [User(email=f"fair-{uuid.uuid4().hex}@test.invalid") for _ in range(n)]
    session.add_all(users)
    await session.flush()
    return [u.id for u in users]


def _job(
    owner: uuid.UUID | None, *, age_s: int, status: str = "queued", stage: str = "compose"
) -> Job:
    """A job queued `age_s` seconds ago, so the order they were asked in is the test's."""
    return Job(
        stage=stage,
        pool=POOL.value,
        payload={},
        idempotency_key=f"fair:{uuid.uuid4().hex}",
        status=status,
        attempts=0,
        run_after=datetime.now(UTC) - timedelta(seconds=age_s),
        user_id=owner,
    )


async def _claim_all(queue: Queue, *, per_user: int | None = None) -> list[uuid.UUID | None]:
    """Whose job each claim took, one claim at a time — a worker with one free slot each time —
    until nothing more can be taken."""
    order: list[uuid.UUID | None] = []
    owners: dict[uuid.UUID, uuid.UUID | None] = {}
    while taken := await queue.claim(POOL, per_user=per_user):
        job = taken[0]
        if job.id not in owners:
            row = await queue._session.get(Job, job.id)
            owners[job.id] = row.user_id if row else None
        order.append(owners[job.id])
        #: Finished at once, so the next claim counts nothing running for that creator.
        await queue.succeed(job.id)
    return order


async def test_one_creators_queue_does_not_hold_up_anothers(session) -> None:
    a, b = await _users(session, 2)
    session.add_all([_job(a, age_s=60 - i) for i in range(5)])
    session.add(_job(b, age_s=10))
    await session.flush()

    order = await _claim_all(Queue(session))

    assert order == [a, b, a, a, a, a], "B asked once, after A's five: B goes second, not sixth"


async def test_creators_take_turns_within_one_batch(session) -> None:
    """A worker with free slots takes several at once: the turns hold inside the batch too."""
    a, b, c = await _users(session, 3)
    session.add_all([_job(a, age_s=60 - i) for i in range(3)])
    session.add_all([_job(b, age_s=30 - i) for i in range(3)])
    session.add(_job(c, age_s=5))
    await session.flush()

    taken = await Queue(session).claim(POOL, limit=3)
    owners = [(await session.get(Job, j.id)).user_id for j in taken]  # type: ignore[union-attr]

    assert sorted(map(str, owners)) == sorted(map(str, [a, b, c])), "one of each, oldest first"
    assert owners[0] == a


async def test_a_creator_at_their_cap_waits_however_empty_the_pool(session) -> None:
    (a,) = await _users(session, 1)
    session.add(_job(a, age_s=120, status="running"))
    session.add_all([_job(a, age_s=60 - i) for i in range(2)])
    await session.flush()

    queue = Queue(session)
    assert await queue.claim(POOL, limit=4, per_user=1) == [], "one running already: the cap"
    assert len(await queue.claim(POOL, limit=4, per_user=2)) == 1, "room for one more"
    assert len(await queue.claim(POOL, limit=4)) == 1, "no cap: the rest"


async def test_the_systems_own_work_waits_in_no_ones_line(session) -> None:
    (a,) = await _users(session, 1)
    session.add_all([_job(a, age_s=60 - i) for i in range(3)])
    session.add_all([_job(None, age_s=30), _job(None, age_s=20)])
    await session.flush()

    order = await _claim_all(Queue(session), per_user=1)

    assert order[:3] == [a, None, None], "ownerless jobs are first turns, by age"
    assert order.count(a) == 3


async def test_background_work_still_comes_after_everything_else(session) -> None:
    a, b = await _users(session, 2)
    session.add(_job(a, age_s=600, stage=Stage.PROXY.value))
    session.add(_job(b, age_s=5))
    await session.flush()

    taken = await Queue(session).claim(POOL)
    first = await session.get(Job, taken[0].id)

    assert Stage.PROXY in BACKGROUND_STAGES
    assert first is not None and first.user_id == b, "background waits, however old"


async def test_two_workers_claiming_at_once_never_take_the_same_job(engine) -> None:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as setup:
        users = await _users(setup, 3)
        jobs = [_job(u, age_s=60 - i) for u in users for i in range(4)]
        setup.add_all(jobs)
        await setup.commit()
    ids = [j.id for j in jobs]
    try:

        async def worker() -> list[uuid.UUID]:
            async with maker() as s:
                taken = await Queue(s).claim(POOL, limit=6)
                await s.commit()
                return [j.id for j in taken]

        first, second = await asyncio.gather(worker(), worker())

        assert not set(first) & set(second), "SKIP LOCKED: each job claimed once"
        assert len(first) + len(second) == 12
    finally:
        async with maker() as cleanup:
            await cleanup.execute(delete(Job).where(Job.id.in_(ids)))
            await cleanup.execute(delete(User).where(User.id.in_(users)))
            await cleanup.commit()


async def test_work_for_a_project_is_its_creators_without_being_told(session) -> None:
    (a,) = await _users(session, 1)
    channel = Channel(user_id=a, name="Fair")
    session.add(channel)
    await session.flush()
    project = Project(channel_id=channel.id, title="Fair", recipe="subtitle_only", language="en")
    session.add(project)
    await session.flush()

    queue = Queue(session)
    for_project = await queue.enqueue(Stage.COMPOSE, {"t": uuid.uuid4().hex}, project=project.id)
    told = await queue.enqueue(Stage.PROXY, {"t": uuid.uuid4().hex}, owner=a)
    systems = await queue.enqueue(Stage.DROP_FILES, {"t": uuid.uuid4().hex})

    owners = [(await session.get(Job, j)).user_id for j in (for_project, told, systems)]  # type: ignore[union-attr]
    assert owners == [a, a, None]
