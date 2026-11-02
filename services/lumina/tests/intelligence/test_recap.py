"""The recap's scenes, budgets, sentences, chunks and the checks on what a model writes."""

from __future__ import annotations

import re
from itertools import pairwise
from pathlib import Path

import pytest

from lumina.intelligence import recap
from lumina.intelligence.moments import Said
from lumina.intelligence.recap import (
    CHUNK_MS,
    SCENE_MAX_MS,
    SCENE_MIN_MS,
    Slot,
    _Passages,
    _problem,
    budget,
    chunks,
    slots,
    told,
)
from lumina.platform import ai
from lumina.platform.ai.kinds import Need


class _Engine:
    """A text engine that hands each question to `answer` as `(parts, system, schema, fast)` —
    stills back as bytes — and reports itself as `model`."""

    def __init__(self, answer, *, name: str = "fake", model: str = "fake-1", images: bool = True):
        self.answer = answer
        self.name = name
        self.model = model
        self.needs: frozenset[Need] = frozenset({"images"}) if images else frozenset()

    async def structured(self, ask, schema):
        parts = [p.data if isinstance(p, ai.Image) else p for p in ask.parts]
        value = await self.answer(parts, system=ask.system, schema=schema, fast=ask.tier == "fast")
        return ai.Answer(value=value, model=self.model)

    async def text(self, ask):
        raise AssertionError("a recap asks for structured answers only")


def _writes_with(monkeypatch, answer, **engine) -> _Engine:
    """Recaps written by a `ModelRecapper` over a fake engine answering with `answer`."""
    fake = _Engine(answer, **engine)
    monkeypatch.setattr(recap, "recapper", lambda: recap.ModelRecapper(fake))
    return fake


def _tiled(spans: list[tuple[int, int]], start: int, end: int) -> None:
    assert spans[0][0] == start
    assert spans[-1][1] == end
    for a, b in pairwise(spans):
        assert a[1] == b[0], "spans must neither overlap nor leave a gap"


def test_scenes_cover_a_silent_video_end_to_end() -> None:
    """A video with nobody speaking still has a recap to be told over all of it."""
    scenes = slots([], 200_000)
    _tiled([(s.start_ms, s.end_ms) for s in scenes], 0, 200_000)
    assert all(s.said == "" for s in scenes)
    assert all(SCENE_MIN_MS <= s.length <= SCENE_MAX_MS + SCENE_MIN_MS for s in scenes)


def test_a_scene_ends_in_the_longest_pause_it_can() -> None:
    """A scene changes where people stop talking: the four-second pause, not the short ones."""
    lines = [
        Said("one", 0, 9_000),
        Said("two", 9_500, 19_000),
        Said("three", 19_400, 24_000),
        Said("four", 28_000, 36_000),
        Said("five", 36_500, 45_000),
        Said("six", 45_400, 60_000),
    ]
    scenes = slots(lines, 60_000)
    _tiled([(s.start_ms, s.end_ms) for s in scenes], 0, 60_000)
    assert scenes[0].end_ms == 26_000, "cut in the middle of the long pause"
    assert scenes[0].said.splitlines() == ["one", "two", "three"]
    every = "\n".join(s.said for s in scenes).split()
    assert every == ["one", "two", "three", "four", "five", "six"], "each line in one scene"


def test_a_short_last_piece_is_folded_into_the_scene_before() -> None:
    scenes = slots([], 50_000)
    assert scenes[-1].length >= SCENE_MIN_MS
    assert scenes[-1].end_ms == 50_000


def test_a_short_video_is_one_scene() -> None:
    assert slots([Said("hi", 0, 1_000)], 3_000) == [Slot(0, 3_000, "hi")]
    assert slots([], 0) == []


def test_a_passage_is_spoken_sentence_by_sentence_across_its_scene() -> None:
    """Each sentence its own line, over its share of the scene, so the voice keeps one pace
    and the captions show one sentence at a time."""
    passage = "Shen Yi refuses. He threatens her, and she laughs. Then the car stops."
    out = told(Slot(10_000, 40_000), passage, "en")
    assert [w.text for w in out] == [
        "Shen Yi refuses.",
        "He threatens her, and she laughs.",
        "Then the car stops.",
    ]
    _tiled([(w.start_ms, w.start_ms + w.duration_ms) for w in out], 10_000, 40_000)
    assert out[1].duration_ms > out[2].duration_ms > out[0].duration_ms, "shared by length"

    quick = told(Slot(0, 9_000), passage, "en")
    assert [w.text for w in quick] == [
        "Shen Yi refuses. He threatens her, and she laughs.",
        "Then the car stops.",
    ], "a sentence too quick to caption joins its neighbour"
    _tiled([(w.start_ms, w.start_ms + w.duration_ms) for w in quick], 0, 9_000)


