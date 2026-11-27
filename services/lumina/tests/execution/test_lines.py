"""Heard words into subtitle lines, and those lines onto the speech."""

from __future__ import annotations

import numpy as np

from lumina.intelligence.languages import get_pack
from lumina.transcript import lines
from lumina.transcript.lines import Segment, Word
from lumina.transcript.speech import SAMPLE_RATE, speaking


def chars(text: str, start_ms: int, step_ms: int = 100) -> list[Word]:
    """One timed unit per character, the way Gemini times Chinese — punctuation rides on the
    character before it."""
    out: list[Word] = []
    at = start_ms
    for ch in text:
        if out and ch in "，。！？":
            last = out[-1]
            out[-1] = Word(last.text + ch, last.start_ms, last.end_ms)
            continue
        out.append(Word(ch, at, at + step_ms))
        at += step_ms
    return out


def test_every_engine_s_lines_are_cleaned_the_same_way() -> None:
    """Engines that time lines — Vertex, Seamless, Whisper on this machine — used to hand
    their lines on as they came, so a loop or an invented "thank you" over music reached the
    subtitles from those engines and not from the ones that time words."""
    heard = lines.Heard(
        lines=(
            Segment("Second, but sent first.", 3_000, 1_000),
            Segment(
                "  I am the Emperor of the Lord of the Lord of the Lord of the Lord!  ", 0, 2_000
            ),
            Segment("Thank you. Thank you. Thank you.", 5_000, 1_000),
            Segment("   ", 6_000, 500),
            Segment("Said at once.", 7_000, 0),
        )
    )
    out = lines.finish(heard, get_pack("en"))

    assert [s.text for s in out] == [
        "I am the Emperor of the Lord!",
        "Second, but sent first.",
        "Said at once.",
    ], "loops collapsed, inventions and empty lines dropped, in the order they were said"
    assert out[-1].duration_ms == lines.SHORTEST_MS, "a line timed at nothing still lasts"


def test_a_line_that_is_only_a_loop_is_dropped_whichever_engine_heard_it() -> None:
    """Judged on the words as heard. Judged after folding, as words were, nothing was left
    to fold and the loop passed as one pass of itself — "of the Lord" over a music bed, from
    every engine that times words."""
    loop = "of the Lord of the Lord of the Lord of the Lord"
    as_words = tuple(Word(w, i * 300, i * 300 + 250) for i, w in enumerate(loop.split()))
    assert lines.finish(lines.Heard(words=as_words), get_pack("en")) == []
    assert lines.finish(lines.Heard(lines=(Segment(loop, 0, 2_000),)), get_pack("en")) == []


def test_a_sentence_written_line_after_line_is_dropped_as_a_loop() -> None:
    """A model cycling on a whole sentence writes it a sentence — a line — at a time, and each
    line alone is fine. The run is the loop; what was said around it stays."""
    said = ["We start here.", *["Thank you."] * 3, "And we end here."]
    as_words = tuple(
        Word(word, i * 1_500 + j * 300, i * 1_500 + j * 300 + 250)
        for i, line in enumerate(said)
        for j, word in enumerate(line.split())
    )
    out = lines.finish(lines.Heard(words=as_words), get_pack("en"))
    assert [s.text for s in out] == ["We start here.", "And we end here."]


def test_a_line_said_again_is_not_a_loop() -> None:
    """People do repeat themselves: twice is speech, and a single word needs four passes —
    "No. No. No." is emphasis, as `collapse_loops` already allows within a line."""
    heard = lines.Heard(
        lines=(
            *(Segment("Thank you.", i * 1_000, 800) for i in range(2)),
            *(Segment("No.", 2_000 + i * 1_000, 800) for i in range(3)),
        )
    )
    assert [s.text for s in lines.finish(heard, get_pack("en"))] == ["Thank you."] * 2 + ["No."] * 3
    four = lines.Heard(lines=tuple(Segment("No.", i * 1_000, 800) for i in range(4)))
    assert lines.finish(four, get_pack("en")) == []


