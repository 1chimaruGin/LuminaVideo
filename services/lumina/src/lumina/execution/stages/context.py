"""What every stage is handed, and how a finished stage remembers its result."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Job
from lumina.domain import errors
from lumina.domain.jobs import Stage

#: Content policy said no. Defined in `domain.errors`, so `platform.failures` can read it.
RejectedError = errors.RejectedError


async def _completed(session: AsyncSession, key: str) -> dict[str, Any] | None:
    """The result of identical work, if it has already been done.

    Deduplicating at the asset layer is not enough on its own: by the time the bytes come
    back, the provider has been called and the charge has been made. Invariant 3 says a
    re-run must not double-charge, so the check has to happen *before* anything is submitted.
    """
    job = await session.scalar(
        select(Job).where(Job.idempotency_key == key, Job.status == "succeeded")
    )
    return job.result if job is not None and job.result else None


async def _remember(session: AsyncSession, key: str, stage: Stage, result: dict[str, Any]) -> None:
    """Record finished work against its idempotency key, so a re-run is free."""
    await session.execute(
        text(
            """
            INSERT INTO jobs (id, stage, pool, payload, idempotency_key, status, result,
                              run_after, attempts, created_at, updated_at, finished_at)
            VALUES (gen_random_uuid(), :stage, 'light', '{}'::jsonb, :key, 'succeeded',
                    CAST(:result AS jsonb), now(), 1, now(), now(), now())
            ON CONFLICT (idempotency_key) DO UPDATE
               SET status = 'succeeded', result = EXCLUDED.result, finished_at = now()
            """
        ),
        {"stage": stage.value, "key": key, "result": json.dumps(result, sort_keys=True)},
    )
