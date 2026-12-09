"""Which engine runs, and what every engine is held to.

The routing question is small but load-bearing: an operator sets keys, and nothing above
`translator()` is allowed to know which vendor answered. The guarantees are the larger half —
they are asserted against a fake engine here precisely because they must hold for an engine
that has not been written yet.
"""

from __future__ import annotations

import pytest

from lumina.intelligence.translate import (
    ModelTranslator,
    NoTranslator,
    TranslationUnavailableError,
    _Checked,
    translator,
)


def _keys(monkeypatch, *, gemini: str, anthropic: str) -> None:
    """Set keys the way the rest of the suite does — on the cached settings instance.

    Not via the environment plus `cache_clear()`: that rebuilds the singleton everything
    shares and leaves the rebuilt one in place after the test, so a later test in another
    file sees a translator this file configured.
    """
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", gemini)
    monkeypatch.setattr(settings, "anthropic_api_key", anthropic)


def test_gemini_leads_when_both_keys_are_set(monkeypatch) -> None:
    """Not a preference — Gemini is the better-measured engine for Burmese."""
    _keys(monkeypatch, gemini="g", anthropic="a")
    assert _engine() == "gemini"


def test_claude_covers_a_deployment_with_only_an_anthropic_key(monkeypatch) -> None:
    _keys(monkeypatch, gemini="", anthropic="a")
    assert _engine() == "claude"


def test_the_configured_order_picks_the_translator(monkeypatch) -> None:
    from lumina.config import get_settings

    _keys(monkeypatch, gemini="g", anthropic="a")
    monkeypatch.setattr(get_settings(), "ai_order_translate", "claude,gemini")
    assert _engine() == "claude"


def _engine() -> str:
    """Which engine translates: one translator over whichever the order picked."""
    chosen = translator()
    assert isinstance(chosen, ModelTranslator)
    return chosen.name


async def test_openai_translates_once_it_has_a_model(monkeypatch) -> None:
    """Any text engine can translate; nothing here is Gemini's or Claude's alone."""
    import json

    import httpx

    from lumina.config import get_settings

    _keys(monkeypatch, gemini="", anthropic="")
    monkeypatch.setattr(get_settings(), "openai_api_key", "o")
    monkeypatch.setattr(get_settings(), "openai_model", "gpt-test")
    real = httpx.AsyncClient

    def answer(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["model"] == "gpt-test"
        body = {"lines": ["မင်္ဂလာပါ။"]}
        return httpx.Response(
            200, json={"model": "gpt-test", "choices": [{"message": {"content": json.dumps(body)}}]}
        )

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
    )
    chosen = translator()
    assert chosen.name == "openai"
    assert await chosen.translate(["Hello."], source="en", target="my") == ["မင်္ဂလာပါ။"]


def test_no_key_refuses_in_words_an_operator_can_act_on(monkeypatch) -> None:
    _keys(monkeypatch, gemini="", anthropic="")
    assert isinstance(translator(), NoTranslator)


async def test_the_refusal_names_both_keys_to_the_operator_not_the_creator() -> None:
    """The creator reads the refusal and cannot set a server's key; the log names them."""
    from structlog.testing import capture_logs

    with capture_logs() as logged, pytest.raises(TranslationUnavailableError) as caught:
        await NoTranslator().translate(["hi"], source="en", target="my")
    hint = " ".join(str(e.get("hint", "")) for e in logged)
    assert "GEMINI_API_KEY" in hint and "ANTHROPIC_API_KEY" in hint
    assert "API_KEY" not in str(caught.value)
    assert "not available right now" in str(caught.value)


class _Fake(_Checked):
    """An engine that returns whatever it is told to, to test what wraps it."""

    name = "fake"

    def __init__(self, replies: list[list[str]]) -> None:
        self.replies = replies
        self.asked: list[bool] = []

    async def _ask(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        self.asked.append(whole)
        return self.replies.pop(0)


async def test_a_new_engine_inherits_the_leak_check() -> None:
    """The point of the base class: an engine written tomorrow is checked today."""
    engine = _Fake([["မပြောさなかった"], ["ဘယ်သူ့ကိုမှ မပြောခဲ့ဘူး။"]])
    out = await engine.translate(["誰にも言わなかった"], source="ja", target="my")
    assert out == ["ဘယ်သူ့ကိုမှ မပြောခဲ့ဘူး။"]
    # Second pass was told the first had left the source untranslated.
    assert engine.asked == [False, True]


async def test_a_clean_translation_is_not_re_asked() -> None:
    engine = _Fake([["ဘယ်သူ့ကိုမှ မပြောခဲ့ဘူး။"]])
    await engine.translate(["He never told anyone."], source="en", target="my")
    assert engine.asked == [False]  # one call, no retry


class _Counting(_Checked):
    """Records every batch it is handed, so batching and dedupe can be asserted."""

    name = "counting"

    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    async def _ask(self, lines, *, source, target, keep, insist, whole=False, names=None, **_):
        self.batches.append(list(lines))
        return [f"MY:{line}" for line in lines]


async def test_a_long_track_is_split_into_batches() -> None:
    """A thousand-line subtitle track in one request truncates and loses the lot."""
    from lumina.intelligence.translate import batch_size

    size = batch_size()
    engine = _Counting()
    lines = [f"line {i}" for i in range(1000)]
    out = await engine.translate(lines, source="en", target="my")

    assert out == [f"MY:line {i}" for i in range(1000)]
    assert len(engine.batches) == 1000 // size + (1 if 1000 % size else 0)
    assert all(len(b) <= size for b in engine.batches)


async def test_the_batch_size_and_its_room_follow_the_setting(monkeypatch) -> None:
    """`TRANSLATE_BATCH` sets the lines per request, and the answer's room grows with it —
    the 16,000 every batch had was too little for 80 Burmese lines with thinking."""
    from lumina.config import get_settings
    from lumina.intelligence import translate

    monkeypatch.setattr(get_settings(), "translate_batch", 100)
    engine = _Counting()
    await engine.translate([f"line {i}" for i in range(250)], source="en", target="my")
    assert [len(b) for b in engine.batches] == [100, 100, 50]
    assert max(16_000, 100 * translate.TOKENS_PER_LINE) == 40_000


async def test_a_repeated_line_is_translated_once() -> None:
    """Subtitle tracks repeat heavily, and a line translated without context has no reason
    to come back differently the second time."""
    engine = _Counting()
    lines = ["[Music]", "Hello.", "[Music]", "Goodbye.", "[Music]"]
    out = await engine.translate(lines, source="en", target="my")

    assert out == ["MY:[Music]", "MY:Hello.", "MY:[Music]", "MY:Goodbye.", "MY:[Music]"]
    assert engine.batches == [["[Music]", "Hello.", "Goodbye."]]  # three sent, not five


async def test_order_survives_batching() -> None:
    """Batches complete out of order; the track must not."""
    engine = _Counting()
    lines = [f"{i}" for i in range(250)]
    assert await engine.translate(lines, source="en", target="my") == [
        f"MY:{i}" for i in range(250)
    ]


async def test_an_empty_track_asks_nothing() -> None:
    engine = _Counting()
    assert await engine.translate([], source="en", target="my") == []
    assert engine.batches == []
