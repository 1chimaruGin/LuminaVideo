"""A dub's line lands where it was said, and is said whole, at one steady pace.

On a drama dubbed into Burmese at 1.2x, 20 of 76 lines needed more than that to fit, and the
fit's speed-up multiplied the creator's pace — lines came out at 1.8x (23 November); on
another, a third of the lines ran between 1.25x and 1.5x and 72 were cut (24 November).
So a dub is never squeezed: a long line starts a moment early into the quiet before it, or
holds the next line back (`speak.layout`), and a line too long to say in its time is written
shorter (`translate.speakable`) — at translation, again once spoken (`stages.speaking`), and
by "Fix the pace".
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

import pytest

from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.intelligence import translate
from lumina.transcript.lines import Segment

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")


def _tone(seconds: float) -> bytes:
    return b"".join(
        int(8000 * math.sin(2 * math.pi * 440 * i / speak.RATE)).to_bytes(2, "little", signed=True)
        for i in range(int(speak.RATE * seconds))
    )


def _heard(wav: bytes) -> tuple[int, int]:
    """Where the voice is heard in a placed track: its first and last loud 10 ms, in ms."""
    pcm = wav[44:]
    step = speak.RATE // 100 * speak.WIDTH
    loud = [
        i // step * 10
        for i in range(0, len(pcm) - 1, step)
        if abs(int.from_bytes(pcm[i : i + 2], "little", signed=True)) > 200
        or abs(int.from_bytes(pcm[i + 2 : i + 4], "little", signed=True)) > 200
    ]
    return (loud[0], loud[-1]) if loud else (-1, -1)


# ── Placed ────────────────────────────────────────────────────────────────────────────────


@needs_ffmpeg
async def test_every_line_is_said_at_the_chosen_pace_and_whole() -> None:
    """3 s of speech at 1.2x, in a 1 s room: 2.5 s, whole — the creator's pace and nothing
    more, rather than squeezed to fit (which made it 1.8x, 23 November) or cut."""
    cues = [speak.Cue("long", 0, 1000), speak.Cue("next", 1000, 1000)]
    wav, spans = await speak.place(cues, [_tone(3), b""], total_ms=4000, speed=1.2)
    start, end = _heard(wav)
    assert start == 0
    assert 2450 <= end <= 2510, end
    assert spans[0][0] == 0 and abs(spans[0][1] - 2500) <= 10, spans[0]


@needs_ffmpeg
@pytest.mark.parametrize("fill", [False, True], ids=["dub", "recap"])
async def test_a_line_listed_last_is_said_at_its_own_moment(fill: bool) -> None:
    """A line added in the editor is listed after the others wherever it is said. Placed in
    the order listed, the line from minute seven of an episode went after the end of the video
    and was never heard (26 November); it is said at its own moment, and its span comes back
    where it was listed, for its caption to follow."""
    cues = [
        speak.Cue("first", 0, 1000),
        speak.Cue("last", 6000, 1000),
        speak.Cue("added in the middle", 3000, 1000),
    ]
    clips = [_tone(0.5), _tone(0.5), _tone(0.5)]
    wav, spans = await speak.place(cues, clips, total_ms=8000, fill=fill)
    assert spans[2][0] == 3000 and spans[2][1] > 3400, spans
    assert spans[1][0] == 6000 and spans[0][0] == 0, spans
    pcm = wav[44:]
    at = speak.RATE * 3200 // 1000 * speak.WIDTH
    middle = pcm[at : at + speak.RATE // 100 * speak.WIDTH]
    loudest = max(
        abs(int.from_bytes(middle[i : i + 2], "little", signed=True))
        for i in range(0, len(middle), 2)
    )
    assert loudest > 1000, "the line is not heard at its moment"


@needs_ffmpeg
async def test_a_long_line_starts_a_moment_early_into_the_quiet_before_it() -> None:
    """1.5 s of speech in a 1.2 s room, nothing said before it: it starts 0.3 s early and is
    said whole at its own pace, rather than sped up."""
    cues = [speak.Cue("line", 1000, 1200), speak.Cue("next", 2200, 500)]
    wav, _spans = await speak.place(cues, [_tone(1.5), b""], total_ms=3000)
    start, end = _heard(wav)
    assert 690 <= start <= 710, start
    assert 2150 <= end <= 2200, end


@needs_ffmpeg
async def test_a_line_never_starts_early_over_the_line_before() -> None:
    """Back to back with the line before, there is no quiet to start into: it waits a breath
    after the line before, which is heard to its end."""
    cues = [speak.Cue("before", 0, 1000), speak.Cue("line", 1000, 1200)]
    wav, spans = await speak.place(cues, [_tone(1.0), _tone(1.5)], total_ms=2200)
    assert spans[1][0] == 1000 + speak.GAP_MS
    pcm = wav[44:]
    at = speak.RATE * 950 // 1000 * speak.WIDTH
    near_end = pcm[at : at + speak.RATE // 100 * speak.WIDTH]  # 10 ms, before the next line
    loudest = max(
        abs(int.from_bytes(near_end[i : i + 2], "little", signed=True))
        for i in range(0, len(near_end), 2)
    )
    assert loudest > 1000, "the line before was cut for this one to start early"


def test_a_line_that_runs_on_holds_the_next_back_until_a_pause_takes_it_up() -> None:
    """A line still too long after starting early runs on, and the next waits a breath for
    it rather than either being cut. A pause long enough soaks the delay up: the line after
    it is back on its own moment."""
    cues = [
        speak.Cue("long", 1000, 1000),
        speak.Cue("pushed", 2000, 1000),
        speak.Cue("on time", 6000, 1000),
    ]
    spans = speak.layout(cues, [2000, 1000, 1000], total_ms=8000)
    assert spans[0] == (1000 - speak.LEAD_MS, 3000 - speak.LEAD_MS)
    assert spans[1] == (2700 + speak.GAP_MS, 3700 + speak.GAP_MS)
    assert spans[2] == (6000, 7000)


def test_a_line_cut_short_is_said_whole_once_the_next_line_is_moved_later() -> None:
    """Three seconds to say with the next line a second later: ended to keep that one at most
    `MOST_LATE_MS` late. Giving it the time in the editor — its end dragged on, the next line
    pushed along — is the next line's new moment, and the line is said whole."""
    spans = speak.layout(
        [speak.Cue("long", 0, 1000), speak.Cue("next", 1000, 1000)], [3000, 1000], 6000
    )
    assert spans[0][1] - spans[0][0] < 3000, "cut short to keep the next line near its moment"
    given = speak.layout(
        [speak.Cue("long", 0, 3100), speak.Cue("next", 3100, 900)], [3000, 1000], 6000
    )
    assert given[0] == (0, 3000)
    #: A breath after it, a moment past its own new start.
    assert given[1][0] == 3000 + speak.GAP_MS