def test_an_empty_passage_leaves_its_scene_to_the_original() -> None:
    assert told(Slot(0, 30_000), "  ", "en") == []


def test_a_budget_follows_how_fast_the_voice_speaks_not_how_fast_captions_are_read() -> None:
    """Burmese is said at 1.6x its reading pace, so a budget from reading wrote recaps half as
    long as the voice could carry; Chinese is said slower than it is read."""
    from lumina.intelligence.languages import get_pack

    scene = Slot(0, 30_000)
    for code in ("my", "zh"):
        read = round(30 * 0.8 * get_pack(code).typography.cps)
        spoken = budget(scene, code, "gemini")
        assert spoken == round(30 * recap.SPEAKING_SHARE * recap.SPOKEN_CPS[code]["gemini"])
        assert (spoken > read * 1.5) if code == "my" else (spoken < read), code


def test_a_budget_follows_the_engine_that_will_say_it() -> None:
    """ElevenLabs says Burmese slower than Gemini does; sized for Gemini, an ElevenLabs recap
    ran out of words before its scenes did. An engine not measured takes the language's first,
    as does a recap written before any voice is known."""
    scene = Slot(0, 30_000)
    eleven, gemini = budget(scene, "my", "eleven"), budget(scene, "my", "gemini")

    assert eleven < gemini
    assert eleven == round(30 * recap.SPEAKING_SHARE * recap.SPOKEN_CPS["my"]["eleven"])
    assert budget(scene, "my", "openai") == budget(scene, "my") == gemini


def test_a_language_not_measured_falls_back_to_its_reading_pace(monkeypatch) -> None:
    from lumina.intelligence.languages import get_pack

    monkeypatch.setattr(recap, "SPOKEN_CPS", {})
    expected = round(10 * recap.SPEAKING_SHARE * get_pack("en").typography.cps)
    assert budget(Slot(0, 10_000), "en") == expected


def test_an_answer_far_under_its_budgets_is_sent_back_and_says_which_scenes() -> None:
    budgets = [100] * 6
    short = _Passages(passages=["x" * 95, "x" * 30, "x" * 20, "x" * 98, "x" * 10, "x" * 90])
    assert "scenes 2, 3, 5 are far under" in recap._thin(short, budgets)
    full = _Passages(passages=["x" * 95, "x" * 70, "x" * 92, "x" * 98, "x" * 30, "x" * 90])
    assert recap._thin(full, budgets) == "", "one short passage in six is a pause"


def test_an_answer_that_leaves_too_much_quiet_is_sent_back() -> None:
    budgets = [100] * 15
    two_empty = _Passages(passages=["", "x" * 95, "", *(["x" * 95] * 12)])
    assert "2 passages are empty" in recap._thin(two_empty, budgets)
    one_empty = _Passages(passages=["", *(["x" * 95] * 14)])
    assert recap._thin(one_empty, budgets) == ""


async def test_a_scene_is_shown_by_stills_spread_across_it(monkeypatch, tmp_path) -> None:
    """One still showed where a scene was; several show what happens in it."""
    asked: list[int] = []

    async def fake_frames(source, out_dir, at_ms, **_):
        asked.extend(at_ms)
        paths = []
        for i, at in enumerate(at_ms):
            path = out_dir / f"{i}.jpg"
            path.write_bytes(str(at).encode())
            paths.append(path)
        return paths

    monkeypatch.setattr(recap.ffmpeg, "frames", fake_frames)
    scenes = [Slot(0, 30_000), Slot(30_000, 45_000)]
    seen = await recap.TranscriptAndFrames().evidence(tmp_path / "v.mp4", scenes)
    assert asked[:6] == [2_500, 7_500, 12_500, 17_500, 22_500, 27_500], "one every five seconds"
    assert asked[6:] == [32_500, 37_500, 42_500]
    assert seen[1].frames == (b"32500", b"37500", b"42500")


async def test_a_chunk_with_too_many_stills_gets_the_fewest_each(monkeypatch, tmp_path) -> None:
    asked: list[int] = []

    async def fake_frames(source, out_dir, at_ms, **_):
        asked.extend(at_ms)
        return [None] * len(at_ms)

    monkeypatch.setattr(recap.ffmpeg, "frames", fake_frames)
    monkeypatch.setattr(recap, "FRAMES_PER_CHUNK", 8)
    scenes = [Slot(0, 30_000), Slot(30_000, 60_000)]
    seen = await recap.TranscriptAndFrames().evidence(tmp_path / "v.mp4", scenes)
    assert len(asked) == 2 * recap.STILLS_MIN, "twelve stills would outgrow the chunk's eight"
    assert [s.frames for s in seen] == [(), ()], "a still that could not be taken is left out"


