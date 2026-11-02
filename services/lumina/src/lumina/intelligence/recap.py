"""A recap told over the whole of the creator's video — the Recap lane's words.

A recap is a dub whose words are written rather than heard: a narrator telling the story of the
video, in the language the creator chose, spoken over it from its first second to its last.
Three halves, kept apart because only one of them is a judgement.

**Where the narration goes** is measured, not guessed. The video is cut into scenes of about
half a minute, at the longest pauses in its speech, so every second belongs to exactly one
scene. The model never writes a timestamp: it is handed the scenes and writes one passage for
each, as `moments` hands a model numbered candidates and copies the times itself. A model asked
for times invents them. Each passage is then cut into sentences, and each sentence spoken over
its share of the scene — so the voice and the captions keep a line's ordinary shape.

Scenes and not seconds, because storytelling is not dubbing. Written eight seconds at a time,
against the dialogue said in those eight seconds, the model paraphrased each exchange line by
line — a translation with extra words. Given a whole scene it tells what the scene *means*:
an argument becomes "he threatens her, and she laughs in his face".

**What the video shows** comes from an `Analyzer`, chosen by the creator. The default reads the
transcript and looks at stills spread across each scene; `Watching` has a model watch the video
itself, sound and all, and describe each scene.

**What to say** is the judgement: one passage per scene, sized to the time it has, told in the
first or third person, in the register of recap channels in that language (`STYLES`). Each
chunk is written in two passes: an analyst reads its dialogue and stills and notes what each
scene *is* as a story, then a storyteller who never sees the dialogue tells it from the notes.
A writer handed the dialogue retold it line by line. A long video is written in chunks after
one pass over the whole transcript for the plot, the people and what happens in each part, so
every chunk knows what came before it and what is coming. Without a model, or when it fails,
the transcript fills the scenes: never a recap, but always a correctly shaped plan, so every
stage after this one runs as it would in production.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

import structlog
from pydantic import BaseModel, ValidationError

from lumina.config import get_settings
from lumina.domain.errors import StepFailedError
from lumina.execution.compose import ffmpeg
from lumina.intelligence import translate
from lumina.intelligence.languages import detect, get_pack
from lumina.intelligence.languages.base import split_sentences
from lumina.intelligence.moments import Said
from lumina.platform import ai, failures
from lumina.platform.ai.vendors import google

log = structlog.get_logger(__name__)

#: Who tells the recap: a storyteller who knows the whole story, or its main character.
#: Who tells a recap: a storyteller, the lead as "I", a storyteller acting the scenes out, or
#: one narrator voicing every character's lines.
Narrator = Literal["third", "first", "retell", "voiced"]
Gender = Literal["female", "male"]

#: How long a scene aims to be, and the most and least it may be: long enough to tell what
#: happens in it rather than repeat what is said, short enough that the narration is still
#: about what is on screen.
SCENE_MS = 30_000
SCENE_MIN_MS = 15_000
SCENE_MAX_MS = 45_000
#: A pause shorter than this is a breath inside a line of dialogue, not a place to cut a scene.
PAUSE_MS = 300
#: A sentence spoken in less than this is folded into its neighbour: too quick to caption.
LINE_MIN_MS = 2_500
#: How much of a scene the voice is given. A recap talks nearly all the time, so nearly all of
#: it; the rest is the breaths between sentences. A sentence that still runs long is sped up to
#: fit by `speak.place`, by up to `speak.MAX_TEMPO`.
SPEAKING_SHARE = 0.92
#: How fast each language's voice *says* text, in characters a second, spaces included, by
#: the speech engine saying it — measured with `scripts/speech_rate.py` on the pack's first
#: voice of each (2026-10-19). Burmese was measured again on 1 November on a written recap's
#: own lines, which are said faster than the script's samples: Gemini 16.2, ElevenLabs 14.9.
#: Sized at the old 14.7, an ElevenLabs recap left 13% of its video silent. Edge was measured
#: on 2 November with the script, on its samples only (a recap's lines are a creator's words,
#: and Edge would be a new place to send them): Burmese by Nilar at 11.8, and Thiha said the
#: same text about 12% faster, so 12.5 between them; the rest by Ava, the multilingual voice
#: every other language is offered first. Low rather than high on purpose: a recap written
#: short is slowed to fill its time (`speak.place`), one written long is rushed.
#:
#: Not `typography.cps`, which is how fast a viewer *reads*. The two differ in both
#: directions: Burmese is said at 1.6x its reading pace, so recaps sized from reading came out
#: half as long as the voice could carry; Chinese and Japanese are said at about two thirds of
#: theirs. An engine not measured for a language takes the language's first; a language not
#: measured at all falls back to its reading pace.
SPOKEN_CPS: dict[str, dict[str, float]] = {
    "en": {"gemini": 13.8, "edge": 15.5},
    "ja": {"gemini": 5.4, "edge": 6.1},
    "ko": {"gemini": 6.8, "edge": 7.9},
    "my": {"gemini": 16.2, "eleven": 14.9, "edge": 12.5},
    "th": {"gemini": 9.4, "edge": 13.0},
    "zh": {"gemini": 4.9, "edge": 4.4},
}
#: A still about this often across a scene, and never fewer or more than these — enough to see
#: what *happens* in it, not just where it is.
STILL_EVERY_MS = 5_000
STILLS_MIN = 3
STILLS_MAX = 9
#: The most stills one chunk may carry. A chunk over it gets `STILLS_MIN` a scene instead.
FRAMES_PER_CHUNK = 120
#: An answer is sent back when more than a third of its passages say less than this share of
#: what their scenes can carry, or when more than one passage in this many is left empty.
SHORT_SHARE = 0.6
EMPTY_ONE_IN = 15
#: A chunk is written in one call: about five minutes, ten scenes or so, and their stills.
CHUNK_MS = 300_000
#: Chunks written at once. The same bound translation uses, for the same rate limits.
PARALLEL = 4
#: The most of a recap's chunks that may fall back to their transcript before the recap is
#: refused rather than handed back. One chunk of a long video told as its dialogue is a rough
#: patch; a recap that is mostly dialogue is not a recap. A 3½-minute retell is one chunk, and
#: when Gemini dropped that one call it came back as the episode's lines translated, spoken at
#: 1.5x with a third of the video silent — and the step said it had succeeded.
MOST_UNTOLD = 0.2
#: Above this many characters the whole transcript is not sent to the outline pass in full.
OUTLINE_CHARS = 120_000
#: A passage this far over its budget is tightened rather than left for the voice to rush.
OVER_BUDGET = 1.2


@dataclass(frozen=True, slots=True)
class Slot:
    """One stretch of the video a passage of the recap is spoken over: a scene."""

    start_ms: int
    end_ms: int
    #: What was said during it, one line of the original per line of text, in the language it
    #: was said in. Empty over silence or music.
    said: str = ""

    @property
    def length(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True, slots=True)
class Seen:
    """What an analyzer gathered about one scene: stills to look at, in time order, or a
    description of it."""

    frames: tuple[bytes, ...] = ()
    description: str = ""


@dataclass(frozen=True, slots=True)
class Written:
    """One sentence of the recap, and the window it is spoken in."""

    text: str
    start_ms: int
    duration_ms: int


def slots(
    lines: Sequence[Said],
    duration_ms: int,
    *,
    aim: int = SCENE_MS,
    least: int = SCENE_MIN_MS,
    most: int = SCENE_MAX_MS,
) -> list[Slot]:
    """The whole video, cut into scenes, in time order — none overlapping, none missing.

    Each scene ends in the middle of a pause in the original speech between `least` and `most`
    after it started — the longest such pause, since a scene changes where people stop
    talking, and of pauses alike the one nearest `aim`. Over silence, or one unbroken
    monologue, it ends at `aim`. A last piece shorter than `least` is folded into the scene
    before it.
    """
    if duration_ms <= 0:
        return []
    ordered = sorted(lines, key=lambda s: s.start_ms)
    #: (where to cut, how long the pause is): the middle of every gap between two lines.
    pauses = [
        ((a.end_ms + b.start_ms) // 2, b.start_ms - a.end_ms)
        for a, b in pairwise(ordered)
        if b.start_ms - a.end_ms >= PAUSE_MS and 0 < (a.end_ms + b.start_ms) // 2 < duration_ms
    ]

    cuts: list[int] = []
    at = 0
    while duration_ms - at > most:
        inside = [(e, gap) for e, gap in pauses if at + least <= e <= at + most]
        if inside:
            target = at + aim
            cut = max(inside, key=lambda p: (p[1], -abs(p[0] - target)))[0]
        else:
            cut = at + aim
        cuts.append(cut)
        at = cut
    if duration_ms - at < least and cuts:
        cuts.pop()

    bounds = [0, *cuts, duration_ms]
    out = []
    for a, b in pairwise(bounds):
        #: A line belongs to the scene its middle falls in, so a line straddling a cut is
        #: counted once, where most of it was said.
        heard = [s.text for s in ordered if a <= (s.start_ms + s.end_ms) // 2 < b]
        out.append(Slot(a, b, "\n".join(heard)))
    return out


def spoken_cps(language: str, speech: str | None = None) -> float:
    """How fast `speech` (a speech engine's name) says `language`, in characters a second —
    see `SPOKEN_CPS` for what stands in where it was never measured."""
    rates = SPOKEN_CPS.get(language, {})
    if speech in rates:
        return rates[speech]
    return next(iter(rates.values()), None) or get_pack(language).typography.cps


def budget(slot: Slot, language: str, speech: str | None = None, pace: float = 1.0) -> int:
    """How many characters of `language` the voice can say in a scene, at the measured pace of
    the engine that will say them (`speech`), when it is known — times `pace`, for a narration
    spoken faster than the voice's own (`PACE`)."""
    cps = spoken_cps(language, speech) * pace
    return max(8, round(slot.length / 1000 * SPEAKING_SHARE * cps))


def told(slot: Slot, passage: str, language: str) -> list[Written]:
    """A scene's passage as sentences, each spoken over its share of the scene.

    Shared by length, so every sentence is said at the same pace and the last ends with the
    scene. A sentence too quick to read as a caption joins the one before it — or, first in
    its scene, the one after.
    """
    sentences = [s for s in split_sentences(passage, get_pack(language)) if s.strip()]
    if not sentences:
        return []
    total = sum(len(s) for s in sentences)

    def span(text: str) -> float:
        return len(text) / total * slot.length

    groups: list[str] = []
    for sentence in sentences:
        if groups and span(groups[-1]) < LINE_MIN_MS:
            groups[-1] = f"{groups[-1]} {sentence}"
        else:
            groups.append(sentence)
    if len(groups) > 1 and span(groups[-1]) < LINE_MIN_MS:
        last = groups.pop()
        groups[-1] = f"{groups[-1]} {last}"

    out: list[Written] = []
    at = float(slot.start_ms)
    for i, text in enumerate(groups):
        end = slot.end_ms if i == len(groups) - 1 else at + span(text)
        out.append(Written(text, round(at), round(end) - round(at)))
        at = end
    return out


class Analyzer(Protocol):
    """What the video shows, one `Seen` per scene. The writer reads whatever comes back."""

    name: str

    async def evidence(self, source: Path, slots: Sequence[Slot]) -> list[Seen]: ...


def stills_for(slot: Slot) -> int:
    """How many stills a scene is shown by: one every `STILL_EVERY_MS`, within the bounds."""
    return max(STILLS_MIN, min(STILLS_MAX, round(slot.length / STILL_EVERY_MS)))


class TranscriptAndFrames:
    """The transcript is already on the scenes; this adds stills spread across each one.

    Cheap, and built from what exists: the speech engine already ran, and a still is one seek.
    Several a scene show what happens in it — one alone showed where a scene was, and the
    recap said where people were rather than what they did. It still misses what happens
    between stills, which is what an analyzer that watches the video is for.
    """

    name = "frames"

    async def evidence(self, source: Path, slots: Sequence[Slot]) -> list[Seen]:
        #: How many stills each scene gets, chosen per chunk so no request outgrows
        #: `FRAMES_PER_CHUNK`: a chunk that would gets the fewest a scene instead.
        counts = [0] * len(slots)
        for group in chunks(slots):
            wanted = [stills_for(slots[i]) for i in group]
            dense = sum(wanted) <= FRAMES_PER_CHUNK
            for i, n in zip(group, wanted, strict=True):
                counts[i] = n if dense else STILLS_MIN
        asked = [
            (i, slot.start_ms + round(slot.length * (k + 0.5) / counts[i]))
            for i, slot in enumerate(slots)
            for k in range(counts[i])
        ]
        with tempfile.TemporaryDirectory(prefix="lumina-recap-") as tmp:
            paths = await ffmpeg.frames(source, Path(tmp), [at for _, at in asked])
            taken: list[list[bytes]] = [[] for _ in slots]
            for (i, _), path in zip(asked, paths, strict=True):
                if path is not None and path.exists():
                    taken[i].append(await asyncio.to_thread(path.read_bytes))
            return [Seen(frames=tuple(f)) for f in taken]


class Watching:
    """A model watches the video itself — every second of it, with its sound — and says what
    happens in each scene.

    Stills show where people are; watching shows what they do between them, and hears how
    things are said: a slap, a chase, a voice breaking. Gemini only, because it is the engine
    here that takes video. The description goes to the analyst beside the transcript, so the
    two passes after it are the same whichever analyzer looked.

    The video is shrunk, uploaded once and watched a chunk at a time — the same chunks the
    recap is written in — so each answer covers ten scenes or so rather than the whole film.
    """

    name = "watch"

    async def evidence(self, source: Path, slots: Sequence[Slot]) -> list[Seen]:
        client = google.client(google.LONG_TIMEOUT_S)
        with tempfile.TemporaryDirectory(prefix="lumina-watch-") as tmp:
            small = await ffmpeg.watchable(source, Path(tmp) / "watch.mp4")
            handle = await client.aio.files.upload(
                file=str(small), config={"mime_type": "video/mp4"}
            )
        try:
            handle = await _ready(client, handle)
            gate = asyncio.Semaphore(PARALLEL)

            async def one(k: int, group: list[int]) -> list[str]:
                async with gate:
                    try:
                        return await _watched(handle, [slots[i] for i in group])
                    except Exception as exc:  # the transcript still covers this chunk
                        log.warning("recap.watch_failed", chunk=k, error=str(exc)[:200])
                        return [""] * len(group)

            groups = chunks(slots)
            seen = await asyncio.gather(*(one(k, g) for k, g in enumerate(groups)))
        finally:
            #: Uploads expire on their own after 48 hours; deleted now because it is the
            #: creator's film sitting on someone else's server.
            try:
                await client.aio.files.delete(name=handle.name or "")
            except Exception as exc:
                log.warning("recap.watch_not_deleted", error=str(exc)[:200])
        out = [Seen() for _ in slots]
        for group, said in zip(groups, seen, strict=True):
            for i, description in zip(group, said, strict=True):
                out[i] = Seen(description=description)
        return out


#: How the video is looked at: stills from it, or the whole of it, watched.
Look = Literal["frames", "watch"]
#: Analyzers by the name a creator picks them by.
ANALYZERS: dict[Look, Callable[[], Analyzer]] = {
    "frames": TranscriptAndFrames,
    "watch": Watching,
}


def analyzer(look: Look = "frames") -> Analyzer:
    """The analyzer the creator chose."""
    return ANALYZERS[look]()


def can_watch() -> bool:
    """Whether this server can have a model watch a video: only Gemini takes one."""
    return bool(get_settings().gemini_api_key)


@dataclass(frozen=True)
class Told:
    """A recap's passages, one per scene, and what the writer learnt about who tells them."""

    passages: list[str]
    #: The lead's gender, as the outline read it from the story; None when it could not tell.
    #: A first-person recap says "I" as the lead, and in Burmese that word is ကျွန်မ or
    #: ကျွန်တော် — a recap written as a woman and spoken by a man's voice is wrong in every line.
    lead: Gender | None = None


@runtime_checkable
class Recapper(Protocol):
    """What writes a recap's passages, one per scene. No vendor concepts above this line.

    Same shape as `translate.Translator`, for the same reason: nothing that asks for a recap
    knows which engine wrote it, and a test can hand in its own.
    """

    @property
    def name(self) -> str: ...

    #: Whether it looks at the video. The file is fetched and its stills taken only for one
    #: that does.
    looks: bool

    async def passages(
        self,
        scenes: Sequence[Slot],
        seen: Sequence[Seen],
        *,
        language: str,
        heard: str,
        narrator: Narrator,
        kept: str = "",
        spellings: Sequence[str] = (),
        speech: str | None = None,
    ) -> Told: ...


class NoRecapper:
    """What runs when no model is set up: the transcript in its scenes.

    Never a recap, but always a correctly shaped plan, so every stage after this one runs as it
    would in production — and the passages, in the video's language, are translated into the
    recap's after (`_in_language`) where a translator is set up.
    """

    name = "none"
    looks = False

    async def passages(
        self,
        scenes: Sequence[Slot],
        seen: Sequence[Seen],
        *,
        language: str,
        heard: str,
        narrator: Narrator,
        kept: str = "",
        spellings: Sequence[str] = (),
        speech: str | None = None,
    ) -> Told:
        return Told([scene.said for scene in scenes])


def recapper() -> Recapper:
    """The engine for this server: the first of the "recap" order (`AI_ORDER_RECAP`, else
    `AI_ORDER_WRITE`, else `AI_ORDER`, else Gemini, Claude, OpenAI — see `ai.order.BUILT_IN`)
    that has a key here and can look at stills, or `NoRecapper` when none can.

    Stills, because the analyst is shown them: an engine that cannot read images would be
    handed every chunk's frames and fail every chunk. Any engine in the order, never only one:
    with Claude the only writer, a deployment with a Gemini key and no Anthropic one "wrote"
    every recap as the video's own transcript — Chinese lines, a Chinese voice and Chinese
    captions on a project the creator had asked to be recapped in Burmese.
    """
    model = ai.text("recap", needs={"images"})
    return NoRecapper() if model is None else ModelRecapper(model)


def engine() -> str | None:
    """Which model writes the recap, or None when none is set up."""
    writer = recapper()
    return writer.name if writer.looks else None


def writes() -> bool:
    """Whether a model is configured to write the recap. Without one the video itself is never
    looked at, so a caller can skip fetching it."""
    return engine() is not None


async def write(
    source: Path | None,
    lines: Sequence[Said],
    *,
    duration_ms: int,
    language: str,
    heard: str,
    narrator: Narrator = "third",
    look: Look = "frames",
    keep: Sequence[str] = (),
    names: dict[str, str] | None = None,
    on_look: Callable[[Look | None], None] | None = None,
    speech: str | None = None,
    on_lead: Callable[[Gender | None], None] | None = None,
) -> list[Written]:
    """A recap of the whole video, in `language`, told by `narrator`, as timed sentences.

    `heard` is what the video is in, so the model is told it is reading one language and
    writing another. Sentences come back with the window they are spoken in; scenes the model
    left quiet do not come back at all. `source` is the video file, looked at only when a model
    writes the recap — in stills, or watched whole when `look` is "watch".

    `keep` and `names` are the channel's "Keep as-is" list: terms left as written, and names
    spelled in `language` as the creator saved them in earlier episodes.

    `on_look` is told how the video was actually looked at — "watch", "frames", or None when
    not at all — which is what the creator is charged for.

    `speech` is the engine that will say it, when known: each scene is written to what that
    engine says in the time (`budget`), since engines differ by more than the slack a line
    has. `on_lead` is told the lead's gender, as the outline read it (`Told.lead`).
    """
    scenes = slots(lines, duration_ms)
    if not scenes:
        return []
    names = names or {}
    writer = recapper()
    seen: list[Seen] = [Seen() for _ in scenes]
    if writer.looks and source is not None:
        seen, used = await _looked(source, scenes, look)
        if on_look is not None:
            on_look(used)
    kept, spellings = _kept(scenes, keep, names)
    written = await writer.passages(
        scenes,
        seen,
        language=language,
        heard=heard,
        narrator=narrator,
        kept=kept,
        spellings=spellings,
        speech=speech,
    )
    if on_lead is not None:
        on_lead(written.lead)
    passages = await _in_language(written.passages, language=language, keep=keep, names=names)
    passages = await _fitted(scenes, passages, language, speech, PACE[narrator])
    out = [
        sentence
        for scene, passage in zip(scenes, passages, strict=True)
        for sentence in told(scene, passage, language)
    ]
    log.info(
        "recap.written", scenes=len(scenes), lines=len(out), language=language, narrator=narrator
    )
    return out


async def _looked(
    source: Path, scenes: Sequence[Slot], look: Look
) -> tuple[list[Seen], Look | None]:
    """What the video shows, by the analyzer chosen — or by stills when watching fails, and by
    nothing when they fail too: pictures are an improvement, and the transcript stands.

    Also which analyzer it came from, so watching is charged only when it happened. A watch
    whose every chunk came back empty did not happen: it is tried in stills instead, rather
    than billed as watched and written from the transcript alone."""
    tried: tuple[Look, ...] = (look, "frames") if look != "frames" else ("frames",)
    for name in tried:
        try:
            seen = await analyzer(name).evidence(source, scenes)
        except Exception as exc:
            log.warning("recap.look_failed", analyzer=name, error=str(exc)[:200])
            continue
        if name == "watch" and not any(x.description for x in seen):
            log.warning("recap.watch_empty", scenes=len(scenes))
            continue
        return seen, name
    return [Seen() for _ in scenes], None


def _kept(
    scenes: Sequence[Slot], keep: Sequence[str], names: dict[str, str]
) -> tuple[str, list[str]]:
    """The channel's "Keep as-is" list as prompt text, worded exactly as translation words it,
    and the saved spellings of the names the video says.

    The names the video says exactly as saved are given as fixed spellings; the channel's other
    names go as ones the transcript may have misheard. A recap is written, not translated, so
    without this a name saved in episode one was spelled however the model guessed in each
    recap — 顾怀安 saved as ဂူဟွိုင်းအန်း came out ဂူဟွိုင်အန်.
    """
    said, misheard = translate._split(names, [scene.said for scene in scenes])
    text = translate._glossary(tuple(keep), None, said, misheard).strip()
    return text, list(dict.fromkeys(said.values()))


async def _in_language(
    texts: list[str],
    *,
    language: str,
    keep: Sequence[str] = (),
    names: dict[str, str] | None = None,
) -> list[str]:
    """Every passage in the recap's language, whatever wrote it.

    The voice speaks these and the captions draw them, so a passage in any other language is
    heard and read in the wrong one. The writer is told the language and checked for it, but a
    chunk that failed falls back to its transcript, and so does a deployment with no writer at
    all — those are translated here, grouped by the language each is in. Left as they are when
    nothing can translate them.
    """
    stray: dict[str, list[int]] = {}
    for i, text in enumerate(texts):
        #: By script, so a passage with none to go on — digits, a name — is left as it is.
        code = detect(text) if text.strip() else None
        if code and code != language:
            stray.setdefault(code, []).append(i)
    if not stray:
        return texts
    out = list(texts)
    for code, at in stray.items():
        try:
            done = await translate.translator().translate(
                [texts[i] for i in at], source=code, target=language, keep=tuple(keep), names=names
            )
        except Exception as exc:  # untranslated is still a recap; the creator can edit it
            log.warning("recap.untranslated", source=code, lines=len(at), error=str(exc)[:200])
            continue
        for i, text in zip(at, done, strict=True):
            out[i] = text
    log.info("recap.translated", lines=sum(len(v) for v in stray.values()), target=language)
    return out


def _named(code: str) -> str:
    """A language as a model should be told it: its English name and its own, with the code."""
    if code == "auto":
        return "an unknown language (work it out from what is said)"
    try:
        pack = get_pack(code)
    except Exception:
        return code
    return f"{pack.english_name} ({pack.endonym}, {code})"


def chunks(scenes: Sequence[Slot]) -> list[list[int]]:
    """Scene indices grouped into chunks of about `CHUNK_MS`, every scene in exactly one."""
    out: list[list[int]] = []
    for i, scene in enumerate(scenes):
        if out and scene.end_ms - scenes[out[-1][0]].start_ms <= CHUNK_MS:
            out[-1].append(i)
        else:
            out.append([i])
    return out


class _Passages(BaseModel):
    passages: list[str]


class _Note(BaseModel):
    """What one scene is, as a story: the first pass's answer, the second pass's material."""

    #: What happens, concretely and summarised: who does what, the gist of what is said.
    events: str
    #: Why it matters: motives, feelings, what is hidden, what changes, what it sets up.
    meaning: str
    #: The one line that turns the story, paraphrased — or empty.
    key_line: str = ""


class _Notes(BaseModel):
    notes: list[_Note]


class _Outline(BaseModel):
    outline: str
    names: list[str]
    #: One line per main character — "Shen Yi: a village girl who will not be pushed around"
    #: — so a chunk can introduce someone the first time they appear in it.
    people: list[str] = []
    #: Whose story it is: the first-person narrator, when the recap is told as one.
    lead: str = ""
    #: The lead's gender, "female" or "male", or empty — read leniently by `_gender`.
    lead_gender: str = ""
    #: What happens in each part, one summary per part, in order: what a chunk is told came
    #: before it and comes after it, so the story runs on across chunks written in parallel.
    parts: list[str] = []


SYSTEM = """You are the narrator of a recap: you tell the story of a video, scene by scene, in
a voice spoken over the video itself from its first second to its last. This is the craft of
movie and drama recap channels — a narrator who makes the viewer want to know what happens
next — not a dub, a translation or a summary.

You are given the video's scenes in order. You do not see the dialogue: each scene comes as
an analyst's notes, with its time and a character budget for your passage. Tell what those
notes describe, the way your narration below asks.

Rules for every narration, in order of importance:
1. Return exactly one passage per scene, in the same order. Never merge or split scenes.
2. Write in the recap's language only. The notes are in English; never translate them line
   by line — retell them.
3. Fill each budget. Aim for 90-100% of its characters: the voice talks through nearly all of
   the video, and a short passage leaves dead air. Far under budget is as much a failure as far
   over it.
4. Stay on the picture. What you tell in a scene happens in that scene, so the voice matches
   what the viewer sees.
5. Keep one tense throughout.
6. No filler and no talk about the video: no "tension rises", "things get complicated", "in
   this scene", "the video shows".
7. Leave a passage empty only where the original must be heard — a key line, a song. At most
   one scene in fifteen.
8. Plain spoken sentences, each ending with a full stop or its equivalent. No headings, no
   timestamps, no speaker labels, no lists."""

#: How a storyteller tells it, in either person: what the story means, not who said what.
_STORY = """How to tell it:
- Tell the story; do not recount the conversation. Say what a scene *means* in the story ("He
  threatens her, and she laughs in his face"). Use the key line, in your own words, only when
  it turns the story.
- Give the story its reasons: why people do what they do, what they want, what they hide, what
  has changed, what is at stake. Feelings and intentions are yours to tell.
- Connect it. Each passage follows from the one before and leads into the next: "But she has
  no idea who is waiting for her at home." Use the outline to set up what is coming.
- Name people, as the outline spells them, and introduce each briefly the first time they
  appear.
- At most one sentence of reported speech a scene ("X says…", "Y asks…"). Turn an exchange
  into what it means for the story.
- In the first part, set up the premise from the outline in a sentence or two before the story
  begins."""

#: How each narrator tells it, added to `SYSTEM`.
VOICES: dict[Narrator, str] = {
    "third": _STORY
    + """

Tell it in the third person, as a storyteller who knows the whole story: name the characters,
say what they feel and want, and hint at what is coming. The vivid present tense suits a
recap: "Shen Yi has no idea who just walked into her life." """,
    "first": _STORY
    + """

Tell it in the first person, as the main character (the lead named in the outline), telling
their own story to a friend: "I", my thoughts, my feelings, what I want.
- Call people what they are to me, then by name: "my husband, Gu Huai'an", then "he" or "my
  husband" — never a title and full name every time, which sounds like a report about
  strangers. The outline's people say who each one is to me.
- Open the way someone starts their own story — "I woke up inside a novel I had once read,
  married to a soldier" — never by introducing myself ("I, Shen Yi, am…").
- What I said to someone is a clause at most ("I told her to stop bowing her head"); spend the
  words on what happens and what I feel. The one sentence of reported speech a scene counts
  my own words too.
- Tell only what I see, hear and come to learn; what I could not know is told as what I find
  out, or left out.
- Keep the past tense of someone telling their own story: "I never thought a soldier would
  end up at my door." """,
    #: The short-drama channels' retell, after a reference recap studied on 2 November: 49 of
    #: its 79 sentences were speech or thought, closed the spoken way, at 25 characters a
    #: second — the opposite of the storyteller's "what it means".
    "retell": """How to tell it: as a fast retell, the way short-drama recap channels do — a
storyteller in the third person who acts each scene out, what people say, how the others react
and what the lead is thinking, quickly and with relish, like telling a friend what happened.
- Act out the exchanges. Give what people say as speech in your own words, then how the other
  reacts: "The shopkeeper swears it cost him a hundred and fifty thousand — and his eyes pop
  when the guy says he will take all twenty." Several lines of speech in a scene is right.
- Say what the lead thinks, as their own words, where it carries the plan or the joke: "He
  thinks: no fuel, no charging — this beats any horse in the old world."
- Call the lead "the guy" (a woman: "the girl") nearly every time, and everyone else by what
  they are — the shopkeeper, the big soldier, the girl in white. "The guy" alone is only ever
  the lead. A name only where the story needs one.
- Keep every number exact: prices, counts, deadlines, what money is left.
- No premise and no setup. Start in the action: the viewer is following a series and this is
  its next part.
- Speak to the viewer at a turn — a reveal, a deal, a threat — and at the very end, which
  stops just as something is about to happen.
- One beat after the next, quickly. No reflection and no "what it means"; the scene says it.""",
    #: The narrated dub, after a second reference studied on 2 November: one voice saying the
    #: episode's own lines in the characters' words ("I", "you"), each change of speaker
    #: announced first — 164 lines in 13 minutes, at an ordinary pace, never to the viewer.
    "voiced": """How to tell it: as one narrator voicing the whole episode — the characters' own
lines, spoken as they say them, with a few words of narration to say who speaks and what they
do. Not a retelling and not a summary: the scene, played.
- Say the lines themselves, in the characters' own words and person: "Has your mother been
  poisoned? I am an alchemist." Not "He asks whether…", not "…, he says".
- Before each change of speaker, a short tag in narration that names them and what they do —
  "Gu Qing turns to the apes and says.", "The third one objects at once." — ended with a full
  stop, never a colon or a dash. Then the line, with nothing after it.
- Fit the budget. A scene usually has more lines than its time can carry: keep the ones that
  turn it, say the others in fewer words, and drop greetings and repeats. Tags stay a few words
  long. A line said in the time it has is worth more than every line said too fast.
- A thought is tagged the same way — "Gu Qing is astonished inside:" — then the thought in
  their own words.
- Between exchanges, a sentence of what happens, only where the picture needs it: who arrives,
  who leaves, what is handed over.
- Name people as the outline spells them, or by what they are where they have no name — the
  mother ape, the old ox.
- Keep the scene's order, and every line that matters to it. Leave out greetings, repetition
  and filler, never a turn of the story.
- No premise, no setup, no hook and nothing said to the viewer: start in the scene, as the next
  part of a series, and stop where it stops.""",
}

#: What the first part of each narration is told to open with. A narrated dub has no narrator
#: of its own to hook anyone: it starts on the scene's first line.
OPENINGS: dict[Narrator, str] = {
    "third": "Open with a hook that makes the viewer stay.",
    "first": "Open with a hook that makes the viewer stay.",
    "retell": "Open with a hook that makes the viewer stay.",
    "voiced": "Start in the scene, on its first line.",
}

#: What the last part is told to end with. A retell and a narrated dub are one part of a
#: series: they stop on what is coming, or where the scene stops, and do not end the story.
ENDINGS: dict[Narrator, str] = {
    "third": "End the story.",
    "first": "End the story.",
    "retell": "Stop just as something is about to happen.",
    "voiced": "Stop where the scene stops; do not sum it up.",
}

#: The narrations heard, not read: the channels they are modelled on put no words of theirs on
#: screen, so their captions start hidden. One switch on the Captions panel brings them back.
UNCAPTIONED: frozenset[Narrator] = frozenset({"retell", "voiced"})

OUTLINE = """You read the transcript of a video, marked in parts, and write the plan a narrator
will tell its recap from, one part at a time.

All in the recap's language:
- outline: first the premise a viewer must know to follow it — the genre and the setup (for
  example: she has woken up inside a novel she once read, and knows how it ends) — then the
  whole story in a few sentences — who the people are, what happens, in order, and how it
  ends.
- names: the people, places and things that recur, spelled as the recap should spell them.
- people: one line per main character — their name, who they are to the lead (husband,
  sister-in-law, rival) and what they want.
- lead: the name of the main character, whose story this is.
- lead_gender: "female" or "male" — the lead's, as the story shows it — or empty when it does
  not show it. In English, whatever the recap's language.
- parts: one summary per part, in order, exactly as many as there are parts — what happens in
  that part and how it moves the story on."""

UNDERSTAND = """You are a story analyst preparing notes for a recap narrator, who will never see
the dialogue — only your notes. You are given one part of a video, scene by scene: everything
said in it (in the video's own language, one line per line) and stills from across it or a
description by someone who watched it, with the outline of the whole story.

For every scene, in English:
- events: what happens and what it changes in the story — a decision, a reveal, a shift in
  power or feeling. Never who-said-what: no reported speech, no exchange of lines.
- meaning: why it matters — what people want, feel or hide, what has changed, what it sets up.
- key_line: the single line of dialogue that most turns the story, paraphrased in English, or
  empty. Most scenes have none.

Return exactly one note per scene, in order. Use the names as the outline spells them. Under
60 words a note: the narrator needs the story, not the script."""

#: The analyst's brief for a retell, which acts the scenes out: the narrator needs the exchange
#: itself — who says what, the numbers, the lead's thoughts — where `UNDERSTAND` withholds it.
UNDERSTAND_RETELL = """You are a story analyst preparing notes for a recap narrator, who will
never see the dialogue — only your notes — and who retells each scene by acting it out. You are
given one part of a video, scene by scene: everything said in it (in the video's own language,
one line per line) and stills from across it or a description by someone who watched it, with
the outline of the whole story.

For every scene, in English:
- events: the scene beat by beat as it plays — who says what to whom, paraphrased and in order,
  how the others react, and what the lead thinks or plans. Keep every number exactly: prices,
  counts, deadlines, money left.
- meaning: a few words on what it sets up, or empty.
- key_line: empty.

Return exactly one note per scene, in order. Use the names as the outline spells them. Under
120 words a note: the beats that matter, not every line."""

#: The analyst's brief for a narrated dub: every line that matters, with who says it, close to
#: the words — the narrator says them as the characters.
UNDERSTAND_VOICED = """You are a story analyst preparing notes for a narrator who will voice a
video's characters, one line after another, and will never see the dialogue — only your notes.
You are given one part of a video, scene by scene: everything said in it (in the video's own
language, one line per line) and stills from across it or a description by someone who watched
it, with the outline of the whole story.

For every scene, in English:
- events: the scene's lines in order, each as "Speaker: the line", translated closely — their
  words, their person ("I", "you"), their tone — and in brackets what someone does, where the
  picture needs saying: "[Gu Qing turns to the apes] Gu Qing: Has your mother been poisoned?"
  Name each speaker as the outline spells them, or by what they are. Keep every number exactly.
  Leave out only greetings, repetition and filler.
- meaning: empty.
- key_line: empty.

Return exactly one note per scene, in order. Under 160 words a note."""

#: The analyst's brief for each narrator.
NOTES: dict[Narrator, str] = {
    "third": UNDERSTAND,
    "first": UNDERSTAND,
    "retell": UNDERSTAND_RETELL,
    "voiced": UNDERSTAND_VOICED,
}

#: How much faster than the voice's natural pace each narrator is written, and spoken
#: (`dub_audio.speed`). A retell is fast talk: the reference ran at 25 characters a second
#: of Burmese, 1.5 times what Gemini says unhurried. A narrated dub too, by choice (2
#: November): its reference spoke at an ordinary pace, but a scene's lines would not fit in
#: it — written at that pace, a test run came out 25% over and the voice rushed most lines.
PACE: dict[Narrator, float] = {"third": 1.0, "first": 1.0, "retell": 1.5, "voiced": 1.5}

#: How a recap sounds in its language — the narrator's register, not the captions'.
#:
#: Used *instead of* the language pack's own suffix for this lane. The packs are written for
#: subtitles and dubbing: Burmese's asks for "sentences short — a caption line is on screen for
#: about two seconds", which is exactly the clipped, line-by-line delivery that made a recap
#: read like a dub. A language with no entry here falls back to its pack's suffix.
STYLES: dict[str, str] = {
    "my": """Write in the spoken Burmese of Burmese movie and drama recap channels: a warm,
conversational storyteller talking to the viewer — not written or literary Burmese, and not
subtitle Burmese.
- Spoken endings, never literary ones: တယ်၊ ပါတယ်၊ နေတယ်၊ ပါတော့တယ်၊ လိုက်ပါတယ်၊ နေတာပေါ့ —
  never သည်၊ ၏၊ ၍၊ ၌၊ မည်.
- Flowing sentences that carry the story forward, joining what happens with ပြီး၊ ပေမဲ့၊
  ဒါကြောင့်၊ အဲဒီအချိန်မှာ၊ ဒီလိုနဲ့ — not short caption fragments, one per action.
- Build suspense the way recap narrators do: ဒါပေမဲ့ … မသိလိုက်တာက…၊ ထင်မထားတာက…၊
  ဘာဖြစ်လာမလဲဆိုတော့…၊ ဒါဟာ အစပဲ ရှိပါသေးတယ်.
- Speak to the viewer now and then — ကြည့်ရှုသူတို့ရေ… — once in a while, never every line.
- In the third person, the lead may be ကျွန်တော်တို့ ဇာတ်လိုက် or ဇာတ်လိုက်မလေး as well as their
  name. In the first person, use ကျွန်မ if the lead is a woman and ကျွန်တော် if a man; call
  people what they are to me — ကျွန်မအမျိုးသား၊ ကျွန်မယောက္ခမ — and keep the plain ပါတယ်
  endings of someone telling their own story, not a storyteller's လေရဲ့.
- Use ordinary Burmese for ordinary words; keep names as the outline spells them.
- Unicode only, never Zawgyi.""",
}


#: How a retell sounds in its language, where it differs from the storyteller's `STYLES`. A
#: language with no entry here is told in its `STYLES` register.
RETELL_STYLES: dict[str, str] = {
    "my": """Write in the spoken Burmese of the short-drama recap channels that act the story
out: quick, chatty and a little cheeky — never written or literary Burmese, never subtitle
Burmese.
- The lead is ကောင်လေး (a woman: ကောင်မလေး) nearly every time — never ဒီကောင်. Everyone else
  by role, the spoken way, always with the word that says who: ဆိုင်ရှင်၊ စစ်သည်ကြီး၊ အဖြူဝတ်
  ကောင်မလေး၊ ဟိုရွာသား. A bare ကောင်လေး or ကောင်မလေး is only ever the lead.
- Close speech the spoken way, with no quotation marks: … ဆိုပြီး ပြောလိုက်တယ်၊ … တဲ့၊
  … လို့ မေးလိုက်တာ. Thoughts: ကောင်လေး စိတ်ထဲက … ဆိုပြီး တွေးလိုက်တယ်.
- Reactions as a narrator says them: မျက်လုံးကြီး ပြူးသွားရော၊ ဝမ်းသာအားရ ဖြစ်သွားတယ်၊
  ခိုးပြုံးလိုက်တယ်၊ မထီမဲ့မြင်နဲ့ ဝင်လှောင်တယ်.
- Run the beats on: ဒါနဲ့၊ ဒီအချိန်မှာပဲ၊ ဒါတင် မကသေးဘူး၊ စကားအရှည်မခံဘဲ၊ တန်း.
- Spoken endings: ပေါ့၊ ရော၊ တော့တာပဲ၊ လိုက်တယ်၊ တာပေါ့ — never သည်၊ ၏၊ ၍၊ ၌၊ မည်.
- ပရိသတ်ကြီးရေ at a turn and at the end of the part — a few times a video, never every line.
- Money and counts as a Burmese speaker says them: သိန်း၊ သောင်း၊ အစီး ၂၀.
- Unicode only, never Zawgyi.""",
}


#: How a narrated dub sounds in its language: plain narration around the characters' own
#: speech. A language with no entry here is told in its `STYLES` register.
VOICED_STYLES: dict[str, str] = {
    "my": """Write in spoken Burmese, as Burmese narrated-dub channels voice a drama: plain,
steady narration around the characters' own speech — not literary Burmese, not subtitle
Burmese, and not a storyteller's asides.
- The tag comes first, ended with ။ — never a dash or a colon — then the line: ဂွမ်ချင်းက
  မျောက်တွေဘက် လှည့်ပြီး ပြောလိုက်ပါတယ်။ then the line by itself, with no ဆိုပြီး၊ တဲ့ or
  လို့ after it.
- Narration ends plainly in ပါတယ် — ပြောလိုက်ပါတယ်၊ ကန့်ကွက်လိုက်ပါတယ်၊ အံ့ဩသွားကြပါတယ်.
- The characters speak as people speak: ငါ / မင်း between equals and to inferiors, ကျွန်တော် /
  ကျွန်မ and ရှင် / ခင်ဗျား upward; ကွာ၊ ဟေ့၊ ကဲ where they would say them.
- A thought: X က စိတ်ထဲမှာ … then the thought in their words.
- Names as the outline spells them; ranks and roles as Burmese drama says them: ဆရာကြီး၊
  ဆီနီယာအစ်မ၊ ဂိုဏ်းချုပ်.
- Never ပရိသတ်ကြီးရေ, never a hook: the narrator is never heard as themself.
- Unicode only, never Zawgyi.""",
}

#: Each narrator's own register, where it has one, before the storyteller's `STYLES`.
_NARRATOR_STYLES: dict[Narrator, dict[str, str]] = {
    "retell": RETELL_STYLES,
    "voiced": VOICED_STYLES,
}


def style_for(language: str, narrator: Narrator = "third") -> str:
    """How a recap in `language` should sound: the narrator's own style where it has one
    (`_NARRATOR_STYLES`), else the recap style, else the language pack's own suffix."""
    own = _NARRATOR_STYLES.get(narrator, {}).get(language)
    return own or STYLES.get(language) or get_pack(language).llm_profile.system_suffix


def _unwritten(cause: Exception) -> Exception:
    """What a recap that could not be written fails with (`MOST_UNTOLD`).

    The engine's own error when it is one that passes — a dropped connection, a busy server —
    so the queue writes the recap again (`failures.transient`). Otherwise a sentence for the
    creator: an engine that twice answered with something unusable will most likely do it
    again, and each try is paid for.
    """
    if failures.transient(cause):
        return cause
    return StepFailedError(
        "I could not write the recap this time. Try again in a few minutes.", status=502
    )


def _gender(said: str) -> Gender | None:
    """The outline's `lead_gender`, read the way a model may write it ("Female", "a woman").
    Anything else is None: a voice is never chosen against a guess."""
    words = said.strip().lower().split()
    if not words:
        return None
    if words[-1] in ("female", "woman", "girl"):
        return "female"
    if words[-1] in ("male", "man", "boy"):
        return "male"
    return None


def _with_saved(outline: _Outline | None, spellings: Sequence[str]) -> _Outline | None:
    """The outline's name list with the channel's saved spellings on it, first."""
    if outline is None or not spellings:
        return outline
    rest = [n for n in outline.names if n not in spellings]
    return outline.model_copy(update={"names": [*spellings, *rest]})


def _context(outline: _Outline | None, part: tuple[int, int]) -> list[str]:
    """What a chunk is told about the whole story: the plot, the people, and where this part
    falls in it."""
    out: list[str] = []
    if outline is not None:
        out.append(f"The whole story:\n{outline.outline}")
        if outline.lead:
            out.append(f"The lead: {outline.lead}")
        if outline.people:
            out.append("People:\n" + "\n".join(f"- {p}" for p in outline.people))
        if outline.names:
            out.append("Names: " + ", ".join(outline.names))
        k = part[0] - 1
        if outline.parts:
            if k:
                out.append("What has happened so far:\n" + " ".join(outline.parts[:k]))
            out.append(f"This part: {outline.parts[k]}")
            if k + 1 < len(outline.parts):
                out.append(f"Coming next: {outline.parts[k + 1]}")
    return out


class ModelRecapper:
    """A recap written by any text engine — Claude, Gemini, OpenAI, whatever the "recap" order
    picks. Every call is the same request whichever engine receives it, so a bench comparing
    two engines is comparing the engines and not two differently-worded prompts.

    Written chunk by chunk in two passes, after one pass over the whole transcript for the plot:
    each chunk is understood from its dialogue and stills, then told from that understanding
    alone. Two passes because a writer who sees the dialogue retells it. Shown every line of an
    argument, the model narrated it line by line — he threatens, she laughs, he says — which is
    a dub with a narrator's voice. The teller sees only what the scenes mean, so it has to tell
    a story.
    """

    looks = True

    def __init__(self, engine: ai.TextModel) -> None:
        self.engine = engine

    @property
    def name(self) -> str:
        #: Read, not kept: with `AI_FALLBACK` the engine is several in turn, and its name is
        #: whichever would answer now.
        return self.engine.name

    async def passages(
        self,
        scenes: Sequence[Slot],
        seen: Sequence[Seen],
        *,
        language: str,
        heard: str,
        narrator: Narrator,
        kept: str = "",
        spellings: Sequence[str] = (),
        speech: str | None = None,
    ) -> Told:
        """Every scene's passage, and the lead's gender as the outline read it. `kept` is the
        channel's "Keep as-is" list, given to every pass that writes a name; `spellings` the
        saved names the video says, put first on the outline's names. A chunk that fails falls
        back to its transcript and the rest still stands — unless more than `MOST_UNTOLD` of
        them do, and then the recap fails (`_unwritten`) rather than come back as dialogue."""
        groups = chunks(scenes)
        outline = _with_saved(
            await self._outline(scenes, groups, language=language, heard=heard, kept=kept),
            spellings,
        )
        gate = asyncio.Semaphore(PARALLEL)
        system = [SYSTEM, VOICES[narrator], style_for(language, narrator)]
        failed: list[Exception] = []

        async def one(k: int, group: list[int]) -> list[str]:
            mine = [scenes[i] for i in group]
            part = (k + 1, len(groups))
            async with gate:
                try:
                    notes = await self._understand(
                        mine,
                        [seen[i] for i in group],
                        heard=heard,
                        outline=outline,
                        part=part,
                        kept=kept,
                        narrator=narrator,
                    )
                    return await self._tell(
                        mine,
                        notes,
                        language=language,
                        outline=outline,
                        part=part,
                        system=system,
                        kept=kept,
                        speech=speech,
                        narrator=narrator,
                    )
                except Exception as exc:  # one chunk must not lose the recap — see below
                    log.warning("recap.chunk_failed", chunk=k, error=str(exc)[:200])
                    failed.append(exc)
                    return [scene.said for scene in mine]

        written = await asyncio.gather(*(one(k, g) for k, g in enumerate(groups)))
        if len(failed) > len(groups) * MOST_UNTOLD:
            log.warning("recap.unwritten", failed=len(failed), chunks=len(groups))
            raise _unwritten(failed[0])
        return Told(
            [passage for part in written for passage in part],
            lead=_gender(outline.lead_gender) if outline is not None else None,
        )

    async def _outline(
        self,
        scenes: Sequence[Slot],
        groups: Sequence[Sequence[int]],
        *,
        language: str,
        heard: str,
        kept: str = "",
    ) -> _Outline | None:
        """The plot, the people and what happens in each part, so each chunk is written knowing
        the whole story — what came before it, and what is coming.

        This is where the recap's names are first spelled, so the channel's saved spellings are
        given here, and the ones the video says are put on its name list whatever came back:
        every later pass is told to spell names as the outline does."""
        marked: list[str] = []
        for k, group in enumerate(groups):
            first, last = scenes[group[0]], scenes[group[-1]]
            marked.append(
                f"=== Part {k + 1} of {len(groups)} "
                f"({_clock(first.start_ms)} to {_clock(last.end_ms)}) ==="
            )
            for i in group:
                if scenes[i].said.strip():
                    marked.append(f"[{_clock(scenes[i].start_ms)}] {scenes[i].said}")
        if not any(s.said.strip() for s in scenes):
            return None
        transcript = "\n".join(marked)[:OUTLINE_CHARS]
        asked = (
            f"The video is in {_named(heard)}. The recap is in {_named(language)}. "
            f"There are {len(groups)} parts.\n\n" + (f"{kept}\n\n" if kept else "") + transcript
        )
        try:
            out = await self._ask([asked], system=[OUTLINE], schema=_Outline)
        except Exception as exc:  # the chunks can still be written without it
            log.warning("recap.outline_failed", error=str(exc)[:200])
            return None
        if out is not None and len(out.parts) != len(groups):
            #: Summaries out of line with the parts would tell a chunk the wrong "so far".
            out = out.model_copy(update={"parts": []})
        return out

    async def _understand(
        self,
        scenes: Sequence[Slot],
        seen: Sequence[Seen],
        *,
        heard: str,
        outline: _Outline | None,
        part: tuple[int, int],
        kept: str = "",
        narrator: Narrator = "third",
    ) -> list[_Note]:
        """The first pass: what each scene of a chunk is, as a story, from its dialogue and
        stills.

        Falls back to notes made of the dialogue itself when no usable answer comes, so the
        chunk is still told — less well, but in the recap's language and on its scenes.
        """
        header = [f"The video is in {_named(heard)}.", *_context(outline, part)]
        if kept:
            header.append(kept)
        header.append(f"This is part {part[0]} of {part[1]}.")
        parts: list[str | bytes] = ["\n\n".join(header)]
        for i, (scene, look) in enumerate(zip(scenes, seen, strict=True)):
            said = " / ".join(x for x in scene.said.splitlines() if x.strip()) or "(nothing said)"
            when = f"{_clock(scene.start_ms)} to {_clock(scene.end_ms)}"
            text = f"Scene {i + 1} [{when}]\n   said: {said}"
            if look.description:
                text += f"\n   shows: {look.description}"
            if look.frames:
                text += f"\n   stills, in order ({len(look.frames)}):"
            parts.append(text)
            parts.extend(look.frames)
        parts.append(f"Write the {len(scenes)} notes.")

        for _ in range(2):
            out = await self._ask(parts, system=[NOTES[narrator]], schema=_Notes)
            if out is not None and len(out.notes) == len(scenes):
                return list(out.notes)
            got = len(out.notes) if out is not None else 0
            log.warning("recap.notes_unusable", part=part[0], got=got, expected=len(scenes))
            parts = [
                *parts,
                f"That answer had {got} notes for {len(scenes)} scenes. "
                "Return exactly one per scene.",
            ]
        return [_Note(events=scene.said.replace("\n", " / "), meaning="") for scene in scenes]

    async def _tell(
        self,
        scenes: Sequence[Slot],
        notes: Sequence[_Note],
        *,
        language: str,
        outline: _Outline | None,
        part: tuple[int, int],
        system: list[str],
        kept: str = "",
        speech: str | None = None,
        narrator: Narrator = "third",
    ) -> list[str]:
        """The second pass: a chunk's passages, told from its notes alone — no dialogue, no
        stills — retried once with the reason when the answer does not fit."""
        header = [f"Tell the recap in {_named(language)}, and only in {_named(language)}."]
        header.extend(_context(outline, part))
        if kept:
            header.append(kept)
        header.append(
            f"This is part {part[0]} of {part[1]}."
            + (f" {OPENINGS[narrator]}" if part[0] == 1 else "")
            + (f" {ENDINGS[narrator]}" if part[0] == part[1] else "")
        )
        budgets = [budget(scene, language, speech, PACE[narrator]) for scene in scenes]
        lines = []
        for i, (scene, note, room) in enumerate(zip(scenes, notes, budgets, strict=True)):
            text = (
                f"Scene {i + 1} [{_clock(scene.start_ms)} to {_clock(scene.end_ms)}] "
                f"[{room} chars]\n   events: {note.events or '(nothing happens)'}"
            )
            if note.meaning:
                text += f"\n   meaning: {note.meaning}"
            if note.key_line:
                text += f"\n   key line: {note.key_line}"
            lines.append(text)
        parts: list[str | bytes] = [
            "\n\n".join(header),
            "\n\n".join(lines),
            f"Tell the {len(scenes)} passages, in {_named(language)}.",
        ]

        problem = ""
        out: _Passages | None = None
        for attempt in range(2):
            out = await self._ask(parts, system=system, schema=_Passages)
            broken = _problem(out, len(scenes), language)
            thin = "" if broken or out is None else _thin(out, budgets)
            problem = broken or thin
            if out is not None and not problem:
                return list(out.passages)
            log.warning("recap.chunk_unusable", part=part[0], problem=problem)
            #: Short passages are still a recap. Kept on the last try rather than thrown away:
            #: the fallback is the transcript, in the video's own language.
            if attempt == 1 and out is not None and not broken:
                return list(out.passages)
            #: Said back in the same request rather than as a conversation, so both engines can
            #: take it the same way.
            previous = out.model_dump_json() if out else "(no answer)"
            parts = [
                *parts,
                f"Your previous answer was: {previous}\nThat cannot be used: {problem}. Try again.",
            ]
        raise RuntimeError(problem or "no usable recap")

    async def _ask[T: BaseModel](
        self, parts: Sequence[str | bytes], *, system: list[str], schema: type[T]
    ) -> T | None:
        """One structured answer from this engine. Text parts are read as text and byte parts
        as JPEG stills, in the order given.

        Every pass on the smart tier, the outline too: the outline is where the recap's premise,
        its lead and the spelling of every name are decided, which is no place to save. With
        the outline on the fast tier, a recap of a drama set inside a novel never said so; with
        it on the smart tier and the premise asked for (`OUTLINE`), the same video's recap
        opened on it — the two changed together, so which did more is not known.

        Logs which model answered, by the version the vendor reports: the model setting is an
        alias by default, so without this a recap that read differently after a deploy would
        have no record of what wrote it."""
        ask = ai.Ask(
            parts=[p if isinstance(p, str) else ai.Image(p) for p in parts],
            system=system,
            tier="smart",
            max_tokens=16_000,
            #: The first block is the task's own instructions, the same for every recap.
            cached=1,
            #: Warmer than translation's zero: telling a story well is a choice among good
            #: phrasings, not a search for the one right one.
            temperature=0.7,
            #: Streamed on Gemini for the reason translation is: a long answer asked for whole
            #: never came back. See `ai.vendors.google.streamed`.
            stream=True,
        )
        answer = await self.engine.structured(ask, schema)
        log.info(
            "recap.asked",
            step=schema.__name__.strip("_").lower(),
            engine=self.engine.name,
            model=answer.model,
            answered=answer.value is not None,
        )
        return answer.value


class _Watched(BaseModel):
    scenes: list[str]


WATCH = """You watch one part of a video, with its sound, for a story analyst who has its
transcript but cannot see it. The part is cut into scenes, given in order with their times.

For every scene, in English, under 80 words: what happens on screen — who is there, what they
do, to whom, how they look and move; what the sound says that words do not — a voice raised or
breaking, a laugh, a crash, the music turning; where it is, when that changes. Never transcribe
the dialogue: the analyst has it. Name no one you cannot tell from the picture; say "the woman
in red" instead.

Return exactly one description per scene, in order."""

#: Frames a second the model watches at. Its own default, written down: a recap scene is
#: half a minute, and what matters in it is longer than a second.
WATCH_FPS = 1.0
#: How long an upload may take to be ready to watch before the stills are used instead.
WATCH_READY_S = 300


async def _ready(client: Any, handle: Any) -> Any:
    """The upload once Gemini has processed it: a video cannot be asked about before then."""
    waited = 0.0
    while getattr(handle.state, "name", "ACTIVE") == "PROCESSING":
        if waited >= WATCH_READY_S:
            raise TimeoutError("the video was not ready to watch")
        await asyncio.sleep(2)
        waited += 2
        handle = await client.aio.files.get(name=handle.name)
    if getattr(handle.state, "name", "ACTIVE") != "ACTIVE":
        raise RuntimeError(f"the upload could not be watched: {handle.state}")
    return handle


async def _watched(handle: Any, scenes: Sequence[Slot]) -> list[str]:
    """One description per scene of a chunk, from watching just that stretch of the upload —
    asked again once when the count is wrong, and empty when it is wrong twice."""
    from google.genai import types

    first, last = scenes[0], scenes[-1]
    clip = types.Part(
        file_data=types.FileData(file_uri=handle.uri, mime_type=handle.mime_type),
        video_metadata=types.VideoMetadata(
            start_offset=f"{first.start_ms / 1000:.1f}s",
            end_offset=f"{last.end_ms / 1000:.1f}s",
            fps=WATCH_FPS,
        ),
    )
    listed = "\n".join(
        f"Scene {i + 1}: {_clock(s.start_ms)} to {_clock(s.end_ms)} ({round(s.length / 1000)} s)"
        for i, s in enumerate(scenes)
    )
    asked = (
        f"This part runs from {_clock(first.start_ms)} to {_clock(last.end_ms)} of the video, "
        f"in {len(scenes)} scenes:\n{listed}\n\nDescribe the {len(scenes)} scenes."
    )
    config = types.GenerateContentConfig(
        system_instruction=WATCH,
        response_mime_type="application/json",
        response_schema=_Watched,
        temperature=0.2,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents: list[Any] = [clip, types.Part.from_text(text=asked)]
    for _ in range(2):
        text, _version = await google.streamed(contents, config)
        try:
            out = _Watched.model_validate_json(text) if text.strip() else None
        except ValidationError:
            out = None
        if out is not None and len(out.scenes) == len(scenes):
            return list(out.scenes)
        got = len(out.scenes) if out is not None else 0
        log.warning("recap.watch_unusable", got=got, expected=len(scenes))
        contents = [
            *contents,
            types.Part.from_text(
                text=f"That answer had {got} descriptions for {len(scenes)} scenes. "
                "Return exactly one per scene."
            ),
        ]
    return [""] * len(scenes)


def _problem(out: _Passages | None, expected: int, language: str) -> str:
    """Why an answer cannot be used, or "" when it can."""
    if out is None:
        return "no answer came back"
    if len(out.passages) != expected:
        return f"{len(out.passages)} passages for {expected} scenes; return exactly one per scene"
    #: A passage the script detector places in another language is not in the recap's. A few
    #: are allowed — a name, a title — and many mean the model answered in the video's.
    strays = sum(1 for p in out.passages if (code := detect(p)) and code != language)
    if strays > max(1, len(out.passages) // 10):
        return f"{strays} passages are not in {language}; write every passage in {language}"
    return ""


def _thin(out: _Passages, budgets: Sequence[int]) -> str:
    """Why an answer says too little to narrate over, or "" when it says enough.

    Separate from `_problem` because it is worth one more try but never worth losing the
    answer over: a recap that is a little sparse is still a recap.
    """
    empty = sum(1 for p in out.passages if not p.strip())
    if empty > max(1, len(out.passages) // EMPTY_ONE_IN):
        return (
            f"{empty} passages are empty; leave one empty only for a key moment, at most one "
            f"in {EMPTY_ONE_IN}, and tell the rest"
        )
    short = [
        i + 1
        for i, (p, room) in enumerate(zip(out.passages, budgets, strict=True))
        if p.strip() and len(p.strip()) < room * SHORT_SHARE
    ]
    said = sum(1 for p in out.passages if p.strip())
    if said and len(short) * 3 > said:
        named = ", ".join(str(n) for n in short[:12]) + (", ..." if len(short) > 12 else "")
        return (
            f"scenes {named} are far under their budgets; tell more of the story in each — "
            "why it happens, what it means, what it leads to"
        )
    return ""


async def _fitted(
    scenes: Sequence[Slot],
    texts: list[str],
    language: str,
    speech: str | None = None,
    pace: float = 1.0,
) -> list[str]:
    """Passages tightened that cannot be said in their scenes, through the same rewrite
    captions use. Unchanged when no engine is set up to do it."""
    over = [
        i
        for i, (scene, text) in enumerate(zip(scenes, texts, strict=True))
        if len(text) > budget(scene, language, speech, pace) * OVER_BUDGET
    ]
    if not over:
        return texts
    try:
        tightened = await translate.condense(
            [texts[i] for i in over],
            [budget(scenes[i], language, speech, pace) for i in over],
            language=language,
        )
    except Exception as exc:  # a long passage is still a passage
        log.warning("recap.condense_failed", error=str(exc)[:200])
        return texts
    out = list(texts)
    for i, text in zip(over, tightened, strict=True):
        out[i] = text
    return out


def _clock(ms: int) -> str:
    s = ms // 1000
    if s >= 3600:
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"
