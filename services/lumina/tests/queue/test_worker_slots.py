"""A worker keeps every slot busy: a slow job never holds up the jobs queued after it.

It used to claim a batch and wait for all of it before claiming again, so one creator's
scenes animating for minutes held every voice, picture and track on the pool behind them.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from lumina.domain.jobs import Pool
from lumina.workers import runner
from lumina.workers.runner import Worker


class _Queue:
    """The queue, in memory: hands out what is pending, up to the limit asked for."""

    pending: ClassVar[list[Any]] = []

    def __init__(self, session: Any) -> None:
        pass

    async def reap(self) -> tuple[list[Any], int]:
        return [], 0

    async def claim(self, pool: Pool, *, limit: int = 1, **_: Any) -> list[Any]:
        taken, _Queue.pending[:] = _Queue.pending[:limit], _Queue.pending[limit:]
        return taken


class _Session:
    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def commit(self) -> None:
        return None


def _job(name: str, seconds: float) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), payload={"name": name, "seconds": seconds})


async def test_a_slow_job_does_not_hold_up_the_ones_behind_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished: list[str] = []

    async def attempt(job: Any) -> None:
        await asyncio.sleep(job.payload["seconds"])
        finished.append(job.payload["name"])

    worker = Worker(Pool.LIGHT, {}, concurrency=4)
    monkeypatch.setattr(runner, "Queue", _Queue)
    monkeypatch.setattr(runner, "IDLE_TIMEOUT_S", 0.05)
    monkeypatch.setattr(worker, "_attempt", attempt)
    _Queue.pending[:] = [_job("slow", 0.8)]

    loop = asyncio.create_task(worker._loop(_Session))
    await asyncio.sleep(0.1)
    _Queue.pending.append(_job("fast", 0.0))
    await asyncio.sleep(0.3)
    assert finished == ["fast"], "the fast job waited for the slow one"

    await asyncio.sleep(0.7)
    assert finished == ["fast", "slow"]
    worker._stop.set()
    await asyncio.wait_for(loop, timeout=2)


async def test_an_announced_job_is_claimed_without_waiting_for_the_idle_tick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The idle tick is the fallback, not the way a new job is noticed."""
    finished: list[str] = []

    async def attempt(job: Any) -> None:
        finished.append(job.payload["name"])

    worker = Worker(Pool.LIGHT, {}, concurrency=2)
    monkeypatch.setattr(runner, "Queue", _Queue)
    monkeypatch.setattr(runner, "IDLE_TIMEOUT_S", 30.0)
    monkeypatch.setattr(worker, "_attempt", attempt)
    _Queue.pending[:] = []

    loop = asyncio.create_task(worker._loop(_Session))
    await asyncio.sleep(0.05)
    _Queue.pending.append(_job("new", 0))
    worker._listener.announced.set()
    await asyncio.sleep(0.2)
    assert finished == ["new"], "seen at once, not thirty seconds later"
    worker._stop.set()
    await asyncio.wait_for(loop, timeout=2)


async def test_no_more_are_claimed_than_there_are_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    running = 0
    most = 0

    async def attempt(job: Any) -> None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.05)
        running -= 1

    worker = Worker(Pool.LIGHT, {}, concurrency=2)
    monkeypatch.setattr(runner, "Queue", _Queue)
    monkeypatch.setattr(runner, "IDLE_TIMEOUT_S", 0.02)
    monkeypatch.setattr(worker, "_attempt", attempt)
    _Queue.pending[:] = [_job(str(i), 0) for i in range(7)]

    loop = asyncio.create_task(worker._loop(_Session))
    await asyncio.sleep(0.5)
    assert not _Queue.pending and running == 0, "every job ran"
    assert most == 2, "never more at once than the worker's slots"
    worker._stop.set()
    await asyncio.wait_for(loop, timeout=2)
