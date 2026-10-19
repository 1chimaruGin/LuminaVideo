"""The recap's scenes, budgets, sentences, chunks and the checks on what a model writes."""

from __future__ import annotations

from itertools import pairwise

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
        spoken = budget(scene, code)
        assert spoken == round(30 * recap.SPEAKING_SHARE * recap.SPOKEN_CPS[code])
        assert (spoken > read * 1.5) if code == "my" else (spoken < read), code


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


@pytest.mark.anyio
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


@pytest.mark.anyio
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


@pytest.mark.anyio
@pytest.mark.parametrize("narrator", ["third", "first"])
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

    monkeypatch.setattr(recap, "writes", lambda: True)
    monkeypatch.setattr(recap, "_ask", fake_ask)
    written = await recap.write(
        None, lines, duration_ms=900_000, language="en", heard="zh", narrator=narrator
    )
    assert written and all(w.text.startswith("Shen Yi") for w in written)
    assert groups > 2 and len(briefs) == groups, "one call per part"
    assert all(recap.VOICES[narrator] in b for b in briefs)
    other = "first" if narrator == "third" else "third"
    assert not any(recap.VOICES[other] in b for b in briefs)
    middle = next(h for h in headers if f"part 2 of {groups}" in h)
    assert "What has happened so far:\nThey meet." in middle
    assert "This part: They argue." in middle and "Coming next: They marry." in middle
    assert "Open with a hook" in next(h for h in headers if f"part 1 of {groups}" in h)
    #: Two passes: the analyst reads the dialogue, the teller only the analyst's notes.
    assert len(understood) == groups
    assert any("line 0" in p for p in understood[0] if isinstance(p, str))
    assert all("line " not in t for t in told_from), "the teller never sees the dialogue"
    assert all("events: She refuses him." in t for t in told_from)


def test_a_burmese_recap_is_told_in_recap_burmese_not_subtitle_burmese() -> None:
    """The pack's own suffix asks for caption-short sentences — the delivery of a dub."""
    from lumina.intelligence.languages import get_pack

    assert recap.style_for("my") == recap.STYLES["my"]
    assert get_pack("my").llm_profile.system_suffix not in recap.style_for("my")
    assert recap.style_for("en") == get_pack("en").llm_profile.system_suffix


def test_gemini_writes_the_recap_where_claude_is_not_set_up(monkeypatch) -> None:
    """With Claude the only writer, a Gemini-only deployment recapped every video as its own
    transcript — Chinese lines, voice and captions on a project recapped into Burmese."""
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "gemini_api_key", "set")
    assert recap.engine() == "gemini" and recap.writes()
    monkeypatch.setattr(settings, "anthropic_api_key", "set")
    assert recap.engine() == "claude"
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "gemini_api_key", None)
    assert recap.engine() is None and not recap.writes()


@pytest.mark.anyio
async def test_a_passage_not_in_the_recap_s_language_is_translated_into_it(monkeypatch) -> None:
    """The voice speaks and the captions draw these, so both are in the language the recap was
    asked for — even where the writer fell back to the video's own words."""
    asked: list[tuple[str, str, list[str]]] = []

    class Fake:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None):
            asked.append((source, target, list(lines)))
            return ["ဘာသာပြန်ထားသည်။" for _ in lines]

    monkeypatch.setattr(recap.translate, "translator", lambda: Fake())
    texts = ["那不一样。", "မင်္ဂလာပါ။", "", "这话是能随便说的吗"]
    out = await recap._in_language(texts, language="my")
    assert out == ["ဘာသာပြန်ထားသည်။", "မင်္ဂလာပါ။", "", "ဘာသာပြန်ထားသည်။"]
    assert asked == [("zh", "my", ["那不一样。", "这话是能随便说的吗"])]


@pytest.mark.anyio
async def test_passages_already_in_the_recap_s_language_are_not_translated(monkeypatch) -> None:
    def refuse():
        raise AssertionError("nothing needed translating")

    monkeypatch.setattr(recap.translate, "translator", refuse)
    texts = ["Light is fast.", "", "42"]
    assert await recap._in_language(texts, language="en") == texts


@pytest.mark.anyio
async def test_without_a_model_the_transcript_fills_its_scenes(monkeypatch) -> None:
    """Offline the recap is the transcript, so every stage after this still runs for real."""
    monkeypatch.setattr(recap, "writes", lambda: False)
    lines = [Said("Light is fast.", 0, 2_000), Said("It is not instant.", 14_000, 16_000)]
    written = await recap.write(None, lines, duration_ms=30_000, language="en", heard="en")
    assert [w.text for w in written] == ["Light is fast.", "It is not instant."]
    _tiled([(w.start_ms, w.start_ms + w.duration_ms) for w in written], 0, 30_000)
