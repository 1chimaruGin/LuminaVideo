"""Two speakers heard as one line are made two lines — where a model reading the line says a new
speaker starts, cut at that character's own time, and only when the answer holds up."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lumina.intelligence import translate, turns
from lumina.platform import ai
from lumina.transcript.lines import GAP_MS, SHORTEST_TURN_MS

#: 9:48 of a drama (15 November): the customer's "…第二件重样的" and the seller's "放心", heard
#: by Paraformer as one line with no pause between them.
SAID = "我不希望在大院里看见第二件重样的放心。"
TIMES = [
    588_480, 588_620, 588_740, 588_840, 588_960, 589_080, 589_200, 589_320, 589_440,
    589_520, 589_620, 589_740, 589_860, 590_000, 590_160, 590_340, 590_720, 590_940,
]  # fmt: skip


def _line() -> dict[str, Any]:
    chars = ["我", "不", "希", "望", "在", "大", "院", "里", "看", "见", "第", "二", "件", "重"]
    chars += ["样", "的", "放", "心。"]
    words = [[c, t, t + 120] for c, t in zip(chars, TIMES, strict=True)]
    return {"text": SAID, "start_ms": 588_480, "duration_ms": 2_820, "words": words}


class _Reader:
    """A text engine that answers with `starts` for line 1, and keeps what it was asked."""

    name = "fake"

    def __init__(self, starts: list[str] | None = None, fail: Exception | None = None) -> None:
        self.starts = starts or []
        self.fail = fail
        self.asked: list[ai.Ask] = []

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        self.asked.append(ask)
        if self.fail is not None:
            raise self.fail
        found = [{"n": 1, "starts": self.starts}] if self.starts else []
        return ai.Answer(value=schema.model_validate({"lines": found}), model="fake-1")


@pytest.fixture
def reader(monkeypatch):
    def install(engine: _Reader | None) -> _Reader | None:
        monkeypatch.setattr(turns.ai, "text", lambda task, **kw: engine)
        return engine

    return install


async def test_a_reply_run_into_the_line_before_is_a_line_of_its_own(reader) -> None:
    engine = reader(_Reader(["放心"]))
    out = await turns.split([_line()], language="zh")

    assert [x["text"] for x in out] == ["我不希望在大院里看见第二件重样的", "放心。"]
    first, second = out
    assert second["start_ms"] == 590_720, "cut where the seller's first character starts"
    assert first["start_ms"] + first["duration_ms"] == 590_720 - GAP_MS
    assert second["start_ms"] + second["duration_ms"] == 588_480 + 2_820, "outer edge kept"
    assert second.get("turn") is True and "turn" not in first
    assert [w[0] for w in second["words"]] == ["放", "心。"]
    assert engine is not None and engine.asked[0].tier == "smart", "the fast tier missed it"


@pytest.mark.parametrize(
    "starts",
    [
        ["放松"],  # not in the line
        ["我不希望"],  # where the line already starts: nothing to cut
    ],
)
async def test_a_turn_that_cannot_be_placed_leaves_the_line_whole(reader, starts) -> None:
    reader(_Reader(starts))
    out = await turns.split([_line()], language="zh")
    assert [x["text"] for x in out] == [SAID]


async def test_where_a_turn_starts_is_the_models_to_say(reader) -> None:
    """Checked only that it quotes the line, on a character: which character is a reading of
    the scene, and the reading is what is asked for."""
    reader(_Reader(["样的放"]))
    out = await turns.split([_line()], language="zh")
    assert [x["text"] for x in out] == ["我不希望在大院里看见第二件重", "样的放心。"]


async def test_a_part_too_short_to_read_is_not_made(reader) -> None:
    line = _line()
    #: The last character said 100 ms before the line ends.
    line["words"][-1] = ["心。", 591_200, 591_300]
    line["words"][-2] = ["放", 591_200, 591_250]
    reader(_Reader(["放心"]))
    out = await turns.split([line], language="zh")
    assert SHORTEST_TURN_MS > 591_300 - 591_200
    assert [x["text"] for x in out] == [SAID]


async def test_without_a_text_engine_the_lines_are_as_heard(reader) -> None:
    reader(None)
    assert await turns.split([_line()], language="zh") == [_line()]


async def test_lines_with_no_timed_words_are_never_sent(reader) -> None:
    engine = reader(_Reader(["放心"]))
    line = {"text": SAID, "start_ms": 0, "duration_ms": 2_000}
    assert await turns.split([line], language="zh") == [line]
    assert engine is not None and engine.asked == []


async def test_an_engine_briefly_unavailable_keeps_the_lines(reader) -> None:
    reader(_Reader(fail=httpx.ConnectError("down")))
    assert await turns.split([_line()], language="zh") == [_line()]


@pytest.mark.parametrize("status", [401, 403, 429])
async def test_an_engine_that_refuses_keeps_the_lines(reader, status: int) -> None:
    """A rejected key or a spent quota failed the whole transcribe step on 19 November, over
    a split the lines can do without."""
    refused = httpx.HTTPStatusError(
        "no",
        request=httpx.Request("POST", "https://example.invalid"),
        response=httpx.Response(status, text="API key not valid. PerDay"),
    )
    reader(_Reader(fail=refused))
    assert await turns.split([_line()], language="zh") == [_line()]


async def test_a_failure_trying_again_cannot_fix_is_raised(reader) -> None:
    reader(_Reader(fail=ValueError("a bug of ours")))
    with pytest.raises(ValueError):
        await turns.split([_line()], language="zh")


# ── Translation never joins across a turn ──────────────────────────────────────────────────


def test_a_join_into_a_new_speakers_line_is_refused() -> None:
    windows = [(588_480, 590_640), (590_720, 591_300)]
    out = ["ဒုတိယတစ်ထည် မမြင်ချင်ဘူး၊ စိတ်ချပါ။", ""]

    runs, refused = translate._runs(out, windows, "my", turns=[False, True])
    assert runs == [] and refused == [0, 1], "asked again line by line"

    runs, refused = translate._runs(out, windows, "my")
    assert runs == [[0, 1]] and refused == [], "the same join, with no turn marked, stands"


def test_a_new_speakers_line_is_shown_as_one() -> None:
    asked = translate._ask_text(
        ["我不希望在大院里看见第二件重样的", "放心。"],
        source="zh",
        target="my",
        keep=(),
        insist=None,
        whole=False,
        windows=[(588_480, 590_640), (590_720, 591_300)],
        turns=[False, True],
    )
    assert f"2. [590.7 to 591.3 s] {translate.NEW_SPEAKER} 放心。" in asked
    assert "1. [588.5 to 590.6 s] 我不希望" in asked
    assert translate._TIMED.sub("", f"[590.7 to 591.3 s] {translate.NEW_SPEAKER} စိတ်ချပါ") == (
        "စိတ်ချပါ"
    )
