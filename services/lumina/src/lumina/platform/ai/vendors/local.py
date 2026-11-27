"""The transcription engines that run on this machine: Paraformer (sherpa-onnx), Whisper
(faster-whisper), Seamless, and the even split that spreads known text over a recording when
nothing can listen."""

from __future__ import annotations

import asyncio
import difflib
import itertools
import json
import threading
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Protocol

import numpy as np
import structlog

from lumina.config import get_settings
from lumina.intelligence.languages import get_pack
from lumina.platform.ai.hearing import Hears, NoSpeechError
from lumina.transcript import speech
from lumina.transcript.lines import Heard, Segment, Word

log = structlog.get_logger(__name__)


class EvenSplit:
    """The no-engine fallback.

    Distributes text it was given across the duration. Given nothing it returns **nothing** —
    not a segment reading "No speech detected", which was the old behaviour and was worse than
    it looks: that string is not empty, so every check for "did we get anything" passed, and it
    became the script. One upload produced a 300-second scene whose narration was the words
    "No speech detected", padded out with filler.

    An empty result is a state the caller has to handle. A plausible-looking sentence is a
    fabrication that travels all the way to the rendered video.
    """

    name = "even-split"
    #: Hears nothing: the times are the text's share of the file.
    hears: ClassVar[Hears] = Hears(timing="guessed", detects=False, runs="here")

    def __init__(self, known_text: str = "") -> None:
        self._text = known_text

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        sentences = [s.strip() for s in self._text.replace("\n", " ").split(".") if s.strip()]
        if not sentences:
            return Heard()

        # Weighted by length rather than split evenly: an even split visibly lags on a long
        # sentence, and a caption drifting out of sync is the first thing anyone notices.
        total = sum(len(s) for s in sentences)
        out: list[Segment] = []
        at = 0
        for s in sentences:
            share = round(duration_ms * len(s) / total) if total and duration_ms else 2500
            out.append(Segment(f"{s}.", at, max(600, share)))
            at += max(600, share)
        return Heard(lines=tuple(out))


#: Paraformer times where each character starts, not where it ends. A character is about a
#: quarter of a second in ordinary Chinese speech, so one ends there or where the next starts,
#: whichever is sooner — and a longer gap reads as the pause it is, which is where `group`
#: breaks lines. `lines.fit` then puts each line's edges onto the voice itself.
CHAR_MS = 250
#: The longest stretch decoded at once. Paraformer is non-autoregressive: it reads a whole
#: stretch in one pass, so memory grows with its length, and half a minute keeps the peak
#: near 600 MB however long the video.
PIECE_MS = 30_000
#: Decoding a piece, Paraformer can lose its place and write nothing more of it: half a minute
#: of a drama gave one line and dropped the sixteen seconds after, which on their own decoded
#: as "麻烦一下帮我把赵雪玲叫出来说有事儿" and the reply. Shorter pieces only make it rarer
#: (13 such holes in fifteen minutes at 30 s, 7 at 6 s), so what the pieces leave unwritten
#: is decoded again on its own (`speech.unheard`): 10 of the 13 came back, for 6 s more on
#: 43 s (15 November). This much either side of such a stretch, so its edges are not clipped.
AGAIN_MARGIN_MS = 300
#: Loudness cannot tell a voice from a score, so a stretch heard again may be only music, and
#: decoded on its own the model writes words into it anyway: "提纲" over a clip's opening bars,
#: where Silero's utterance around it had decoded as nothing. So what a stretch says is checked
#: by decoding it twice more, cut this far either side instead, and kept only if at least
#: `AGAIN_AGREES` of its words come back in one of them. Speech says the same thing however it
#: is cut, give or take a character at an edge — 42 of 44 lines of a drama, the two lost a lone
#: "是" and a "别动" misheard three ways; that opening wrote "", "提问题" and "сть" (23 November).
AGAIN_CHECK_MS = (0, 800)
AGAIN_AGREES = 0.5
#: Heard again on its own, a stretch of a laugh, a sigh or a hummed tune comes back as nothing
#: but these: not a line anyone needs, so not kept.
_FILLERS = frozenset("嗯啊哦呃嘿哈唉哎呀诶喔噢呵哼啦")
#: A piece shorter than this is the quiet between two cut points, not something said.
SLIVER_MS = 250
#: With Silero set up (`SILERO_VAD_MODEL`), the pieces are its utterances rather than loudness
#: cuts: each one sentence or a few, which is how Paraformer is meant to be fed. On a fifteen-
#: minute drama that wrote every character the loudness cuts did, and some they lost ("听媳妇
#: 儿的", "事实唯一的办法"), in 42 s instead of 62 (15 November). It does not keep songs out:
#: singing is a voice to it, and no threshold dropped the lyrics without also dropping lines
#: said over the score. This much of the recording either side of an utterance, so its first
#: and last characters are whole — never past halfway to the next one, so none is decoded twice.
UTTERANCE_PAD_MS = 200
#: Silero's own settings: a pause this long ends an utterance, and one is cut here at the
#: longest, under `PIECE_MS`. Its default threshold (0.5); lower kept as much music as speech.
VAD_SILENCE_S = 0.3
VAD_LONGEST_S = 20.0
#: The most Qwen3-ASR may write for one piece. Half a minute of quick Chinese is under 250
#: characters with their marks; sherpa's default of 128 cut long pieces short.
QWEN_TOKENS = 512
#: A unit Qwen wrote that Paraformer did not hear goes this far after the one before it, or
#: before the one after, when nothing on the other side is timed: about one character.
_UNHEARD_STEP_S = 0.2


