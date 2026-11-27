"""Heard words into subtitle lines, and those lines onto the speech.

An engine that times every word hands back a stream, not subtitles. Where that stream is cut
decides whether a subtitle reads as something a person said, and where each cut lands in time
decides whether it appears with the voice or a beat either side of it. Both used to be decided
by a stopwatch alone — a 700 ms pause, or six seconds whichever came first — and on Chinese
that cut "如果" in half: the speaker paused half a second after a full stop, which was not
long enough to count, and the line ran into the next sentence until the clock ran out two
characters later.

So, in order:

1. **Cut where the sentences are.** The engines punctuate, and the punctuation is the best
   evidence there is of where one thing said ends. A long pause still always ends a line; a
   sentence end ends one unless it would leave a fragment; a line that is too long — in time,
   or in characters for this script — is cut at the best place *already in it*: a sentence
   end, then a clause, then the longest pause. Never simply at the word that overflowed.
2. **Put the edges on the voice.** Engines round: Gemini reports tenths of a second, and a
   subtitle a tenth late is visibly late. Each edge is moved to where a voice detector says
   the speech actually starts or stops — by at most `SNAP_MS`, because this corrects
   rounding, it does not re-time anything.
3. **Space them like subtitles.** On screen long enough to read once, never touching the
   next one, and no flicker of a few frames' gap between two lines that follow on.
"""

from __future__ import annotations

import itertools
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from lumina.intelligence.languages import LanguagePack, detect, get_pack
from lumina.transcript.cleanup import collapse_loops, looks_hallucinated, looping_lines
from lumina.transcript.speech import WINDOW_MS

#: A pause this long always ends a line. Below it, a pause is inside a sentence.
PAUSE_MS = 700
#: The longest a subtitle may stay up. Past this a reader has long finished and is waiting.
MAX_MS = 7_000
#: A sentence end closes a line unless the line would be shorter than this *and* the speaker
#: ran straight on — "好。欢迎…" said in one breath stays one subtitle, not a flash of "好。".
MIN_MS = 1_000
#: The pause after a sentence end that is enough to close the line however short it is.
SENTENCE_PAUSE_MS = 200

#: How far an edge may move to meet the voice. Twice the rounding of the coarsest engine.
SNAP_MS = 200
#: Shortest time on screen. Anything less is gone before it is read.
MIN_SHOW_MS = 800
#: Clear space between two subtitles — two frames — so the eye sees a change.
GAP_MS = 80
#: A script written without spaces is timed in pieces of words — Gemini times Burmese by the
#: syllable, "တ" then "ယ်။" — and its times drift by a few hundred milliseconds at the edges
#: of a breath. So a sentence's last syllables land after the pause and open the next line
#: ("သိလား။ ၁၆၃၈..."), and a word's first syllable is stranded before one ("အ" | "လင်း").
#: A tail this short that ends a sentence goes back to the line it finishes; a piece this
#: short that ends nothing goes on to the line it starts, if that line follows within
#: `STRANDED_GAP_MS`.
TAIL_CHARS = 8
STRANDED_CHARS = 6
STRANDED_GAP_MS = 1_500
#: How long after its sentence a tail may be heard and still go back to it. A drift at a
#: breath is a second or two — Gemini's Burmese "သိလား။" 1.6 s on, Paraformer's second "洗" of
#: "我洗洗" 2.0 s on — and longer is someone else speaking. Without it, "来。" of the next
#: speaker's "来晚了，肉没了" — punctuated as an end by a model that reads text and hears no
#: pause — went back 5.9 s onto "…招待", and that subtitle stayed up through the silence; so
#: did tails 4.1 and 7.8 s on in the same video (15 November). Each was settled by decoding
#: the audio either side of the pause on its own.
TAIL_GAP_MS = 3_000
#: Two subtitles closer than this are chained: the first stays until just before the next,
#: rather than blinking off for a moment nobody can use.
CHAIN_MS = 250

#: Ends a sentence in every script here. Each pack's own list is added to it.
_ENDERS = frozenset("。！？!?…။")
#: Ends a clause: a decent place to cut a line that has to be cut.
_CLAUSE = frozenset("，、,;；:：၊—–")
#: Closing quotes and brackets that may follow the punctuation that matters.
_CLOSERS = "\"'”’」』）)]】"

