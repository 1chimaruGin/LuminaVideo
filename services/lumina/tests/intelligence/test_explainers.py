"""Explainers: facts found with Google Search first, then written from those alone."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from lumina.config import get_settings
from lumina.intelligence import explainers


def _found(text: str, sites: list[str]) -> Any:
    chunks = [SimpleNamespace(web=SimpleNamespace(title=t, uri="https://x")) for t in sites]
    meta = SimpleNamespace(grounding_chunks=chunks)
    return SimpleNamespace(text=text, candidates=[SimpleNamespace(grounding_metadata=meta)])


class _Client:
    """Gemini, answering the research calls and then the writing call in turn."""

    def __init__(self, answers: list[Any]) -> None:
        self.answers = answers
        self.asked: list[dict[str, Any]] = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._answer))

    async def _answer(self, **kwargs: Any) -> Any:
        self.asked.append(kwargs)
        return self.answers.pop(0)


def _use(monkeypatch: pytest.MonkeyPatch, client: _Client) -> None:
    from lumina.platform.ai.vendors import google

    monkeypatch.setattr(get_settings(), "gemini_api_key", "g")
    monkeypatch.setattr(google, "client", lambda *_: client)


def _written(lines: int) -> Any:
    out = explainers._Written(
        title="တွင်းနက်",
        lines=[explainers.Line(say=f"line {i}", shot=f"shot {i}") for i in range(lines)],
    )
    return SimpleNamespace(parsed=out)


async def test_it_is_written_from_what_was_found_with_where(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client(
        [
            _found("Earth would be 9 mm.", ["nasa.gov", "wikipedia.org", "nasa.gov", "reddit.com"]),
            _written(4),
        ]
    )
    _use(monkeypatch, client)
    out = await explainers.write("How big is a black hole?", "space", "my")
    assert out.sources == ["nasa.gov", "wikipedia.org"], "each site once, and no forums"
    assert [x.say for x in out.lines] == ["line 0", "line 1", "line 2", "line 3"]
    assert out.lines[0].shot.startswith("shot 0") and "no dialogue" in out.lines[0].shot
    research, write = client.asked
    assert research["config"].tools, "the research searches"
    assert "Earth would be 9 mm." in write["contents"], "the writing is given the facts"


async def test_a_present_day_figure_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, _Client([_found("REFUSED: a living person.", [])]))
    out = await explainers.write("someone alive", "generals", "my")
    assert out.refused == "a living person." and not out.lines


async def test_facts_with_no_sources_are_looked_up_again_then_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _Client([_found("A fact.", []), _found("A fact.", ["britannica.com"]), _written(3)])
    _use(monkeypatch, client)
    out = await explainers.write("Pompeii", "dark_facts", "en")
    assert out.sources == ["britannica.com"] and len(client.asked) == 3
    _use(monkeypatch, _Client([_found("A fact.", []), _found("A fact.", [])]))
    with pytest.raises(explainers.ExplainerError, match="Nothing reliable"):
        await explainers.write("Pompeii", "dark_facts", "en")


async def test_written_burmese_is_said_again_the_way_people_talk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stiff = explainers._Written(
        title="အလင်း",
        lines=[
            explainers.Line(say="အလင်းသည် အလွန်မြန်ပါသည်။", shot="shot 0", local=True),
            explainers.Line(say="ကြယ်တွေ လင်းတယ်။", shot="shot 1"),
        ],
    )
    said = explainers._Said(lines=["1. အလင်းက အရမ်းမြန်တယ်။", "2. ကြယ်တွေ လင်းတယ်။"])
    client = _Client(
        [_found("Light is fast.", ["nasa.gov"]), SimpleNamespace(parsed=stiff), _spoken(said)]
    )
    _use(monkeypatch, client)
    out = await explainers.write("speed of light", "space", "my")
    assert [x.say for x in out.lines] == ["အလင်းက အရမ်းမြန်တယ်။", "ကြယ်တွေ လင်းတယ်။"]
    assert out.lines[0].local and not out.lines[1].local, "the shots are kept as written"
    assert len(client.asked) == 3


async def test_spoken_burmese_is_not_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _Client([_found("A fact.", ["nasa.gov"]), _written(3)])
    _use(monkeypatch, client)
    await explainers.write("speed of light", "space", "my")
    assert len(client.asked) == 2


def _spoken(said: Any) -> Any:
    return SimpleNamespace(parsed=said)
