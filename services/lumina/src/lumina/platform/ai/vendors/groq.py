"""Groq: hosted Whisper, for transcription."""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any, ClassVar

import structlog

from lumina.config import get_settings
from lumina.intelligence.languages import LanguagePack, get_pack
from lumina.platform.ai import hearing
from lumina.platform.ai.hearing import Hears, NoSpeechError
from lumina.transcript.cleanup import NO_SPEECH
from lumina.transcript.lines import Heard, Segment, Word

log = structlog.get_logger(__name__)


def has_key() -> bool:
    return bool(get_settings().groq_api_key)


class HostedWhisper:
    """Whisper, hosted. OpenAI-compatible, so any provider of that shape works.

    Groq by default because the economics are not close: Whisper large-v3-turbo there runs at
    a couple of hundred times real time for about four cents an hour of audio, against roughly
    thirty-six at OpenAI. A forty-minute lecture costs less than three cents and comes back in
    around ten seconds.

    Lines are Whisper's segments — its text and where it breaks — but each starts at its
    first word (`_started`). A segment starts where the one before it ended, pause and all:
    on a Chinese drama its starts were 0.39 s early at the median and over a second early on
    43 of 239 lines, worst on a short reply after a pause ("什么", 5.4 s), and the snap onto
    the voice (`lines.fit`) could not pull them later, since the score under the dialogue
    reads as speech. Its first words landed 0.02 s from Gemini's measured ones, with one line
    in a hundred over 0.3 s out (1111-1902, 13 November). Asked for in the same request, at
    no extra cost. Only the start: the end was not measured, and stays the segment's.

    The words stay on the line too (`_spelled`), so a line Whisper heard can be cut where a
    second speaker starts (`turns`) and its words deleted in the editor at the moment they were
    said, as Gemini's and Scribe's can.
    """

    name = "whisper"
    #: One language, named, for the whole file. Ten minutes a request: Groq caps an upload at
    #: 25 MB on the free tier, and mono 16 kHz PCM — what `extract_audio` produces, because it
    #: is what every ASR model wants — runs at 1.92 MB a minute. So the wall is about thirteen
    #: minutes, and it is not a polite refusal: a larger file returns a 502. Ten leaves room for
    #: the header, and a longer recording is cut on its pauses (`hearing.heard`).
    hears: ClassVar[Hears] = Hears(timing="lines", detects=False, runs="hosted", longest_s=600)
    #: Where, with whose key and which model — all a provider of this shape differs in.
    #: `vendors.openai.OpenAIWhisper` overrides these four and nothing else.
    url = "https://api.groq.com/openai/v1/audio/transcriptions"
    label = "groq"

    def _key(self) -> str:
        return get_settings().groq_api_key

    def _model(self, pack: LanguagePack) -> str:
        return pack.asr.models["whisper"]

    async def hear(self, audio: Path, *, language: str, duration_ms: int) -> Heard:
        import httpx

        pack = get_pack(language)
        key = self._key()
        if not key:
            raise NoSpeechError(configured=False)

        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=15.0)) as client:

            async def send() -> httpx.Response:
                #: Opened for each try: a retried request sends the file from its start.
                with audio.open("rb") as fh:
                    return await client.post(
                        self.url,
                        headers={"Authorization": f"Bearer {key}"},
                        files={"file": (audio.name, fh, "audio/wav")},
                        data={
                            # Named, never guessed. Whisper's own language detection is a coin
                            # toss between Chinese and Japanese on short clips, and being wrong
                            # produces fluent output in the wrong script rather than an error.
                            "model": self._model(pack),
                            "language": pack.asr.decode.get("language", language),
                            "response_format": "verbose_json",
                            "temperature": "0",
                            #: Both: the segments say what is a line, the words when it starts.
                            "timestamp_granularities[]": ["segment", "word"],
                        },
                    )

            reply = await hearing.sent(send, engine=self.label)

        said = reply.json()
        segments = said.get("segments", [])
        out = [
            line
            for seg, line in zip(segments, _lines(segments, said.get("words") or []), strict=True)
            # The model's own verdict on whether anyone was speaking — Whisper's alone, so read
            # here; what any engine invents is `lines.finish`'s. Over a music bed it runs high
            # while the words still look confident, which is exactly the case a reader cannot
            # tell from a real caption.
            if float(seg.get("no_speech_prob", 0.0)) < NO_SPEECH
        ]
        log.info("transcribe.hosted", engine=self.label, segments=len(out), language=language)
        return Heard(lines=tuple(out))


#: How far before a segment's start its first word may begin and still be its own: the two
#: are rounded separately, to hundredths of a second. Only for a segment whose words could not
#: be found by their letters (`_owned`).
_WORD_SLACK_S = 0.05
#: How far, in letters, a segment's words are looked for around where they should be: just
#: after the last segment's, or — past a segment whose words were not found — where they would
#: have ended. Behind by a little, since a segment written one way and spoken another ("Today
#: I 100 percent" over the words "Today I'm 100 percent") is not quite its own length; ahead by
#: more, for one the words skip. Never so far that a short line is matched to a later
#: "Thank you."
_BEHIND, _AHEAD = 40, 200