#: Burmese heard as Burmese still comes back with other scripts' marks in it: the Devanagari
#: danda for ။, and a Thai tone mark or a Khmer vowel in place of a Burmese one. Shown as
#: boxes, and the danda hides every sentence end. Folded only in a transcript that is mostly
#: Burmese — none of these is a letter anyone writes in a Burmese line.
_DANDA = str.maketrans({"\u0964": "\u104b", "\u0965": "\u104b"})
_STRAY = {*range(0x0E00, 0x0E80), *range(0x1780, 0x1800)}


@dataclass(frozen=True, slots=True)
class Segment:
    """One stretch of speech, with when it was said."""

    text: str
    start_ms: int
    duration_ms: int
    #: The timed words it was grouped from, when the engine timed words. The editor cuts the
    #: video by them — deleting "um" from the transcript removes those 300 ms from the edit —
    #: so they are kept on the source's clock, untouched by the line's own edges moving.
    words: tuple[Word, ...] = ()

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms


@dataclass(frozen=True, slots=True)
class Word:
    """One unit an engine timed — a word, or in Chinese and Japanese, a character."""

    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True, slots=True)
class Heard:
    """What an engine heard, as it heard it — before any of it is a subtitle.

    Words from an engine that times each word, lines from one that times lines (or writes them
    with no times at all). Making either into subtitles is not the engine's business: it is
    the same work whichever engine heard, so it is done once, by `finish`. Engines used to do
    it themselves, each its own way, and only some of them were cleaned of what a speech model
    invents.
    """

    words: tuple[Word, ...] = ()
    lines: tuple[Segment, ...] = ()
    #: The punctuation was put in afterwards by a model that reads the text (Paraformer's), not
    #: heard: a mark there is a guess at a sentence, and only the pauses are the voice. Lines are
    #: then made from the pauses (`group`).
    read_marks: bool = False

    def moved(self, by_ms: int) -> Heard:
        """The same, said `by_ms` later: a piece of a recording, heard as though it began at
        zero, put back where in the video it was cut from."""
        if not by_ms:
            return self
        return Heard(
            words=tuple(_later(w, by_ms) for w in self.words),
            lines=tuple(
                Segment(
                    s.text,
                    s.start_ms + by_ms,
                    s.duration_ms,
                    tuple(_later(w, by_ms) for w in s.words),
                )
                for s in self.lines
            ),
            read_marks=self.read_marks,
        )


def _later(word: Word, by_ms: int) -> Word:
    return Word(word.text, word.start_ms + by_ms, word.end_ms + by_ms)


#: The shortest a heard line is taken to last: a line an engine timed at nothing still took
#: a moment to say.
SHORTEST_MS = 200


def finish(heard: Heard, pack: LanguagePack | None) -> list[Segment]:
    """What an engine heard, as subtitle lines — the same way whichever engine heard it.

    Words are grouped into lines by the language's rules (`group`); lines are taken as the
    engine made them. Either way each line is cleaned of the loops a speech model gets stuck
    in, and one that reads as a model's invention — "Thanks for watching" over a music bed —
    is dropped, as is one with nothing in it, and a run of lines that is one line written over
    and over (`cleanup.looping_lines`). Not yet put onto the voice: that needs the
    recording (`fit`).

    `pack` is None for a file heard in no named language.
    """
    out = group(heard.words, pack, read_marks=heard.read_marks) if heard.words else []
    for line in heard.lines:
        if (said := _cleaned(line.text)) is None:
            continue
        out.append(Segment(said, line.start_ms, max(SHORTEST_MS, line.duration_ms), line.words))
    out.sort(key=lambda s: s.start_ms)
    #: And a loop of whole lines — one sentence written pass after pass — which no check on a
    #: line alone can see.
    looping = looping_lines([s.text for s in out])
    return [s for i, s in enumerate(out) if i not in looping]