def test_words_are_grouped_into_lines_whichever_engine_timed_them() -> None:
    """Grouping is the language's rules, not the engine's: the same words make the same lines
    from Scribe, Chirp or Gemini."""
    words = (
        Word("Light", 0, 400),
        Word("is", 400, 600),
        Word("fast.", 600, 1_000),
        Word("But", 2_500, 2_800),
        Word("not", 2_800, 3_000),
        Word("instant.", 3_000, 3_600),
    )
    out = lines.finish(lines.Heard(words=words), get_pack("en"))
    assert [s.text for s in out] == ["Light is fast.", "But not instant."]
    assert out[0].words == words[:3], "the timed words are kept, for cutting by word"


def test_a_line_ends_at_the_sentence_not_where_the_clock_ran_out() -> None:
    """The real case: Gemini's own timings for a 9 s Chinese clip. A half-second pause after a
    full stop was too short for the old 700 ms rule, so the line ran on and was cut by the
    six-second ceiling between 如 and 果 — one word split across two subtitles."""
    raw = [
        ("大", 0.3, 0.4), ("家", 0.4, 0.6), ("好，", 0.6, 1.0), ("欢", 1.0, 1.2),
        ("迎", 1.2, 1.4), ("来", 1.4, 1.5), ("到", 1.5, 1.6), ("我", 1.6, 1.7),
        ("的", 1.7, 1.8), ("频", 1.8, 2.0), ("道。", 2.0, 2.6), ("今", 2.6, 2.8),
        ("天", 2.8, 3.0), ("我", 3.0, 3.1), ("们", 3.1, 3.2), ("来", 3.2, 3.4),
        ("聊", 3.4, 3.6), ("聊", 3.6, 3.8), ("怎", 3.8, 4.1), ("么", 4.1, 4.1),
        ("用", 4.1, 4.3), ("电", 4.3, 4.4), ("脑", 4.4, 4.7), ("剪", 4.7, 4.9),
        ("辑", 4.9, 5.1), ("视", 5.1, 5.2), ("频。", 5.2, 5.6), ("如", 6.1, 6.2),
        ("果", 6.2, 6.4), ("你", 6.4, 6.5), ("喜", 6.5, 6.7), ("欢", 6.7, 6.8),
        ("这", 6.8, 6.9), ("个", 6.9, 7.0), ("视", 7.0, 7.1), ("频，", 7.1, 7.4),
        ("请", 7.5, 7.7), ("点", 7.7, 7.9), ("赞", 7.9, 8.2), ("和", 8.2, 8.3),
        ("订", 8.3, 8.5), ("阅。", 8.5, 8.6),
    ]  # fmt: skip
    words = lines.words_from({"text": t, "start": a, "end": b} for t, a, b in raw)
    out = lines.group(words, get_pack("zh"))
    assert [s.text for s in out] == [
        "大家好，欢迎来到我的频道。",
        "今天我们来聊聊怎么用电脑剪辑视频。",
        "如果你喜欢这个视频，请点赞和订阅。",
    ]
    assert (out[1].start_ms, out[1].end_ms) == (2_600, 5_600)
    assert out[2].start_ms == 6_100


def test_a_short_sentence_said_in_one_breath_stays_with_the_next() -> None:
    """ "好。" alone would be a subtitle that flashes. Said straight into the next sentence, it
    belongs to it; after a real pause, it stands on its own."""
    run_on = chars("好。我们开始吧。", 0)
    assert [s.text for s in lines.group(run_on, get_pack("zh"))] == ["好。我们开始吧。"]

    paused = [*chars("好。", 0), *chars("我们开始吧。", 400)]
    assert [s.text for s in lines.group(paused, get_pack("zh"))] == ["好。", "我们开始吧。"]


def test_a_line_too_long_to_read_is_cut_at_its_comma() -> None:
    """Over two lines' worth of characters for the script. Cut where it can be — the clause —
    not at whichever character happened to overflow."""
    text = "我们今天要讲的是一个非常重要的问题，就是怎么用最简单的方法把视频剪得又快又好。"
    out = lines.group(chars(text, 0, step_ms=80), get_pack("zh"))
    assert [s.text for s in out] == [
        "我们今天要讲的是一个非常重要的问题，",
        "就是怎么用最简单的方法把视频剪得又快又好。",
    ]
    budget = 2 * get_pack("zh").typography.line_chars
    assert all(len(s.text) <= budget for s in out)


