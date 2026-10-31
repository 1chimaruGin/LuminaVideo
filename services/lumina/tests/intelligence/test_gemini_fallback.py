"""The writing tools that were Claude-only fall back to Gemini on a server without Claude.

Before the shared text layer, a server with only a Gemini key planned, matched footage and
wrote ads from offline drafts, though it had a model that could do all three.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lumina.config import get_settings
from lumina.domain.plan import Recipe
from lumina.intelligence import footage, makers, planner
from lumina.platform.ai.vendors import google


def _gemini_only(monkeypatch: pytest.MonkeyPatch, parsed: Any) -> list[dict[str, Any]]:
    """A server with a Gemini key and no Anthropic one, and a Gemini that answers `parsed`."""
    asked: list[dict[str, Any]] = []

    async def generate_content(**kwargs: Any) -> Any:
        asked.append(kwargs)
        return SimpleNamespace(parsed=parsed, model_version="gemini-test-001")

    fake = SimpleNamespace(
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    )
    monkeypatch.setattr(get_settings(), "gemini_api_key", "g")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    monkeypatch.setattr(google, "client", lambda *_a, **_k: fake)
    return asked


async def test_the_planner_writes_with_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    drafted = planner.DraftedVideo.model_validate(
        planner._offline("Why the sky is blue", Recipe.EXPLAINER, "en", 30_000).model_dump()
    )
    asked = _gemini_only(monkeypatch, drafted)
    out = await planner.plan("Why the sky is blue", target_ms=30_000)
    assert len(asked) == 1
    assert asked[0]["config"].response_schema is planner.DraftedVideo
    assert [s.script_line for s in out.scenes] == [s.script_line for s in drafted.scenes]


async def test_footage_is_matched_by_gemini_looking_at_the_pictures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = _gemini_only(monkeypatch, footage.Placement(pictures=[1, 0]))
    out = await footage.match(["The sea.", "A boat."], [b"jpeg-0", b"jpeg-1"])
    assert out == [1, 0]
    images = [p for p in asked[0]["contents"] if getattr(p, "inline_data", None)]
    assert len(images) == 2


async def test_an_ad_is_written_by_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = ["Fresh tea.", "Grown in Shan.", "Ten percent off.", "Today only.", "Order now."]
    _gemini_only(monkeypatch, makers._Ad(lines=lines))
    assert await makers.ad_lines("Tea", "10% off", "en", 15) == lines


async def test_with_no_model_at_all_the_offline_draft_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "")
    assert await makers.ad_lines("Tea", "", "en", 15) == makers.offline_ad("Tea", "", "en", 5)