def _cleaned(text: str) -> str | None:
    """A line's text with its loops folded away, or None for a line that was nothing else.

    Asked of the text as heard, before folding: `looks_hallucinated` measures how much the
    folding takes away, so asked afterwards it finds nothing to take and passes every loop.
    """
    said = text.strip()
    if not said or looks_hallucinated(said):
        return None
    return collapse_loops(said)


def words_from(raw: Iterable[dict[str, object]]) -> list[Word]:
    """Engine output (`text`, `start`, `end` in seconds) as words, in order, punctuation attached.

    Some engines time a full stop as a word of its own. Left alone it would be a line's last
    "word" with no punctuation on the word before it, so a sentence end would go unseen; it
    belongs on the word it ends.
    """
    out: list[Word] = []
    for item in raw:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        start = round(float(str(item.get("start", 0) or 0)) * 1000)
        end = max(start, round(float(str(item.get("end", 0) or 0)) * 1000))
        if out and _is_punctuation(text):
            last = out[-1]
            out[-1] = Word(last.text + text, last.start_ms, max(last.end_ms, end))
            continue
        out.append(Word(text, start, end))
    out.sort(key=lambda w: w.start_ms)
    return out


def group(
    words: Sequence[Word], pack: LanguagePack | None, *, read_marks: bool = False
) -> list[Segment]:
    """Words into subtitle lines: at sentences, within the length a reader can take.

    `pack` is None for a file transcribed with no language named: each line is then held to,
    and joined by, the rules of the script it came back in (`_budget`, `_join`).

    With `read_marks` (`Heard.read_marks`) a pause is never undone: the drift mending
    (`_mended`), made for engines whose times slip at a breath, joined Paraformer's lines back
    across pauses of 1 to 1.6 s that were one character answering another — "恨不得捅你个透心凉，
    ⟨1.6 s⟩ 把衣服解开" (15 November). Character times from an acoustic model do not slip that
    way, so it is not applied. And a line too long is cut at its longest pause, a mark only
    telling pauses of about the same length apart (`_best_cut`).

    A read sentence mark still ends a line said in one breath, as a heard one does. Between
    quick lines of a drama there is often no pause at all — not in the character times, and
    not in the loudness either, under the score — so the mark is the only sign of most turns
    there; it was right in four of six such places on that drama. A sentence cut in two where
    it was wrong is joined again by translation (`translate._runs`); two speakers left in one
    line are not.
    """
    words = _burmese_slips(words)
    enders = _ENDERS | frozenset(pack.typography.sentence_enders if pack else ())
    spaced = pack.typography.space_between_units if pack else None

    lines: list[list[Word]] = []
    bucket: list[Word] = []

    def too_long(run: list[Word]) -> bool:
        if len(run) < 2:
            return False
        text = _join(run, spaced)
        return run[-1].end_ms - run[0].start_ms > MAX_MS or seen(text) > _budget(text, pack)

    for word in words:
        if bucket:
            pause = word.start_ms - bucket[-1].end_ms
            held = bucket[-1].end_ms - bucket[0].start_ms
            if pause >= PAUSE_MS or (
                _ends(bucket[-1].text, enders) and (pause >= SENTENCE_PAUSE_MS or held >= MIN_MS)
            ):
                lines.append(bucket)
                bucket = []
        bucket.append(word)
        while too_long(bucket):
            cut = _best_cut(bucket, enders, read_marks=read_marks)
            lines.append(bucket[: cut + 1])
            bucket = bucket[cut + 1 :]
    if bucket:
        lines.append(bucket)
    if not read_marks:
        lines = _mended(lines, enders, spaced)

    out: list[Segment] = []
    for run in lines:
        # Applied here so every word-timed engine gets it, not only the one that happened to
        # report its own doubt. A loop is a loop whoever wrote it.
        if (said := _cleaned(_join(run, spaced))) is None:
            continue
        start = run[0].start_ms
        out.append(Segment(said, start, max(SHORTEST_MS, run[-1].end_ms - start), tuple(run)))
    return out


#: The shortest part a line is cut into at a change of speaker. A reply of one or two
#: characters — "放心", "嗯" — is that short, and is a subtitle of its own.
SHORTEST_TURN_MS = 300