def test_chunks_take_every_scene_once_in_order() -> None:
    scenes = slots([], 23 * 60_000)
    groups = chunks(scenes)
    assert [i for g in groups for i in g] == list(range(len(scenes)))
    assert len(groups) > 1
    for g in groups:
        assert scenes[g[-1]].end_ms - scenes[g[0]].start_ms <= CHUNK_MS


def test_an_answer_must_have_one_passage_per_scene() -> None:
    assert "2 passages for 3" in _problem(_Passages(passages=["a", "b"]), 3, "en")
    assert _problem(_Passages(passages=["a", "", "c"]), 3, "en") == ""
    assert _problem(None, 3, "en")


def test_an_answer_in_the_video_s_language_is_refused() -> None:
    """The failure a recap of a Japanese film into English invites: answered in Japanese."""
    japanese = ["彼は東京に戻った。", "そして彼女に会った。", "すべてが変わった。"]
    assert "not in en" in _problem(_Passages(passages=japanese), 3, "en")


@pytest.mark.parametrize("narrator", ["third", "first", "retell", "voiced"])
async def test_the_recap_is_told_by_the_narrator_chosen(monkeypatch, narrator) -> None:
    """Storytelling, in the person the creator picked: the writer is briefed as that narrator,
    and told what happens in the parts around its own so the story runs on across chunks."""
    briefs: list[list[str]] = []
    headers: list[str] = []
    understood: list[list[str]] = []
    told_from: list[str] = []
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(45)]
    groups = len(chunks(slots(lines, 900_000)))
    summaries = ["They meet.", "They argue.", "They marry.", "They part."][:groups]

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return recap._Outline(
                outline="A soldier meets a village girl.",
                names=["Shen Yi"],
                people=["Shen Yi: a village girl"],
                lead="Shen Yi",
                parts=summaries,
            )
        if schema is recap._Notes:
            understood.append(parts)
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(
                notes=[recap._Note(events="She refuses him.", meaning="Pride.")] * n
            )
        briefs.append(system)
        headers.append(parts[0])
        told_from.append(parts[1])
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["Shen Yi stands her ground. " * 12] * n)

    _writes_with(monkeypatch, fake_ask)
    written = await recap.write(
        None, lines, duration_ms=900_000, language="en", heard="zh", narrator=narrator
    )
    assert written and all(w.text.startswith("Shen Yi") for w in written)
    assert groups > 2 and len(briefs) == groups, "one call per part"
    assert all(recap.VOICES[narrator] in b for b in briefs)
    for other in recap.VOICES.keys() - {narrator}:
        assert not any(recap.VOICES[other] in b for b in briefs)
    middle = next(h for h in headers if f"part 2 of {groups}" in h)
    assert "What has happened so far:\nThey meet." in middle
    assert "This part: They argue." in middle and "Coming next: They marry." in middle
    assert recap.OPENINGS[narrator] in next(h for h in headers if f"part 1 of {groups}" in h)
    assert recap.ENDINGS[narrator] in next(h for h in headers if f"part {groups} of" in h)
    #: Two passes: the analyst reads the dialogue, the teller only the analyst's notes.
    assert len(understood) == groups
    assert any("line 0" in p for p in understood[0] if isinstance(p, str))
    assert all("line " not in t for t in told_from), "the teller never sees the dialogue"
    assert all("events: She refuses him." in t for t in told_from)


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("female", "female"),
        ("Female", "female"),
        ("a woman", "female"),
        ("male", "male"),
        ("Man", "male"),
        ("", None),
        ("unclear", None),
    ],
)
async def test_the_writer_says_who_the_lead_is(monkeypatch, said, read) -> None:
    """A first-person recap says "I" as its lead — ကျွန်မ or ကျွန်တော် in Burmese — so the voice
    has to match them. The outline's word for it is read leniently, and never guessed."""
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(3)]

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return recap._Outline(
                outline="She wakes up in a novel.", names=["Shen Yi"], lead_gender=said
            )
        if schema is recap._Notes:
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="She refuses him.", meaning="")] * n)
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["Shen Yi stands her ground. " * 8] * n)

    _writes_with(monkeypatch, fake_ask)
    leads: list[recap.Gender | None] = []
    await recap.write(
        None, lines, duration_ms=60_000, language="en", heard="zh", on_lead=leads.append
    )
    assert leads == [read]


async def test_without_a_writer_no_lead_is_known(monkeypatch) -> None:
    monkeypatch.setattr(recap, "recapper", recap.NoRecapper)
    leads: list[recap.Gender | None] = []
    await recap.write(
        None,
        [Said("hello there", 0, 5_000)],
        duration_ms=30_000,
        language="en",
        heard="en",
        on_lead=leads.append,
    )
    assert leads == [None]


def test_the_first_person_calls_people_what_they_are_to_the_narrator() -> None:
    """Told as Shen Yi, the recap called her husband "officer Gu Huai'an" in every line and
    never said he was her husband, and opened with "I, Shen Yi, am…"."""
    first = recap.VOICES["first"]
    assert "my husband" in first and "never by introducing myself" in first
    assert "lead_gender" in recap.OUTLINE and "who they are to the lead" in recap.OUTLINE


