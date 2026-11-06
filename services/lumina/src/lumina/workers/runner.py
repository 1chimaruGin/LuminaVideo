"""Shared worker loop.

Both pools run this; they differ only in which `Pool` they claim for and which stage
handlers they register. Splitting them into separate deployables happens in the Dockerfile,
not here — mixing resource profiles in one pool is the classic mistake that triples cost.
"""

from __future__ import annotations

import asyncio
import secrets
import signal
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.base import get_engine, sessionmaker_for
from lumina.db.models import LedgerEntry, Render, Scene, Split
from lumina.domain.jobs import Pool, Stage
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState
from lumina.domain.split import SplitState
from lumina.platform import failures
from lumina.queue import Queue
from lumina.queue.queue import MAX_ATTEMPTS, STOPPED, Listener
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

#: How often a worker renews the lease on what it is running — well inside the lease, so a
#: slow beat or two never lets a live job look dead.
HEARTBEAT_S = 120.0


def backoff(attempt: int) -> timedelta:
    """How long a job that failed for a passing reason waits before it runs again: 30 s, then
    2 min — long enough for a rate limit to refill or a provider to come back."""
    return timedelta(seconds=30 * 4 ** max(0, attempt - 1))


class Worker:
    def __init__(self, pool: Pool, handlers: Mapping[Stage, Handler], *, concurrency: int = 8):
        self.pool = pool
        self.handlers = handlers
        self.concurrency = concurrency
        self._stop = asyncio.Event()
        #: Set by the NOTIFY listener when a job is enqueued for this pool (see `run`).
        self._listener = Listener(pool)
        #: What is running now, so a stop can hand it back rather than let it be killed.
        self._inflight: set[asyncio.Task[None]] = set()
        #: The ids of those jobs, whose leases the heartbeat renews.
        self._running: set[uuid.UUID] = set()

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
        #: Best effort: without it the worker still finds every job on its idle tick.
        await self._listener.start(get_engine())
        beating = asyncio.create_task(self._heartbeat())
        try:
            await self._loop(sm)
        finally:
            beating.cancel()
            await self._listener.close()

    async def _heartbeat(self) -> None:
        """Renew the lease on every job this worker is running, until it stops."""
        sm = sessionmaker_for()
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            if not self._running:
                continue
            try:
                async with sm() as session:
                    await Queue(session).heartbeat(list(self._running))
                    await session.commit()
            except Exception:
                #: A missed beat is not a failure: the next one renews, and the lease is
                #: several beats long.
                log.warning("worker.heartbeat_failed", pool=self.pool.value, exc_info=True)

    async def _loop(self, sm: Any) -> None:
        """Keep every slot busy: claim as many jobs as there are free slots, and claim again
        the moment one finishes.

        It used to claim a batch and wait for the whole batch before claiming again — so one
        creator's four scenes animating for five minutes held every voice, picture and track
        on the pool behind them, everyone else's included.
        """
        reaped_at = 0.0
        #: Set when a job finishes, so its slot is filled at once, not at the next idle tick.
        freed = asyncio.Event()
        announced = self._listener.announced
        while not self._stop.is_set():
            freed.clear()
            #: Cleared before claiming, so a NOTIFY for a job this claim misses still wakes
            #: the next wait.
            announced.clear()
            free = self.concurrency - len(self._inflight)
            jobs: list[Any] = []
            async with sm() as session:
                queue = Queue(session)
                #: Jobs whose worker died mid-flight — killed for memory, a deploy, a crash —
                #: back to the queue once their lease lapses. Nothing called this before, so a
                #: job interrupted that way stayed "running" for ever and its render with it.
                now = asyncio.get_running_loop().time()
                if now - reaped_at >= REAP_EVERY_S:
                    reaped_at = now
                    dead, back = await queue.reap()
                    for job in dead:
                        #: Failed by the reaper: its money and its export, as for any failure.
                        await self._aftermath(session, job, STOPPED)
                    if dead or back:
                        log.info("worker.reaped", pool=self.pool.value, back=back, failed=len(dead))
                if free > 0:
                    jobs = await queue.claim(self.pool, limit=free)
                await session.commit()

            for job in jobs:
                task = asyncio.create_task(self._run_one(job))
                self._inflight.add(task)
                task.add_done_callback(self._inflight.discard)
                task.add_done_callback(lambda _: freed.set())
            if jobs:
                log.debug(
                    "worker.batch",
                    pool=self.pool.value,
                    claimed=len(jobs),
                    running=len(self._inflight),
                )

            # Wait for a new job's NOTIFY, a slot to free, a stop, or the idle tick — NOTIFYs
            # can be missed across a reconnect, and reaped jobs are runnable without anyone
            # announcing them. A NOTIFY with no free slot waits for the slot instead.
            stop = asyncio.ensure_future(self._stop.wait())
            slot = asyncio.ensure_future(freed.wait())
            waits = {stop, slot}
            if len(self._inflight) < self.concurrency:
                waits.add(asyncio.ensure_future(announced.wait()))
            _, pending = await asyncio.wait(
                waits, timeout=IDLE_TIMEOUT_S, return_when=asyncio.FIRST_COMPLETED
            )
            for waiting in pending:
                waiting.cancel()

        #: Stopped: what was running is being handed back (`request_stop` cancelled it) — let
        #: that finish before the worker exits.
        if self._inflight:
            await asyncio.gather(*list(self._inflight), return_exceptions=True)

    async def _run_one(self, job: Any) -> None:
        self._running.add(job.id)
        try:
            await self._attempt(job)
        except asyncio.CancelledError:
            raise
        except Exception:
            #: Recording the outcome itself failed — the database blinked mid-commit, or a
            #: failure handler raised. Gathered with `return_exceptions`, this vanished
            #: without a line in the log and left the job "running" until its lease ran out.
            log.exception("job.outcome_unrecorded", job_id=str(job.id), stage=job.stage.value)
            await self._last_resort(job)
        finally:
            self._running.discard(job.id)

    async def _last_resort(self, job: Any) -> None:
        """Fail the job in a fresh session, so its money and its export are not left hanging."""
        try:
            async with sessionmaker_for()() as fresh:
                await self._failed(fresh, job, "Something went wrong while making this. Try again.")
                await fresh.commit()
        except Exception:
            log.exception("job.last_resort_failed", job_id=str(job.id))

    async def _attempt(self, job: Any) -> None:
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
                #: The full error, with its traceback and a reference, for whoever reads the
                #: log; a sentence for the creator, who reads the job, the card and the export.
                ref = secrets.token_hex(3)
                if failures.transient(exc) and job.attempts < MAX_ATTEMPTS:
                    wait = backoff(job.attempts)
                    log.warning(
                        "job.retrying",
                        job_id=str(job.id),
                        stage=job.stage.value,
                        attempt=job.attempts,
                        in_s=wait.total_seconds(),
                        ref=ref,
                        error=f"{type(exc).__name__}: {str(exc)[:300]}",
                    )
                    await Queue(session).fail(job.id, failures.public(exc), retry_in=wait)
                else:
                    log.exception("job.failed", job_id=str(job.id), stage=job.stage.value, ref=ref)
                    await self._failed(session, job, failures.public(exc))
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
        await self._aftermath(session, job, error)

    async def _aftermath(self, session: AsyncSession, job: Any, error: str) -> None:
        """What a final failure leaves behind, whoever failed it: its money handed back, and
        the reason on the card and the export it was making."""
        await self._release(session, job)
        await self._mark_scene(session, job, error)
        await self._mark_render(session, job, error)
        await self._mark_split(session, job, error)
        await self._mark_phase(session, job, error)
        await self._unstrand(session, job)

    async def _mark_phase(self, session: AsyncSession, job: Any, error: str) -> None:
        """A step of a recipe's chain failed for good: the project says which, and why."""
        from lumina.execution import pipeline

        if pipeline.is_step(job.payload):
            await pipeline.failed(session, job.payload, error)

    async def _unstrand(self, session: AsyncSession, job: Any) -> None:
        """A library character's picture failed for good: the scenes waiting for it stop
        waiting for it — drawn from the others' pictures, or from their own words — so the
        video is not left half-made for ever. See `stages.cast_settled`."""
        from lumina.execution.stages import cast_settled

        scene_id = job.payload.get("scene_id")
        if not scene_id:
            return
        failed = await session.get(Scene, uuid.UUID(str(scene_id)))
        if failed is not None:
            await cast_settled(session, failed, None)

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

    async def _mark_render(self, session: AsyncSession, job: Any, error: str) -> None:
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
            render.error = error[:500]

    async def _mark_split(self, session: AsyncSession, job: Any, error: str) -> None:
        """Fail the split a measuring or cutting job was for, so its page says why instead of
        "Measuring…" for ever. A cut that was superseded never fails, so this is the one the
        creator asked for."""
        split_id = job.payload.get("split_id")
        if not split_id:
            return
        split = await session.get(Split, uuid.UUID(str(split_id)))
        if split is not None and split.state != SplitState.DONE:
            split.state = SplitState.FAILED
            split.error = error[:500]


async def serve(worker: Worker) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.request_stop)
    await worker.run()
