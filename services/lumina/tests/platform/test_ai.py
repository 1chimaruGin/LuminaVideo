"""One structure for every AI vendor: what each engine is sent, and which engine is picked."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from lumina.config import get_settings
from lumina.platform import ai, failures
from lumina.platform.ai import order
from lumina.platform.ai.vendors import google
from lumina.platform.ai.vendors.anthropic import Claude
from lumina.platform.ai.vendors.google import Gemini
from lumina.platform.ai.vendors.openai import GPT


class Picks(BaseModel):
    picks: list[int]


def _keys(
    monkeypatch,
    *,
    anthropic_key: str = "",
    gemini_key: str = "",
    openai_key: str = "",
    openai_model: str = "",
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", anthropic_key, raising=False)
    monkeypatch.setattr(settings, "gemini_api_key", gemini_key, raising=False)
    monkeypatch.setattr(settings, "openai_api_key", openai_key, raising=False)
    monkeypatch.setattr(settings, "openai_model", openai_model, raising=False)


def _order(monkeypatch, **orders: str) -> None:
    for name, value in orders.items():
        monkeypatch.setattr(get_settings(), name, value, raising=False)


def _claude(monkeypatch, answer: Any = None) -> dict[str, Any]:
    """A Claude that records what it was sent and answers `answer`."""
    seen: dict[str, Any] = {}

    class Messages:
        async def parse(self, **kw):
            seen.update(kw, call="parse")
            return SimpleNamespace(parsed_output=answer, stop_reason="end_turn")

        async def create(self, **kw):
            seen.update(kw, call="create")
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text=answer)], stop_reason="end_turn"
            )

    class Client:
        def __init__(self, **_kw):
            self.messages = Messages()

    monkeypatch.setattr(anthropic, "AsyncAnthropic", Client)
    return seen


def _gemini(
    monkeypatch, *, parsed: Any = None, stream: list[Any] | None = None, finish: str = "STOP"
) -> dict[str, Any]:
    """A Gemini that records what it was sent. `stream` is a list of answers, each a list of
    text pieces or an exception, one per call. `finish` is why it stopped, given on the whole
    answer and on a stream's last piece, as Gemini gives it."""
    seen: dict[str, Any] = {"calls": 0}
    ended = [SimpleNamespace(finish_reason=SimpleNamespace(name=finish))]

    async def generate_content(**kw):
        seen.update(kw)
        return SimpleNamespace(
            parsed=parsed, text=parsed, model_version="gemini-test-001", candidates=ended
        )

    async def generate_content_stream(**kw):
        seen.update(kw)
        seen["calls"] += 1
        answer = (stream or [])[seen["calls"] - 1]
        if isinstance(answer, Exception):
            raise answer

        async def pieces():
            for i, text in enumerate(answer):
                last = i == len(answer) - 1
                yield SimpleNamespace(
                    text=text, model_version="gemini-test-001", candidates=ended if last else []
                )

        return pieces()

    fake = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(
                generate_content=generate_content, generate_content_stream=generate_content_stream
            )
        )
    )
    monkeypatch.setattr(google, "client", lambda *_a, **_k: fake)
    return seen


def _openai(monkeypatch, status: int, body: dict[str, Any] | str) -> list[dict[str, Any]]:
    """OpenAI's chat endpoint, answering `body` with `status`; records each request."""
    sent: list[dict[str, Any]] = []
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append({"url": str(request.url), **json.loads(request.content)})
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    return sent


# ------------------------------------------------------------------------------------ order


def test_built_in_orders_are_what_each_task_was_measured_with(monkeypatch) -> None:
    assert order.order("write") == ("claude", "gemini", "openai")
    assert order.order("translate") == ("gemini", "claude", "openai")
    assert order.order("rank") == ("gemini", "claude", "openai")
    assert order.order("recap") == ("gemini", "claude", "openai")


def test_a_recap_order_changes_recaps_and_nothing_else(monkeypatch) -> None:
    _order(monkeypatch, ai_order_recap="gemini, openai")
    assert order.order("recap") == ("gemini", "openai")
    assert order.order("write") == ("claude", "gemini", "openai")


def test_unset_a_recap_follows_the_write_order_it_used_to_share(monkeypatch) -> None:
    """A server that chose its recap engine through `AI_ORDER_WRITE` keeps that engine."""
    _order(monkeypatch, ai_order="openai", ai_order_write="gemini")
    assert order.order("recap") == ("gemini",)
    _order(monkeypatch, ai_order_recap="claude")
    assert order.order("recap") == ("claude",)
    assert order.order("write") == ("gemini",)


