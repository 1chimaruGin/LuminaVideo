"""A translation says what each line says, fitted to the time it has as speech or as reading.

Told to keep every sentence short, with no timing to go on, the translator trimmed every line
— and a dub, which Burmese says about 1.6 times faster than it reads, came out too short for
its voice. Lines that still run long are shortened afterwards (`translate.condense`).
"""

from __future__ import annotations

from typing import Any

import httpx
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


def test_a_subtitle_and_a_dub_are_asked_for_the_same_whole_translation() -> None:
    """Each line goes with its time, for reference only. Told a dub's lines would be spoken
    in that time, the translator cut them short — a dub at 1.5x most of all (26 November);
    one translation now serves the reader and the voice, and its timing is fitted after."""

    def asked(spoken: bool) -> str:
        return translate._ask_text(
            ["Hello there.", "We leave at dawn."],
            source="en",
            target="my",
            keep=(),
            insist=None,
            whole=False,
            seconds=[1.25, 3.0],
            spoken=spoken,
        )

    text = asked(True)
    assert "1. [1.2 s] Hello there." in text and "2. [3.0 s] We leave at dawn." in text
    assert text == asked(False)
    assert "spoken aloud" not in text and "fit" not in translate._SYSTEM.split("3.")[1][:400]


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
    assert "[1.2 s]" in str(engine.asked[0].parts[0])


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
    assert seen == {
        "seconds": [1.5, 4.0], "spoken": True, "windows": None, "turns": None, "title": "",
        "story": None,
    }  # fmt: skip


async def test_lines_that_may_be_joined_reach_the_translator_with_their_place(
    monkeypatch,
) -> None:
    seen: dict[str, Any] = {}

    class Joining:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **timing):
            seen.update(timing)
            return ["<one two>", ""]

    monkeypatch.setattr(translate, "translator", Joining)
    done = await translate.translate_segments(
        [Segment("one", 47_100, 700), Segment("two", 47_880, 980)],
        source="en",
        target="my",
        join=True,
    )
    #: Joined, the second keeps its time and says nothing: the caller merges it.
    assert [(s.text, s.start_ms, s.end_ms) for s in done] == [
        ("<one two>", 47_100, 47_800),
        ("", 47_880, 48_860),
    ]
    assert seen["windows"] == [(47_100, 47_800), (47_880, 48_860)]
    assert seen["seconds"] is None


#: What the fake engine says for each line: Burmese, so the check for untranslated words
#: has nothing to ask again about.
_SAID = {
    "妈": "အမေ",
    "对": "ဟုတ်",
    "走了": "သွားပြီ",
    "进来": "ဝင်ခဲ့",
    "好险": "တော်သေး",
    "什么": "ဘာလဲ",
    "撒手": "လွှတ်",
}


class _Joining:
    """A text engine that, handed more than four lines, joins the first two into one — as
    Claude joined Whisper's one-word Chinese lines into Burmese sentences — and keeps how many
    lines each request carried."""

    name = "fake"

    def __init__(self) -> None:
        self.sizes: list[int] = []

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        rows = [
            r.split(". ", 1)[1]
            for r in str(ask.parts[0]).splitlines()
            if r[:1].isdigit() and ". " in r
        ]
        self.sizes.append(len(rows))
        said = [_SAID[r] for r in rows]
        if len(said) > 4:
            said = [said[0] + said[1], *said[2:]]
        return ai.Answer(value=schema(lines=said), model="fake-1")


async def test_a_batch_that_comes_back_short_is_asked_again_in_halves() -> None:
    engine = _Joining()
    lines = ["妈", "对", "走了", "进来", "好险", "什么", "撒手"]
    out = await translate.ModelTranslator(engine).translate(lines, source="zh", target="my")
    #: Every line has its own translation, in order — the count was never relaxed.
    assert out == [_SAID[line] for line in lines]
    #: Seven came back as six; then three and four, each whole.
    assert engine.sizes == [7, 3, 4]


async def test_a_single_line_that_comes_back_as_two_still_fails() -> None:
    class Splitting(_Joining):
        async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
            return ai.Answer(value=schema(lines=["a", "b"]), model="fake-1")

    with pytest.raises(translate.MiscountedError):
        await translate.ModelTranslator(Splitting()).translate(["妈"], source="zh", target="my")


#: Whisper's lines of 1113-1754, 72-76 s, as heard: "Let me tell you / though he meddles /
#: there's one good thing" is one sentence in three pieces; "他来了" after a pause is not.
_HEARD = ["我跟你说", "他虽然管得宽", "但有一点好", "他来了"]
_AT = [(72_020, 73_200), (73_280, 74_440), (74_520, 75_960), (76_800, 77_700)]
_SENTENCE = "ပြောပြမယ်၊ သူက စည်းကမ်းကြီးပေမဲ့ ကောင်းတာတစ်ခုရှိတယ်"
_EACH = {
    "我跟你说": "ပြောပြမယ်",
    "他虽然管得宽": "သူက စည်းကမ်းကြီးတယ်",
    "但有一点好": "ကောင်းတာတစ်ခုရှိတယ်",
    "他来了": "သူလာပြီ",
}