def test_a_chinese_file_heard_in_no_named_language_keeps_to_chinese_line_lengths() -> None:
    """A file heard in "auto" has no pack, and was held to 84 characters a line — the widest
    of any script. Chinese holds 32, and a translation cannot split a line, so the Burmese
    captions of a Chinese drama ran to four and five rows. The script it came back in says
    which limit is the right one."""
    text = (
        "政委，现在的雨势太大，地图可能有偏差，嫂子既然熟悉地形，那就是向导人选，"
        "要是顾团在，肯定也想第一眼看见他。"
    )
    out = lines.group(chars(text, 0, step_ms=100), None)
    budget = 2 * get_pack("zh").typography.line_chars
    assert len(out) > 1
    assert all(lines.seen(s.text) <= budget for s in out)
    assert "".join(s.text for s in out) == text


def test_an_english_file_heard_in_no_named_language_keeps_its_longer_lines() -> None:
    """The fix for Chinese must not cut English, which holds 42 characters a row, at 32."""
    said = "So we went up the hill, and then we came all the way back down again."
    words = [Word(w, i * 250, i * 250 + 200) for i, w in enumerate(said.split())]
    assert [s.text for s in lines.group(words, None)] == [said]


def test_with_no_punctuation_the_longest_pause_is_the_cut() -> None:
    """No sentence marks to go on, and too long for one subtitle: the speaker's own breath is
    the next best evidence of where one thought ends."""
    words = [
        Word(f"w{i}", i * 400 + (300 if i >= 6 else 0), i * 400 + 380 + (300 if i >= 6 else 0))
        for i in range(20)
    ]
    out = lines.group(words, get_pack("en"))
    assert out[0].text == "w0 w1 w2 w3 w4 w5", "cut where the 320 ms pause was"
    assert all(s.duration_ms <= lines.MAX_MS for s in out)


def test_a_full_stop_timed_as_its_own_word_still_ends_the_sentence() -> None:
    words = lines.words_from(
        [
            {"text": "Hello", "start": 0.0, "end": 0.5},
            {"text": "there", "start": 0.5, "end": 1.1},
            {"text": ".", "start": 1.1, "end": 1.1},
            {"text": "Next", "start": 1.4, "end": 1.8},
        ]
    )
    out = lines.group(words, get_pack("en"))
    assert [s.text for s in out] == ["Hello there.", "Next"]


def test_a_burmese_sentence_end_is_its_own_mark() -> None:
    """Burmese ends a sentence with ။ — a splitter that only knows "." runs every sentence of a
    Burmese video into the next."""
    words = [
        Word("မင်္ဂလာပါ။", 0, 1_200),
        Word("ဒီနေ့", 1_250, 1_700),
        Word("စမယ်။", 1_700, 2_400),
    ]
    out = lines.group(words, get_pack("my"))
    assert [s.text for s in out] == ["မင်္ဂလာပါ။", "ဒီနေ့စမယ်။"]


def test_burmese_heard_with_other_scripts_marks_is_folded_back() -> None:
    """The engine writes the Devanagari danda for ။ and slips in a Thai tone mark: shown as
    boxes, and the danda hid every sentence end. Auto-detected, so no pack says it is Burmese."""
    words = [
        Word("မင်္ဂလာပါ\u0964", 0, 1_200),
        Word("ဒီနေ့", 1_250, 1_700),
        Word("စမယ်ပေါ\u0e4a\u0964", 1_700, 2_400),
    ]
    out = lines.group(words, None)
    assert [s.text for s in out] == ["မင်္ဂလာပါ။", "ဒီနေ့စမယ်ပေါ။"]


def test_a_burmese_sentence_tail_heard_after_the_pause_goes_back_to_its_sentence() -> None:
    """Gemini times Burmese by the syllable and drifts at a breath: "သိလား။" lands after the
    pause, and opened the next line instead of ending its own."""
    words = [
        Word("စမ်း", 0, 400),
        Word("ခဲ့", 400, 700),
        Word("တာ", 700, 900),
        Word("သိ", 2_500, 2_600),
        Word("လား။", 2_600, 2_800),
        Word("၁၆၃၈", 2_900, 3_400),
        Word("မှာ", 3_400, 3_700),
        Word("စမ်းတယ်။", 3_700, 4_400),
    ]
    out = lines.group(words, get_pack("my"))
    assert [s.text for s in out] == ["စမ်းခဲ့တာသိလား။", "၁၆၃၈မှာစမ်းတယ်။"]