def test_with_neither_set_a_recap_takes_the_server_order(monkeypatch) -> None:
    _order(monkeypatch, ai_order="openai, gemini")
    assert order.order("recap") == ("openai", "gemini")


def test_a_language_pack_list_wins_over_the_server_order(monkeypatch) -> None:
    _order(monkeypatch, ai_order="openai,gemini")
    assert order.order("speech", pack=("gemini", "openai")) == ("gemini", "openai")


def test_the_server_order_replaces_the_text_defaults(monkeypatch) -> None:
    _order(monkeypatch, ai_order=" OpenAI , claude ")
    assert order.order("write") == ("openai", "claude")
    assert order.order("translate") == ("openai", "claude")


def test_a_task_order_wins_over_everything(monkeypatch) -> None:
    _order(monkeypatch, ai_order="openai", ai_order_translate="claude", ai_order_speech="openai")
    assert order.order("translate") == ("claude",)
    assert order.order("speech", pack=("gemini",)) == ("openai",)


# ---------------------------------------------------------------------------------- picking


def test_writing_prefers_claude_and_falls_back_to_gemini(monkeypatch) -> None:
    _keys(monkeypatch, anthropic_key="a", gemini_key="g")
    assert isinstance(ai.text(), Claude)
    _keys(monkeypatch, gemini_key="g")
    assert isinstance(ai.text(), Gemini)


def test_translation_prefers_gemini(monkeypatch) -> None:
    _keys(monkeypatch, anthropic_key="a", gemini_key="g")
    assert isinstance(ai.text("translate"), Gemini)


def test_configuration_changes_the_engine(monkeypatch) -> None:
    _keys(monkeypatch, anthropic_key="a", gemini_key="g")
    _order(monkeypatch, ai_order_write="gemini,claude")
    assert isinstance(ai.text("write"), Gemini)


def test_only_narrows_the_choice(monkeypatch) -> None:
    _keys(monkeypatch, anthropic_key="a")
    assert ai.text("translate", only=("gemini",)) is None


def test_with_no_key_there_is_no_model(monkeypatch) -> None:
    _keys(monkeypatch)
    assert ai.text() is None
    assert ai.available() is False


def test_an_openai_key_alone_is_not_a_text_engine(monkeypatch) -> None:
    """The key may be there for speech; text waits until a model is named."""
    _keys(monkeypatch, openai_key="o")
    assert ai.text() is None
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    assert isinstance(ai.text(), GPT)


# ----------------------------------------------------------------------------------- Claude