class _Sentences:
    """A text engine that, where it may join lines, answers with `joined` — and otherwise
    translates each line on its own. Keeps every request."""

    name = "fake"

    def __init__(self, joined: list[str]) -> None:
        self.joined = joined
        self.asked: list[str] = []

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        text = str(ask.parts[0])
        self.asked.append(text)
        rows = [
            translate._TIMED.sub("", r.split(". ", 1)[1])
            for r in text.splitlines()
            if r[:1].isdigit() and ". " in r
        ]
        if "may be joined" in text or "join them" in text:
            return ai.Answer(value=schema(lines=self.joined), model="fake-1")
        return ai.Answer(value=schema(lines=[_EACH[r] for r in rows]), model="fake-1")


async def test_pieces_of_one_sentence_come_back_as_one_line() -> None:
    engine = _Sentences([_SENTENCE, "", "", _EACH["他来了"]])
    out = await translate.ModelTranslator(engine).translate(
        _HEARD, source="zh", target="my", windows=_AT
    )
    assert out == [_SENTENCE, "", "", _EACH["他来了"]]
    #: Told when each line is said — the gaps are how a sentence's end shows — and the rule.
    assert "1. [72.0 to 73.2 s] 我跟你说" in engine.asked[0]
    assert "two speakers" in engine.asked[0] and 'empty string ""' in engine.asked[0]
    assert len(engine.asked) == 1


@pytest.mark.parametrize(
    ("joined", "why"),
    [
        #: "他来了" is 0.84 s after the line before: a pause, not a sentence going on.
        ([_EACH["我跟你说"], _EACH["他虽然管得宽"], _SENTENCE, ""], "across a pause"),
        #: Nothing before the first line to join it into.
        (["", _EACH["他虽然管得宽"], _EACH["但有一点好"], _EACH["他来了"]], "into nothing"),
        #: Far past two Burmese caption rows.
        ([_SENTENCE * 3, "", "", _EACH["他来了"]], "past two rows"),
    ],
)
async def test_a_join_past_the_limits_is_asked_again_line_by_line(
    joined: list[str], why: str
) -> None:
    engine = _Sentences(joined)
    out = await translate.ModelTranslator(engine).translate(
        _HEARD, source="zh", target="my", windows=_AT
    )
    #: The lines of the refused join each their own again, asked once more; every other line
    #: here was answered on its own the first time.
    assert out == [_EACH[line] for line in _HEARD], why
    assert len(engine.asked) == 2, why
    assert "join them" not in engine.asked[1], why


async def test_a_join_longer_than_a_subtitle_stays_is_refused() -> None:
    long = [(0, 3_000), (3_100, 6_000), (6_100, 9_000), (9_100, 9_900)]
    engine = _Sentences([_SENTENCE, "", "", _EACH["他来了"]])
    out = await translate.ModelTranslator(engine).translate(
        _HEARD, source="zh", target="my", windows=long
    )
    assert out == [_EACH[line] for line in _HEARD[:3]] + [_EACH["他来了"]]


async def test_without_windows_lines_are_never_joined() -> None:
    engine = _Sentences([_SENTENCE, "", "", _EACH["他来了"]])
    out = await translate.ModelTranslator(engine).translate(_HEARD, source="zh", target="my")
    assert out == [_EACH[line] for line in _HEARD]
    assert "join them" not in engine.asked[0]


def _rows_of(ask: ai.Ask) -> list[str]:
    return [
        translate._TIMED.sub("", r.split(". ", 1)[1])
        for r in str(ask.parts[0]).splitlines()
        if r[:1].isdigit() and ". " in r
    ]


class _Numbering:
    """A text engine that answers numbered, leaving out the numbers in `drop` the first time
    it is asked — or, with `joining`, answering a request that may join with `joined` — and
    keeps how many lines each request carried."""

    name = "fake"

    def __init__(self, drop: set[int], joined: dict[int, str] | None = None) -> None:
        self.drop = drop
        self.joined = joined
        self.sizes: list[int] = []

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        rows = _rows_of(ask)
        self.sizes.append(len(rows))
        if self.joined is not None and "join them" in str(ask.parts[0]):
            items = [{"n": n, "text": t} for n, t in self.joined.items()]
        else:
            first = len(self.sizes) == 1
            items = [
                {"n": i + 1, "text": _SAID.get(r) or _EACH[r]}
                for i, r in enumerate(rows)
                if not (first and i + 1 in self.drop)
            ]
        return ai.Answer(value=schema.model_validate({"lines": items}), model="fake-1")


