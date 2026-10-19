"""Shared worker loop.

Both pools run this; they differ only in which `Pool` they claim for and which stage
handlers they register. Splitting them into separate deployables happens in the Dockerfile,
not here — mixing resource profiles in one pool is the classic mistake that triples cost.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import uuid
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.base import sessionmaker_for
from lumina.db.models import LedgerEntry, Render, Scene
from lumina.domain.jobs import Pool, Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState
from lumina.queue import Queue
from lumina.state.ledger import Ledger

#: States a scene can legally move to FAILED from. A scene that already reached FINAL keeps
#: its finished asset — a failed *upgrade* must not throw away the video the user already has.
_CAN_FAIL = frozenset({SceneState.DRAFT, SceneState.PREVIEWING, SceneState.UPGRADING})

log = structlog.get_logger(__name__)

Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

#: How long to sleep when the queue is empty and no NOTIFY arrives. Also bounds how long a
#: reaped job waits, since nothing notifies about those.
IDLE_TIMEOUT_S = 5.0

#: How often a worker returns abandoned jobs to the queue.
REAP_EVERY_S = 30.0


class Worker:
    def __init__(self, pool: Pool, handlers: Mapping[Stage, Handler], *, concurrency: int = 8):
        self.pool = pool
        self.handlers = handlers
        self.concurrency = concurrency
        self._stop = asyncio.Event()
        #: What is running now, so a stop can hand it back rather than let it be killed.
        self._inflight: set[asyncio.Task[None]] = set()

    def request_stop(self) -> None:
        """Stop claiming, and give the jobs in hand back to the queue straight away.

        A deploy sends SIGTERM and, ten or thirty seconds later, SIGKILL. A render takes
        longer than that, so waiting for it only meant it was killed anyway — and then sat
        "running" until its lease ran out. Cancelled here, each one is handed back
        (`_run_one`) and the worker that replaces this one starts it again within seconds.
        """
        self._stop.set()
        for task in list(self._inflight):
            task.cancel()

    async def run(self) -> None:
        log.info(
            "worker.start", pool=self.pool.value, stages=sorted(s.value for s in self.handlers)
        )
        sm = sessionmaker_for()

        reaped_at = 0.0
        while not self._stop.is_set():
            claimed = 0
            async with sm() as session:
                queue = Queue(session)
                #: Jobs whose worker died mid-flight — killed for memory, a deploy, a crash —
                #: back to the queue once their lease lapses. Nothing called this before, so a
                #: job interrupted that way stayed "running" for ever and its render with it.
                now = asyncio.get_running_loop().time()
                if now - reaped_at >= REAP_EVERY_S:
                    reaped_at = now
                    if back := await queue.reap_expired():
                        log.info("worker.reaped", pool=self.pool.value, jobs=back)
                jobs = await queue.claim(self.pool, limit=self.concurrency)
                await session.commit()
                claimed = len(jobs)

            if not jobs:
                # Nothing runnable. Wait for a NOTIFY, but wake up anyway on timeout —
                # notifications can be missed across a reconnect, and reaped jobs are
                # runnable without anyone announcing them.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=IDLE_TIMEOUT_S)
                continue

            tasks = [asyncio.create_task(self._run_one(job)) for job in jobs]
            self._inflight.update(tasks)
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                self._inflight.difference_update(tasks)
            log.debug("worker.batch", pool=self.pool.value, claimed=claimed)

    async def _run_one(self, job: Any) -> None:
        handler = self.handlers.get(job.stage)
        sm = sessionmaker_for()
        async with sm() as session:
            queue = Queue(session)
            if handler is None:
                await self._failed(session, job, f"no handler for stage {job.stage.value}")
                await session.commit()
                return
            try:
                # The job's own id goes in with the payload. A stage needs it to find the
                # credit hold the job was queued with — without it, `generate` cannot tell
                # "already paid for at plan approval" from "not paid for yet" and reserves a
                # second time, holding twice the money for one picture.
                result = await handler({**job.payload, "job_id": str(job.id)})
            except asyncio.CancelledError:
                #: Stopping, not failing — see `request_stop`. Its own session, because this
                #: one may be mid-transaction with the stage's half-written work in it.
                await session.rollback()
                async with sm() as fresh:
                    await Queue(fresh).hand_back(job.id)
                    await fresh.commit()
                log.info("job.handed_back", job_id=str(job.id), stage=job.stage.value)
                return
            except Exception as exc:
                log.exception("job.failed", job_id=str(job.id), stage=job.stage.value)
                await self._failed(session, job, str(exc))
            else:
                await queue.succeed(job.id, result)
                await self._settle(session, job)
            await session.commit()

    async def _failed(self, session: AsyncSession, job: Any, error: str) -> None:
        """Everything that has to be true once a job has definitively failed.

        Done here rather than inside the stage because a stage's own session is rolled back by
        the exception that failed it. `generate` calls `refund()` and then raises — and that
        refund never reached the database, so a provider error held the user's credits for
        ever. Same for the scene's FAILED state, which is why a failed scene showed as one
        that had simply never started.

        This session is the one that commits, so this is where those have to happen.

        Retry policy stays the caller's decision: a transport blip should retry and a policy
        rejection never should. Until a stage says which it was, a failure is final — and a
        final failure must release its money.
        """
        await Queue(session).fail(job.id, error)
        await self._release(session, job)
        await self._mark_scene(session, job, error)
        await self._mark_render(session, job)

    async def _settle(self, session: AsyncSession, job: Any) -> None:
        """Book what a finished job still holds, at the amount held.

        Flat-tariff work — an export, a narration — is priced before it runs and costs what
        was quoted, so the hold is the charge. A stage that books its own real cost (`generate`
        commits the provider's price) has already discharged its hold and is not touched.
        """
        for entry in await self._held(session, job):
            await Ledger(session).commit(entry, Cents(entry.amount))

    async def _held(self, session: AsyncSession, job: Any) -> list[Any]:
        discharged = select(LedgerEntry.reserve_entry_id).where(
            LedgerEntry.kind.in_(("commit", "refund")),
            LedgerEntry.reserve_entry_id.is_not(None),
        )
        return list(
            await session.scalars(
                select(LedgerEntry).where(
                    LedgerEntry.job_id == job.id,
                    LedgerEntry.kind == "reserve",
                    LedgerEntry.id.not_in(discharged),
                )
            )
        )

    async def _release(self, session: AsyncSession, job: Any) -> None:
        """Refund whatever this job was holding.

        Scoped to holds that have not already been discharged, so a stage that *did* manage to
        refund or commit before failing is not double-discharged — the ledger's single-
        discharge index would reject that, correctly, but as a database error rather than as
        the "already settled" it actually is.
        """
        discharged = select(LedgerEntry.reserve_entry_id).where(
            LedgerEntry.kind.in_(("commit", "refund")),
            LedgerEntry.reserve_entry_id.is_not(None),
        )
        held = (
            await session.scalars(
                select(LedgerEntry).where(
                    LedgerEntry.job_id == job.id,
                    LedgerEntry.kind == "reserve",
                    LedgerEntry.id.not_in(discharged),
                )
            )
        ).all()
        for entry in held:
            await Ledger(session).refund(entry, "job_failed")
        if held:
            log.info("job.refunded", job_id=str(job.id), entries=len(held))

    async def _mark_scene(self, session: AsyncSession, job: Any, error: str) -> None:
        """Show the failure on the card it belongs to.

        Per-scene progress is the storyboard's whole promise; a scene whose job died silently
        reverting to "not started" is the one state that breaks it.
        """
        scene_id = job.payload.get("scene_id")
        if not scene_id:
            return
        scene = await session.get(Scene, uuid.UUID(str(scene_id)))
        if scene is None:
            return
        if SceneState(scene.state) in _CAN_FAIL:
            scene.state = SceneState.FAILED.value
        scene.error = error[:500]

    async def _mark_render(self, session: AsyncSession, job: Any) -> None:
        """Fail the render a `captions` or `compose` job was making.

        Nothing did, so a render whose job died stayed `queued` for ever — and the delivery
        screen, which polls until every render is finished, said "rendering" for ever with it.
        """
        render_id = job.payload.get("render_id")
        if not render_id:
            return
        render = await session.get(Render, uuid.UUID(str(render_id)))
        if render is not None and render.status != "ready":
            render.status = "failed"


async def serve(worker: Worker) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.request_stop)
    await worker.run()