def test_in_dialogue_with_no_pauses_the_delay_never_builds_past_the_limit() -> None:
    """Every line half again too long, back to back: left alone, the delay grows with every
    line (30 s on average across a real episode). It is held at `MOST_LATE_MS`, the line
    before ended to make way."""
    cues = [speak.Cue(f"{i}", i * 1000, 1000) for i in range(60)]
    spans = speak.layout(cues, [1500] * 60, total_ms=70_000)
    assert max(s - c.start_ms for c, (s, _) in zip(cues, spans, strict=True)) <= speak.MOST_LATE_MS
    for (_, end), (start, _) in itertools.pairwise(spans):
        assert start >= end + speak.GAP_MS, "never two lines at once"


def test_a_line_moved_to_its_voice_is_placed_again_from_where_it_was_said() -> None:
    """The caption follows the voice (`dubtrack.follow`), but the voice is placed from the
    moment the line was said — or every new voice would move every line again. A line moved
    by hand since is placed from where it was put."""
    from types import SimpleNamespace

    from lumina.execution import dubtrack

    kept = {"s": {"said": [1000, 800], "placed": [700, 1500]}}
    followed = SimpleNamespace(id="s", source_start_ms=700, duration_ms=1500)
    assert dubtrack.moment(followed, kept) == (1000, 800)  # type: ignore[arg-type]
    by_hand = SimpleNamespace(id="s", source_start_ms=900, duration_ms=1500)
    assert dubtrack.moment(by_hand, kept) == (900, 1500)  # type: ignore[arg-type]


def test_words_shortened_for_the_voice_are_kept_for_reset_pace() -> None:
    """Shortened twice, a line goes back to its first wording; retyped by hand in between,
    to what the creator typed. In the record "Reset pace" reads."""
    from types import SimpleNamespace

    from lumina.execution.stages.speaking import remember_shortened

    scene = SimpleNamespace(id="s", source_start_ms=1000, duration_ms=2000)
    field = "translations.my"
    undo: dict = {}
    remember_shortened(undo, scene, field, "the whole line", "the line")  # type: ignore[arg-type]
    remember_shortened(undo, scene, field, "the line", "line")  # type: ignore[arg-type]
    assert undo["s"]["before"]["text"] == {field: "the whole line"}
    assert undo["s"]["after"]["text"] == {field: "line"}
    assert undo["s"]["before"]["start"] == undo["s"]["after"]["start"] == 1000

    remember_shortened(undo, scene, field, "typed by hand", "typed")  # type: ignore[arg-type]
    assert undo["s"]["before"]["text"] == {field: "typed by hand"}