def test_a_tail_heard_long_after_the_sentence_is_the_next_speakers() -> None:
    """Paraformer at 1:15 (15 November): "来" opens "来晚了，肉没了", but the punctuation model,
    which reads text and hears no pause, wrote "招待来。晚了". As a tail it went back 5.9 s
    onto "…招待", and that subtitle stayed up through the silence."""
    words = [
        Word("那", 77_360, 77_580),
        Word("我", 77_580, 77_700),
        Word("就", 77_700, 77_840),
        Word("好", 77_840, 77_940),
        Word("好", 77_940, 78_190),
        Word("招", 78_200, 78_340),
        Word("待，", 78_340, 78_480),
        Word("招", 78_480, 78_640),
        Word("待", 78_640, 78_890),
        Word("来。", 84_780, 84_940),
        Word("晚", 84_940, 85_060),
        Word("了", 85_060, 85_260),
        Word("肉", 85_260, 85_420),
        Word("没", 85_420, 85_540),
        Word("了。", 85_540, 85_790),
    ]
    out = lines.group(words, get_pack("zh"))
    assert out[0].text == "那我就好好招待，招待"
    assert out[0].end_ms == 78_890, "off the screen when the speaker stops, not 6 s later"
    assert all("来" not in s.text or s.start_ms >= 84_780 for s in out)


def test_a_character_timed_two_seconds_late_still_finishes_its_word() -> None:
    """The same video at 4:48: "我洗洗", the second "洗" timed 2.0 s late, on the next speaker's
    first word. Decoded on its own, the audio before the pause says "洗洗": it goes back.

    For an engine whose marks are heard. Paraformer's are read (`Heard.read_marks`), and its
    lines no longer get this mending: far more often a piece after a pause that long was the
    other speaker (`test_with_read_marks_a_pause_is_never_joined_across`)."""
    words = [
        Word("让", 287_000, 287_200),
        Word("个", 287_200, 287_350),
        Word("地", 287_350, 287_500),
        Word("儿", 287_500, 287_600),
        Word("我", 287_600, 287_720),
        Word("洗", 287_720, 288_010),
        Word("洗。", 290_040, 290_200),
        Word("哎", 290_340, 290_500),
        Word("呦。", 290_500, 290_800),
    ]
    out = lines.group(words, get_pack("zh"))
    assert out[0].text == "让个地儿我洗洗。"


def _said(text: str, start_ms: int, step_ms: int = 200) -> list[Word]:
    """Characters said one after another from `start_ms`, a mark kept on the one before it."""
    out: list[Word] = []
    for ch in text:
        if out and not ch.isalnum():
            last = out[-1]
            out[-1] = Word(last.text + ch, last.start_ms, last.end_ms)
            continue
        at = start_ms + len(out) * step_ms
        out.append(Word(ch, at, at + step_ms))
    return out


def test_with_read_marks_a_pause_is_never_joined_across() -> None:
    """A drama, 15 November, Paraformer: the doctor thinks "恨不得捅你个透心凉", and 1.6 s later
    says "把衣服解开。" — a short sentence after a pause, which the drift mending sent back
    onto the thought; and "不傻，", 1.4 s before what follows it, which it sent forward."""
    thought = _said("恨不得捅你个透心凉，", 166_040)
    said = _said("把衣服解开。", thought[-1].end_ms + 1_590)
    reply = _said("不傻，", said[-1].end_ms + 3_000)
    rest = _said("这捡回来的媳妇儿还真是个宝贝。", reply[-1].end_ms + 1_390)
    words = thought + said + reply + rest

    out = lines.group(words, get_pack("zh"), read_marks=True)
    assert [s.text for s in out] == [
        "恨不得捅你个透心凉，",
        "把衣服解开。",
        "不傻，",
        "这捡回来的媳妇儿还真是个宝贝。",
    ]
    heard = lines.group(words, get_pack("zh"))
    assert heard[0].text == "恨不得捅你个透心凉，把衣服解开。", "heard marks: mended, as before"