async def test_a_retell_acts_the_dialogue_out_fast(monkeypatch) -> None:
    """The analyst keeps the exchange and the numbers, where a storyteller's never sees them;
    the teller gets room for a voice half as fast again, the retell's Burmese register, and a
    last part that stops on what is coming instead of ending."""
    noted: list[str] = []
    headers: list[str] = []
    systems: list[list[str]] = []
    budgets: list[str] = []
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(3)]

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return recap._Outline(outline="He buys up a city.", names=[], lead_gender="male")
        if schema is recap._Notes:
            noted.extend(system)
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="He buys all 20 vans.", meaning="")] * n)
        systems.append(system)
        headers.append(parts[0])
        budgets.extend(re.findall(r"\[(\d+) chars\]", parts[1]))
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["ကောင်လေးက အစီး ၂၀ လုံး ယူမယ် ဆိုပြီး ပြောလိုက်တယ်။ " * 9] * n)

    _writes_with(monkeypatch, fake_ask)
    await recap.write(None, lines, duration_ms=60_000, language="my", heard="zh", narrator="retell")

    assert noted == [recap.UNDERSTAND_RETELL]
    assert "who says what" in recap.UNDERSTAND_RETELL and "number" in recap.UNDERSTAND_RETELL
    assert all(recap.RETELL_STYLES["my"] in s for s in systems)
    assert "Stop just as something is about to happen." in headers[-1]
    assert "End the story." not in headers[-1]
    scenes = recap.slots(lines, 60_000)
    assert [int(b) for b in budgets] == [budget(s, "my", None, 1.5) for s in scenes]
    assert budget(scenes[0], "my", None, 1.5) > budget(scenes[0], "my")


def _failing_teller(fail):
    """An engine that outlines and notes every chunk, and tells each through `fail(header)`:
    an exception to raise for that chunk, or None to tell it."""

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return recap._Outline(outline="He buys up a city.", names=[])
        if schema is recap._Notes:
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="He buys the vans.", meaning="")] * n)
        if (exc := fail(parts[0])) is not None:
            raise exc
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["He buys every van in the yard. " * 12] * n)

    return fake_ask


async def test_a_dropped_call_fails_the_recap_so_the_queue_writes_it_again(monkeypatch) -> None:
    """A 3½-minute retell is one chunk. Gemini dropped that call, and the recap came back as
    the episode's dialogue translated — and the step said it had succeeded."""
    import httpx

    from lumina.platform import failures

    dropped = httpx.RemoteProtocolError("Server disconnected without sending a response.")
    _writes_with(monkeypatch, _failing_teller(lambda header: dropped))
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(10)]

    with pytest.raises(httpx.RemoteProtocolError) as raised:
        await recap.write(None, lines, duration_ms=209_000, language="my", heard="zh")
    assert failures.transient(raised.value), "the queue tries it again"


async def test_an_answer_unusable_twice_fails_with_a_sentence_and_no_retry(monkeypatch) -> None:
    from lumina.domain.errors import StepFailedError
    from lumina.platform import failures

    _writes_with(monkeypatch, _failing_teller(lambda header: RuntimeError("no usable recap")))
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(10)]

    with pytest.raises(StepFailedError) as raised:
        await recap.write(None, lines, duration_ms=209_000, language="my", heard="zh")
    assert "could not write the recap" in raised.value.message
    assert not failures.transient(raised.value)


async def test_one_failed_chunk_of_a_long_recap_is_told_as_its_transcript(monkeypatch) -> None:
    """A rough patch in a long video is still a recap; the rest stands."""
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(90)]
    groups = len(chunks(slots(lines, 1_800_000)))
    assert groups >= 5
    one_part = f"part 2 of {groups}"

    def fail(header: str) -> Exception | None:
        return RuntimeError("no usable recap") if one_part in header else None

    _writes_with(monkeypatch, _failing_teller(fail))

    written = await recap.write(None, lines, duration_ms=1_800_000, language="en", heard="en")
    assert any(w.text.startswith("line ") for w in written), "the failed part is its dialogue"
    assert any("every van" in w.text for w in written), "the other parts are the recap"


def test_a_burmese_retell_calls_its_lead_the_guy() -> None:
    """ကောင်လေး, the guy — not ဒီကောင်, this guy — and no one else by that word alone."""
    style = recap.RETELL_STYLES["my"]
    assert "The lead is ကောင်လေး (a woman: ကောင်မလေး)" in style
    assert "never ဒီကောင်" in style and "only ever the lead" in style
    assert '"the guy"' in recap.VOICES["retell"] and "this guy" not in recap.VOICES["retell"]


