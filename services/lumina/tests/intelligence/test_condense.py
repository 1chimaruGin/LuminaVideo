"""Long lines are tightened in batches, with room for the answer, streamed.

Asked in one call at the default 4,000 tokens, a recap's Burmese passages were cut off
mid-string: the JSON could not be read and every passage stayed as long as it was — on 1 and 2
November, the recap's last check on length did nothing at all.
"""

from __future__ import annotations

from lumina.intelligence import translate
from lumina.platform import ai


class _Shortener:
    """A text engine that halves every line it is asked to tighten, and keeps what it was asked."""

    name = "fake"

    def __init__(self) -> None:
        self.asks: list[ai.Ask] = []

    async def structured(self, ask, schema):
        self.asks.append(ask)
        listed = ask.parts[0].split("\n\n", 1)[1].splitlines()
        lines = [row.split("] ", 1)[1] for row in listed]
        return ai.Answer(value=schema(lines=[line[: len(line) // 2] for line in lines]), model="x")


async def test_long_lines_are_tightened_in_batches_with_room_streamed(monkeypatch) -> None:
    engine = _Shortener()
    monkeypatch.setattr(translate.ai, "text", lambda task="write", **_: engine)
    lines = [f"Passage {i}: " + "ဒီကောင်က အစီး ၂၀ လုံး ယူမယ် ဆိုပြီး ပြောလိုက်တယ်။ " * 8 for i in range(45)]

    out = await translate.condense(lines, [100] * len(lines), language="my")

    assert len(engine.asks) == 3, "45 lines in batches of 20"
    assert all(a.max_tokens == translate.CONDENSE_TOKENS >= 16_000 for a in engine.asks)
    assert all(a.stream for a in engine.asks)
    assert out == [line[: len(line) // 2] for line in lines], "in order, every batch kept"


async def test_a_batch_that_comes_back_unusable_leaves_only_its_own_lines(monkeypatch) -> None:
    engine = _Shortener()
    calls = 0

    async def flaky(ask, schema):
        nonlocal calls
        calls += 1
        if calls == 2:
            return ai.Answer(value=None, model="x")
        return await _Shortener.structured(engine, ask, schema)

    monkeypatch.setattr(engine, "structured", flaky)
    monkeypatch.setattr(translate.ai, "text", lambda task="write", **_: engine)
    monkeypatch.setattr(translate, "lanes", lambda: 1)
    lines = [f"Passage {i}: " + "ဒီကောင် ပြောလိုက်တယ်။ " * 8 for i in range(40)]

    out = await translate.condense(lines, [50] * len(lines), language="my")

    assert out[20:] == lines[20:], "the second batch stays as it was"
    assert all(len(a) < len(b) for a, b in zip(out[:20], lines[:20], strict=True))
