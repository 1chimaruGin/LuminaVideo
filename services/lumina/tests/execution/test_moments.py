"""Where a clip's moments can be, and how they are ranked when no model is asked.

The placeholder this replaced made every moment the clip's whole length from wherever its line
started, so moments said seconds apart overlapped and played the same footage twice, and ranked
them on English keywords no Burmese line could contain.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import pytest

from lumina.intelligence import moments as m

#: The real model ranking, kept before `no_model` replaces it, for the tests that check it
#: against a fake model.
REAL_RANKER = m.ranked_by_model


def _lines(*spec: tuple[str, int, int]) -> list[dict[str, Any]]:
    return [{"text": t, "start_ms": s, "duration_ms": d} for t, s, d in spec]


def _talk(start: int, count: int, *, every: int = 2_500, text: str = "ပြောနေတာ") -> list:
    """`count` lines back to back from `start`: a run of continuous speech."""
    return [(f"{text} {i}", start + i * every, every - 200) for i in range(count)]


@pytest.fixture(autouse=True)
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test here reaches a real model, whatever keys the environment has."""

    async def none(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(m, "ranked_by_model", none)


def test_moments_start_and_end_on_lines_and_never_overlap() -> None:
    heard = m.said(_lines(*_talk(0, 30), *_talk(90_000, 12)))
    spans = m.spans(heard, target_ms=30_000)

    assert spans, "no moments in a minute and a half of speech"
    edges = {(x.start_ms, x.end_ms) for x in heard}
    starts = {a for a, _ in edges}
    ends = {b for _, b in edges}
    for span in spans:
        assert span.start_ms in starts and span.end_ms in ends, "a moment cut a line in half"
        assert span.length <= m.MAX_MS
    for a, b in pairwise(spans):
        assert a.end_ms <= b.start_ms, "two moments overlap"


def test_a_long_run_is_split_at_its_longest_pause() -> None:
    #: Twenty seconds of speech, a 1.2 s breath (not long enough to end the run), twenty more.
    first = _talk(0, 8)
    second = _talk(first[-1][1] + first[-1][2] + 1_200, 8)
    spans = m.spans(m.said(_lines(*first, *second)), target_ms=30_000)

    assert len(spans) == 2
    assert spans[0].end_ms == first[-1][1] + first[-1][2]


def test_no_moment_is_longer_than_the_clip() -> None:
    spans = m.spans(m.said(_lines(*_talk(0, 40))), target_ms=12_000)
    assert spans and all(s.length <= 12_000 for s in spans)


def test_burmese_without_full_stops_still_gives_several_moments() -> None:
    """The planner split on "." — Burmese ends sentences with "။", so a whole video was one."""
    heard = m.said(_lines(*_talk(0, 10), *_talk(40_000, 10), *_talk(80_000, 10)))
    assert len(m.spans(heard, target_ms=30_000)) >= 3


def test_dense_continuous_speech_outranks_a_sparse_stretch() -> None:
    dense = _talk(10_000, 6, every=2_000, text="ပြောနေတာအများကြီးပဲ")
    sparse = [("ဟုတ်", 60_000 + i * 3_000, 600) for i in range(5)]
    spans = m.spans(m.said(_lines(*dense, *sparse)), target_ms=30_000)
    ranked = sorted(m.measured(spans, 120_000), key=lambda x: -x["score"])

    assert ranked[0]["start_ms"] == 10_000
    assert all(x["reason"] for x in ranked), "a ranking with no reason looks like a verdict"
    assert all(1 <= x["score"] <= 99 for x in ranked)


async def test_find_returns_the_best_first_and_no_more_than_it_keeps() -> None:
    lines = _lines(*[x for k in range(12) for x in _talk(k * 40_000, 6)])
    found = await m.find(lines, language="my", target_ms=30_000, video_ms=480_000)

    assert 1 <= len(found) <= m.KEEP
    assert [x["score"] for x in found] == sorted((x["score"] for x in found), reverse=True)
    assert {"start_ms", "end_ms", "score", "line", "reason"} <= set(found[0])


class _Gemini:
    """Settings with a Gemini key, so the real ranker asks `_ask_gemini` — which each test
    replaces. Nothing leaves the machine."""

    gemini_api_key = "test"
    anthropic_api_key = None


async def test_a_model_s_ranking_is_used_and_its_bad_answers_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Numbers that are not candidates, and the same one twice, are ignored — not an error."""
    spans = m.spans(m.said(_lines(*_talk(0, 6), *_talk(60_000, 6))), target_ms=30_000)

    async def answer(prompt: str, suffix: str) -> m._Picks:
        return m._Picks(
            picks=[
                m._Pick(index=2, score=91, reason="A strong opinion."),
                m._Pick(index=2, score=10, reason="Again."),
                m._Pick(index=99, score=80, reason="Not a candidate."),
            ]
        )

    monkeypatch.setattr(m, "get_settings", _Gemini)
    monkeypatch.setattr(m, "_ask_gemini", answer)
    out = await REAL_RANKER(spans, "my")

    assert out is not None and len(out) == 1
    assert out[0]["start_ms"] == spans[1].start_ms
    assert (out[0]["score"], out[0]["reason"]) == (91, "A strong opinion.")


async def test_a_detected_language_is_ranked_rather_than_crashing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A clip whose spoken language is left to be detected arrives as "auto", which has no
    language pack. Looking one up crashed planning with a bare 500 — "That did not work"."""
    seen: list[str] = []

    async def answer(prompt: str, suffix: str) -> m._Picks:
        seen.append(suffix)
        return m._Picks(picks=[m._Pick(index=1, score=70, reason="Good.")])

    monkeypatch.setattr(m, "get_settings", _Gemini)
    monkeypatch.setattr(m, "_ask_gemini", answer)
    spans = m.spans(m.said(_lines(*_talk(0, 6))), target_ms=30_000)

    out = await REAL_RANKER(spans, "auto")
    assert out is not None and out[0]["reason"] == "Good."
    assert seen == [""], "asked without a language's prompting, as there is none for 'auto'"


async def test_a_model_that_fails_is_no_ranking_rather_than_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(prompt: str, suffix: str) -> m._Picks:
        raise RuntimeError("network")

    monkeypatch.setattr(m, "get_settings", _Gemini)
    monkeypatch.setattr(m, "_ask_gemini", broken)
    spans = m.spans(m.said(_lines(*_talk(0, 6), *_talk(60_000, 6))), target_ms=30_000)

    #: None, which `find` answers with the measured ranking (covered above).
    assert await REAL_RANKER(spans, "my") is None