@dataclass(frozen=True, slots=True)
class _Piece:
    """What the model heard in one stretch: its tokens, where each starts (seconds into the
    stretch), and the same text with punctuation put in ("" with no punctuation model)."""

    at_ms: int
    tokens: tuple[str, ...]
    starts: tuple[float, ...]
    punctuated: str


class _Hearing(Protocol):
    def heard(self, audio: Path) -> Iterator[_Piece]: ...


class _Sherpa:
    """Paraformer, the punctuation model, Silero and Qwen3-ASR, through sherpa-onnx. The only
    code here that knows sherpa's API; everything about turning its answer into words is
    `Paraformer`'s.

    The stretches of speech are decoded `parallel` at a time, on threads sharing one copy of
    the models, each stretch on streams of its own — which sherpa-onnx allows, and which is
    where the time goes: Qwen writes one token after another, so threads on one stretch buy
    little, and stretches side by side buy most (`config.asr_parallel`).
    """

    #: One at a time unless told otherwise — and for a stand-in built without `__init__`.
    _parallel = 1
    #: The punctuation model was not measured shared between threads, so it is not shared.
    _marking = threading.Lock()

    def __init__(
        self,
        model_dir: Path,
        punctuation_dir: Path | None,
        threads: int,
        vad_model: Path | None = None,
        qwen_dir: Path | None = None,
        parallel: int = 1,
    ) -> None:
        import sherpa_onnx  # imported here: optional dependency (the `asr` extra)

        self._parallel = max(1, parallel)
        self._marking = threading.Lock()

        self._qwen: Any = None
        if qwen_dir is not None:
            self._qwen = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
                conv_frontend=str(qwen_dir / "conv_frontend.onnx"),
                encoder=str(qwen_dir / "encoder.int8.onnx"),
                decoder=str(qwen_dir / "decoder.int8.onnx"),
                tokenizer=str(qwen_dir / "tokenizer"),
                num_threads=threads,
                sample_rate=speech.SAMPLE_RATE,
                max_new_tokens=QWEN_TOKENS,
                max_total_len=QWEN_TOKENS * 2,
            )

        self._vad: Any = None
        if vad_model is not None:
            self._vad = sherpa_onnx.VadModelConfig()
            self._vad.silero_vad.model = str(vad_model)
            self._vad.silero_vad.min_silence_duration = VAD_SILENCE_S
            self._vad.silero_vad.max_speech_duration = VAD_LONGEST_S
            self._vad.sample_rate = speech.SAMPLE_RATE
            self._vad.num_threads = 1

        self._recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(model_dir / "model.int8.onnx"),
            tokens=str(model_dir / "tokens.txt"),
            num_threads=threads,
            sample_rate=speech.SAMPLE_RATE,
        )
        self._punctuation = (
            sherpa_onnx.OfflinePunctuation(
                sherpa_onnx.OfflinePunctuationConfig(
                    model=sherpa_onnx.OfflinePunctuationModelConfig(
                        ct_transformer=str(punctuation_dir / "model.int8.onnx"),
                        num_threads=threads,
                    )
                )
            )
            if punctuation_dir is not None
            else None
        )

    def heard(self, audio: Path) -> Iterator[_Piece]:
        """Each piece the recording is cut into (`_pieces`), decoded; then each stretch of
        voice the pieces left unwritten, decoded on its own (`speech.unheard`). In time order."""
        wave = speech.read_wav(audio)
        if wave is None:
            raise RuntimeError("paraformer: the audio is not a 16 kHz 16-bit wav")
        rate = speech.SAMPLE_RATE
        found = [
            piece
            for piece in self._each(lambda ab: self._decoded(wave, *ab), self._pieces(wave))
            if piece is not None
        ]

        starts = [p.at_ms + round(s * 1000) for p in found for s in p.starts]
        again = speech.unheard(speech.speaking(wave), starts)

        def cut(gap: speech.Stretch, margin_ms: int) -> _Piece | None:
            a = max(0, (gap.start_ms - margin_ms) * rate // 1000)
            b = min(wave.size, (gap.end_ms + margin_ms) * rate // 1000)
            return self._decoded(wave, a, b, keep=(gap.start_ms, gap.end_ms))

        def heard_again(gap: speech.Stretch) -> _Piece | None:
            piece = cut(gap, AGAIN_MARGIN_MS)
            if piece is None or set(piece.tokens) <= _FILLERS:
                return None
            checks = [cut(gap, m) for m in AGAIN_CHECK_MS]
            return piece if _agrees(piece.tokens, [c.tokens for c in checks if c]) else None

        kept = 0
        for piece in self._each(heard_again, again):
            if piece is not None:
                found.append(piece)
                kept += 1
        log.info("transcribe.paraformer.again", stretches=len(again), heard=kept)
        yield from sorted(found, key=lambda p: p.at_ms + round(p.starts[0] * 1000))

    def _each[T, R](self, decode: Callable[[T], R], items: Sequence[T]) -> list[R]:
        """`decode` over `items`, `_parallel` at a time, the answers in the order asked."""
        if self._parallel <= 1 or len(items) <= 1:
            return [decode(x) for x in items]
        with ThreadPoolExecutor(min(self._parallel, len(items))) as pool:
            return list(pool.map(decode, items))

    def _pieces(self, wave: np.ndarray) -> list[tuple[int, int]]:
        """Where to decode, in samples: Silero's utterances, padded (`UTTERANCE_PAD_MS`), or
        with no Silero set up, the recording cut at its quietest under `PIECE_MS`."""
        rate = speech.SAMPLE_RATE
        if self._vad is not None:
            return _padded(self._utterances(wave), wave.size, UTTERANCE_PAD_MS * rate // 1000)
        edges = [0, *speech.split_points(wave, max_ms=PIECE_MS), wave.size]
        #: Two cut points can land a window apart, leaving a sliver of quiet that the model
        #: cannot take (onnxruntime: "Invalid input shape").
        return [(a, b) for a, b in itertools.pairwise(edges) if (b - a) * 1000 >= SLIVER_MS * rate]

    def _utterances(self, wave: np.ndarray) -> list[tuple[int, int]]:
        """Silero's utterances, in samples. A detector per call: it keeps state as it goes."""
        import sherpa_onnx

        vad = sherpa_onnx.VoiceActivityDetector(self._vad, buffer_size_in_seconds=VAD_LONGEST_S * 3)
        samples = wave.astype(np.float32) / 32768.0
        window = self._vad.silero_vad.window_size
        out: list[tuple[int, int]] = []

        def drain() -> None:
            while not vad.empty():
                out.append((vad.front.start, vad.front.start + len(vad.front.samples)))
                vad.pop()

        for i in range(0, samples.size, window):
            vad.accept_waveform(samples[i : i + window])
            drain()
        vad.flush()
        drain()
        return out

    def _decoded(
        self, wave: np.ndarray, a: int, b: int, keep: tuple[int, int] | None = None
    ) -> _Piece | None:
        """Samples `a` to `b` decoded and punctuated; with `keep`, only the tokens that start
        within those milliseconds of the recording — the margin around a stretch heard again
        is there for the model's sake, and its words were written by the pass before.

        With Qwen3-ASR set up, its words and marks on Paraformer's times (`_on_times`)."""
        samples = wave[a:b].astype(np.float32) / 32768.0
        stream = self._recognizer.create_stream()
        stream.accept_waveform(speech.SAMPLE_RATE, samples)
        self._recognizer.decode_stream(stream)
        said = stream.result
        at_ms = round(a * 1000 / speech.SAMPLE_RATE)
        pairs = list(zip(said.tokens, said.timestamps, strict=False))
        if self._qwen is not None:
            return self._written(samples, at_ms, pairs, keep)
        if keep is not None:
            pairs = [(t, s) for t, s in pairs if keep[0] <= at_ms + s * 1000 <= keep[1]]
        if not pairs:
            return None
        tokens = tuple(t for t, _ in pairs)
        text = said.text if keep is None else _spoken(tokens)
        punctuated = ""
        if self._punctuation:
            with self._marking:
                punctuated = self._punctuation.add_punctuation(text)
        return _Piece(
            at_ms=at_ms,
            tokens=tokens,
            starts=tuple(s for _, s in pairs),
            punctuated=punctuated,
        )

    def _written(
        self,
        samples: np.ndarray,
        at_ms: int,
        heard: Sequence[tuple[str, float]],
        keep: tuple[int, int] | None,
    ) -> _Piece | None:
        """The same samples as Qwen3-ASR writes them, each unit on the time Paraformer heard
        it at. Its marks are its own — heard with the voice, so no punctuation model."""
        stream = self._qwen.create_stream()
        stream.accept_waveform(speech.SAMPLE_RATE, samples)
        self._qwen.decode_stream(stream)
        written = _written_units(str(stream.result.text))
        starts = _on_times(
            [u for u, _ in written], _heard_units(heard), samples.size / speech.SAMPLE_RATE
        )
        kept = [
            (unit, marks, start)
            for (unit, marks), start in zip(written, starts, strict=True)
            if keep is None or keep[0] <= at_ms + start * 1000 <= keep[1]
        ]
        if not kept:
            return None
        return _Piece(
            at_ms=at_ms,
            tokens=tuple(u for u, _, _ in kept),
            starts=tuple(s for _, _, s in kept),
            punctuated=" ".join(u + m for u, m, _ in kept),
        )


class Paraformer:
    """Paraformer-zh, on the asr pool: Chinese, timed a character at a time.

    Alibaba's open model, run through sherpa-onnx as int8 ONNX: about 600 MB at its peak and
    no torch, which is what lets it share a 4 GB server with an export. It reads ten minutes
    of speech in about thirty seconds on two threads, costs nothing per minute, and sends no
    audio anywhere. Being non-autoregressive it cannot loop on silence the way Whisper does,
    and it times every character, where Whisper times only the lines it cut — at every clause,
    in Chinese.

    Its text has no punctuation, so a second small model puts it in, and the marks are laid
    back onto the timed characters: that is what lets `group` end lines at sentences.

    With Qwen3-ASR set up (`QWEN3_ASR_MODEL_DIR`), Qwen writes the words and Paraformer only
    times them. On a drama Qwen corrected words Paraformer misheard ("会演" for "慧演") and put
    a full stop where one speaker answered another with no pause ("…重样的。放心"), which the
    punctuation model reading the text had not; but it decoded ten times slower (386 s for
    fifteen minutes, against 38) and peaked at 3.3 GB with Paraformer (15 November).

    Loaded per call and let go after, not held like `LocalWhisper`: loading takes under two
    seconds, and held, its half a gigabyte would sit beside every export the worker renders.
    The recording is cut in memory on its pauses (`PIECE_MS`) rather than by `hearing.cut`,
    so one call is one load.
    """

    name = "paraformer"
    hears: ClassVar[Hears] = Hears(timing="words", detects=False, runs="here")

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        settings = get_settings()
        #: Not set up, or asked for a language it does not read: the model is Mandarin (with
        #: some English), and a language with no Paraformer model named gets none.
        if not settings.paraformer_model_dir or "paraformer" not in get_pack(language).asr.models:
            raise NoSpeechError(configured=False)
        return await asyncio.to_thread(self._run, audio)

    def _run(self, audio: Path) -> Heard:
        words: list[Word] = []
        pieces = 0
        for piece in self._load().heard(audio):
            words.extend(_timed(piece))
            pieces += 1
        #: A stretch heard again sits inside the piece it was dropped from.
        words.sort(key=lambda w: w.start_ms)
        log.info("transcribe.paraformer", words=len(words), pieces=pieces)
        #: The marks are the punctuation model's guesses from the text: lines follow the pauses.
        return Heard(words=tuple(words), read_marks=True)

    def _load(self) -> _Hearing:
        settings = get_settings()
        punctuation = settings.punctuation_model_dir
        vad = settings.silero_vad_model
        qwen = settings.qwen3_asr_model_dir
        return _Sherpa(
            Path(settings.paraformer_model_dir),
            #: Qwen writes its own marks, heard with the voice; the text model is not loaded.
            Path(punctuation) if punctuation and not qwen else None,
            max(1, settings.asr_threads),
            Path(vad) if vad else None,
            Path(qwen) if qwen else None,
            parallel=settings.asr_parallel,
        )


def _timed(piece: _Piece) -> list[Word]:
    """A piece's tokens as timed words on the recording's clock, punctuated where the
    punctuation model says.

    English comes back in sub-word pieces ("hel@@", "lo"), joined here into the word, and a
    Latin word after another keeps the space between them, which a line of Chinese is joined
    without (`lines._join`).
    """
    units: list[tuple[str, float]] = []
    joining = False
    for token, start in zip(piece.tokens, piece.starts, strict=False):
        text = token.removesuffix("@@")
        if joining and units:
            units[-1] = (units[-1][0] + text, units[-1][1])
        else:
            units.append((text, start))
        joining = token.endswith("@@")
    units = [(t, s) for t, s in units if t.strip()]

    marks = _marks([t for t, _ in units], piece.punctuated)
    out: list[Word] = []
    for i, (text, start) in enumerate(units):
        begin = piece.at_ms + round(start * 1000)
        upto = piece.at_ms + round(units[i + 1][1] * 1000) if i + 1 < len(units) else None
        end = begin + CHAR_MS if upto is None else max(begin, min(upto, begin + CHAR_MS))
        if i and _latin(text) and _latin(units[i - 1][0]):
            text = f" {text}"
        out.append(Word(text + marks[i], begin, end))
    return out


def _agrees(said: Sequence[str], checks: Sequence[Sequence[str]]) -> bool:
    """Whether at least `AGAIN_AGREES` of `said` comes back, in order, in one of `checks`."""
    if not said:
        return False
    return any(
        sum(b.size for b in difflib.SequenceMatcher(None, said, c).get_matching_blocks())
        >= AGAIN_AGREES * len(said)
        for c in checks
    )


def _spoken(tokens: Sequence[str]) -> str:
    """Tokens as the text the model would have written for them: sub-word pieces joined, and a
    space only between two Latin words — what the punctuation model is given."""
    units: list[str] = []
    joining = False
    for token in tokens:
        text = token.removesuffix("@@")
        if joining and units:
            units[-1] += text
        else:
            units.append(text)
        joining = token.endswith("@@")
    out = ""
    for i, unit in enumerate(units):
        if i and _latin(unit) and _latin(units[i - 1]):
            out += " "
        out += unit
    return out


def _padded(spans: Sequence[tuple[int, int]], size: int, pad: int) -> list[tuple[int, int]]:
    """Each span widened by `pad` either side, within the recording and never past halfway to
    its neighbour: two utterances a breath apart must not both decode the breath's words."""
    out: list[tuple[int, int]] = []
    for i, (a, b) in enumerate(spans):
        before = spans[i - 1][1] if i else -pad * 2
        after = spans[i + 1][0] if i + 1 < len(spans) else size + pad * 2
        out.append((max(0, a - pad, (before + a) // 2), min(size, b + pad, (b + after) // 2)))
    return out


def _written_units(text: str) -> list[tuple[str, str]]:
    """Qwen's text as (unit, the marks after it): a Han character or a run of Latin letters
    and digits each — the units Paraformer times — with spaces dropped."""
    out: list[tuple[str, str]] = []
    run = ""
    for ch in text:
        if ch.isascii() and ch.isalnum():
            run += ch
            continue
        if run:
            out.append((run, ""))
            run = ""
        if ch.isspace():
            continue
        if unicodedata.category(ch).startswith("P"):
            if out:
                out[-1] = (out[-1][0], out[-1][1] + ch)
            continue
        out.append((ch, ""))
    if run:
        out.append((run, ""))
    return out


def _heard_units(pairs: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    """Paraformer's tokens as units, a word's sub-word pieces ("hel@@", "lo") joined."""
    out: list[tuple[str, float]] = []
    joining = False
    for token, start in pairs:
        text = token.removesuffix("@@")
        if joining and out:
            out[-1] = (out[-1][0] + text, out[-1][1])
        else:
            out.append((text, start))
        joining = token.endswith("@@")
    return [(t, s) for t, s in out if t.strip()]


def _on_times(
    written: Sequence[str], heard: Sequence[tuple[str, float]], span_s: float
) -> list[float]:
    """Where each unit Qwen wrote starts, in seconds into the piece, from Paraformer's times.

    The two texts are lined up by edit distance, and a unit takes the time of the one it lines
    up with — the same character, or the one Paraformer heard in its place ("慧" for "会").
    A unit only Qwen wrote goes evenly between its timed neighbours. On a fifteen-minute drama
    3,071 of 3,085 units found a time this way (15 November). Times only ever rise: a pairing
    that would go back is dropped and the unit placed instead.
    """
    n, m = len(written), len(heard)
    cost = [[i + j if not (i and j) else 0 for j in range(m + 1)] for i in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            same = written[i - 1].lower() == heard[j - 1][0].lower()
            cost[i][j] = min(
                cost[i - 1][j - 1] + (0 if same else 1), cost[i - 1][j] + 1, cost[i][j - 1] + 1
            )
    times: list[float | None] = [None] * n
    i, j = n, m
    while i and j:
        same = written[i - 1].lower() == heard[j - 1][0].lower()
        if cost[i][j] == cost[i - 1][j - 1] + (0 if same else 1):
            times[i - 1] = heard[j - 1][1]
            i, j = i - 1, j - 1
        elif cost[i][j] == cost[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    last = -1.0
    for k, t in enumerate(times):
        if t is not None and t <= last:
            times[k] = None
        elif t is not None:
            last = t

    known = [(k, t) for k, t in enumerate(times) if t is not None]
    if not known:
        return [span_s * k / max(n, 1) for k in range(n)]
    out: list[float] = []
    for k, t in enumerate(times):
        if t is not None:
            out.append(t)
            continue
        before = next(((x, s) for x, s in reversed(known) if x < k), None)
        after = next(((x, s) for x, s in known if x > k), None)
        #: `known` is not empty, so a unit has a timed neighbour on one side or both.
        if before is not None and after is not None:
            share = (k - before[0]) / (after[0] - before[0])
            out.append(before[1] + (after[1] - before[1]) * share)
        elif before is not None:
            out.append(min(span_s, before[1] + _UNHEARD_STEP_S * (k - before[0])))
        elif after is not None:
            out.append(max(0.0, after[1] - _UNHEARD_STEP_S * (after[0] - k)))
    return out


def _marks(units: Sequence[str], punctuated: str) -> list[str]:
    """The punctuation to put after each unit, read from the punctuated text.

    The punctuation model only adds marks, so the units are found in its text in order and
    what sits between two of them is the mark after the first. Should its text ever differ in
    anything but marks and spaces, there are no marks rather than marks on the wrong
    characters — the lines then end on pauses alone.
    """
    none = [""] * len(units)
    if not punctuated:
        return none
    #: Matched without case, unless lowering changes a length and so every offset after it.
    caseless = len(punctuated.lower()) == len(punctuated)
    text = punctuated.lower() if caseless else punctuated
    marks: list[str] = []
    at = 0
    for unit in units:
        found = text.find(unit.lower() if caseless else unit, at)
        if found < 0 or not _only_marks(punctuated[at:found]):
            log.info("transcribe.paraformer.unpunctuated", at=at)
            return none
        if marks:
            marks[-1] += punctuated[at:found].strip()
        at = found + len(unit)
        marks.append("")
    if not _only_marks(punctuated[at:]):
        return none
    if marks:
        marks[-1] += punctuated[at:].strip()
    return marks


def _only_marks(text: str) -> bool:
    return all(ch.isspace() or unicodedata.category(ch).startswith("P") for ch in text)


def _latin(text: str) -> bool:
    return text.isascii() and any(ch.isalpha() for ch in text)


class LocalWhisper:
    """faster-whisper, on the asr pool.

    Model id and decode parameters come from the language pack, not from here — reading speed,
    script and the right beam width all vary by language, and hardcoding one engine's defaults
    is exactly the leak `LanguagePack` exists to prevent.

    Loaded lazily and once. The model is hundreds of megabytes and takes seconds to bring up;
    doing that per job would dominate the runtime of a short clip.
    """

    name = "faster-whisper"
    hears: ClassVar[Hears] = Hears(timing="lines", detects=False, runs="here")
    _model: object | None = None

    def __init__(self, compute_type: str = "int8") -> None:
        self._compute_type = compute_type

    def _load(self, model_id: str) -> object:
        if LocalWhisper._model is None:
            from faster_whisper import WhisperModel  # imported here: optional dependency

            LocalWhisper._model = WhisperModel(model_id, compute_type=self._compute_type)
            log.info("transcribe.model.loaded", model=model_id)
        return LocalWhisper._model

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        pack = get_pack(language)
        # Decoding is CPU-bound and blocking. This runs on the asr pool, whose whole job is
        # work like this, but it still must not sit on the event loop.
        # The local runner takes a faster-whisper size, not whatever model the language's
        # preferred engine uses — a language that prefers Scribe would otherwise ask
        # faster-whisper to load "scribe_v1". A language with no Whisper model named has none
        # for a reason, and gets refused rather than transcribed by an engine that cannot
        # read it.
        wanted = pack.asr.models.get("whisper")
        if wanted is None:
            raise NoSpeechError(configured=False)
        return await asyncio.to_thread(self._run, audio, _local_size(wanted), language)

    def _run(self, audio: Path, model_id: str, language: str) -> Heard:
        model = self._load(model_id)
        segments, _info = model.transcribe(  # type: ignore[attr-defined]
            str(audio),
            language=language.split("-")[0],
            vad_filter=True,  # drops silence, which otherwise becomes empty caption states
            word_timestamps=False,
        )
        out: list[Segment] = []
        for seg in segments:
            start = round(seg.start * 1000)
            out.append(Segment(seg.text, start, round(seg.end * 1000) - start))
        log.info("transcribe.whisper", segments=len(out), model=model_id)
        return Heard(lines=tuple(out))


#: Hosted Whisper names its models the way OpenAI does; faster-whisper wants a bare size.
_LOCAL_SIZES = {"whisper-large-v3-turbo": "large-v3", "whisper-large-v3": "large-v3"}


def _local_size(model: str) -> str:
    return _LOCAL_SIZES.get(model, model)


#: Resolved at import, not per call: `Path.resolve` touches the filesystem, and doing that
#: inside a coroutine is the habit that matters for real in a worker.
#: `parents[5]` is `services/lumina`, from `src/lumina/platform/ai/vendors/`.
_WORKER = Path(__file__).resolve().parents[5] / "scripts" / "seamless_worker.py"


class Seamless:
    """SeamlessM4T v2, out of process.

    Meta's open model, and the reason it earns a slot is Burmese: every hosted option is
    either untested on it or reports a figure that is not comparable to any other figure, and
    a model that runs here is a model that can be measured on real audio.

    Two consequences it does not hide:

    *It runs in another interpreter.* torch and the CUDA build live in a conda environment;
    the service does not. So this shells out to `scripts/seamless_worker.py` and speaks JSON
    over a pipe, which keeps a nine-gigabyte dependency out of the API image.

    One process per call, which costs about seven seconds of torch import and model load each
    time. That is the right trade for a subtitle job — one call per video, against a worker
    that would otherwise hold nine gigabytes of VRAM between jobs — but it is why the bench
    reports ten seconds for a four-second clip whose inference took under two.

    *It has no timestamps.* Seamless is sequence-to-sequence — it returns a sentence, not an
    alignment. The worker therefore splits the audio on silence and gives each stretch of
    speech the times it actually occupies. The captions land where someone is speaking, which
    is true, rather than at offsets computed from character counts, which would not be.
    """

    name = "seamless"
    #: Sentences with no times; the worker times the stretches of speech it splits on.
    hears: ClassVar[Hears] = Hears(timing="stretches", detects=False, runs="here")

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        settings = get_settings()
        if not (settings.seamless_model_dir and settings.seamless_python):
            raise NoSpeechError(configured=False)

        job = json.dumps(
            {
                "model_dir": settings.seamless_model_dir,
                "audio": str(audio),
                "language": language,
            }
        )

        process = await asyncio.create_subprocess_exec(
            settings.seamless_python,
            str(_WORKER),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await process.communicate(job.encode())
        if process.returncode != 0:
            # The worker's own last line, not a generic failure: it is usually a missing
            # weight file or a CUDA mismatch, and both are fixed by reading it.
            tail = err.decode(errors="replace").strip().splitlines()[-1:] or ["no output"]
            raise RuntimeError(f"seamless worker failed: {tail[0][:200]}")

        body = json.loads(out.decode().strip().splitlines()[-1])
        if "error" in body:
            raise RuntimeError(f"seamless: {body['error']}")

        segments = [
            Segment(
                text=str(seg["text"]),
                start_ms=int(seg["start_ms"]),
                duration_ms=int(seg["duration_ms"]),
            )
            for seg in body.get("segments", [])
        ]
        log.info(
            "transcribe.local",
            engine="seamless",
            segments=len(segments),
            language=language,
            device=body.get("device"),
        )
        return Heard(lines=tuple(segments))


class Spleeter:
    """Deezer's Spleeter, two stems, int8 through sherpa-onnx: what in a recording is a voice
    and what is everything else — the score, the room, a door, a crowd.

    A dub replaces the voices and should keep the rest; muting the original under each line,
    which is all there was before, took the music out with it. Of what sherpa runs, it was the
    one that fits beside an export on a 4 GB server: on 2 minutes of a drama it took 6 s and
    0.7 GB at its peak, where UVR's small MDX-Net took 40 s and 2.5 GB and its HQ model ran out
    of memory past 6 GB; under a spoken line it took the sound from -7.5 to -24.7 dB, against
    UVR's -25.8, and by ear it was the one chosen (23 November).

    It decodes all it is given at once, so it is given `SECONDS` at a time (`execution.
    separate`). Built once per job and let go after, like `Paraformer`.
    """

    #: Spleeter's own rate, and what it is fed: stereo, 44.1 kHz.
    RATE = 44_100
    #: How much it is given at once. Its memory grows with this (0.4 GB at 10 s, 0.6 at 20).
    SECONDS = 10

    def __init__(self, model_dir: Path, threads: int) -> None:
        import sherpa_onnx  # imported here: optional dependency (the `asr` extra)

        self._split = sherpa_onnx.OfflineSourceSeparation(
            sherpa_onnx.OfflineSourceSeparationConfig(
                model=sherpa_onnx.OfflineSourceSeparationModelConfig(
                    spleeter=sherpa_onnx.OfflineSourceSeparationSpleeterModelConfig(
                        vocals=str(model_dir / "vocals.int8.onnx"),
                        accompaniment=str(model_dir / "accompaniment.int8.onnx"),
                    ),
                    num_threads=threads,
                    provider="cpu",
                )
            )
        )

    @classmethod
    def configured(cls) -> Spleeter | None:
        """The model, if `SPLEETER_MODEL_DIR` is set; None, and the original kept as it is,
        if not."""
        settings = get_settings()
        if not settings.spleeter_model_dir:
            return None
        return cls(Path(settings.spleeter_model_dir), max(1, settings.asr_threads))

    def background(self, samples: np.ndarray) -> np.ndarray:
        """Everything but the voices in `samples` — float32, (2, n) at `RATE` — as (2, n).
        The model hands back a little less than it was given, a frame's rounding; the rest is
        silence, so a stretch stays as long as it was."""
        out = self._split.process(sample_rate=self.RATE, samples=np.ascontiguousarray(samples))
        rest = np.asarray(out.stems[1].data, dtype=np.float32)[:, : samples.shape[1]]
        return np.pad(rest, ((0, 0), (0, samples.shape[1] - rest.shape[1])))
