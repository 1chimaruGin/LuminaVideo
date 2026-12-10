"""A translation reads the whole track before it translates any of it.

The lines go out forty at a time, and a batch knows nothing of the story: not that 顾淮安 and
顾怀安 are one man, nor that the transcript's 他 is the heroine. Two drama episodes translated
by hand, from the whole transcript, read far better than the engine's (19 November) — so one
request first writes a story sheet, and every batch is sent with it.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from google.genai.errors import ClientError

from lumina.intelligence import story_sheet, translate
from lumina.intelligence.languages import get_pack
from lumina.platform import ai

#: 1977, an army base: the hero heard two ways, the heroine written as 他.
SAID = ["顾淮安醒了。", "顾怀安特意半夜跑回来警告我。", "他先是去给邓钦透密。"] * 8
STORY = {
    "setting": "An army base in China, 1977. A period drama.",
    "people": [
        {
            "heard": ["顾淮安", "顾怀安"],
            "spelled": "ကူဟွိုင်အန်",
            "gender": "male",
            "who": "a regiment commander, Shen Yu's husband",
        },
        {"heard": ["沈玉"], "spelled": "ရှန်ယွီ", "gender": "female", "who": "the heroine"},
    ],
    "addresses": [
        {"speaker": "ကူဟွိုင်အန်", "to": "ရှန်ယွီ", "says": "ငါ / မင်း; rough, teasing"},
        {"speaker": "ရှန်ယွီ", "to": "ကူဟွိုင်အန်", "says": "ကျွန်မ / ရှင်; playful"},
    ],
    "notes": ["The transcript writes 他 for Shen Yu; she is a woman."],
}


class _Reading:
    """A text engine that writes `story` when asked for a sheet, translates every line as
    "ဘာသာပြန်", and keeps every request."""

    name = "fake"

    def __init__(self, story: Any = STORY, fail: Exception | None = None) -> None:
        self.story = story
        self.fail = fail
        self.asked: list[tuple[type, ai.Ask]] = []

    async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
        self.asked.append((schema, ask))
        if schema is story_sheet.Story:
            if self.fail is not None:
                raise self.fail
            if self.story is None:
                return ai.Answer(value=None, model="fake-1")
            return ai.Answer(value=schema.model_validate(self.story), model="fake-1")
        rows = [r for r in str(ask.parts[0]).splitlines() if r[:1].isdigit() and ". " in r]
        return ai.Answer(value=schema(lines=["ဘာသာပြန်"] * len(rows)), model="fake-1")

    def batches(self) -> list[str]:
        return [str(a.parts[0]) for s, a in self.asked if s is not story_sheet.Story]

    def sheets(self) -> list[ai.Ask]:
        return [a for s, a in self.asked if s is story_sheet.Story]


async def _translated(engine: _Reading, lines: list[str], **kw: Any) -> list[str]:
    return await translate.ModelTranslator(engine).translate(lines, source="zh", target="my", **kw)


async def test_every_batch_is_sent_with_the_story_of_the_whole_track() -> None:
    engine = _Reading()
    lines = [f"{line}{i}" for i, line in enumerate(SAID * 3)]  # 72 lines, two batches
    out = await _translated(engine, lines, title="拦婚赴安")
    assert out == ["ဘာသာပြန်"] * len(lines)

    (sheet,) = engine.sheets()
    asked = str(sheet.parts[0])
    assert "拦婚赴安" in asked, "the video's name helps"
    assert all(line in asked for line in lines), "read whole, not a batch of it"

    batches = engine.batches()
    assert len(batches) == 2
    for request in batches:
        assert "About this video" in request
        assert "顾淮安 / 顾怀安 → ကူဟွိုင်အန် (male)" in request, "one spelling for both"
        assert "The transcript writes 他 for Shen Yu" in request
        #: How each pair speaks, decided once for the whole video, in every batch alike.
        assert "ကူဟွိုင်အန် to ရှန်ယွီ: ငါ / မင်း; rough, teasing" in request
        assert "ရှန်ယွီ to ကူဟွိုင်အန်: ကျွန်မ / ရှင်; playful" in request
        #: Before the lines, which are still the last thing in the request.
        assert request.index("About this video") < request.index("1. ")


async def test_every_batch_reads_the_whole_episode_and_knows_which_lines_are_its_own() -> None:
    """Forty lines and a summary was all a batch saw: the capital (京里) went on being "the
    manager" (经理) where only a later scene made it plain, and the heroine got another
    woman's name (26 November). Each batch now reads every line of the video first — still
    writing back only its own — told which of them those are."""
    engine = _Reading()
    lines = [f"{line}{i}" for i, line in enumerate(SAID * 3)]  # 72 lines, two batches
    await _translated(engine, lines)
    first, second = engine.batches()
    for request in (first, second):
        assert lines[0] in request and lines[-1] in request
        assert "for reading only" in request
        #: Read before it is asked for anything, and the same opening for every batch.
        assert request.index("for reading only") < request.index("Translate from")
        #: Never numbered by place in the video: a batch numbered by it answered by it, and
        #: every line of lines 41 to 80 came back "missing" (27 November).
        assert "[41]" not in request and "answer only for the lines of the request" in (
            request.lower()
        )
    #: Its own stretch marked, the rest not.
    assert f">> {lines[0]}" in first and f"   {lines[40]}" in first
    assert f"   {lines[0]}" in second and f">> {lines[40]}" in second


def test_the_sheet_is_asked_to_decide_how_each_pair_speaks() -> None:
    assert "How they speak to each other" in story_sheet._SYSTEM
    assert "decided once" in story_sheet._SYSTEM


def test_letters_of_a_third_script_are_caught_one_is_enough() -> None:
    """A Khmer sign in a Burmese word, a Thai one in another (26 November): no reader can read
    them, and nothing should ever put one there."""
    garbled = translate._garbled
    assert garbled("ဒါဆိုရင်တော့ တ្យာခံရတော့မှာပဲ။", source="zh", target="my")
    assert garbled("လျှောက်ပြួតမနေနဲ့", source="zh", target="my")
    #: Burmese itself, English words, numbers and the lyric mark are all at home there; the
    #: source's own script is a different failure (`_leaked`).
    assert not garbled("ဒါဆိုရင်တော့ လေပဲ စားရမယ်။", source="zh", target="my")
    assert not garbled("Wi-Fi ချိတ်ထားတယ် ♪ ၁၉၇၆ café", source="zh", target="my")
    assert not garbled("淮安 က", source="zh", target="my")


async def test_a_garbled_line_is_asked_for_again() -> None:
    class _Slipping(_Reading):
        """Writes a Khmer sign into the first answer, and clean Burmese when asked again."""

        def __init__(self) -> None:
            super().__init__()
            self.tries = 0

        async def structured(self, ask: ai.Ask, schema: Any) -> ai.Answer:
            if schema is story_sheet.Story:
                return await super().structured(ask, schema)
            self.asked.append((schema, ask))
            self.tries += 1
            rows = [r for r in str(ask.parts[0]).splitlines() if r[:1].isdigit() and ". " in r]
            said = "တ្យာ" if self.tries == 1 else "ဘာသာပြန်"
            return ai.Answer(value=schema(lines=[said] * len(rows)), model="fake-1")

    engine = _Slipping()
    out = await _translated(engine, ["人呢。", "这门是不是开过。"])
    assert out == ["ဘာသာပြန်", "ဘာသာပြန်"]
    assert "letters of another script" in engine.batches()[-1]


def test_a_long_video_is_read_around_the_batch() -> None:
    """A long talk is thousands of lines: what goes with a batch is the stretch around it, as
    much as `EPISODE_CHARS` holds, the batch itself always in it."""
    lines = [f"第{i}句话这是一句很长的台词。" for i in range(5000)]
    text = story_sheet.episode_text(lines, list(range(2500, 2540)))
    assert f">> {lines[2500]}" in text and f">> {lines[2539]}" in text
    assert lines[0] not in text and lines[4999] not in text
    assert f"   {lines[2499]}" in text, "the lines around it, unmarked"
    assert len(text) < story_sheet.EPISODE_CHARS + 500


async def test_the_system_prompt_stays_the_same_for_every_batch() -> None:
    """The sheet goes in the request, not the system prompt: every batch reads that at cache
    prices only while it is byte-identical."""
    engine = _Reading()
    await _translated(engine, [f"{line}{i}" for i, line in enumerate(SAID)])
    (_, ask), *_ = [(s, a) for s, a in engine.asked if s is not story_sheet.Story]
    assert ask.system[0] == translate._SYSTEM


async def test_a_short_track_has_no_sheet() -> None:
    engine = _Reading()
    await _translated(engine, SAID[: story_sheet.STORY_MIN_LINES - 1])
    assert engine.sheets() == []
    assert all("About this video" not in r for r in engine.batches())


async def test_names_already_saved_go_into_the_sheet_as_they_are() -> None:
    engine = _Reading()
    await _translated(engine, [f"{line}{i}" for i, line in enumerate(SAID)], names={"沈玉": "ရှန်ယွီ"})
    (sheet,) = engine.sheets()
    assert "沈玉 → ရှန်ယွီ" in str(sheet.parts[0])


@pytest.mark.parametrize(
    "fail",
    [
        httpx.ConnectError("down"),
        httpx.HTTPStatusError(
            "no",
            request=httpx.Request("POST", "https://example.invalid"),
            response=httpx.Response(401, text="API key not valid."),
        ),
    ],
)
async def test_a_sheet_that_cannot_be_written_leaves_the_translation_as_it_was(
    fail: Exception,
) -> None:
    engine = _Reading(fail=fail)
    out = await _translated(engine, [f"{line}{i}" for i, line in enumerate(SAID)])
    assert out == ["ဘာသာပြန်"] * len(SAID)
    assert all("About this video" not in r for r in engine.batches())


async def test_a_sheet_that_does_not_read_is_left_out() -> None:
    engine = _Reading(story=None)
    await _translated(engine, [f"{line}{i}" for i, line in enumerate(SAID)])
    assert all("About this video" not in r for r in engine.batches())


async def test_our_own_bug_in_the_sheet_is_raised() -> None:
    engine = _Reading(fail=TypeError("a bug of ours"))
    with pytest.raises(TypeError):
        await _translated(engine, [f"{line}{i}" for i, line in enumerate(SAID)])


def test_a_long_transcript_is_read_from_its_start() -> None:
    lines = ["这是一句很长的台词说了很多很多的话。" * 5] * 2_000
    asked = story_sheet._asked(lines, source="zh", target="my", title="", names={})
    assert len(asked) < story_sheet.STORY_CHARS + 500
    assert f"of {len(lines)} lines" in asked


def test_an_empty_sheet_adds_nothing() -> None:
    assert story_sheet.sheet_text(story_sheet.Story(setting=" ")) == ""


async def test_a_sheet_read_already_is_not_read_again() -> None:
    """The translate step reads the sheet itself, to keep the names it found, and hands it in."""
    engine = _Reading()
    story = story_sheet.Story.model_validate(STORY)
    await _translated(engine, [f"{line}{i}" for i, line in enumerate(SAID)], story=story)
    assert engine.sheets() == []
    assert all("ကူဟွိုင်အန်" in r for r in engine.batches())


# ── Song lyrics ────────────────────────────────────────────────────────────────────────────


def test_song_lyrics_are_marked_not_guessed() -> None:
    """Both hand-translated episodes had a song over the scene, misheard into nonsense — the
    worst lines in either. Marked, a reader knows them for lyrics; guessed, they read as
    dialogue that makes no sense."""
    rules = translate._SYSTEM
    assert "♪ the words ♪" in rules
    assert 'answered "♪" alone' in rules and "never with" in rules
    assert "song" in story_sheet._SYSTEM, "the sheet says where one is"


# ── Questions the transcript wrote as statements ───────────────────────────────────────────


def test_a_question_is_read_from_the_scene_not_its_mark() -> None:
    """Paraformer's punctuation model reads text and hears nothing, so 还没抹完 — a husband
    asking whether she has finished — came out "。", and its Burmese came out a statement
    (20 November)."""
    rules = translate._SYSTEM
    assert "never heard" in rules and "translate a question as a question" in rules
    assert "whatever mark the source line ends in" in rules


def test_burmese_says_how_a_question_ends() -> None:
    from lumina.intelligence.languages import get_pack

    burmese = get_pack("my").llm_profile.for_translation
    assert "လား" in burmese and "လဲ" in burmese
    assert "even when the source line ends in 。" in burmese


def test_a_lyric_mark_alone_is_not_read_as_untranslated() -> None:
    assert not translate._leaked("♪", source="zh", target="my")


# ── Names kept for the next episode ────────────────────────────────────────────────────────


def test_each_persons_names_are_found_with_their_spelling() -> None:
    story = story_sheet.Story.model_validate(STORY)
    assert story_sheet.names_found(story) == [
        ("顾淮安", "ကူဟွိုင်အန်"),
        ("顾怀安", "ကူဟွိုင်အန်"),
        ("沈玉", "ရှန်ယွီ"),
    ]


def test_a_name_heard_as_another_word_is_not_kept() -> None:
    """神谕, "an oracle", was 沈玉 misheard. Kept, every later line about an oracle would say
    her name."""
    story = story_sheet.Story(
        setting="",
        people=[
            story_sheet.StoryPerson(
                heard=["沈玉", "神谕", "玉"], spelled="ရှန်ယွီ", gender="female", who=""
            )
        ],
    )
    assert story_sheet.names_found(story) == [("沈玉", "ရှန်ယွီ")]


# ── Waiting for a rate limit as long as it says ────────────────────────────────────────────


def _limited(delay: str | None) -> ClientError:
    """Gemini's 429, as its SDK raises it — the body, `retryDelay` and all, in the message."""
    details = [{"retryDelay": delay}] if delay else []
    return ClientError(
        429,
        {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": details}},
    )


def test_a_rate_limit_is_waited_out_for_the_time_it_names() -> None:
    """A free Gemini key: five a minute, and `retryDelay: '57s'` for the sixth. Asked again
    after five seconds, it refused again, each refusal counted against the day's twenty."""
    assert translate._wait_after(_limited("57s"), 0) == 57.0


def test_a_named_wait_is_held_to_a_minute_and_a_half() -> None:
    assert translate._wait_after(_limited("600s"), 0) == translate.RATE_WAIT_MAX_S


@pytest.mark.parametrize("attempt", [0, 1])
def test_without_a_named_time_the_waits_are_as_they_were(attempt: int) -> None:
    assert translate._wait_after(_limited(None), attempt) == translate.RETRY_WAIT_S[attempt]
    down = httpx.ConnectError("down")
    assert translate._wait_after(down, attempt) == translate.RETRY_WAIT_S[attempt]


# ── Burmese said as people say it ──────────────────────────────────────────────────────────


def test_burmese_is_told_whose_pronouns_and_endings_to_use() -> None:
    told = get_pack("my").llm_profile.for_translation
    assert "ကျွန်မ" in told and "ရှင်" in told, "a woman's pronouns"
    assert "ငါ" in told and "မင်း" in told, "a rough man's"
    assert "ဦးလေး" in told, "kinship terms, not titles"
    assert "老子" in told, "swagger is not 'father'"
    assert "他 for a woman" in told and "သူမ" in told
