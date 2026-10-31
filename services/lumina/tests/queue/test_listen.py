"""Workers hear a job announced on their pool's channel, on a real Postgres.

The queue always sent a NOTIFY with each job; nothing listened, so every new job waited up to
the worker's idle tick to be seen.
"""

from __future__ import annotations

import asyncio
import os

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.domain.jobs import Pool
from lumina.queue.queue import Listener, Queue

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


async def test_a_notify_on_the_pool_s_channel_wakes_its_listener() -> None:
    engine = create_async_engine(DB or "")
    light, render = Listener(Pool.LIGHT), Listener(Pool.CPU_RENDER)
    try:
        assert await light.start(engine) and await render.start(engine)
        assert light.listening
        async with async_sessionmaker(engine)() as session:
            await Queue(session).notify(Pool.LIGHT)
            await session.commit()
        await asyncio.wait_for(light.announced.wait(), timeout=5)
        await asyncio.sleep(0.2)
        assert not render.announced.is_set(), "a render worker is not woken by planning work"
    finally:
        await light.close()
        await render.close()
        await engine.dispose()
    assert not light.listening


async def test_a_listener_that_cannot_connect_leaves_the_worker_polling() -> None:
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/nothing")
    listener = Listener(Pool.LIGHT)
    try:
        assert await listener.start(engine) is False
        assert not listener.listening
    finally:
        await engine.dispose()
