"""Planning a clip: its moments become the project's edit, and every line in them a scene.

A moment is several lines. It used to be one scene captioned with its first line, held for the
whole moment, and each moment was the clip's full target length — so moments overlapped and the
rest of what was said in them went uncaptioned. And the moments reached the planner as one
joined brief, split again on full stops: Burmese, which ends sentences with "။", came back as one
scene and planning failed with "planned 1 scenes for 6 transcript lines".
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from lumina.db.models import Asset, Project
from lumina.execution import stages
from lumina.execution.stages import prepare
from lumina.execution.stages.phase import Ask, Found
from lumina.intelligence import moments, planner

#: Three stretches of continuous Burmese speech, a minute apart, and nothing between.
LINES = [
    {"text": f"ပြောနေတာ {run}-{i}", "start_ms": run * 60_000 + i * 2_500, "duration_ms": 2_300}
    for run in range(3)
    for i in range(6)
]


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> None:
    async def transcribe(ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
        return {"lines": LINES, "engine": "test"}

    async def no_model(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(stages, "transcribe", transcribe)
    #: Ranked by the measure, never a real model, whatever keys the environment has.
    monkeypatch.setattr(moments, "ranked_by_model", no_model)


async def _source(target_ms: int) -> Found:
    """A clip's prepare steps up to the plan: heard, then its moments found."""
    project = Project(recipe="clip_long_video", language="my")
    asset = Asset(id=uuid.uuid4(), kind="video", width=1280, height=720, duration_ms=200_000)

    async def get(_model: Any, _id: Any) -> Asset:
        return asset

    ctx: Any = SimpleNamespace(session=SimpleNamespace(get=get))
    ask = Ask(brief="x", target_ms=target_ms, language="my", source_asset_id=asset.id)
    source = await prepare.hear(ctx, project, ask, Found(brief="x", target_ms=target_ms))
    return await prepare.find_moments(ctx, project, ask, source)


async def test_every_line_near_a_moment_is_its_own_scene(heard: None) -> None:
    source = await _source(30_000)
    planned = await planner.plan(source.brief, language="my", lines=source.lines or None)

    #: One scene per line, each at the moment it was said — none merged, none dropped.
    assert len(planned.scenes) == len(source.windows) == len(source.lines)
    assert [s.script_line for s in planned.scenes] == source.lines
    said = {(x["start_ms"], x["duration_ms"]) for x in LINES}
    assert set(source.windows) <= said


async def test_the_clip_is_the_best_moments_that_fit_and_the_rest_wait(heard: None) -> None:
    source = await _source(30_000)
    chosen = [m for m in source.moments if m["chosen"]]

    assert chosen, "a clip with no moments"
    assert sum(m["end_ms"] - m["start_ms"] for m in chosen) <= 30_000
    assert any(not m["chosen"] for m in source.moments), "nothing left to tick in"
    assert all(m["reason"] for m in source.moments)


async def test_the_chosen_moments_are_the_edit_in_the_order_they_were_said(heard: None) -> None:
    source = await _source(60_000)
    asset = "6f0c4a1e-0000-4000-8000-000000000000"
    clips = prepare.moment_edit(source.moments, uuid.UUID(asset))["clips"]
    chosen = sorted((m for m in source.moments if m["chosen"]), key=lambda m: m["start_ms"])

    assert [(c["in_ms"], c["out_ms"]) for c in clips] == [
        (m["start_ms"], m["end_ms"]) for m in chosen
    ]
    assert all(c["asset_id"] == asset for c in clips)
    assert [c["in_ms"] for c in clips] == sorted(c["in_ms"] for c in clips)