def test_with_read_marks_a_sentence_said_in_one_breath_still_ends_a_line() -> None:
    """Between the quick lines of a drama there is often no pause, and the mark is the only
    sign of the turn: "你懂啥人家？" and the answer "那是团长夫人" run on."""
    words = _said("你懂啥人家？那是团长夫人，这就叫排场。", 0)
    out = lines.group(words, get_pack("zh"), read_marks=True)
    assert [s.text for s in out] == ["你懂啥人家？", "那是团长夫人，这就叫排场。"]


def test_with_read_marks_a_long_line_is_cut_at_a_pause_rather_than_a_guess() -> None:
    """Too long to stand, it has to be cut somewhere: at the comma the speaker paused on, not
    at the "。" the punctuation model guessed mid-breath ("清理的时候会。带出腐肉"); and at a
    comma rather than a hesitation inside a phrase ("一⟨430⟩见")."""
    first = _said("你看清楚点，", 0, 250)
    breath = first[-1].end_ms + 430
    second = _said("这就是贯穿伤肌肉组织严重受损里面的肉芽正在生长清理的时候会。", breath, 250)
    tail = _said("带出腐肉和脓血", second[-1].end_ms, 250)
    run = first + second + tail
    enders = frozenset("。")
    assert run[lines._best_cut(run, enders, read_marks=True)].text == "点，"
    assert run[lines._best_cut(run, enders)].text == "会。", "heard marks: the sentence end"

    phrase = _said("我这人有个毛病，一", 0) + _said("见穿白大褂的", 2_230)
    assert phrase[lines._best_cut(phrase, enders, read_marks=True)].text == "病，"


def test_read_marks_are_kept_when_a_piece_is_moved_into_place() -> None:
    heard = lines.Heard(words=(Word("好", 0, 200),), read_marks=True)
    assert heard.moved(5_000).read_marks is True


def test_a_burmese_syllable_stranded_before_a_pause_joins_its_word() -> None:
    words = [
        Word("ခေါ်တယ်။", 0, 1_200),
        Word("အ", 1_300, 1_300),
        Word("လင်း", 1_800, 2_100),
        Word("မြန်တယ်။", 2_100, 2_800),
    ]
    out = lines.group(words, get_pack("my"))
    assert [s.text for s in out] == ["ခေါ်တယ်။", "အလင်းမြန်တယ်။"]


def test_an_english_line_of_one_word_is_left_alone() -> None:
    words = [Word("Wait.", 0, 400), Word("So", 1_400, 1_600), Word("then", 2_700, 3_000)]
    out = lines.group(words, get_pack("en"))
    assert [s.text for s in out] == ["Wait.", "So", "then"]


def test_a_thai_transcript_keeps_its_thai() -> None:
    out = lines.group([Word("สวัสดีครับ", 0, 1_000)], get_pack("th"))
    assert [s.text for s in out] == ["สวัสดีครับ"]


# ── Onto the voice ──────────────────────────────────────────────────────────────────────────


