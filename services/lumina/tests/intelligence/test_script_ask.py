"""Asking for a change to the script in words."""

from __future__ import annotations

from types import SimpleNamespace

import anthropic
import pytest

from lumina.config import get_settings
from lumina.intelligence import script as studio


async def test_without_a_writing_model_it_says_so(monkeypatch):
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "", raising=False)
    with pytest.raises(studio.AskUnavailableError):
        await studio.ask([("hook", "Light is fast.")], "make it funnier")


async def test_the_change_comes_back_as_beats_with_what_was_changed(monkeypatch):
    seen: dict[str, object] = {}

    class Messages:
        async def parse(self, **kw):
            seen.update(kw)
            return SimpleNamespace(
                parsed_output=studio.Asked(
                    beats=[studio.AskedBeat(kind="hook", text="Light is fast. Rude, even.")],
                    said="Made the hook funnier.",
                ),
                stop_reason="end_turn",
            )

    class Client:
        def __init__(self, **_kw):
            self.messages = Messages()

    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test", raising=False)
    monkeypatch.setattr(anthropic, "AsyncAnthropic", Client)
    out = await studio.ask([("hook", "Light is fast.")], "make the hook funnier", target_ms=30_000)
    assert out.beats[0].text == "Light is fast. Rude, even."
    assert out.said == "Made the hook funnier."
    prompt = seen["messages"][0]["content"]  # type: ignore[index]
    assert "make the hook funnier" in prompt and "30 seconds" in prompt