async def test_only_the_lines_a_numbered_answer_left_out_are_asked_again() -> None:
    engine = _Numbering(drop={3, 6})
    lines = ["妈", "对", "走了", "进来", "好险", "什么", "撒手"]
    out = await translate.ModelTranslator(engine).translate(lines, source="zh", target="my")
    assert out == [_SAID[line] for line in lines]
    assert engine.sizes == [7, 2], "the five that came back were kept; two asked again"


async def test_an_answer_cut_off_at_its_token_limit_is_asked_again_in_halves() -> None:
    """Not read as a refusal ("returned nothing… sensitive"): 80 Burmese lines ran past the
    limit, all thinking and no answer, twice, and failed the job (15 November)."""

    class Overflowing(_Numbering):
        async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
            rows = _rows_of(ask)
            self.sizes.append(len(rows))
            if len(rows) > 4:
                return ai.Answer(value=None, model="fake-1", cut_off=True)
            items = [{"n": i + 1, "text": _SAID[r]} for i, r in enumerate(rows)]
            return ai.Answer(value=schema.model_validate({"lines": items}), model="fake-1")

    engine = Overflowing(drop=set())
    lines = ["妈", "对", "走了", "进来", "好险", "什么", "撒手"]
    out = await translate.ModelTranslator(engine).translate(lines, source="zh", target="my")
    assert out == [_SAID[line] for line in lines]
    assert engine.sizes == [7, 3, 4], "too much for one answer: asked for less, not again"


async def test_a_numbered_answer_in_any_order_is_read_by_number() -> None:
    class Shuffled(_Numbering):
        async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
            rows = _rows_of(ask)
            items = [{"n": i + 1, "text": _SAID[r]} for i, r in enumerate(rows)][::-1]
            return ai.Answer(value=schema.model_validate({"lines": items}), model="fake-1")

    lines = ["妈", "对", "走了"]
    out = await translate.ModelTranslator(Shuffled(set())).translate(
        lines, source="zh", target="my"
    )
    assert out == [_SAID[line] for line in lines]


async def test_lines_left_out_of_a_join_are_read_as_joined() -> None:
    """Asked to join, Claude left the joined lines out instead of answering "" for them."""
    engine = _Numbering(set(), joined={1: _SENTENCE, 4: _EACH["他来了"]})
    out = await translate.ModelTranslator(engine).translate(
        _HEARD, source="zh", target="my", windows=_AT
    )
    assert out == [_SENTENCE, "", "", _EACH["他来了"]]
    assert engine.sizes == [4], "nothing asked again"


async def test_a_line_left_out_across_a_pause_is_asked_again_with_its_run() -> None:
    """The line after the pause, read as joined, breaks the limits: the whole run is asked
    line by line — so the sentence is not said twice."""
    engine = _Numbering(set(), joined={1: _SENTENCE})
    out = await translate.ModelTranslator(engine).translate(
        _HEARD, source="zh", target="my", windows=_AT
    )
    assert out == [_EACH[line] for line in _HEARD]
    assert engine.sizes == [4, 4]


class _Dropping:
    """A text engine whose first `fails` requests raise `error`, then answers each line."""

    name = "fake"

    def __init__(self, error: BaseException, fails: int) -> None:
        self.error = error
        self.fails = fails
        self.calls = 0

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        self.calls += 1
        if self.calls <= self.fails:
            raise self.error
        items = [{"n": i + 1, "text": _SAID[r]} for i, r in enumerate(_rows_of(ask))]
        return ai.Answer(value=schema.model_validate({"lines": items}), model="fake-1")


@pytest.fixture
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(translate, "RETRY_WAIT_S", (0.0, 0.0))


@pytest.mark.usefixtures("_no_wait")
@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("dropped"), httpx.ReadTimeout("stalled")],
    ids=["dropped", "stalled"],
)
async def test_a_batch_that_could_not_reach_the_engine_is_asked_again_on_its_own(
    error: BaseException,
) -> None:
    engine = _Dropping(error, fails=2)
    lines = ["妈", "对"]
    out = await translate.ModelTranslator(engine).translate(lines, source="zh", target="my")
    assert out == [_SAID[line] for line in lines]
    assert engine.calls == 3


@pytest.mark.usefixtures("_no_wait")
async def test_a_batch_that_keeps_failing_fails_the_track() -> None:
    engine = _Dropping(httpx.ConnectError("down"), fails=99)
    with pytest.raises(translate.TranslationUnavailableError):
        await translate.ModelTranslator(engine).translate(["妈"], source="zh", target="my")
    assert engine.calls == translate.BATCH_TRIES


@pytest.mark.usefixtures("_no_wait")
async def test_a_failure_trying_again_cannot_fix_is_not_tried_again() -> None:
    engine = _Dropping(ValueError("our own bug"), fails=99)
    with pytest.raises(ValueError):
        await translate.ModelTranslator(engine).translate(["妈"], source="zh", target="my")
    assert engine.calls == 1