def test_only_a_retell_takes_the_retell_style() -> None:
    assert recap.style_for("my", "retell") == recap.RETELL_STYLES["my"]
    assert recap.style_for("my", "voiced") == recap.VOICED_STYLES["my"]
    assert recap.style_for("en", "voiced") == recap.style_for("en")
    assert recap.style_for("my", "third") == recap.style_for("my", "first") == recap.STYLES["my"]
    #: No retell register for English yet: it is told in its recap register instead.
    assert recap.style_for("en", "retell") == recap.style_for("en")


def test_a_burmese_recap_is_told_in_recap_burmese_not_subtitle_burmese() -> None:
    """The pack's own suffix asks for caption-short sentences — the delivery of a dub."""
    from lumina.intelligence.languages import get_pack

    assert recap.style_for("my") == recap.STYLES["my"]
    assert get_pack("my").llm_profile.system_suffix not in recap.style_for("my")
    assert recap.style_for("en") == get_pack("en").llm_profile.system_suffix


def test_whichever_engine_is_set_up_writes_the_recap(monkeypatch) -> None:
    """With Claude the only writer, a Gemini-only deployment recapped every video as its own
    transcript — Chinese lines, voice and captions on a project recapped into Burmese."""
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "gemini_api_key", "set")
    assert recap.engine() == "gemini" and recap.writes()
    monkeypatch.setattr(settings, "anthropic_api_key", "set")
    monkeypatch.setattr(settings, "gemini_api_key", None)
    assert recap.engine() == "claude" and recap.writes()
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    assert recap.engine() is None and not recap.writes()


def test_the_recap_engine_is_chosen_by_its_own_order(monkeypatch) -> None:
    """A server can tell its recaps with one engine and plan and write scripts with another —
    by default, Gemini tells the recap while Claude plans."""
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", "set")
    monkeypatch.setattr(settings, "gemini_api_key", "set")
    assert recap.engine() == "gemini"
    writer = ai.text("write")
    assert writer is not None and writer.name == "claude", "plans and scripts keep theirs"
    monkeypatch.setattr(settings, "ai_order_recap", "claude")
    assert recap.engine() == "claude"


def test_until_it_has_an_order_of_its_own_a_recap_follows_the_write_order(monkeypatch) -> None:
    """A server that chose its recap engine through `AI_ORDER_WRITE`, before recaps had an order
    of their own, keeps the engine it chose."""
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", "set")
    monkeypatch.setattr(settings, "gemini_api_key", "set")
    monkeypatch.setattr(settings, "ai_order_write", "claude")
    assert recap.engine() == "claude"
    monkeypatch.setattr(settings, "ai_order_recap", "gemini")
    assert recap.engine() == "gemini"


def test_the_analyst_notes_what_changes_not_who_said_what() -> None:
    """Asked for the gist of each argument, the notes carried the argument, and the teller told
    it line by line: thirteen "X says…" in a 27-line recap."""
    assert "Never who-said-what" in recap.UNDERSTAND
    assert "gist of what they argue" not in recap.UNDERSTAND


def test_the_premise_is_planned_and_then_told_first() -> None:
    """A drama set inside a novel was recapped without ever saying so. A storyteller, in
    either person, sets it up; a retell is the next part of a series, and starts in the action."""
    assert "the premise a viewer must know" in recap.OUTLINE
    for narrator in ("third", "first"):
        assert "set up the premise" in recap.VOICES[narrator]
        assert "At most one sentence of reported speech a scene" in recap.VOICES[narrator]
    for serial in ("retell", "voiced"):
        assert "No premise" in recap.VOICES[serial]
        assert "reported speech" not in recap.VOICES[serial]


async def test_one_voice_says_each_character_s_own_lines(monkeypatch) -> None:
    """The narrated dub: the analyst keeps every line with who says it, the teller voices them
    in the characters' own words with a tag before each speaker, written for a voice half as
    fast again, and no hook or ending of a narrator's own."""
    noted: list[str] = []
    systems: list[list[str]] = []
    headers: list[str] = []
    budgets: list[str] = []
    lines = [Said(f"line {i}", i * 20_000, i * 20_000 + 5_000) for i in range(3)]

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return recap._Outline(outline="An alchemist cures an ape.", names=["Gu Qing"])
        if schema is recap._Notes:
            noted.extend(system)
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            note = recap._Note(events="Gu Qing: Has your mother been poisoned?", meaning="")
            return recap._Notes(notes=[note] * n)
        systems.append(system)
        headers.append(parts[0])
        budgets.extend(re.findall(r"\[(\d+) chars\]", parts[1]))
        n = parts[1].count("Scene ")
        line = "ဂွမ်ချင်းက ပြောလိုက်ပါတယ်။ မင်းတို့အမေ အဆိပ်ခတ်ခံထားရတာလား။ "
        return recap._Passages(passages=[line * 11] * n)

    _writes_with(monkeypatch, fake_ask)
    await recap.write(None, lines, duration_ms=60_000, language="my", heard="zh", narrator="voiced")

    assert noted == [recap.UNDERSTAND_VOICED]
    assert '"Speaker: the line"' in recap.UNDERSTAND_VOICED
    assert all(recap.VOICED_STYLES["my"] in s for s in systems)
    assert "Open with a hook" not in headers[0] and recap.OPENINGS["voiced"] in headers[0]
    scenes = recap.slots(lines, 60_000)
    assert recap.PACE["voiced"] == 1.5
    assert [int(b) for b in budgets] == [budget(s, "my", None, 1.5) for s in scenes]