def _lines(segments: list[dict[str, Any]], words: list[dict[str, Any]]) -> list[Segment]:
    """Whisper's segments as lines, in order: each starting at its first word (`_started`) and
    carrying its words, given out by `_owned`."""
    return [
        _started(seg, words, own)
        for seg, own in zip(segments, _owned(segments, words), strict=True)
    ]


def _owned(
    segments: list[dict[str, Any]], words: list[dict[str, Any]]
) -> list[list[dict[str, Any]]]:
    """Each segment's own words, found by their letters rather than their times.

    The two are timed separately and do not agree: on a NASA briefing a line's first word began
    before its segment on most lines ("Well," at 1.70 s, its segment at 2.00 s), so taken by
    time it went to the line before and neither line's words spelled it — 92 of 135 lines lost
    their words (6 December). Segments and words come in one order, so a segment's words are
    the run whose letters are its letters, starting at a word, ending at one, near where the
    last one's ended. They are not quite one decode — now and then a segment's text and its
    words differ by a word — and such a segment gets none.
    """
    kept = [w for w in words if _letters(str(w.get("word", "")))]
    stream = ""
    starts: dict[int, int] = {}
    for i, w in enumerate(kept):
        starts[len(stream)] = i
        stream += _letters(str(w["word"]))
    starts[len(stream)] = len(kept)
    out: list[list[dict[str, Any]]] = []
    done = 0  # where the last segment found ended: its words are not looked at again
    due = 0  # where the next segment's words should start
    for seg in segments:
        bare = _letters(str(seg.get("text", "")))
        at = stream.find(bare, max(done, due - _BEHIND)) if bare else -1
        while (
            at != -1 and at <= due + _AHEAD and (at not in starts or at + len(bare) not in starts)
        ):
            at = stream.find(bare, at + 1)
        if at == -1 or at > due + _AHEAD:
            out.append([])
            due += len(bare)
            continue
        out.append(kept[starts[at] : starts[at + len(bare)]])
        done = due = at + len(bare)
    return out


def _started(
    seg: dict[str, Any], words: list[dict[str, Any]], own: list[dict[str, Any]]
) -> Segment:
    """A Whisper segment as a line that starts at its first word, not at the end of the
    pause before it (see `HostedWhisper`), and carries `own`, its words. A segment whose words
    were not found starts at the first of `words` timed inside it, and carries none; one with
    no word at all — a provider that ignored the request for words — keeps its own start.
    Never earlier than its own start, never later than its own end."""
    start = float(seg.get("start", 0))
    end = float(seg.get("end", 0))
    text = str(seg.get("text", ""))
    inside = own or [w for w in words if start - _WORD_SLACK_S <= float(w.get("start", -1)) < end]
    first = float(inside[0]["start"]) if inside else start
    begin = min(max(first, start), end)
    line = Segment(text, round(begin * 1000), round((end - begin) * 1000))
    return Segment(line.text, line.start_ms, line.duration_ms, _spelled(text, own, line))


def _spelled(text: str, words: list[dict[str, Any]], line: Segment) -> tuple[Word, ...]:
    """`words`, each written as the line writes it and timed as Whisper timed it — or none,
    when they do not spell the line.

    Whisper's words come without the line's punctuation ("All", "right", "thank", "you" for
    "All right, thank you."), and a line cut in two is written from its words
    (`lines.cut_before`), so taken as they come a cut line would lose its commas and full stops.
    Each word is given its own stretch of the line instead: from its first letter to the next
    word's, the punctuation after it included, an opening quote or bracket handed on to the
    word it opens. Matched by letters and digits alone, case ignored; a word that is not where
    the line says it should be — a stray from the next segment, a number written two ways —
    means none of them is trusted, and the line is kept whole, as it was before it had words.

    Timed inside `line` and in order: Whisper times a word now and then before the one ahead
    of it ("I" at 4.10 s after "it." at 4.44 s), or before its segment begins.
    """
    starts: list[int] = []
    at = 0
    for w in words:
        bare = _letters(str(w.get("word", "")))
        if not bare:
            return ()
        while at < len(text) and not _letters(text[at]):
            at += 1
        starts.append(at)
        for ch in bare:
            while at < len(text) and not _letters(text[at]):
                at += 1
            if at >= len(text) or _letters(text[at]) != ch:
                return ()
            at += 1
    if not starts or _letters(text[at:]):
        return ()
    ends = [*starts[1:], len(text)]
    spans = [text[a:b] for a, b in zip(starts, ends, strict=True)]
    spans[0] = text[: starts[0]] + spans[0]
    for i in range(len(spans) - 1):
        head, gap, opener = spans[i].rpartition(" ")
        if gap and opener and not _letters(opener):
            spans[i], spans[i + 1] = head, opener + spans[i + 1]
    out: list[Word] = []
    floor = line.start_ms
    for span, w in zip(spans, words, strict=True):
        a = min(max(round(float(w.get("start", 0)) * 1000), floor), line.end_ms)
        b = min(max(round(float(w.get("end", 0)) * 1000), a), line.end_ms)
        out.append(Word(span.strip(), a, b))
        floor = a
    return tuple(out)


def _letters(text: str) -> str:
    """The letters, digits and marks of `text`, lowered: what a word and its line are matched by."""
    return "".join(ch.lower() for ch in text if unicodedata.category(ch)[0] in "LNM")
