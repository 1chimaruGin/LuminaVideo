"""Postgres-backed job queue.

Deviation 1 in TECHSTACK.md. The queue lives in the same database as the ledger and the
scene state machine so that reserving credits, transitioning a scene, and enqueuing the work
commit or fail as ONE transaction. A Redis queue here would be a dual write with no shared
transaction, and its two failure modes — charged-but-never-ran, and ran-twice-charged-twice —
are both invariant 4 violations that cost real money.

Mechanics:
  - `SELECT ... FOR UPDATE SKIP LOCKED` for contention-free claiming across N workers.
  - `LISTEN/NOTIFY` for wakeups, so idle workers do not poll a hot table.
  - `idempotency_key` under a UNIQUE constraint: enqueuing identical work twice is a no-op
    that returns the original job.
  - A lease (`claimed_until`). A worker that dies mid-flight has its job returned to the
    queue by `reap_expired`, not lost.
  - Creators in turns, oldest first within each creator's line, and background work
    (`BACKGROUND_STAGES`) after everything else: an ordering inside the one queue, not a second
    queue. See `claim`.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

import structlog
from sqlalchemy import CursorResult, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from lumina.domain.jobs import BACKGROUND_STAGES, Pool, Stage, idempotency_key

log = structlog.get_logger(__name__)

#: How long a worker may hold a job before it is considered dead and redelivered.
DEFAULT_LEASE = timedelta(minutes=15)

#: How many times a job may be claimed before a lapsed lease fails it rather than retrying.
MAX_ATTEMPTS = 3

#: How far back `claim` looks to see whose turn it is: a creator served within this long waits
#: behind one who has not been. Bounded so a claim reads an hour of the pool's jobs, not its
#: whole history.
FAIRNESS_MEMORY = timedelta(hours=1)

#: What a job failed by the reaper says. For the creator, who reads it on the export.
STOPPED = "This stopped several times before it could finish. Try again in a few minutes."


#: Channel workers LISTEN on. One per pool so a render worker is not woken by planning work.
def channel(pool: Pool) -> str:
    return f"lumina_jobs_{pool.value.replace('-', '_')}"


@dataclass(frozen=True, slots=True)
class QueuedJob:
    id: uuid.UUID
    stage: Stage
    pool: Pool
    payload: dict[str, Any]
    attempts: int
    idempotency_key: str


class Queue:
    """Thin wrapper over the `jobs` table. Takes a session so the caller controls the
    transaction — enqueue is meant to be called *inside* the caller's unit of work."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def release(self, job_id: uuid.UUID) -> None:
        """Let a job queued to wait — `run_after` far off — run now. Does NOT commit."""
        await self._session.execute(
            text("UPDATE jobs SET run_after = now() WHERE id = :id AND status = 'queued'"),
            {"id": job_id},
        )

    async def enqueue(
        self,
        stage: Stage,
        payload: dict[str, Any],
        *,
        pool: Pool | None = None,
        run_after: datetime | None = None,
        project: uuid.UUID | None = None,
        owner: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """Enqueue work, idempotently.

        `owner` is the creator whose work this is, so `claim` can take creators in turns. Work
        for a project needs none: its owner is read from the project's channel. Work with
        neither is the system's own, and waits in no one's line.

        Does NOT commit. The caller commits, together with whatever ledger and scene-state
        changes belong to the same decision. That co-commit is the entire point of putting
        the queue in Postgres.

        `project` fills in `jobs.project_id`. The column existed from the start and nothing
        ever wrote to it, so every job in the database had a null there and no query could ask
        "what work belongs to this project" — which is what deleting one needs in order to
        find the credit reservations it is still holding.
        """
        from lumina.domain.jobs import STAGE_POOL

        key = idempotency_key(stage, payload)
        target_pool = pool or STAGE_POOL[stage]

        row = await self._session.execute(
            text(
                """
                INSERT INTO jobs (id, stage, pool, payload, idempotency_key, status,
                                  run_after, attempts, created_at, project_id, user_id)
                VALUES (gen_random_uuid(), :stage, :pool, CAST(:payload AS jsonb), :key,
                        'queued', COALESCE(:run_after, now()), 0, now(), :project,
                        COALESCE(CAST(:owner AS uuid),
                                 (SELECT c.user_id FROM projects p
                                    JOIN channels c ON c.id = p.channel_id
                                   WHERE p.id = :project)))
                ON CONFLICT (idempotency_key) DO UPDATE
                    SET idempotency_key = EXCLUDED.idempotency_key  -- no-op, forces RETURNING
                RETURNING id
                """
            ),
            {
                "stage": stage.value,
                "pool": target_pool.value,
                "payload": _json(payload),
                "key": key,
                "run_after": run_after,
                "project": project,
                "owner": owner,
            },
        )
        job_id: uuid.UUID = row.scalar_one()

        # Wake a worker after this transaction commits. NOTIFY is transactional in
        # Postgres — it fires on COMMIT and is discarded on ROLLBACK, which is exactly the
        # behaviour we want and the reason this is safe to call here.
        await self._session.execute(
            text("SELECT pg_notify(:chan, :payload)"),
            {"chan": channel(target_pool), "payload": str(job_id)},
        )
        return job_id

    async def notify(self, pool: Pool | str) -> None:
        """Wake a worker without enqueuing anything.

        `enqueue` announces its own job, but a requeued one was already in the table — its
        status changed and nothing fired. Without this the retry runs only when the idle poll
        next comes round, which reads as a button that did nothing.
        """
        target = pool if isinstance(pool, Pool) else Pool(pool)
        await self._session.execute(text("SELECT pg_notify(:chan, '')"), {"chan": channel(target)})

    async def claim(
        self,
        pool: Pool,
        *,
        limit: int = 1,
        lease: timedelta = DEFAULT_LEASE,
        per_user: int | None = None,
    ) -> list[QueuedJob]:
        """Atomically claim up to `limit` runnable jobs for this pool, taking creators in turns.

        Oldest first was fair to jobs and unfair to people: one creator's ten exports went
        ahead of everyone who asked a minute later, and the render pool runs one at a time.
        Now each waiting job's turn is its creator's jobs already running here plus its place
        in that creator's line, and the lowest turns go first. Among equal turns, the creator
        served longest ago goes first, then the oldest job: counting only what is running was
        not enough, because with one render slot A's job has finished by the next claim and A
        has nothing running again — A's older jobs won every tie and the line was oldest first
        after all. So one creator's five and another's one run A, B, A, A, A, A. "Served"
        remembers an hour (`FAIRNESS_MEMORY`); longer ago is as good as never. A creator at
        `per_user` running jobs waits until one finishes, however empty the pool. Background work
        (`BACKGROUND_STAGES`) still comes after everything else, however long it has waited.

        The cap is soft: two workers claiming at the same moment each count the running jobs
        before the other's commit, so a creator can briefly run one over it. Holding it exactly
        would mean a lock per creator on every claim, for one job that would have run anyway.

        Jobs with no owner — the system's own — are each their own first turn, so they are
        never held back by anyone else's line.
        """
        rows = await self._session.execute(
            text(
                """
                WITH served AS (
                    SELECT user_id,
                           count(*) FILTER (WHERE status = 'running') AS n,
                           max(claimed_at) AS last
                      FROM jobs
                     WHERE pool = :pool
                       AND user_id IS NOT NULL
                       AND (status = 'running'
                            OR claimed_at > now() - CAST(:memory AS interval))
                     GROUP BY user_id
                ),
                waiting AS (
                    SELECT j.id,
                           j.stage = ANY(:background) AS later,
                           j.run_after,
                           s.last,
                           CASE WHEN j.user_id IS NULL THEN 1
                                ELSE COALESCE(s.n, 0) + row_number() OVER (
                                    PARTITION BY j.user_id
                                    ORDER BY j.stage = ANY(:background), j.run_after, j.id)
                           END AS turn
                      FROM jobs j
                      LEFT JOIN served s ON s.user_id = j.user_id
                     WHERE j.pool = :pool
                       AND j.status = 'queued'
                       AND j.run_after <= now()
                ),
                claimed AS (
                    -- The status again: a row another worker claimed after `waiting` read it
                    -- is re-read under the lock, and must not be taken twice.
                    SELECT j.id FROM jobs j
                      JOIN waiting w ON w.id = j.id
                     WHERE j.status = 'queued'
                       AND w.turn <= :per_user
                     ORDER BY w.later, w.turn, w.last NULLS FIRST, w.run_after, j.id
                     FOR UPDATE OF j SKIP LOCKED
                     LIMIT :limit
                )
                UPDATE jobs j
                   SET status = 'running',
                       attempts = j.attempts + 1,
                       claimed_at = now(),
                       claimed_until = now() + :lease,
                       updated_at = now()
                  FROM claimed c
                 WHERE j.id = c.id
                RETURNING j.id, j.stage, j.pool, j.payload, j.attempts, j.idempotency_key
                """
            ),
            {
                "pool": pool.value,
                "limit": limit,
                "lease": lease,
                #: No cap: every turn is at most the number of jobs in the table.
                "per_user": per_user if per_user is not None else 2**31 - 1,
                "memory": FAIRNESS_MEMORY,
                "background": sorted(s.value for s in BACKGROUND_STAGES),
            },
        )
        return [
            QueuedJob(
                id=r.id,
                stage=Stage(r.stage),
                pool=Pool(r.pool),
                payload=r.payload,
                attempts=r.attempts,
                idempotency_key=r.idempotency_key,
            )
            for r in rows
        ]

    async def succeed(self, job_id: uuid.UUID, result: dict[str, Any] | None = None) -> None:
        await self._session.execute(
            text(
                """
                UPDATE jobs
                   SET status = 'succeeded', result = CAST(:result AS jsonb),
                       claimed_until = NULL, finished_at = now(), updated_at = now()
                 WHERE id = :id AND status = 'running'
                """
            ),
            {"id": job_id, "result": _json(result or {})},
        )

    async def fail(
        self, job_id: uuid.UUID, error: str, *, retry_in: timedelta | None = None
    ) -> None:
        """Fail a job, optionally scheduling a retry.

        Retry puts it back to 'queued' with a later `run_after` — exponential backoff is the
        caller's decision because it depends on whether the provider said 'try again' or
        'never'."""
        if retry_in is not None:
            await self._session.execute(
                text(
                    """
                    UPDATE jobs
                       SET status = 'queued', error = :error, run_after = now() + :delay,
                           claimed_until = NULL, updated_at = now()
                     WHERE id = :id AND status = 'running'
                    """
                ),
                {"id": job_id, "error": error, "delay": retry_in},
            )
        else:
            await self._session.execute(
                text(
                    """
                    UPDATE jobs
                       SET status = 'failed', error = :error, claimed_until = NULL,
                           finished_at = now(), updated_at = now()
                     WHERE id = :id
                    """
                ),
                {"id": job_id, "error": error},
            )

    async def hand_back(self, job_id: Any) -> None:
        """Return a job this worker was running, untouched, because the worker is stopping.

        Not a failure and not a retry: the work was interrupted, not attempted, so the attempt
        the claim counted is given back and it is runnable at once. Left to its lease instead,
        a deploy froze every export in flight for fifteen minutes at whatever percentage it
        had reached.
        """
        await self._session.execute(
            text(
                """
                UPDATE jobs
                   SET status = 'queued', claimed_until = NULL, run_after = now(),
                       attempts = GREATEST(attempts - 1, 0), updated_at = now()
                 WHERE id = :id AND status = 'running'
                """
            ),
            {"id": job_id},
        )

    async def heartbeat(self, job_ids: list[uuid.UUID], lease: timedelta = DEFAULT_LEASE) -> None:
        """Extend the lease on jobs this worker is still running.

        The lease is how a dead worker's job is noticed, not a limit on how long work may take.
        Without this, an export of a long video or a paced narration of a long script outlived
        its fifteen minutes while still running — and was handed to a second worker, which did
        the paid work again, while the first one's success was dropped as not "running".
        """
        if not job_ids:
            return
        await self._session.execute(
            text(
                """
                UPDATE jobs SET claimed_until = now() + :lease, updated_at = now()
                 WHERE id = ANY(:ids) AND status = 'running'
                """
            ),
            {"ids": list(job_ids), "lease": lease},
        )

    async def reap_expired(self, max_attempts: int = MAX_ATTEMPTS) -> int:
        """Return jobs whose lease expired to the queue; how many went back or were failed."""
        dead, back = await self.reap(max_attempts)
        return len(dead) + back

    async def reap(self, max_attempts: int = MAX_ATTEMPTS) -> tuple[list[QueuedJob], int]:
        """Jobs whose lease expired: back to the queue, or failed — and the failed ones.

        Up to `max_attempts` claims. A job that has killed its worker that many times is the
        likely cause rather than a victim — re-queued again it would take the next worker down
        too — so it is failed instead, saying why. It is returned so the caller can do what
        any failure must: release the credits it held and mark the export or card it was
        making. Failed here in SQL alone, it held the money for ever and its export said
        "rendering" for ever.
        """
        rows = await self._session.execute(
            text(
                """
                UPDATE jobs
                   SET status = 'failed', claimed_until = NULL, updated_at = now(),
                       finished_at = now(),
                       error = :said
                 WHERE status = 'running' AND claimed_until < now() AND attempts >= :cap
                RETURNING id, stage, pool, payload, attempts, idempotency_key
                """
            ),
            {"cap": max_attempts, "said": STOPPED},
        )
        dead = [
            QueuedJob(
                id=r.id,
                stage=Stage(r.stage),
                pool=Pool(r.pool),
                payload=r.payload,
                attempts=r.attempts,
                idempotency_key=r.idempotency_key,
            )
            for r in rows
        ]
        result = await self._session.execute(
            text(
                """
                UPDATE jobs
                   SET status = 'queued', claimed_until = NULL, updated_at = now()
                 WHERE status = 'running' AND claimed_until < now()
                """
            )
        )
        return dead, cast(CursorResult[Any], result).rowcount or 0


class Listener:
    """Hears the NOTIFYs for one pool, for as long as a worker runs, and sets `announced`.

    Subscribed once, on a connection of its own, rather than around each wait: a worker
    busy running jobs is not waiting, and a NOTIFY sent then would be missed by a listener
    that only subscribes while it waits.

    A wake-up and nothing more. A notification can be lost across a reconnect, and reaped
    jobs are runnable without anyone announcing them, so the worker still polls on its idle
    tick; this only means a new job no longer waits for that tick to be seen.
    """

    def __init__(self, pool: Pool) -> None:
        self.pool = pool
        self.announced = asyncio.Event()
        self._conn: AsyncConnection | None = None

    def _heard(self, *_: object) -> None:
        self.announced.set()

    @property
    def listening(self) -> bool:
        return self._conn is not None and not self._conn.closed

    async def start(self, engine: AsyncEngine) -> bool:
        """Subscribe. False, and the worker carries on polling, if it cannot."""
        try:
            self._conn = await engine.connect()
            raw = await self._conn.get_raw_connection()
            driver = raw.driver_connection  # asyncpg.Connection
            if driver is None:  # pragma: no cover — only on a closed pool
                raise RuntimeError("no raw asyncpg connection available for LISTEN")
            await driver.add_listener(channel(self.pool), self._heard)
        except Exception:
            log.warning("queue.listen_failed", pool=self.pool.value, exc_info=True)
            await self.close()
            return False
        log.info("queue.listening", pool=self.pool.value)
        return True

    async def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            try:
                await conn.close()
            except Exception:
                log.warning("queue.listen_close_failed", pool=self.pool.value, exc_info=True)


def _json(value: dict[str, Any]) -> str:
    import json

    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