async def test_every_pass_is_asked_of_the_smart_tier(monkeypatch) -> None:
    """The outline decides the premise, the lead and every name — no place to save."""
    tiers: dict[str, bool] = {}

    async def answer(parts, *, system, schema, fast):
        tiers[schema.__name__] = fast
        if schema is recap._Outline:
            return recap._Outline(outline="She has woken up in a novel.", names=["Shen Yu"])
        if schema is recap._Notes:
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="She stays.", meaning="")] * n)
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["She stays, and she will not be moved. " * 6] * n)

    _writes_with(monkeypatch, answer)
    lines = [Said("Stay.", 1_000, 2_000), Said("No.", 20_000, 21_000)]
    await recap.write(None, lines, duration_ms=40_000, language="en", heard="en")
    assert tiers == {"_Outline": False, "_Notes": False, "_Passages": False}


def test_an_engine_that_cannot_read_stills_does_not_write_recaps(monkeypatch) -> None:
    """The analyst is shown each scene's stills: an engine that cannot take them would fail
    every chunk, and the recap would be the transcript."""
    from lumina.platform.ai import registry

    async def never(*args, **kw):
        raise AssertionError("not asked")

    blind = _Engine(never, name="claude", images=False)
    sees = _Engine(never, name="gemini")
    monkeypatch.setattr(registry, "text_engines", lambda: {"claude": blind, "gemini": sees})
    assert recap.engine() == "gemini"
    monkeypatch.setattr(registry, "text_engines", lambda: {"claude": blind})
    assert recap.engine() is None and isinstance(recap.recapper(), recap.NoRecapper)


async def test_every_answer_logs_the_model_that_gave_it(monkeypatch) -> None:
    """The model setting is an alias by default; the version that answered is the only record
    of why a recap read differently after a deploy."""
    from structlog.testing import capture_logs

    async def answer(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return None
        if schema is recap._Notes:
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="He leaves.", meaning="")] * n)
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["He walks out and does not look back. " * 6] * n)

    _writes_with(monkeypatch, answer, name="gemini", model="gemini-3.5-flash-001")
    lines = [Said("Goodbye.", 1_000, 2_000), Said("Wait.", 40_000, 41_000)]
    with capture_logs() as logged:
        await recap.write(None, lines, duration_ms=60_000, language="en", heard="en")
    asked = [e for e in logged if e["event"] == "recap.asked"]
    assert {e["step"] for e in asked} == {"outline", "notes", "passages"}
    assert all(e["engine"] == "gemini" and e["model"] == "gemini-3.5-flash-001" for e in asked)
    assert next(e for e in asked if e["step"] == "outline")["answered"] is False


async def test_a_passage_not_in_the_recap_s_language_is_translated_into_it(monkeypatch) -> None:
    """The voice speaks and the captions draw these, so both are in the language the recap was
    asked for — even where the writer fell back to the video's own words."""
    asked: list[tuple[str, str, list[str]]] = []

    class Fake:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            asked.append((source, target, list(lines)))
            return ["ဘာသာပြန်ထားသည်။" for _ in lines]

    monkeypatch.setattr(recap.translate, "translator", lambda: Fake())
    texts = ["那不一样。", "မင်္ဂလာပါ။", "", "这话是能随便说的吗"]
    out = await recap._in_language(texts, language="my")
    assert out == ["ဘာသာပြန်ထားသည်။", "မင်္ဂလာပါ။", "", "ဘာသာပြန်ထားသည်။"]
    assert asked == [("zh", "my", ["那不一样。", "这话是能随便说的吗"])]


async def test_passages_already_in_the_recap_s_language_are_not_translated(monkeypatch) -> None:
    def refuse():
        raise AssertionError("nothing needed translating")

    monkeypatch.setattr(recap.translate, "translator", refuse)
    texts = ["Light is fast.", "", "42"]
    assert await recap._in_language(texts, language="en") == texts