def test_only_the_end_of_the_video_cuts_a_line_and_a_silent_line_takes_no_time() -> None:
    cues = [speak.Cue("", 0, 500), speak.Cue("last", 1000, 1000)]
    assert speak.layout(cues, [0, 3000], total_ms=2500) == [(0, 0), (1000 - speak.LEAD_MS, 2500)]


# ── Written to fit ────────────────────────────────────────────────────────────────────────


def test_a_line_s_speaking_time_comes_from_the_measured_rate() -> None:
    #: Burmese is measured at 12 characters a second, spaces left out.
    assert translate.spoken_ms("က" * 24, "my") == 2000
    assert translate.spoken_ms("abc", "en") is None, "no rate measured: nothing assumed"


async def test_only_lines_too_long_to_say_are_tightened(monkeypatch) -> None:
    asked: list[tuple[list[str], list[int]]] = []

    async def condense(lines: list[str], budgets: list[int], *, language: str) -> list[str]:
        asked.append((lines, budgets))
        return ["short" for _ in lines]

    monkeypatch.setattr(translate, "condense", condense)
    fits = "က" * 12  # 1 s, in a 1 s room
    over = "က" * 36  # 3 s, in a 1 s room
    out = await translate.speakable([fits, over, ""], [1000, 1000, 1000], language="my")
    assert out == [fits, "short", ""]
    [(lines, budgets)] = asked
    assert lines == [over]
    #: The share of its letters a voice says in the room, at the ease allowed.
    assert budgets == [int(36 * 1000 * translate.SPOKEN_EASE / 3000)]


async def test_a_spoken_line_is_shortened_to_its_room_and_no_further(monkeypatch) -> None:
    """Generating the voice with long lines shortened: a line taking three seconds in a
    two-second room is asked for two seconds' worth of its letters — the room, not a margin
    under it. Asked for less, the rewrite cut words it had time for (26 November)."""
    from types import SimpleNamespace

    from lumina.execution import dubtrack
    from lumina.execution.stages import speaking

    asked: list[list[int]] = []

    async def condense(lines: list[str], budgets: list[int], *, language: str) -> list[str]:
        asked.append(budgets)
        return lines

    scene = SimpleNamespace(id="s", caption="", translations={})
    line = "က" * 30

    async def said(*_: object) -> list[dubtrack.Said]:
        return [dubtrack.Said(scene, line, 3000, 2000)]  # type: ignore[arg-type]

    async def flush() -> None:
        return None

    monkeypatch.setattr(translate, "condense", condense)
    monkeypatch.setattr(dubtrack, "said", said)
    ctx = SimpleNamespace(session=SimpleNamespace(flush=flush), assets=None)
    project = SimpleNamespace(id="p", language="my", source_language="zh")
    await speaking.shorten_long(ctx, project, [])  # type: ignore[arg-type]
    assert asked == [[20]], "two thirds of its letters: what fits in two of its three seconds"


async def test_a_language_with_no_measured_rate_is_left_as_it_was(monkeypatch) -> None:
    async def condense(*_: object, **__: object) -> Sequence[str]:
        raise AssertionError("nothing to measure it by")

    monkeypatch.setattr(translate, "condense", condense)
    assert await translate.speakable(["a" * 300], [500], language="en") == ["a" * 300]


async def test_a_busy_engine_leaves_the_translation_as_it_was(monkeypatch) -> None:
    """Gemini answered 503 to the shortening (23 November). The translation it follows is done
    and right: it is kept, not failed for want of a shorter line. Anything else still raises."""

    async def busy(*_: object, **__: object) -> Sequence[str]:
        raise TimeoutError("the engine is busy")

    monkeypatch.setattr(translate, "condense", busy)
    over = "က" * 36
    assert await translate.speakable([over], [1000], language="my") == [over]

    async def broken(*_: object, **__: object) -> Sequence[str]:
        raise ValueError("our own bug")

    monkeypatch.setattr(translate, "condense", broken)
    with pytest.raises(ValueError):
        await translate.speakable([over], [1000], language="my")


def test_a_line_s_room_runs_to_the_next_line_said() -> None:
    """With real places, the room is up to the next line spoken — a joined line ("") has
    none of its own, so the run it joined reaches past it."""
    segments = [Segment("a", 0, 1000), Segment("b", 1500, 500), Segment("c", 3000, 800)]
    assert translate._rooms(segments, ["A", "", "C"], timed=True) == [3000, 500, 800]
    assert translate._rooms(segments, ["A", "B", "C"], timed=False) == [1000, 500, 800]
