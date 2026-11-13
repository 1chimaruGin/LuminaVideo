"""The voice picker never waits on ElevenLabs for the credits left (8 Nov 2026: opening a
picker took 1.5 s every five minutes, "I feel some delay")."""

from __future__ import annotations

import asyncio
import time

import pytest

from lumina.config import get_settings
from lumina.platform.ai.vendors import elevenlabs


async def test_the_count_is_answered_at_once_and_asked_again_in_the_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "k")
    #: Asked one freshness window ago. Not 0.0: `monotonic()` counts from boot, and a CI
    #: machine booted minutes ago would still call a count from time 0 fresh.
    then = time.monotonic() - elevenlabs.LEFT_FRESH_S - 1
    monkeypatch.setattr(elevenlabs, "_LEFT", [then, 1234])
    monkeypatch.setattr(elevenlabs, "_ASKING", [None])
    asked = asyncio.Event()
    asks: list[str] = []

    async def slow(key: str) -> None:
        asks.append(key)
        await asked.wait()
        elevenlabs._LEFT[1] = 99

    monkeypatch.setattr(elevenlabs, "_ask_left", slow)
    #: Stale: the old count comes back at once, and one ask starts behind it.
    assert await asyncio.wait_for(elevenlabs.eleven_left(), 0.05) == 1234
    assert await elevenlabs.eleven_left() == 1234
    await asyncio.sleep(0)
    assert asks == ["k"], "one ask at a time"
    asked.set()
    await asyncio.sleep(0.01)
    assert await elevenlabs.eleven_left() == 99


async def test_a_new_process_asks_at_once_even_just_after_boot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "k")
    monkeypatch.setattr(elevenlabs, "_LEFT", [elevenlabs._NEVER, None])
    monkeypatch.setattr(elevenlabs, "_ASKING", [None])
    #: A machine booted ten seconds ago.
    monkeypatch.setattr(elevenlabs.time, "monotonic", lambda: 10.0)
    asks: list[str] = []

    async def ask(key: str) -> None:
        asks.append(key)

    monkeypatch.setattr(elevenlabs, "_ask_left", ask)
    assert await elevenlabs.eleven_left() is None
    await asyncio.sleep(0)
    assert asks == ["k"], "the first open asks, however recently the machine started"
