"""Speech Paraformer drops without a sign is found and heard again.

Decoding half a minute at once, Paraformer can lose its place and write nothing more of the
piece: on a drama it wrote one line and dropped the sixteen seconds after, which on their own
decoded as a whole exchange (15 November). The voice no word is near is found by loudness
(`speech.unheard`) and decoded on its own (`local._Sherpa.heard`). No model here: the
recognizer is a stand-in that answers as Paraformer did.
"""

from __future__ import annotations

import threading
import time
import wave as wavfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from lumina.platform.ai.vendors import local
from lumina.transcript import speech
from lumina.transcript.speech import SAMPLE_RATE, WINDOW_MS

# ── Where the voice no word is near ────────────────────────────────────────────────────────


def _voice(*spans_ms: tuple[int, int], length_ms: int = 20_000) -> np.ndarray:
    out = np.zeros(length_ms // WINDOW_MS, dtype=bool)
    for a, b in spans_ms:
        out[a // WINDOW_MS : b // WINDOW_MS] = True
    return out


def test_voice_with_no_word_near_it_is_unheard() -> None:
    voice = _voice((1_000, 3_000), (8_000, 12_000))
    words = [1_100, 1_400, 1_800, 2_300]
    assert speech.unheard(voice, words) == [speech.Stretch(8_000, 12_000)]


def test_voice_around_the_words_heard_is_theirs() -> None:
    """A word and the breath around it: voice within a second of where a word starts."""
    voice = _voice((1_000, 4_000))
    assert speech.unheard(voice, [1_200, 2_000, 2_900]) == []


def test_a_sigh_is_too_short_to_hear_again() -> None:
    voice = _voice((8_000, 8_000 + speech.UNHEARD_MS - WINDOW_MS))
    assert speech.unheard(voice, []) == []


def test_a_short_quiet_inside_unheard_voice_does_not_cut_it_in_two() -> None:
    voice = _voice((8_000, 8_900), (9_200, 10_000))
    assert speech.unheard(voice, []) == [speech.Stretch(8_000, 10_000)]


# ── Heard again ────────────────────────────────────────────────────────────────────────────


def _recording(path: Path, *spans_ms: tuple[int, int], length_ms: int = 20_000) -> Path:
    """A tone where someone speaks, quiet elsewhere."""
    samples = np.zeros(length_ms * SAMPLE_RATE // 1000, dtype=np.int16)
    for a, b in spans_ms:
        n = (b - a) * SAMPLE_RATE // 1000
        t = np.arange(n) / SAMPLE_RATE
        samples[a * 16 : a * 16 + n] = (np.sin(2 * np.pi * 220 * t) * 12_000).astype(np.int16)
    with wavfile.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(samples.tobytes())
    return path


class _Result:
    def __init__(self, said: list[tuple[str, float]]) -> None:
        self.tokens = [t for t, _ in said]
        self.timestamps = [s for _, s in said]
        self.text = "".join(self.tokens)


class _Stream:
    def __init__(self) -> None:
        self.samples = 0
        self.result = _Result([])

    def accept_waveform(self, rate: int, samples: np.ndarray) -> None:
        self.samples = samples.size


class _Recognizer:
    """Answers by what it is given: the whole recording as Paraformer did — the first line,
    then nothing — and anything shorter with `again`, in seconds from where it starts."""

    def __init__(self, again: list[tuple[str, float]]) -> None:
        self.again = again
        self.decoded: list[int] = []

    def create_stream(self) -> _Stream:
        return _Stream()

    def decode_stream(self, stream: _Stream) -> None:
        self.decoded.append(stream.samples)
        whole = stream.samples >= 19 * SAMPLE_RATE
        stream.result = _Result([("你", 1.0), ("好", 1.3)] if whole else self.again)


def _sherpa(recognizer: _Recognizer) -> Any:
    #: Built without its models: the recognizer is the stand-in, and there is no punctuation.
    made = object.__new__(local._Sherpa)
    made._recognizer = recognizer
    made._punctuation = None
    made._vad = None
    made._qwen = None
    return made


def test_speech_the_pieces_dropped_is_heard_again_and_kept_in_order(tmp_path) -> None:
    audio = _recording(tmp_path / "drama.wav", (1_000, 1_600), (8_000, 12_000))
    #: The stretch is decoded from 300 ms before it: "麻" at 0.1 s is in that margin.
    recognizer = _Recognizer([("麻", 0.1), ("烦", 0.5), ("一", 1.2), ("下", 1.5)])

    pieces = list(_sherpa(recognizer).heard(audio))

    assert [p.tokens for p in pieces] == [("你", "好"), ("烦", "一", "下")]
    second = pieces[1]
    assert second.at_ms == 8_000 - local.AGAIN_MARGIN_MS
    assert second.at_ms + round(second.starts[0] * 1000) == 8_200
    assert len(recognizer.decoded) == 4, "the whole piece once, the dropped stretch three times"


def test_a_stretch_heard_again_as_only_a_laugh_is_not_kept(tmp_path) -> None:
    audio = _recording(tmp_path / "drama.wav", (1_000, 1_600), (8_000, 12_000))
    recognizer = _Recognizer([("嘿", 0.5), ("嘿", 0.8), ("嗯", 1.2)])
    pieces = list(_sherpa(recognizer).heard(audio))
    assert [p.tokens for p in pieces] == [("你", "好")]


class _Music(_Recognizer):
    """Writes something different into the same bars each time they are cut differently, as
    Paraformer did over a clip's opening: "", "提问题", "сть" (23 November)."""

    def __init__(self, guesses: list[list[tuple[str, float]]]) -> None:
        super().__init__([])
        self.guesses = guesses

    def decode_stream(self, stream: _Stream) -> None:
        super().decode_stream(stream)
        if stream.samples < 19 * SAMPLE_RATE:
            stream.result = _Result(self.guesses.pop(0) if self.guesses else [])


def test_words_written_into_music_are_not_kept(tmp_path) -> None:
    audio = _recording(tmp_path / "clip.wav", (1_000, 1_600), (8_000, 12_000))
    recognizer = _Music([[("提", 0.5), ("问", 0.7), ("题", 1.6)], [], [("萨", 1.0), ("特", 1.2)]])
    pieces = list(_sherpa(recognizer).heard(audio))
    assert [p.tokens for p in pieces] == [("你", "好")]


def test_speech_heard_again_agrees_with_itself_give_or_take_an_edge() -> None:
    said = ("昨", "天", "踩", "缝", "纫", "机")
    assert local._agrees(said, [("天", "踩", "缝", "纫", "机", "你")])
    assert local._agrees(said, [(), ("昨", "天", "采", "逢", "人", "机")])
    assert not local._agrees(("提", "问", "题"), [(), ("萨", "特")])
    assert not local._agrees(("北", "斗"), [("没", "到"), ("到",)])


def test_a_sliver_between_two_cuts_is_never_decoded(tmp_path, monkeypatch) -> None:
    """Two cut points a window apart left 20 ms the model cannot take (onnxruntime: "Invalid
    input shape"), logged as an error ten times in one video."""
    audio = _recording(tmp_path / "drama.wav", (1_000, 1_600))
    monkeypatch.setattr(speech, "split_points", lambda w, max_ms: [19_000 * 16, 19_020 * 16])
    recognizer = _Recognizer([])
    list(_sherpa(recognizer).heard(audio))
    assert all(n >= local.SLIVER_MS * 16 for n in recognizer.decoded), recognizer.decoded


def test_tokens_heard_again_are_written_as_the_model_writes_them() -> None:
    assert local._spoken(["麻", "烦", "light", "is", "fa@@", "st", "啊"]) == "麻烦light is fast啊"


# ── Fed one utterance at a time ────────────────────────────────────────────────────────────


def test_with_silero_each_utterance_is_decoded_with_a_little_either_side(tmp_path) -> None:
    audio = _recording(tmp_path / "drama.wav", (1_000, 1_600), (8_000, 9_000))
    recognizer = _Recognizer([("麻", 0.3), ("烦", 0.6)])
    made = _sherpa(recognizer)
    made._vad = object()  #: set up; `_utterances` below answers for it
    made._utterances = lambda wave: [(1_000 * 16, 1_600 * 16), (8_000 * 16, 9_000 * 16)]

    pieces = list(made.heard(audio))

    pad = local.UTTERANCE_PAD_MS * 16
    assert recognizer.decoded == [600 * 16 + 2 * pad, 1_000 * 16 + 2 * pad]
    assert [p.at_ms for p in pieces] == [800, 7_800]


def test_utterances_a_breath_apart_do_not_share_it() -> None:
    """Padded past each other, the words in the breath would be decoded twice — once on each
    side — and written twice."""
    pad = 3_200
    spans = [(0, 16_000), (17_000, 30_000), (60_000, 70_000)]
    assert local._padded(spans, 72_000, pad) == [
        (0, 16_500),
        (16_500, 30_000 + pad),
        (60_000 - pad, 72_000),
    ]


# ── Stretches decoded side by side ─────────────────────────────────────────────────────────


class _Slow(_Recognizer):
    """Takes a while over each stretch, and counts how many it is decoding at once."""

    def __init__(self, again: list[tuple[str, float]]) -> None:
        super().__init__(again)
        self.now = 0
        self.most = 0
        self.lock = threading.Lock()

    def decode_stream(self, stream: _Stream) -> None:
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        time.sleep(0.05)
        #: Each stretch answers with where it is, so an answer out of order would show.
        stream.result = _Result([(str(stream.samples), 0.1)])
        with self.lock:
            self.now -= 1
            self.decoded.append(stream.samples)


def _utterances(made: Any, count: int) -> None:
    made._vad = object()
    #: Stretches of growing length, so each is told apart by its size.
    made._utterances = lambda wave: [
        ((1_000 + 1_500 * i) * 16, (1_000 + 1_500 * i + 300 + 20 * i) * 16) for i in range(count)
    ]


def test_stretches_decoded_side_by_side_come_back_in_order(tmp_path) -> None:
    """Four at a time on one copy of the models (`config.asr_parallel`): twice as fast on a
    drama, and the same words in the same order as one at a time (19 November)."""
    audio = _recording(tmp_path / "drama.wav", length_ms=20_000)

    one = _sherpa(_Slow([]))
    _utterances(one, 8)
    alone = [p.tokens for p in one.heard(audio)]

    recognizer = _Slow([])
    four = _sherpa(recognizer)
    four._parallel = 4
    _utterances(four, 8)
    together = [p.tokens for p in four.heard(audio)]

    assert together == alone and len(together) == 8
    assert recognizer.most == 4, "four at once, never more"


def test_one_at_a_time_is_one_at_a_time(tmp_path) -> None:
    recognizer = _Slow([])
    made = _sherpa(recognizer)
    _utterances(made, 4)
    list(made.heard(_recording(tmp_path / "drama.wav", length_ms=20_000)))
    assert recognizer.most == 1


# ── Qwen's words on Paraformer's times ─────────────────────────────────────────────────────


def test_what_qwen_writes_is_split_into_the_units_paraformer_times() -> None:
    assert local._written_units("沈毅。这 light 30块…") == [
        ("沈", ""),
        ("毅", "。"),
        ("这", ""),
        ("light", ""),
        ("30", ""),
        ("块", "…"),
    ]


def test_each_word_qwen_wrote_takes_the_time_paraformer_heard_it_at() -> None:
    heard = [("慧", 1.0), ("演", 1.2), ("之", 1.4), ("前", 1.6)]
    #: "会" where Paraformer heard "慧": the same place, so the same time.
    assert local._on_times(["会", "演", "之", "前"], heard, 3.0) == [1.0, 1.2, 1.4, 1.6]


def test_a_word_only_qwen_wrote_goes_between_its_neighbours() -> None:
    heard = [("老", 1.0), ("实", 1.2), ("交", 1.4), ("代", 1.6)]
    times = local._on_times(["你", "老", "实", "交", "代", "你", "这"], heard, 2.5)
    assert times[1:5] == [1.0, 1.2, 1.4, 1.6]
    assert times[0] == pytest.approx(0.8)
    assert times[5:] == pytest.approx([1.8, 2.0])
    assert times == sorted(times)


def test_with_nothing_paraformer_heard_the_words_are_spread_over_the_piece() -> None:
    assert local._on_times(["好", "的"], [], 2.0) == [0.0, 1.0]


class _Qwen:
    def __init__(self, text: str) -> None:
        self.text = text

    def create_stream(self) -> _Stream:
        return _Stream()

    def decode_stream(self, stream: _Stream) -> None:
        stream.result = _Result([])
        stream.result.text = self.text


def test_with_qwen_its_words_and_marks_are_kept_on_paraformer_times(tmp_path) -> None:
    audio = _recording(tmp_path / "drama.wav", (1_000, 2_000))
    #: Paraformer hears it as one run, with no mark; Qwen hears the seller answer.
    heard = _Result([("重", 0.2), ("样", 0.4), ("的", 0.6), ("放", 1.0), ("心", 1.2)])
    recognizer = _Recognizer([])
    recognizer.decode_stream = lambda stream: setattr(stream, "result", heard)  # type: ignore[method-assign]
    made = _sherpa(recognizer)
    made._qwen = _Qwen("重样的。放心…")

    piece = made._decoded(local.speech.read_wav(audio), 0, 16_000 * 3)
    words = local._timed(piece)

    assert [w.text for w in words] == ["重", "样", "的。", "放", "心…"]
    assert [w.start_ms for w in words] == [200, 400, 600, 1_000, 1_200]
