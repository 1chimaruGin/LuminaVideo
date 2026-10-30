"""Moving on from a spent engine (`platform.ai.fallback`): only when `AI_FALLBACK` is on, only
for a spent quota, and remembering the spent engine until its limit lifts."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from lumina.config import get_settings
from lumina.intelligence import translate
from lumina.platform import ai, failures
from lumina.platform.ai import limits, registry
from lumina.platform.ai.fallback import Fallback
from lumina.platform.ai.kinds import Answer, Ask

ASK = Ask(parts=["hello"])

#: Gemini's own wording when a free key's daily allowance is gone (30 Oct 2026).
SPENT = (
    "429 RESOURCE_EXHAUSTED. You exceeded your current quota. Quota exceeded for metric: "
    "generate_content_free_tier_requests, quotaId: GenerateRequestsPerDayPerProjectPerModel. "
    "Please retry in 8h48m23.9s. 'retryDelay': '31703s'"
)


def _error(status: int, message: str) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.invalid")
    return httpx.HTTPStatusError(
        message, request=request, response=httpx.Response(status, request=request)
    )


class _Reply(BaseModel):
    said: str


class _Engine:
    def __init__(self, name: str, fails: Exception | None = None) -> None:
        self.name = name
        self.needs: frozenset[Any] = frozenset({"images"})
        self.fails = fails
        self.asked = 0

    async def structured(self, ask: Ask, schema: type[_Reply]) -> Answer[_Reply]:
        self.asked += 1
        if self.fails:
            raise self.fails
        return Answer(value=schema(said=self.name), model=self.name)

    async def text(self, ask: Ask) -> Answer[str]:
        self.asked += 1
        if self.fails:
            raise self.fails
        return Answer(value=self.name, model=self.name)


@pytest.fixture
def engines(monkeypatch: pytest.MonkeyPatch):
    """Gemini then Claude, as the "translate" order has them; fallback on unless a test says."""
    monkeypatch.setattr(limits, "_resting", {})
    monkeypatch.setattr(get_settings(), "ai_fallback", True, raising=False)

    def install(**by_name: _Engine) -> None:
        monkeypatch.setattr(registry, "text_engines", lambda: by_name)

    return install


def test_off_by_default_the_first_engine_is_the_only_one(engines, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "ai_fallback", False, raising=False)
    gemini, claude = _Engine("gemini"), _Engine("claude")
    engines(gemini=gemini, claude=claude)
    assert ai.text("translate") is gemini


async def test_a_spent_engine_hands_over_to_the_next_and_is_left_alone(engines) -> None:
    gemini, claude = _Engine("gemini", _error(429, SPENT)), _Engine("claude")
    engines(gemini=gemini, claude=claude)
    model = ai.text("translate")
    assert isinstance(model, Fallback)

    first = await model.structured(ASK, _Reply)
    assert first.value is not None and first.value.said == "claude"
    assert limits.resting("gemini"), "spent until the time Gemini named"

    again = ai.text("translate")
    assert again is not None and again.name == "claude", "the next request starts at Claude"
    await again.text(ASK)
    assert gemini.asked == 1, "a spent engine is not asked again before its limit lifts"


async def test_a_rate_limit_is_not_spent_and_is_not_passed_on(engines) -> None:
    """Busy passes in seconds: the job is retried on the same engine, not moved to a paid one."""
    gemini, claude = _Engine("gemini", _error(429, "429 Too Many Requests")), _Engine("claude")
    engines(gemini=gemini, claude=claude)
    model = ai.text("translate")
    assert model is not None
    with pytest.raises(httpx.HTTPStatusError):
        await model.text(ASK)
    assert claude.asked == 0
    assert not limits.resting("gemini")


async def test_any_other_error_is_the_callers(engines) -> None:
    gemini, claude = _Engine("gemini", ValueError("bad input")), _Engine("claude")
    engines(gemini=gemini, claude=claude)
    model = ai.text("translate")
    assert model is not None
    with pytest.raises(ValueError):
        await model.text(ASK)
    assert claude.asked == 0


async def test_when_every_engine_is_spent_the_last_ones_error_is_raised(engines) -> None:
    last = _error(400, "Your credit balance is too low to access the Anthropic API.")
    engines(gemini=_Engine("gemini", _error(429, SPENT)), claude=_Engine("claude", last))
    model = ai.text("translate")
    assert model is not None
    with pytest.raises(httpx.HTTPStatusError) as raised:
        await model.text(ASK)
    assert raised.value is last
    assert failures.public(raised.value).startswith("The AI service has reached its usage limit")


def test_one_engine_is_handed_back_as_it_is(engines) -> None:
    gemini = _Engine("gemini")
    engines(gemini=gemini)
    assert ai.text("translate") is gemini


def test_translation_goes_through_every_engine(engines) -> None:
    engines(gemini=_Engine("gemini"), claude=_Engine("claude"))
    chosen = translate.translator()
    assert isinstance(chosen, translate.ModelTranslator)
    assert isinstance(chosen.engine, Fallback)


@pytest.mark.parametrize(
    ("message", "seconds"),
    [
        ("... 'retryDelay': '31703s' ...", 31703.0),
        ("Please retry in 8h48m23.9s.", 8 * 3600 + 48 * 60 + 23.9),
        ("Please retry in 45s.", 45.0),
        ("exceeded its monthly spending cap", limits.DEFAULT_REST_S),
    ],
)
def test_the_rest_is_what_the_provider_names(message: str, seconds: float) -> None:
    assert limits.rest_after(_error(429, message)) == pytest.approx(seconds)
