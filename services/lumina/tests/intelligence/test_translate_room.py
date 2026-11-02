"""A translation says what each line says, fitted to the time it has as speech or as reading.

Told to keep every sentence short, with no timing to go on, the translator trimmed every line
— and a dub, which Burmese says about 1.6 times faster than it reads, came out too short for
its voice. Lines that still run long are shortened afterwards (`translate.condense`).
"""

from __future__ import annotations

from typing import Any

import pytest

from lumina.intelligence import translate
from lumina.intelligence.languages import get_pack
from lumina.platform import ai
from lumina.transcript.lines import Segment


def test_a_translation_is_told_to_keep_what_a_line_says() -> None:
    assert "Never leave out what a line says" in translate._SYSTEM
    assert "short enough to read" not in translate._SYSTEM


def test_a_translation_is_told_what_a_line_means_not_only_what_it_says() -> None:
    """On 2 November a subtitle track came back with 铁饭碗 as an iron cup, 顾村长 — a
    mishearing of 顾团长 — as a village, and "Nice name." as "the name hurts"."""
    rules = translate._SYSTEM
    assert "never its words one by one" in rules, "idioms by their sense"
    assert "may be misheard" in rules and "most likely said" in rules
    assert "complete, natural sentence" in rules, "a short reply made whole"


@pytest.mark.parametrize("code", ["my", "zh", "ja", "ko", "th", "en"])
def test_no_language_tells_its_translator_to_keep_sentences_short(code: str) -> None:
    """The brevity stays where it belongs — hooks, scripts, captions written to fit — and
    leaves the one prompt that has no timing to fit to."""
    profile = get_pack(code).llm_profile
    assert "short" not in profile.for_translation.lower(), code
    assert profile.for_translation != profile.system_suffix, "a translation register of its own"


@pytest.mark.parametrize(
    ("spoken", "said"), [(True, "spoken aloud by a voice"), (False, "read as a caption")]
)
def test_each_line_goes_with_its_time_and_how_it_will_be_used(spoken: bool, said: str) -> None:
    text = translate._ask_text(
        ["Hello there.", "We leave at dawn."],
        source="en",
        target="my",
        keep=(),
        insist=None,
        whole=False,
        seconds=[1.25, 3.0],
        spoken=spoken,
    )
    assert "1. [1.2 s] Hello there." in text and "2. [3.0 s] We leave at dawn." in text
    assert said in text


def test_without_timing_the_request_is_as_it_was() -> None:
    text = translate._ask_text(
        ["Hello there."], source="en", target="my", keep=(), insist=None, whole=False
    )
    assert "1. Hello there." in text and "[" not in text.split("\n\n")[-1]


class _Echoing:
    """A text engine that hands back each line with the time it was shown, as a careless
    model might, and keeps the request."""

    name = "fake"

    def __init__(self) -> None:
        self.asked: list[ai.Ask] = []

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        self.asked.append(ask)
        rows = [r for r in str(ask.parts[0]).splitlines() if r[:1].isdigit() and ". [" in r]
        echoed = [f"[{r.split('[', 1)[1].split(']', 1)[0]}] ဘာသာပြန်" for r in rows]
        return ai.Answer(value=schema(lines=echoed), model="fake-1")


async def test_a_time_echoed_back_is_not_kept_in_the_translation() -> None:
    engine = _Echoing()
    out = await translate.ModelTranslator(engine).translate(
        ["Hello there.", "We leave at dawn."],
        source="en",
        target="my",
        seconds=[1.2, 3.0],
        spoken=True,
    )
    assert out == ["ဘာသာပြန်", "ဘာသာပြန်"]
    assert "spoken aloud" in str(engine.asked[0].parts[0])


async def test_timed_lines_reach_the_translator_with_their_seconds(monkeypatch) -> None:
    seen: dict[str, Any] = {}

    class Recording:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **timing):
            seen.update(timing)
            return [f"<{line}>" for line in lines]

    monkeypatch.setattr(translate, "translator", Recording)
    done = await translate.translate_segments(
        [Segment("one", 0, 1500), Segment("two", 1500, 4000)],
        source="en",
        target="my",
        spoken=True,
    )
    assert [s.text for s in done] == ["<one>", "<two>"]
    assert seen == {"seconds": [1.5, 4.0], "spoken": True}