async def test_without_a_model_the_transcript_fills_its_scenes(monkeypatch) -> None:
    """Offline the recap is the transcript, so every stage after this still runs for real."""
    monkeypatch.setattr(recap, "recapper", recap.NoRecapper)
    assert recap.engine() is None and not recap.writes()
    lines = [Said("Light is fast.", 0, 2_000), Said("It is not instant.", 14_000, 16_000)]
    written = await recap.write(None, lines, duration_ms=30_000, language="en", heard="en")
    assert [w.text for w in written] == ["Light is fast.", "It is not instant."]
    _tiled([(w.start_ms, w.start_ms + w.duration_ms) for w in written], 0, 30_000)


def test_watching_needs_gemini(monkeypatch) -> None:
    """Only Gemini takes video, so a server with Claude alone cannot watch."""
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", "set")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    assert not recap.can_watch()
    monkeypatch.setattr(settings, "gemini_api_key", "set")
    assert recap.can_watch()
    assert isinstance(recap.analyzer("watch"), recap.Watching)
    assert isinstance(recap.analyzer(), recap.TranscriptAndFrames)


async def test_a_failed_watch_falls_back_to_stills(monkeypatch, tmp_path) -> None:
    """Watching is an improvement; stills are what the recap was written from before it."""

    async def broken(self, source, slots):
        raise RuntimeError("upload refused")

    async def stills(self, source, slots):
        return [recap.Seen(frames=(b"jpeg",)) for _ in slots]

    monkeypatch.setattr(recap.Watching, "evidence", broken)
    monkeypatch.setattr(recap.TranscriptAndFrames, "evidence", stills)
    scenes = [Slot(0, 30_000), Slot(30_000, 60_000)]
    seen, used = await recap._looked(tmp_path / "v.mp4", scenes, "watch")
    assert [s.frames for s in seen] == [(b"jpeg",), (b"jpeg",)]
    assert used == "frames", "so watching is not charged"


async def test_a_watch_that_saw_nothing_falls_back_to_stills(monkeypatch, tmp_path) -> None:
    """Every chunk failing returns blanks, not an error: that is no watch either."""

    async def blank(self, source, slots):
        return [recap.Seen() for _ in slots]

    async def stills(self, source, slots):
        return [recap.Seen(frames=(b"jpeg",)) for _ in slots]

    monkeypatch.setattr(recap.Watching, "evidence", blank)
    monkeypatch.setattr(recap.TranscriptAndFrames, "evidence", stills)
    seen, used = await recap._looked(tmp_path / "v.mp4", [Slot(0, 30_000)], "watch")
    assert used == "frames" and seen[0].frames == (b"jpeg",)


async def test_a_watched_scene_reaches_the_analyst_as_what_it_shows(monkeypatch) -> None:
    understood: list[list[str | bytes]] = []

    async def watched(self, source, slots):
        return [recap.Seen(description=f"She slaps him, scene {i}.") for i in range(len(slots))]

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            return None
        if schema is recap._Notes:
            understood.append(list(parts))
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="She slaps him.", meaning="")] * n)
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["She slaps him hard, and he does not move. " * 6] * n)

    _writes_with(monkeypatch, fake_ask)
    monkeypatch.setattr(recap.Watching, "evidence", watched)
    lines = [Said("How dare you.", 1_000, 3_000), Said("Get out.", 40_000, 42_000)]
    written = await recap.write(
        Path("v.mp4"), lines, duration_ms=60_000, language="en", heard="en", look="watch"
    )
    assert written
    text = [p for p in understood[0] if isinstance(p, str)]
    assert any("shows: She slaps him, scene 0." in p for p in text)
    assert not any(isinstance(p, bytes) for p in understood[0]), "no stills when watched"


async def test_each_chunk_is_watched_from_its_own_stretch(monkeypatch, tmp_path) -> None:
    """One upload, watched a chunk at a time; a wrong count is asked again; the upload is
    deleted afterwards."""
    from types import SimpleNamespace

    from lumina.platform.ai.vendors import google

    deleted: list[str] = []
    asked: list[tuple[str, str, int]] = []

    uploaded: list[str] = []

    async def upload(*, file, config):
        uploaded.append(file)
        return SimpleNamespace(
            name="files/abc",
            uri="https://x/files/abc",
            mime_type="video/mp4",
            state=SimpleNamespace(name="ACTIVE"),
        )

    async def delete(*, name):
        deleted.append(name)

    files = SimpleNamespace(upload=upload, delete=delete)
    client = SimpleNamespace(aio=SimpleNamespace(files=files))
    monkeypatch.setattr(google, "client", lambda *_: client)

    async def watchable(source, out, **_):
        out.write_bytes(b"mp4")
        return out

    monkeypatch.setattr(recap.ffmpeg, "watchable", watchable)
    wrong_once: set[str] = set()

    async def streamed(contents, config):
        meta = contents[0].video_metadata
        n = contents[1].text.count("\nScene ")
        asked.append((meta.start_offset, meta.end_offset, n))
        if meta.start_offset not in wrong_once:
            wrong_once.add(meta.start_offset)
            return recap._Watched(scenes=["too few"]).model_dump_json(), None
        return recap._Watched(scenes=[f"at {meta.start_offset}"] * n).model_dump_json(), None

    monkeypatch.setattr(recap.google, "streamed", streamed)
    scenes = slots([], 600_000)
    seen = await recap.Watching().evidence(tmp_path / "film.mp4", scenes)

    groups = chunks(scenes)
    assert len(groups) == 2
    assert len(seen) == len(scenes) and all(s.description.startswith("at ") for s in seen)
    starts = sorted({a for a, _, _ in asked})
    assert starts == ["0.0s", f"{scenes[groups[1][0]].start_ms / 1000:.1f}s"]
    assert len(asked) == 4, "each chunk asked again once after a wrong count"
    assert len(uploaded) == 1 and uploaded[0].endswith("watch.mp4"), "the small copy, once"
    assert deleted == ["files/abc"]