def cut_before(line: Segment, at: int, pack: LanguagePack | None) -> tuple[Segment, Segment] | None:
    """`line` in two before its `at`th word — where another speaker starts — or None when
    either part would be shorter than `SHORTEST_TURN_MS` or `at` is not inside the line.

    The cut is at that word's start; the first part ends `GAP_MS` before it, so the change of
    subtitle shows. The outer edges stay where `fit` put them, on the voice.
    """
    if not 0 < at < len(line.words):
        return None
    spaced = pack.typography.space_between_units if pack else None
    head, tail = line.words[:at], line.words[at:]
    cut = tail[0].start_ms
    first = Segment(_join(head, spaced), line.start_ms, cut - GAP_MS - line.start_ms, head)
    second = Segment(_join(tail, spaced), cut, line.end_ms - cut, tail)
    if min(first.duration_ms, second.duration_ms) < SHORTEST_TURN_MS:
        return None
    return first, second


def at_sentences(lines: list[dict[str, Any]], pack: LanguagePack | None) -> list[dict[str, Any]]:
    """Each heard line cut after every sentence end inside it, by its words' timing — for a
    lane whose translation joins pieces of one sentence back together (`translate._runs`).

    `group` keeps a sentence end that comes very early in a line — "对。" with the next
    sentence straight after it — inside the line, so as not to leave a one-word subtitle. On a
    lane that joins, that piece goes back onto the words before it, and keeping it there glued
    the end of one sentence to the start of another: a remark about a couple and the
    attendant's directions to their room became one line (27 November). The pause cannot be
    trusted to say so: the engine had none there, and three seconds inside a word before it.

    The first part ends at its last word; the second starts at its first. A line with no timed
    words, or with nothing said after its sentence end, is left whole. Keys other than the
    text, its timing and its words are kept on the first part, and a new speaker's mark with it.
    """
    enders = _ENDERS | frozenset(pack.typography.sentence_enders if pack else ())
    spaced = pack.typography.space_between_units if pack else None
    out: list[dict[str, Any]] = []
    for line in lines:
        words = [Word(str(t), int(a), int(b)) for t, a, b in line.get("words") or []]
        cuts = [
            k + 1
            for k in range(len(words) - 1)
            if _ends(words[k].text, enders)
            and any(not _is_punctuation(w.text) for w in words[k + 1 :])
        ]
        if not cuts:
            out.append(line)
            continue
        kept = {
            k: v for k, v in line.items() if k not in ("text", "start_ms", "duration_ms", "words")
        }
        bounds = [0, *cuts, len(words)]
        for n, (a, b) in enumerate(itertools.pairwise(bounds)):
            part = words[a:b]
            start = line["start_ms"] if n == 0 else part[0].start_ms
            end = part[-1].end_ms if b < len(words) else line["start_ms"] + line["duration_ms"]
            out.append(
                {
                    **(kept if n == 0 else {k: v for k, v in kept.items() if k != "turn"}),
                    "text": _join(part, spaced),
                    "start_ms": int(start),
                    "duration_ms": max(1, int(end - start)),
                    "words": [[w.text, w.start_ms, w.end_ms] for w in part],
                }
            )
    return out


def fit(lines: Sequence[Segment], voice: np.ndarray | None) -> list[Segment]:
    """Lines onto the voice, then spaced the way subtitles are.

    `voice` says whether someone is speaking, one answer per `WINDOW_MS` — `speech.speaking`
    in the pipeline. None keeps the engine's own edges and only spaces them.

    A line with no voice under it at all, nor within `SNAP_MS` of either edge, is dropped
    (`unvoiced`): it is what a speech model writes over silence. Paraformer heard "民生" in a
    pause 41 dB quieter than the lines either side of it, and the translation made it a fluent
    Burmese caption over nothing — four such in one episode (23 November).
    """
    ordered = sorted(lines, key=lambda s: s.start_ms)
    if voice is not None and voice.any():
        ordered = _onto_speech([s for s in ordered if not unvoiced(s, voice)], voice)
    return _spaced(ordered)