async def test_claude_caches_the_stable_blocks_and_nothing_after(monkeypatch) -> None:
    _keys(monkeypatch, anthropic_key="a")
    seen = _claude(monkeypatch, Picks(picks=[1]))
    ask = ai.Ask(parts=["rank these"], system=["same for all", "per language"], cached=1)
    out = await Claude().structured(ask, Picks)
    assert out.value == Picks(picks=[1])
    assert seen["call"] == "parse" and seen["output_format"] is Picks
    assert seen["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in seen["system"][1]
    assert seen["messages"] == [{"role": "user", "content": "rank these"}]
    assert "thinking" not in seen


async def test_claude_tier_think_and_pictures(monkeypatch) -> None:
    settings = get_settings()
    _keys(monkeypatch, anthropic_key="a")
    seen = _claude(monkeypatch, Picks(picks=[0]))
    ask = ai.Ask(parts=["Picture 0:", ai.Image(b"\xff\xd8jpeg"), "which?"], tier="fast", think=True)
    await Claude().structured(ask, Picks)
    assert seen["model"] == settings.fast_model
    assert seen["thinking"] == {"type": "adaptive"}
    assert "system" not in seen
    blocks = seen["messages"][0]["content"]
    assert [b["type"] for b in blocks] == ["text", "image", "text"]
    assert blocks[1]["source"]["media_type"] == "image/jpeg"


async def test_claude_says_when_it_ran_out_of_room(monkeypatch) -> None:
    """Thinking until the limit with no answer, or an answer stopped mid-JSON: both are "ask
    for less", never an empty answer read as a refusal (15 November)."""
    _keys(monkeypatch, anthropic_key="a")

    async def all_thinking(self, **kw):
        return SimpleNamespace(parsed_output=None, stop_reason="max_tokens")

    _claude(monkeypatch)
    monkeypatch.setattr(
        anthropic.AsyncAnthropic(api_key="a").messages.__class__, "parse", all_thinking
    )
    out = await Claude().structured(ai.Ask(parts=["translate"]), Picks)
    assert out.value is None and out.cut_off

    async def stopped_mid_json(self, **kw):
        return Picks.model_validate_json('{"picks": [1, 2')

    monkeypatch.setattr(
        anthropic.AsyncAnthropic(api_key="a").messages.__class__, "parse", stopped_mid_json
    )
    out = await Claude().structured(ai.Ask(parts=["translate"]), Picks)
    assert out.value is None and out.cut_off

    _claude(monkeypatch, Picks(picks=[1]))
    assert not (await Claude().structured(ai.Ask(parts=["translate"]), Picks)).cut_off


async def test_claude_text(monkeypatch) -> None:
    _keys(monkeypatch, anthropic_key="a")
    seen = _claude(monkeypatch, "Shorter line.")
    out = await Claude().text(ai.Ask(parts=["shorten"], max_tokens=1_000))
    assert out.value == "Shorter line."
    assert seen["call"] == "create" and seen["max_tokens"] == 1_000


# ----------------------------------------------------------------------------------- Gemini


async def test_gemini_structured_config(monkeypatch) -> None:
    _keys(monkeypatch, gemini_key="g")
    seen = _gemini(monkeypatch, parsed=Picks(picks=[2]))
    ask = ai.Ask(parts=["rank these"], system=["a", "", "b"], temperature=0.0)
    out = await Gemini().structured(ask, Picks)
    assert out.value == Picks(picks=[2])
    assert out.model == "gemini-test-001"
    config = seen["config"]
    assert config.system_instruction == ["a", "b"]
    assert config.response_schema is Picks
    assert config.response_mime_type == "application/json"
    assert config.temperature == 0.0
    assert config.automatic_function_calling.disable is True
    assert seen["contents"] == "rank these"


async def test_gemini_answer_of_the_wrong_shape_is_none(monkeypatch) -> None:
    _keys(monkeypatch, gemini_key="g")
    _gemini(monkeypatch, parsed={"picks": "not a model"})
    out = await Gemini().structured(ai.Ask(parts=["x"]), Picks)
    assert out.value is None


async def test_gemini_streams_pieces_into_one_answer(monkeypatch) -> None:
    _keys(monkeypatch, gemini_key="g")
    _gemini(monkeypatch, stream=[['{"picks": [', "3]}"]])
    out = await Gemini().structured(ai.Ask(parts=["x"], stream=True), Picks)
    assert out.value == Picks(picks=[3])


async def test_gemini_stream_is_asked_again_once_after_a_stall(monkeypatch) -> None:
    _keys(monkeypatch, gemini_key="g")
    seen = _gemini(monkeypatch, stream=[httpx.ReadTimeout("stalled"), ['{"picks": [4]}']])
    out = await Gemini().structured(ai.Ask(parts=["x"], stream=True), Picks)
    assert out.value == Picks(picks=[4])
    assert seen["calls"] == 2


async def test_two_stalls_reach_the_caller(monkeypatch) -> None:
    _keys(monkeypatch, gemini_key="g")
    _gemini(monkeypatch, stream=[httpx.ReadTimeout("a"), httpx.ReadTimeout("b")])
    with pytest.raises(httpx.TransportError):
        await Gemini().structured(ai.Ask(parts=["x"], stream=True), Picks)


@pytest.mark.parametrize("pieces", [[], [""], ['{"picks": ']])
async def test_an_empty_or_cut_off_stream_is_none(monkeypatch, pieces: list[str]) -> None:
    _keys(monkeypatch, gemini_key="g")
    _gemini(monkeypatch, stream=[pieces])
    out = await Gemini().structured(ai.Ask(parts=["x"], stream=True), Picks)
    assert out.value is None


async def test_gemini_says_when_it_ran_out_of_room(monkeypatch) -> None:
    """Streamed or whole, an answer stopped at `MAX_TOKENS` says so, as Claude's does: the
    translator then asks for half as many lines instead of reading it as nothing."""
    _keys(monkeypatch, gemini_key="g")
    _gemini(monkeypatch, stream=[['{"picks": [1, ', "2"]], finish="MAX_TOKENS")
    out = await Gemini().structured(ai.Ask(parts=["x"], stream=True), Picks)
    assert out.value is None and out.cut_off

    _gemini(monkeypatch, parsed=None, finish="MAX_TOKENS")
    assert (await Gemini().structured(ai.Ask(parts=["x"]), Picks)).cut_off

    _gemini(monkeypatch, stream=[['{"picks": [1]}']])
    out = await Gemini().structured(ai.Ask(parts=["x"], stream=True), Picks)
    assert out.value == Picks(picks=[1]) and not out.cut_off


async def test_gemini_pictures_go_as_parts(monkeypatch) -> None:
    _keys(monkeypatch, gemini_key="g")
    seen = _gemini(monkeypatch, parsed=Picks(picks=[0]))
    await Gemini().structured(ai.Ask(parts=["Picture 0:", ai.Image(b"jpeg")]), Picks)
    contents = seen["contents"]
    assert contents[0].text == "Picture 0:"
    assert contents[1].inline_data.mime_type == "image/jpeg"


# ----------------------------------------------------------------------------------- OpenAI


def _chat(content: str, finish: str = "stop") -> dict[str, Any]:
    return {
        "model": "gpt-test-2026",
        "choices": [{"message": {"content": content}, "finish_reason": finish}],
    }


async def test_openai_structured_request_and_answer(monkeypatch) -> None:
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    monkeypatch.setattr(get_settings(), "openai_fast_model", "gpt-test-mini", raising=False)
    sent = _openai(monkeypatch, 200, _chat('{"picks": [5]}'))
    ask = ai.Ask(
        parts=["Picture 0:", ai.Image(b"jpeg"), "which?"],
        system=["a", "b"],
        tier="fast",
        temperature=0.0,
        max_tokens=900,
    )
    out = await GPT().structured(ask, Picks)
    assert out.value == Picks(picks=[5])
    assert out.model == "gpt-test-2026"
    request = sent[0]
    assert request["url"].endswith("/v1/chat/completions")
    assert request["model"] == "gpt-test-mini"
    assert request["max_completion_tokens"] == 900
    assert "temperature" not in request, "reasoning models refuse one"
    assert request["messages"][0] == {"role": "system", "content": "a\n\nb"}
    parts = request["messages"][1]["content"]
    assert [p["type"] for p in parts] == ["text", "image_url", "text"]
    assert parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    schema = request["response_format"]["json_schema"]
    assert schema["name"] == "Picks" and schema["schema"]["properties"]["picks"]


async def test_openai_answer_of_the_wrong_shape_is_none(monkeypatch) -> None:
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    _openai(monkeypatch, 200, _chat("not json"))
    out = await GPT().structured(ai.Ask(parts=["x"]), Picks)
    assert out.value is None


async def test_openai_says_when_it_ran_out_of_room(monkeypatch) -> None:
    """`finish_reason: length` — stopped at `max_completion_tokens`, reasoning included."""
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    _openai(monkeypatch, 200, _chat('{"picks": [1, ', finish="length"))
    out = await GPT().structured(ai.Ask(parts=["x"]), Picks)
    assert out.value is None and out.cut_off


async def test_an_openai_answer_that_finished_is_not_cut_off(monkeypatch) -> None:
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    _openai(monkeypatch, 200, _chat('{"picks": [1]}'))
    out = await GPT().structured(ai.Ask(parts=["x"]), Picks)
    assert out.value == Picks(picks=[1]) and not out.cut_off


async def test_openai_text(monkeypatch) -> None:
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    sent = _openai(monkeypatch, 200, _chat("Shorter line."))
    out = await GPT().text(ai.Ask(parts=["shorten"]))
    assert out.value == "Shorter line."
    assert sent[0]["model"] == "gpt-test"
    assert sent[0]["messages"] == [{"role": "user", "content": "shorten"}]


async def test_an_openai_account_out_of_credit_is_said_so(monkeypatch) -> None:
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    _openai(monkeypatch, 429, '{"error": {"code": "insufficient_quota"}}')
    with pytest.raises(httpx.HTTPStatusError) as caught:
        await GPT().text(ai.Ask(parts=["x"]))
    status, sentence, _ = failures.explain(caught.value)
    assert status == 503 and "usage limit" in sentence
    assert failures.transient(caught.value) is False


async def test_a_busy_openai_is_tried_again_later(monkeypatch) -> None:
    _keys(monkeypatch, openai_key="o", openai_model="gpt-test")
    _openai(monkeypatch, 429, '{"error": {"code": "rate_limit_exceeded"}}')
    with pytest.raises(httpx.HTTPStatusError) as caught:
        await GPT().text(ai.Ask(parts=["x"]))
    assert "busy" in failures.explain(caught.value)[1]
    assert failures.transient(caught.value) is True