def voice(*spans: tuple[int, int], total_ms: int = 6_000) -> np.ndarray:
    """Where someone is "speaking": a tone in silence, as the loudness detector hears it."""
    wave = np.zeros(total_ms * SAMPLE_RATE // 1000, dtype=np.float32)
    for a, b in spans:
        i, j = a * SAMPLE_RATE // 1000, b * SAMPLE_RATE // 1000
        t = np.arange(j - i) / SAMPLE_RATE
        wave[i:j] = 0.3 * np.sin(2 * np.pi * 220 * t)
    return speaking(wave)


def test_an_edge_rounded_late_moves_back_to_where_the_voice_starts() -> None:
    """Gemini reports tenths of a second. Speech that began at 1.04 s reported as 1.1 s is a
    subtitle visibly late — the waveform says where it really began."""
    out = lines.fit([Segment("hello", 1_100, 1_400)], voice((1_040, 2_460)))
    assert out[0].start_ms == 1_040
    assert out[0].end_ms == 2_460


def test_an_edge_on_silence_moves_forward_onto_the_voice() -> None:
    out = lines.fit([Segment("hello", 900, 1_700)], voice((1_060, 2_400)))
    assert out[0].start_ms == 1_060


def test_an_edge_moves_only_as_far_as_rounding_could_explain() -> None:
    """Correcting rounding, not re-timing: a voice half a second away is a different sound, and
    the engine's word stands."""
    out = lines.fit([Segment("hello", 1_000, 1_000)], voice((300, 2_000)))
    assert out[0].start_ms == 1_000 - lines.SNAP_MS


def test_two_lines_meeting_the_voice_never_overlap() -> None:
    said = [Segment("one", 1_000, 1_000), Segment("two", 2_050, 1_000)]
    out = lines.fit(said, voice((900, 3_200)))
    assert out[0].end_ms + lines.GAP_MS <= out[1].start_ms


def test_a_line_heard_over_silence_is_dropped() -> None:
    """A speech model writes words into a pause — "民生" in a gap 41 dB quieter than the lines
    either side — and translated, it became a caption over nothing."""
    said = [
        Segment("又闯祸了。", 500, 800),
        Segment("民生。", 2_700, 800),
        Segment("告状了。", 4_500, 800),
    ]
    out = lines.fit(said, voice((500, 1_300), (4_500, 5_300)))
    assert [s.text for s in out] == ["又闯祸了。", "告状了。"]


def test_a_word_timed_just_off_the_voice_is_kept() -> None:
    """The trailing word of a sentence cut in two, timed a little after the voice ends: within
    the reach an edge may move, so it is speech, not an invention."""
    out = lines.fit([Segment("娇。", 2_000 + lines.SNAP_MS - 40, 600)], voice((1_000, 2_000)))
    assert [s.text for s in out] == ["娇。"]


def test_a_line_past_what_was_measured_is_never_judged() -> None:
    said = [Segment("one", 1_000, 800), Segment("late", 7_000, 800)]
    out = lines.fit(said, voice((1_000, 1_800)))
    assert [s.text for s in out] == ["one", "late"]


# ── Spaced like subtitles ───────────────────────────────────────────────────────────────────


def test_a_flash_is_held_long_enough_to_read() -> None:
    out = lines.fit([Segment("Yes.", 1_000, 300)], None)
    assert out[0].duration_ms == lines.MIN_SHOW_MS


def test_a_blink_between_two_lines_is_closed() -> None:
    """A gap of a few frames is a flicker, not a pause anyone can use."""
    out = lines.fit([Segment("one", 0, 1_500), Segment("two", 1_650, 1_500)], None)
    assert out[0].end_ms == 1_650 - lines.GAP_MS


def test_a_held_line_never_runs_over_the_next() -> None:
    out = lines.fit([Segment("Yes.", 1_000, 200), Segment("No.", 1_400, 900)], None)
    assert out[0].end_ms == 1_400 - lines.GAP_MS
    assert out[1].start_ms == 1_400


# ── The words a line was made of ────────────────────────────────────────────────────────────


def test_a_line_keeps_the_timed_words_it_was_grouped_from() -> None:
    """The editor cuts by them: deleting "um" from the transcript removes exactly the stretch
    the engine timed for it, so each line has to remember its own words and their times."""
    heard = [
        Word("Um,", 0, 300),
        Word("this", 500, 700),
        Word("is", 720, 850),
        Word("it.", 870, 1_200),
    ]
    out = lines.group(heard, get_pack("en"))
    assert len(out) == 1
    assert out[0].words == tuple(heard)


def test_words_stay_on_the_source_clock_when_a_line_moves_onto_the_voice() -> None:
    """Meeting the voice moves a line's edges. Its words are where they were said — moving them
    with the edges would cut the wrong few hundred milliseconds out of the video."""
    said = [Word("hello", 1_100, 1_500), Word("there", 1_600, 2_500)]
    out = lines.fit([Segment("hello there", 1_100, 1_400, tuple(said))], voice((1_040, 2_460)))
    assert out[0].start_ms == 1_040
    assert out[0].words == tuple(said)


def test_a_line_read_from_a_file_has_no_words() -> None:
    assert Segment("Yes.", 0, 900).words == ()
