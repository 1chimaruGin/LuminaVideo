"""Finding the moments in a long video: edges, overlaps, and the keyless fallback."""

from __future__ import annotations

from typing import Any

import pytest

from lumina.config import get_settings
from lumina.intelligence import moments
from lumina.intelligence.moments import FoundMoment, FoundMoments


def _lines(*spans: tuple[int, int, str]) -> list[dict[str, Any]]:
    return [{"start_ms": s, "duration_ms": d, "text": t} for s, d, t in spans]


LINES = _lines(
    (0, 2_000, "So, welcome back."),
    (3_000, 2_000, "Why do batteries die in winter?"),
    (5_200, 3_000, "Cold slows the chemistry down."),
    (9_000, 2_000, "That is the whole answer."),
    (20_000, 2_000, "Anyway, moving on."),
)


def test_edges_reach_into_the_pauses_but_never_past_half_of_one() -> None:
    start, end = moments.edges(LINES, 1, 3)
    # 1 s pause before line 1: half of it is 500 ms, more than the 250 ms lead.
    assert start == 3_000 - moments.LEAD_MS
    # 9 s pause after line 3: the tail is capped, not half the gap.
    assert end == 11_000 + moments.TAIL_MS
    # A tight gap is shared, never crossed: 200 ms between lines 1 and 2.
    _, end_of_first = moments.edges(LINES, 1, 1)
    start_of_next, _ = moments.edges(LINES, 2, 2)
    assert end_of_first <= start_of_next
    assert moments.edges(LINES, 0, 0)[0] == 0


def test_settle_keeps_the_best_and_drops_what_overlaps_or_falls_outside() -> None:
    found = [
        FoundMoment(first_line=0, last_line=1, title="a", why="", score=40),
        FoundMoment(first_line=1, last_line=3, title="b", why="", score=90),
        FoundMoment(first_line=9, last_line=12, title="c", why="", score=99),
        FoundMoment(first_line=4, last_line=4, title="d", why="", score=60),
    ]
    settled = moments._settle(LINES, found)
    assert [m.title for m in settled] == ["b", "d"]  # a overlaps b; c is out of range


async def test_without_a_key_the_cuts_still_land_on_line_edges() -> None:
    found = await moments.find(LINES, language="en", target_ms=10_000)
    assert found
    for m in found:
        assert m.start_ms <= LINES[m.first_line]["start_ms"]
        last = LINES[m.last_line]
        assert m.end_ms >= last["start_ms"] + last["duration_ms"]


async def test_claude_picks_by_line_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")

    async def ask(lines: Any, *, language: str, target_ms: int) -> FoundMoments:
        return FoundMoments(
            moments=[
                FoundMoment(
                    first_line=1,
                    last_line=3,
                    title="Why batteries die in winter",
                    why="Question then answer.",
                    score=88,
                )
            ]
        )

    monkeypatch.setattr(moments, "_ask_claude", ask)
    [m] = await moments.find(LINES, language="en", target_ms=30_000)
    assert (m.first_line, m.last_line, m.title) == (1, 3, "Why batteries die in winter")
    assert m.as_dict(LINES)["line"] == "Why do batteries die in winter?"


async def test_a_failed_call_falls_back_rather_than_failing_the_upload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "test")

    async def broken(*a: Any, **k: Any) -> FoundMoments:
        raise RuntimeError("overloaded")

    monkeypatch.setattr(moments, "_ask_claude", broken)
    assert await moments.find(LINES, language="en", target_ms=10_000)