async def test_the_channel_s_keep_as_is_list_reaches_every_pass_that_writes_a_name(
    monkeypatch,
) -> None:
    """A recap is written, not translated, so it used to skip the list: 顾怀安, saved as
    ဂူဟွိုင်းအန်း in an earlier episode, came out ဂူဟွိုင်အန်."""
    saved = {"顾怀安": "ဂူဟွိုင်းအန်း", "沈玉": "ရှန်ယွဲ့", "王叔": "ဦးလေးဝမ်"}
    outlined: list[str] = []
    understood: list[str] = []
    told_with: list[str] = []
    outline_names: list[list[str]] = []

    async def fake_ask(parts, *, system, schema, fast):
        if schema is recap._Outline:
            outlined.append(parts[0])
            return recap._Outline(outline="A soldier and his wife.", names=["ဂူဟွိုင်အန်"])
        if schema is recap._Notes:
            understood.append(parts[0])
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="He buys her clothes.", meaning="")] * n)
        told_with.append(parts[0])
        outline_names.append([line for line in parts[0].split("\n") if line.startswith("Names:")])
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["ဂူဟွိုင်းအန်း သူမအတွက် အဝတ်ဝယ်ပေးတယ်။ " * 8] * n)

    _writes_with(monkeypatch, fake_ask)
    lines = [Said("顾怀安你给我站住。", 1_000, 3_000), Said("沈玉别闹。", 20_000, 22_000)]
    written = await recap.write(
        None,
        lines,
        duration_ms=40_000,
        language="my",
        heard="zh",
        keep=["CBD"],
        names=saved,
    )

    assert written
    for asked in (outlined[0], understood[0], told_with[0]):
        assert '"顾怀安" -> "ဂူဟွိုင်းအန်း"' in asked, "a name the video says, spelled as saved"
        assert '"沈玉" -> "ရှန်ယွဲ့"' in asked
        assert '"CBD"' in asked, "a kept term is left as written"
        assert "misheard" in asked and '"王叔" -> "ဦးလေးဝမ်"' in asked, (
            "a saved name the transcript does not say may still be in it, misheard"
        )
    #: The outline is where the recap spells its names first; the saved spellings lead its
    #: list whatever it came back with, so every later pass spells them that way.
    assert outline_names[0][0].startswith("Names: ဂူဟွိုင်းအန်း, ရှန်ယွဲ့")


async def test_a_recap_with_nothing_kept_says_nothing_about_it(monkeypatch) -> None:
    asked: list[str] = []

    async def fake_ask(parts, *, system, schema, fast):
        asked.extend(p for p in parts if isinstance(p, str))
        if schema is recap._Outline:
            return None
        if schema is recap._Notes:
            n = sum(1 for p in parts if isinstance(p, str) and p.startswith("Scene "))
            return recap._Notes(notes=[recap._Note(events="Light is fast.", meaning="")] * n)
        n = parts[1].count("Scene ")
        return recap._Passages(passages=["Light is fast, but it is not instant. " * 8] * n)

    _writes_with(monkeypatch, fake_ask)
    lines = [Said("Light is fast.", 0, 2_000)]
    await recap.write(None, lines, duration_ms=30_000, language="en", heard="en")
    assert not any("already have a translation" in p or "exactly as written" in p for p in asked)


async def test_a_stray_passage_is_translated_with_the_saved_names(monkeypatch) -> None:
    """A chunk that fell back to its transcript is translated, and with the same list."""
    got: dict[str, object] = {}

    class Fake:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            got.update(keep=keep, names=names)
            return ["ဂူဟွိုင်းအန်း ရပ်လိုက်။" for _ in lines]

    monkeypatch.setattr(recap.translate, "translator", lambda: Fake())
    saved = {"顾怀安": "ဂူဟွိုင်းအန်း"}
    await recap._in_language(["顾怀安站住。"], language="my", keep=["CBD"], names=saved)
    assert got == {"keep": ("CBD",), "names": saved}