def unvoiced(line: Segment, frames: np.ndarray) -> bool:
    """Whether no one is speaking anywhere under `line`, or within `SNAP_MS` of its edges.

    The reach is the one an edge may move to meet the voice, so a real word the engine timed a
    little off the speech — the trailing "娇" of a sentence cut in two — still touches it and is
    kept. Music partly reads as voice to the loudness detector, so a lyric over a song is kept
    too; only silence drops a line. A line past the end of what was measured is never judged.
    """
    reach = SNAP_MS // WINDOW_MS
    a = max(0, line.start_ms // WINDOW_MS - reach)
    b = line.end_ms // WINDOW_MS + reach + 1
    return a < len(frames) and not frames[a:b].any()


def _onto_speech(lines: list[Segment], frames: np.ndarray) -> list[Segment]:
    reach = SNAP_MS // WINDOW_MS
    last = len(frames) - 1

    def live(i: int) -> bool:
        return 0 <= i <= last and bool(frames[i])

    out: list[Segment] = []
    for i, line in enumerate(lines):
        floor = out[-1].end_ms + GAP_MS if out else 0
        ceiling = lines[i + 1].start_ms - GAP_MS if i + 1 < len(lines) else (last + 1) * WINDOW_MS

        # The start: back to where the voice began, or forward past silence to where it does.
        a = line.start_ms // WINDOW_MS
        if live(a):
            steps = 0
            while steps < reach and live(a - 1) and (a - 1) * WINDOW_MS >= floor:
                a, steps = a - 1, steps + 1
        else:
            ahead = next((a + k for k in range(1, reach + 1) if live(a + k)), None)
            a = ahead if ahead is not None else a
        start = max(floor, a * WINDOW_MS)

        # The end: on through the last of the voice, or back off trailing silence.
        b = max(0, (line.end_ms - 1) // WINDOW_MS)
        if live(b):
            steps = 0
            while steps < reach and live(b + 1) and (b + 2) * WINDOW_MS <= ceiling:
                b, steps = b + 1, steps + 1
        else:
            behind = next((b - k for k in range(1, reach + 1) if live(b - k)), None)
            b = behind if behind is not None else b
        end = min(max((b + 1) * WINDOW_MS, start + 200), max(ceiling, start + 200))

        out.append(Segment(line.text, start, end - start, line.words))
    return out


def _spaced(lines: list[Segment]) -> list[Segment]:
    out: list[Segment] = []
    for i, line in enumerate(lines):
        start, end = line.start_ms, line.end_ms
        nxt = lines[i + 1].start_ms if i + 1 < len(lines) else None
        if end - start < MIN_SHOW_MS:
            end = start + MIN_SHOW_MS
        if nxt is not None:
            if nxt - end < CHAIN_MS:
                end = nxt - GAP_MS
            # Never over the next one — two subtitles on screen at once read as one.
            end = max(min(end, nxt - GAP_MS), start + 200)
        out.append(Segment(line.text, start, end - start, line.words))
    return out


def _burmese_slips(words: Sequence[Word]) -> Sequence[Word]:
    """The words with `_DANDA` and `_STRAY` folded, when most of their letters are Burmese."""
    letters = [c for w in words for c in w.text if c.isalpha() or unicodedata.category(c) == "Mn"]
    burmese = sum(1 for c in letters if "\u1000" <= c <= "\u109f")
    if not letters or burmese * 2 < len(letters):
        return words
    out = []
    for w in words:
        text = "".join(c for c in w.text.translate(_DANDA) if ord(c) not in _STRAY)
        if text:
            out.append(Word(text, w.start_ms, w.end_ms))
    return out


def _mended(
    lines: list[list[Word]], enders: frozenset[str], spaced: bool | None
) -> list[list[Word]]:
    """`TAIL_CHARS` and `STRANDED_CHARS` applied, to lines of a script written without spaces."""

    def spaceless(run: list[Word]) -> bool:
        if spaced is not None:
            return not spaced
        code = detect("".join(w.text for w in run))
        return code is not None and not get_pack(code).typography.space_between_units

    out = [list(run) for run in lines]
    for i in range(1, len(out)):
        run, before = out[i], out[i - 1]
        if not run or not before or _ends(before[-1].text, enders) or not spaceless(run):
            continue
        k = next((k for k, w in enumerate(run) if _ends(w.text, enders)), None)
        if (
            k is not None
            and seen("".join(w.text for w in run[: k + 1])) <= TAIL_CHARS
            and run[0].start_ms - before[-1].end_ms <= TAIL_GAP_MS
        ):
            before.extend(run[: k + 1])
            out[i] = run[k + 1 :]
    for i in range(len(out) - 1):
        run, after = out[i], out[i + 1]
        if (
            run
            and after
            and not _ends(run[-1].text, enders)
            and seen("".join(w.text for w in run)) <= STRANDED_CHARS
            and after[0].start_ms - run[-1].end_ms <= STRANDED_GAP_MS
            and spaceless(run + after)
        ):
            out[i + 1] = run + after
            out[i] = []
    return [run for run in out if run]


def _best_cut(run: list[Word], enders: frozenset[str], *, read_marks: bool = False) -> int:
    """Where to end a line that has to end: the index of its last word.

    Ranked by what the cut lands on — a sentence end, then a clause, then nothing — and then
    by the pause after it. With `read_marks` the pause counts double: a comma with a pause at
    it beats a guessed sentence end said straight through ("…清理的时候会。|带出腐肉"), but a
    comma still beats a hesitation inside a phrase ("一|见穿白大褂的"). A cut that would
    leave a line too short to read is ranked down, not ruled out. Ties go to the later cut,
    which keeps lines full.
    """
    pause_weight = 2.0 if read_marks else 1.0
    best, best_score = len(run) - 2, float("-inf")
    for k in range(len(run) - 1):
        text = run[k].text
        score = 3.0 if _ends(text, enders) else 2.0 if _ends(text, _CLAUSE) else 0.0
        score += pause_weight * min(run[k + 1].start_ms - run[k].end_ms, PAUSE_MS) / PAUSE_MS
        if run[k].end_ms - run[0].start_ms < MIN_MS:
            score -= 2.0
        if score >= best_score:
            best, best_score = k, score
    return best


#: Characters on one caption row when neither a pack nor the script says otherwise.
_ROW_CHARS = 42


def _budget(text: str, pack: LanguagePack | None) -> int:
    """How many characters a line may hold: two caption rows of its language.

    With no language named, the language is read off the line's own script. This used to be
    the widest of any script, 84, and a Chinese file heard in "auto" came out in lines of up
    to 53 characters where Chinese holds 32. A line cannot be split once it is translated —
    its timing is fixed — so each one became a Burmese caption of four or five rows.
    """
    if pack is None and (code := detect(text)) is not None:
        pack = get_pack(code)
    return 2 * (pack.typography.line_chars if pack else _ROW_CHARS)


def _join(run: Sequence[Word], spaced: bool | None) -> str:
    parts = [w.text for w in run]
    if spaced is not None:
        return (" " if spaced else "").join(parts)
    #: Detected from the words themselves. Tried without spaces first because that is the form
    #: a spaceless script is written in, and `detect` reads the script, not the gaps.
    code = detect("".join(parts))
    if code is None:
        #: No script won — digits, punctuation, a stray token. Spaces are the safe answer
        #: because they are what every Latin-script line needs and cost nothing here.
        return " ".join(parts)
    return (" " if get_pack(code).typography.space_between_units else "").join(parts)


def _ends(text: str, marks: frozenset[str]) -> bool:
    stripped = text.rstrip().rstrip(_CLOSERS)
    return bool(stripped) and stripped[-1] in marks


def ends_at(text: str, pack: LanguagePack | None) -> int:
    """What cutting a line after `text` lands on: 2 a sentence end, 1 a clause, 0 neither —
    the ranking `_best_cut` uses, for a caption split onto rows of its own (`captions.one_row`)
    to choose its cuts the way a heard line's are chosen."""
    enders = _ENDERS | frozenset(pack.typography.sentence_enders if pack else ())
    return 2 if _ends(text, enders) else 1 if _ends(text, _CLAUSE) else 0


def _is_punctuation(text: str) -> bool:
    return all(unicodedata.category(ch).startswith("P") for ch in text)


def seen(text: str) -> int:
    """Characters as a reader counts them: combining marks are part of the letter they sit on."""
    return sum(1 for ch in text if not unicodedata.category(ch).startswith("M"))
