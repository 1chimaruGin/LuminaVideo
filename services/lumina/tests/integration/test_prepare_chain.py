"""A recipe's prepare phase as a chain of jobs: each step queues the next, the hold follows the
work, a failure refunds it, and a retry carries on from the step that failed.

Driven through the worker, not by calling the steps: holds are booked and refunded by the
worker's own success and failure paths, in its own sessions, and what counts is what a fresh
connection can see afterwards (see `test_pipeline.test_a_rejected_job_releases_its_hold…`).
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.routers import jobs as jobs_router
from lumina.db.base import get_engine, sessionmaker_for
from lumina.db.models import Channel, Job, Plan, Project, Scene, User
from lumina.domain.jobs import Pool, Stage
from lumina.domain.money import Cents
from lumina.domain.recipes import Phase
from lumina.execution import pipeline
from lumina.execution.stages import prepare
from lumina.intelligence import translate
from lumina.queue.queue import QueuedJob
from lumina.state.ledger import Ledger
from lumina.transcript.lines import Segment

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

#: Held when the phase starts: a fixed item, and the most translation could cost.
BILL = pipeline.Bill(fixed=((40, "write script"),), translating=25)
GRANT = 1000


@pytest.fixture
async def maker():
    assert os.environ.get("DATABASE_URL") == DB, (
        "run via `make test`: the worker's own sessions must reach the test database"
    )
    #: The worker's engine is cached for the process, and each test has its own event loop: a
    #: connection made on the last test's loop cannot be used on this one.
    get_engine.cache_clear()
    sessionmaker_for.cache_clear()
    engine = create_async_engine(DB or "")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()
    await get_engine().dispose()
    get_engine.cache_clear()
    sessionmaker_for.cache_clear()


@pytest.fixture
def translated(monkeypatch: pytest.MonkeyPatch) -> None:
    async def into_english(segments: list[Segment], **_: Any) -> list[Segment]:
        return [Segment(f"EN {s.text}", s.start_ms, s.duration_ms) for s in segments]

    monkeypatch.setattr(translate, "translate_segments", into_english)


@pytest.fixture
def untranslatable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(*_: Any, **__: Any) -> list[Segment]:
        raise translate.TranslationUnavailableError("No translator is set up on this server.")

    monkeypatch.setattr(translate, "translate_segments", refuse)


async def _started(maker: Any, **project: Any) -> tuple[uuid.UUID, uuid.UUID]:
    """An explainer — plan, then translate — started through the pipeline and committed."""
    async with maker() as s:
        user = User(email=f"{uuid.uuid4()}@example.com")
        s.add(user)
        await s.flush()
        channel = Channel(user_id=user.id, name="Test", language="en", identity={})
        s.add(channel)
        await s.flush()
        made = Project(
            channel_id=channel.id,
            title="Webb",
            recipe="explainer",
            **{"language": "en", **project},
        )
        s.add(made)
        await s.flush()
        await Ledger(s).grant(user.id, Cents(GRANT))
        ask = prepare.Brief(
            brief="How the Webb telescope unfolds in space.", target_ms=20_000, language="en"
        )
        await pipeline.start(s, made, ask, user_id=user.id, bill=BILL)
        await s.commit()
        return user.id, made.id


async def _drain(maker: Any, project_id: uuid.UUID) -> None:
    """Run this project's queued steps until its chain stops, as the worker would.

    Claimed by hand rather than out of the queue — claiming has its own tests, and the queue
    may hold other tests' work — but marked running first, as a claim does: a job finishes
    only from running.
    """
    from lumina.workers.light import handlers
    from lumina.workers.runner import Worker

    worker = Worker(Pool.LIGHT, handlers())
    for _ in range(10):
        async with maker() as s:
            job = await s.scalar(
                select(Job).where(Job.project_id == project_id, Job.status == "queued")
            )
            if job is None:
                return
            job.status = "running"
            job.attempts += 1
            await s.commit()
            claimed = QueuedJob(
                id=job.id,
                stage=Stage(job.stage),
                pool=Pool.LIGHT,
                payload=job.payload,
                attempts=job.attempts,
                idempotency_key=job.idempotency_key,
            )
        await worker._run_one(claimed)
    raise AssertionError("the chain never stopped")


async def _project(maker: Any, project_id: uuid.UUID) -> Project:
    async with maker() as s:
        found = await s.get(Project, project_id)
        assert found is not None
        return found


def _prep(project: Project | None) -> dict[str, Any] | None:
    return pipeline.record_of(project, Phase.PREPARE)


async def test_each_step_queues_the_next_and_the_phase_books_what_it_cost(maker) -> None:
    user_id, project_id = await _started(maker)
    async with maker() as s:
        _, held, _ = await Ledger(s).balance(user_id)
    assert held == 65, "the whole phase is held before its first step runs"

    await _drain(maker, project_id)

    project = await _project(maker, project_id)
    prep = _prep(project)
    assert prep is not None
    assert prep["status"] == "ready"
    assert [st["stage"] for st in prep["steps"]] == ["plan", "translate"]
    assert all(st["output"] for st in prep["steps"]), "every step kept what it found"
    assert project.current_plan_id is not None

    async with maker() as s:
        scenes = await s.scalar(
            select(func.count()).select_from(Scene).where(Scene.plan_id == project.current_plan_id)
        )
        assert scenes, "the plan has its scenes"
        for st in prep["steps"]:
            job = await s.get(Job, uuid.UUID(st["job_id"]))
            assert job is not None and job.status == "succeeded"

        available, held, committed = await Ledger(s).balance(user_id)
    assert held == 0, "nothing is left held once the phase is done"
    #: Nothing was translated — the project is not a translation — so only the fixed item.
    assert committed == 40
    assert available == GRANT - 40


async def test_a_failed_step_refunds_the_phase_and_says_why(maker, untranslatable) -> None:
    user_id, project_id = await _started(maker, source_language="ja")

    await _drain(maker, project_id)

    project = await _project(maker, project_id)
    prep = _prep(project)
    assert prep is not None
    assert prep["status"] == "failed"
    assert prep["error"] == "No translator is set up on this server."
    plan_step, translate_step = prep["steps"]
    assert plan_step["output"] and not plan_step.get("error"), "the plan it made is kept"
    assert translate_step["error"] == prep["error"]

    async with maker() as s:
        job = await s.get(Job, uuid.UUID(translate_step["job_id"]))
        assert job is not None and job.status == "failed"
        available, held, committed = await Ledger(s).balance(user_id)
    assert (available, held, committed) == (GRANT, 0, 0), "a failed phase costs nothing"


async def test_a_retry_carries_on_from_the_step_that_failed(
    maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(*_: Any, **__: Any) -> list[Segment]:
        raise translate.TranslationUnavailableError("No translator is set up on this server.")

    monkeypatch.setattr(translate, "translate_segments", refuse)
    user_id, project_id = await _started(maker, source_language="ja")
    await _drain(maker, project_id)
    failed = _prep(await _project(maker, project_id))
    assert failed is not None and failed["status"] == "failed"

    async def into_english(segments: list[Segment], **_: Any) -> list[Segment]:
        return [Segment(f"EN {s.text}", s.start_ms, s.duration_ms) for s in segments]

    monkeypatch.setattr(translate, "translate_segments", into_english)
    async with maker() as s:
        user = await s.get(User, user_id)
        assert user is not None
        await jobs_router.retry(uuid.UUID(failed["steps"][1]["job_id"]), s, user)
        resumed = await s.get(Project, project_id)
        again = _prep(resumed)
        assert again is not None
        assert again["status"] == "running", "the retry clears the failure"
        _, held, _ = await Ledger(s).balance(user_id)
    assert held == 65, "the retry holds the phase again"

    await _drain(maker, project_id)

    project = await _project(maker, project_id)
    done = _prep(project)
    assert done is not None and done["status"] == "ready"
    async with maker() as s:
        plans = await s.scalar(
            select(func.count()).select_from(Plan).where(Plan.project_id == project_id)
        )
        assert plans == 1, "the plan step was not run again"
        scenes = list(
            await s.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
        )
        assert scenes and all(sc.translations.get("en", "").startswith("EN ") for sc in scenes)
        available, held, committed = await Ledger(s).balance(user_id)
    assert held == 0
    #: A short video's translation is inside what listening includes, so it costs nothing.
    assert committed == 40
    assert available == GRANT - 40


async def test_a_chain_started_again_lets_the_old_one_go(maker, translated) -> None:
    """Preparing again supersedes the run in flight: its next step does nothing and hands
    back what it held, instead of being booked as finished work."""
    user_id, project_id = await _started(maker)
    async with maker() as s:
        project = await s.get(Project, project_id)
        prep = _prep(project)
        assert project is not None and prep is not None
        #: Another run took over (as preparing the project again would).
        project.phases = {"prepare": {**prep, "run": "someone-else"}}
        await s.commit()

    await _drain(maker, project_id)

    async with maker() as s:
        available, held, committed = await Ledger(s).balance(user_id)
        plans = await s.scalar(
            select(func.count()).select_from(Plan).where(Plan.project_id == project_id)
        )
    assert (available, held, committed) == (GRANT, 0, 0)
    assert plans == 0, "a superseded step does no work"


def test_the_bill_never_books_more_than_it_held() -> None:
    bill = pipeline.Bill(fixed=((40, "listen"),), watching=30, translating=10)
    heard = prepare.Source(brief="", target_ms=0, translated_ms=60 * 60_000)
    assert sum(int(a) for a, _ in bill.held()) == 80
    owed = dict((r, int(a)) for a, r in bill.owed(heard))
    assert owed == {"listen": 40, "translate": 10}, "unwatched is free, translation capped"
    watched = prepare.Source(brief="", target_ms=0, watched=True)
    assert dict((r, int(a)) for a, r in bill.owed(watched)) == {"listen": 40, "watch video": 30}
    assert pipeline.Bill.from_json(bill.to_json()) == bill


def test_a_join_books_each_caption_language_on_its_own_line(monkeypatch) -> None:
    """As adding a track always has — "translate my", "translate en" — within one ceiling."""
    from lumina.intelligence import pricing

    monkeypatch.setattr(pricing, "translate_price", lambda ms: Cents(ms // 1000))
    bill = pipeline.Bill(fixed=((5, "listen"),), translating=50)
    joined = prepare.Source(brief="", target_ms=0, tracks={"my": 30_000, "en": 40_000})
    assert [(r, int(a)) for a, r in bill.owed(joined)] == [
        ("listen", 5),
        ("translate en", 40),
        ("translate my", 10),
    ], "never more than was held"


def test_what_a_step_hands_on_survives_the_trip_through_json() -> None:
    source = prepare.Source(
        brief="b",
        target_ms=5,
        windows=[(1, 2)],
        words=[[["a", 1, 2]]],
        plan_id=uuid.uuid4(),
        grown=[0],
    )
    assert prepare.Source.from_json(source.to_json()) == source
    ask = prepare.Brief(brief="b", target_ms=5, language="my", pool=(uuid.uuid4(),), look="watch")
    assert prepare.Brief.from_json(ask.to_json()) == ask
