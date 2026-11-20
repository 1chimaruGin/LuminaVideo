"""Starting a phase the way the Studio does: start it, wait for it, then read what it made.

`POST /projects`, `POST /projects/{id}/voice`, `POST /projects/{id}/clips` and the routes that add
caption languages (`/projects/{id}/tracks`) answer 202 at once,
and the work runs as a chain of jobs (`execution.pipeline`). Most tests here are about what that
work produces — a plan's lines, a dub's track, a joined clip's captions, what it cost — not about
how long it takes, so the clients they use wrap their transport in `Prepared`: after a 202 it
runs that project's queued steps through the real worker, in this process, and answers with what
the Studio would then read.

What a test sees is therefore not the raw response. It is the outcome of starting the phase and
waiting for it:

- a project prepared → `201` and its plan (`GET /projects/{id}/plan`);
- a voice made → `200` and the plan, as the voice route answered when it spoke inline;
- a clip joined → `200` and the edit (`GET /projects/{id}/sequence`), likewise;
- a caption language added or the languages set → `200` and the plan, likewise;
- a step failed → `422` and the sentence the step left on the phase.

The raw contract — 202, the project, its `phases` — is tested on its own, with a client that
does not wait (`test_api.test_creating_a_project_answers_before_it_is_prepared`).
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from lumina.db.base import get_engine, sessionmaker_for
from lumina.db.models import Job, Project
from lumina.domain.jobs import Pool, Stage
from lumina.queue.queue import QueuedJob

#: A chain is at most a handful of steps; a few more for steps a passing failure requeues.
MOST_JOBS = 20

#: The routes that start a phase, the methods that do, the phase each starts, what to read once
#: it is done, the status the route answered with when it did the work inline, and whether a
#: 200 means it had nothing to start (a caption language already translated) — read the same.
_STARTS = [
    (re.compile(r"^/projects$"), {"POST"}, "prepare", "/projects/{id}/plan", 201, False),
    (re.compile(r"^/projects/[^/]+/voice$"), {"POST"}, "voice", "/projects/{id}/plan", 200, False),
    (
        re.compile(r"^/projects/[^/]+/clips$"),
        {"POST"},
        "join",
        "/projects/{id}/sequence",
        200,
        False,
    ),
    (
        re.compile(r"^/projects/[^/]+/tracks(/[^/]+)?$"),
        {"POST", "PUT"},
        "tracks",
        "/projects/{id}/plan",
        200,
        True,
    ),
]


async def drain(
    project_id: uuid.UUID,
    phase: str = "prepare",
    *,
    stage: Stage | tuple[Stage, ...] | None = None,
) -> dict[str, Any] | None:
    """Run this project's queued chain steps until there are none left, as the workers would,
    and return the phase's record.

    Claimed by hand rather than out of the queue — claiming has its own tests, and the queue
    may hold other tests' work — but marked running first, as a claim does. Only a chain's
    steps: a drawn video's own voice job is not this test's to run. Given `stage`, those
    stages' jobs instead — work queued beside the chains, such as a voice's preview. Each job
    is run by its own pool's worker, as a voice's steps are: spoken in one, put together in
    the other.
    """
    from lumina.workers import asr, light, render
    from lumina.workers.runner import Worker

    #: The worker's engine is cached for the process, and each test has its own event loop.
    get_engine.cache_clear()
    sessionmaker_for.cache_clear()
    maker = sessionmaker_for()
    workers = {
        Pool.LIGHT: Worker(Pool.LIGHT, light.handlers()),
        Pool.CPU_RENDER: Worker(Pool.CPU_RENDER, render.handlers()),
        Pool.ASR: Worker(Pool.ASR, asr.handlers()),
    }
    stages = {stage} if isinstance(stage, Stage) else set(stage or ())
    try:
        for _ in range(MOST_JOBS):
            async with maker() as s:
                job = await s.scalar(
                    select(Job)
                    .where(
                        Job.project_id == project_id,
                        Job.status == "queued",
                        Job.run_after <= func.now(),
                        Job.payload["run"].astext.is_not(None)
                        if not stages
                        else Job.stage.in_([s.value for s in stages]),
                    )
                    .order_by(Job.created_at)
                )
                if job is None:
                    break
                job.status = "running"
                job.attempts += 1
                await s.commit()
                claimed = QueuedJob(
                    id=job.id,
                    stage=Stage(job.stage),
                    pool=Pool(job.pool),
                    payload=job.payload,
                    attempts=job.attempts,
                    idempotency_key=job.idempotency_key,
                )
            await workers[claimed.pool]._run_one(claimed)
        async with maker() as s:
            project = await s.get(Project, project_id)
            found = ((project.phases if project is not None else None) or {}).get(phase)
            return found if isinstance(found, dict) else None
    finally:
        await get_engine().dispose()
        get_engine.cache_clear()
        sessionmaker_for.cache_clear()


class Prepared(httpx.AsyncBaseTransport):
    """A transport that waits for a phase it started — see the module docstring."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        start = next(
            (s for s in _STARTS if request.method in s[1] and s[0].match(request.url.path)),
            None,
        )
        if start is None:
            return response
        _, _, phase, then, answered, at_once = start
        started = response.status_code == 202
        if not started and not (at_once and response.status_code == 200):
            return response
        await response.aread()
        project_id = uuid.UUID(json.loads(response.content)["id"])
        record = await drain(project_id, phase) if started else None
        #: A drawn video's voice is its draft's own job, not a phase: nothing to wait for.
        if record is not None and record.get("status") == "failed":
            return httpx.Response(422, json={"detail": record.get("error")}, request=request)
        if record is not None and record.get("status") != "ready":
            return httpx.Response(503, json={"detail": f"still running: {record}"}, request=request)
        #: The same caller, asking for the result: its credentials, not the body's headers.
        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in ("content-length", "content-type")
        }
        made = await self._inner.handle_async_request(
            httpx.Request(
                "GET",
                request.url.copy_with(path=then.format(id=project_id)),
                headers=headers,
            )
        )
        await made.aread()
        if made.status_code != 200:
            return made
        return httpx.Response(
            answered,
            content=made.content,
            headers={"content-type": "application/json"},
            request=request,
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


@pytest.fixture
def prepared():
    """Wrap a transport so starting a phase waits for it."""
    return Prepared


@pytest.fixture
def drained():
    """Run a project's queued steps, for a test that watches a phase run."""
    return drain


@pytest.fixture(autouse=True)
async def _own_engine():
    """Give each test its own process-wide engine, made on that test's event loop.

    Steps open their own sessions through `sessionmaker_for()` (a failed Series step saves why
    it failed that way). The engine behind it is cached for the process, as a worker wants, but
    each test has its own loop: a connection a previous test left in the pool belongs to a loop
    that has closed, and the next test to touch it fails with "attached to a different loop".
    """
    get_engine.cache_clear()
    sessionmaker_for.cache_clear()
    yield
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
    get_engine.cache_clear()
    sessionmaker_for.cache_clear()
