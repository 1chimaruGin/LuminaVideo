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
import base64
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
import structlog
from pydantic import BaseModel, ValidationError

from lumina.config import get_settings
from lumina.execution.compose import ffmpeg
from lumina.intelligence import translate
from lumina.intelligence.languages import detect, get_pack
from lumina.intelligence.languages.base import split_sentences
from lumina.intelligence.moments import Said

log = structlog.get_logger(__name__)

#: Who tells the recap: a storyteller who knows the whole story, or its main character.
Narrator = Literal["third", "first"]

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
#: fit by `speak.dub`, by up to `speak.MAX_TEMPO`.
SPEAKING_SHARE = 0.92
#: How fast each language's voice *says* text, in characters a second, spaces included —
#: measured with `scripts/speech_rate.py` on the pack's first Gemini voice (2026-10-19).
#:
#: Not `typography.cps`, which is how fast a viewer *reads*. The two differ in both
#: directions: Burmese is said at 1.6x its reading pace, so recaps sized from reading came out
#: half as long as the voice could carry; Chinese and Japanese are said at about two thirds of
#: theirs. A language not measured here falls back to its reading pace.
SPOKEN_CPS: dict[str, float] = {
    "en": 13.8,
    "ja": 5.4,
    "ko": 6.8,
    "my": 14.7,
    "th": 9.4,
    "zh": 4.9,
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

    @property
    def middle_ms(self) -> int:
        return (self.start_ms + self.end_ms) // 2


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


def budget(slot: Slot, language: str) -> int:
    """How many characters of `language` the voice can say in a scene, at its measured pace."""
    cps = SPOKEN_CPS.get(language) or get_pack(language).typography.cps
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
        from lumina.platform import gemini

        client = gemini.client(gemini.LONG_TIMEOUT_S)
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


def engine() -> str | None:
    """Which model writes the recap: Claude where it is set up, Gemini otherwise, or none.

    Gemini is not a lesser fallback here: it is what most deployments of this product run on,
    and with Claude as the only writer a deployment with a Gemini key and no Anthropic one
    "wrote" every recap as the video's own transcript — Chinese lines, a Chinese voice and
    Chinese captions on a project the creator had asked to be recapped in Burmese.
    """
    settings = get_settings()
    if settings.anthropic_api_key:
        return "claude"
    if settings.gemini_api_key:
        return "gemini"
    return None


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
    """
    scenes = slots(lines, duration_ms)
    if not scenes:
        return []
    names = names or {}
    seen: list[Seen] = [Seen() for _ in scenes]
    passages: list[str]
    if writes():
        if source is not None:
            seen, used = await _looked(source, scenes, look)
            if on_look is not None:
                on_look(used)
        kept, spellings = _kept(scenes, keep, names)
        passages = await _written(
            scenes,
            seen,
            language=language,
            heard=heard,
            narrator=narrator,
            kept=kept,
            spellings=spellings,
        )
    else:
        passages = _offline(scenes)
    passages = await _in_language(passages, language=language, keep=keep, names=names)
    passages = await _fitted(scenes, passages, language)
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


def _offline(scenes: Sequence[Slot]) -> list[str]:
    """The transcript in its scenes: not a recap, but the right shape — see the module note."""
    return [scene.said for scene in scenes]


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
    #: What happens in each part, one summary per part, in order: what a chunk is told came
    #: before it and comes after it, so the story runs on across chunks written in parallel.
    parts: list[str] = []


SYSTEM = """You are the narrator of a recap: you tell the story of a video, scene by scene, in
a voice spoken over the video itself from its first second to its last. This is the craft of
movie and drama recap channels — a storyteller who makes the viewer want to know what happens
next — not a dub, a translation or a summary.

You are given the video's scenes in order. You do not see the dialogue: each scene comes as
an analyst's notes — what happens, what it means, and at most one line worth quoting — with
its time and a character budget for your passage. Tell the story those notes describe.

Rules, in order of importance:
1. Return exactly one passage per scene, in the same order. Never merge or split scenes.
2. Write in the recap's language only. The notes are in English; never translate them line
   by line — retell them.
3. Tell the story; do not recount the conversation. Say what a scene *means* in the story
   ("He threatens her, and she laughs in his face"). Use the key line, in your own words,
   only when it turns the story.
4. Give the story its reasons: why people do what they do, what they want, what they hide,
   what has changed, what is at stake. Feelings and intentions are yours to tell.
5. Connect it. Each passage follows from the one before and leads into the next: "But she has
   no idea who is waiting for her at home." Use the outline to set up what is coming.
6. Fill each budget. Aim for 90-100% of its characters: the voice talks through nearly all of
   the video, and a short passage leaves dead air. Far under budget is as much a failure as far
   over it.
7. Stay on the picture. What you tell in a scene happens in that scene, so the voice matches
   what the viewer sees.
8. Name people, as the outline spells them, and introduce each briefly the first time they
   appear. Keep one tense throughout.
9. No filler and no talk about the video: no "tension rises", "things get complicated", "in
   this scene", "the video shows".
10. Leave a passage empty only where the original must be heard — a key line, a song. At most
   one scene in fifteen.
11. Plain spoken sentences, each ending with a full stop or its equivalent. No headings, no
   timestamps, no speaker labels, no lists."""

#: How each narrator tells it, added to `SYSTEM`.
VOICES: dict[Narrator, str] = {
    "third": """Tell it in the third person, as a storyteller who knows the whole story: name
the characters, say what they feel and want, and hint at what is coming. The vivid present
tense suits a recap: "Shen Yi has no idea who just walked into her life." """,
    "first": """Tell it in the first person, as the main character (the lead named in the
outline): "I", my thoughts, my feelings, what I want; everyone else by name. Tell only what I
see, hear and come to learn; what I could not know is told as what I find out, or left out.
Keep the past tense of someone telling their own story: "I never thought a soldier would end
up at my door." """,
}

OUTLINE = """You read the transcript of a video, marked in parts, and write the plan a narrator
will tell its recap from, one part at a time.

All in the recap's language:
- outline: the whole story in a few sentences — who the people are, what happens, in order,
  and how it ends.
- names: the people, places and things that recur, spelled as the recap should spell them.
- people: one line per main character — their name, who they are and what they want.
- lead: the name of the main character, whose story this is.
- parts: one summary per part, in order, exactly as many as there are parts — what happens in
  that part and how it moves the story on."""

UNDERSTAND = """You are a story analyst preparing notes for a recap narrator, who will never see
the dialogue — only your notes. You are given one part of a video, scene by scene: everything
said in it (in the video's own language, one line per line) and stills from across it or a
description by someone who watched it, with the outline of the whole story.

For every scene, in English:
- events: what happens, concretely — who does what, to whom, and the gist of what they argue
  about, reveal or decide. Summarise the conversation; never transcribe it.
- meaning: why it matters — what people want, feel or hide, what has changed, what it sets up.
- key_line: the single line of dialogue that most turns the story, paraphrased in English, or
  empty. Most scenes have none.

Return exactly one note per scene, in order. Use the names as the outline spells them. Under
60 words a note: the narrator needs the story, not the script."""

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
  name. In the first person, use ကျွန်မ if the lead is a woman and ကျွန်တော် if a man.
- Use ordinary Burmese for ordinary words; keep names as the outline spells them.
- Unicode only, never Zawgyi.""",
}


def style_for(language: str) -> str:
    """How a recap in `language` should sound: its recap style, or its pack's own suffix."""
    return STYLES.get(language) or get_pack(language).llm_profile.system_suffix


async def _written(
    scenes: Sequence[Slot],
    seen: Sequence[Seen],
    *,
    language: str,
    heard: str,
    narrator: Narrator,
    kept: str = "",
    spellings: Sequence[str] = (),
) -> list[str]:
    """Every scene's passage, written chunk by chunk in two passes: the chunk is understood
    from its dialogue and stills, then told from that understanding alone. `kept` is the
    channel's "Keep as-is" list, given to every pass that writes a name.

    Two passes because a writer who sees the dialogue retells it. Shown every line of an
    argument, the model narrated it line by line — he threatens, she laughs, he says — which
    is a dub with a narrator's voice. The teller sees only what the scenes mean, so it has to
    tell a story. A chunk that fails falls back to its transcript, and the rest still stands.
    """
    groups = chunks(scenes)
    outline = _with_saved(
        await _outline(scenes, groups, language=language, heard=heard, kept=kept), spellings
    )
    gate = asyncio.Semaphore(PARALLEL)
    system = [SYSTEM, VOICES[narrator], style_for(language)]

    async def one(k: int, group: list[int]) -> list[str]:
        mine = [scenes[i] for i in group]
        part = (k + 1, len(groups))
        async with gate:
            try:
                notes = await _understand(
                    mine,
                    [seen[i] for i in group],
                    heard=heard,
                    outline=outline,
                    part=part,
                    kept=kept,
                )
                return await _tell(
                    mine,
                    notes,
                    language=language,
                    outline=outline,
                    part=part,
                    system=system,
                    kept=kept,
                )
            except Exception as exc:  # one chunk must not lose the recap
                log.warning("recap.chunk_failed", chunk=k, error=str(exc)[:200])
                return [scene.said for scene in mine]

    written = await asyncio.gather(*(one(k, g) for k, g in enumerate(groups)))
    return [passage for part in written for passage in part]


async def _outline(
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
        out = await _ask([asked], system=[OUTLINE], schema=_Outline, fast=True)
    except Exception as exc:  # the chunks can still be written without it
        log.warning("recap.outline_failed", error=str(exc)[:200])
        return None
    if out is not None and len(out.parts) != len(groups):
        #: Summaries that do not line up with the parts would tell a chunk the wrong "so far".
        out = out.model_copy(update={"parts": []})
    return out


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


async def _understand(
    scenes: Sequence[Slot],
    seen: Sequence[Seen],
    *,
    heard: str,
    outline: _Outline | None,
    part: tuple[int, int],
    kept: str = "",
) -> list[_Note]:
    """The first pass: what each scene of a chunk is, as a story, from its dialogue and stills.

    Falls back to notes made of the dialogue itself when no usable answer comes, so the chunk
    is still told — less well, but in the recap's language and on its scenes.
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
        out = await _ask(parts, system=[UNDERSTAND], schema=_Notes, fast=False)
        if out is not None and len(out.notes) == len(scenes):
            return list(out.notes)
        got = len(out.notes) if out is not None else 0
        log.warning("recap.notes_unusable", part=part[0], got=got, expected=len(scenes))
        parts = [
            *parts,
            f"That answer had {got} notes for {len(scenes)} scenes. Return exactly one per scene.",
        ]
    return [_Note(events=scene.said.replace("\n", " / "), meaning="") for scene in scenes]


async def _tell(
    scenes: Sequence[Slot],
    notes: Sequence[_Note],
    *,
    language: str,
    outline: _Outline | None,
    part: tuple[int, int],
    system: list[str],
    kept: str = "",
) -> list[str]:
    """The second pass: a chunk's passages, told from its notes alone — no dialogue, no stills
    — retried once with the reason when the answer does not fit."""
    header = [f"Tell the recap in {_named(language)}, and only in {_named(language)}."]
    header.extend(_context(outline, part))
    if kept:
        header.append(kept)
    header.append(
        f"This is part {part[0]} of {part[1]}."
        + (" Open with a hook that makes the viewer stay." if part[0] == 1 else "")
        + (" End the story." if part[0] == part[1] else "")
    )
    budgets = [budget(scene, language) for scene in scenes]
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
        out = await _ask(parts, system=system, schema=_Passages, fast=False)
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
        parts = [
            *parts,
            f"Your previous answer was: {out.model_dump_json() if out else '(no answer)'}\n"
            f"That cannot be used: {problem}. Try again.",
        ]
    raise RuntimeError(problem or "no usable recap")


async def _ask[T: BaseModel](
    parts: Sequence[str | bytes], *, system: list[str], schema: type[T], fast: bool
) -> T | None:
    """One structured answer from whichever engine writes recaps. Text parts are read as
    text and byte parts as JPEG stills, in the order given."""
    settings = get_settings()
    if engine() == "claude":
        from anthropic import AsyncAnthropic

        content: list[dict[str, object]] = [
            {"type": "text", "text": p}
            if isinstance(p, str)
            else {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.b64encode(p).decode(),
                },
            }
            for p in parts
        ]
        blocks: list[dict[str, object]] = [
            {"type": "text", "text": text} for text in system if text
        ]
        blocks[0]["cache_control"] = {"type": "ephemeral"}
        response = await AsyncAnthropic(api_key=settings.anthropic_api_key).messages.parse(
            model=settings.fast_model if fast else settings.planner_model,
            max_tokens=4_000 if fast else 16_000,
            system=blocks,  # type: ignore[arg-type]
            messages=[{"role": "user", "content": content}],  # type: ignore[typeddict-item]
            output_format=schema,
        )
        return response.parsed_output

    from google.genai import types

    contents = [
        types.Part.from_text(text=p)
        if isinstance(p, str)
        else types.Part.from_bytes(data=p, mime_type="image/jpeg")
        for p in parts
    ]
    config = types.GenerateContentConfig(
        system_instruction=[text for text in system if text],
        response_mime_type="application/json",
        response_schema=schema,
        #: Warmer than translation's zero: telling a story well is a choice among good
        #: phrasings, not a search for the one right one.
        temperature=0.7 if not fast else 0.3,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    #: Streamed, and retried once on a stall, for the reason translation is: a long answer
    #: asked for whole never came back. See `translate._streamed`.
    text = ""
    for attempt in range(1, translate.STREAM_ATTEMPTS + 1):
        try:
            text, _ = await translate._streamed(settings.gemini_model, contents, config)
            break
        except httpx.TransportError:
            if attempt == translate.STREAM_ATTEMPTS:
                raise
            log.warning("recap.stalled", attempt=attempt)
    try:
        return schema.model_validate_json(text) if text.strip() else None
    except ValidationError:
        return None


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
        text, _version = await translate._streamed(get_settings().gemini_model, contents, config)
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


async def _fitted(scenes: Sequence[Slot], texts: list[str], language: str) -> list[str]:
    """Passages tightened that cannot be said in their scenes, through the same rewrite
    captions use. Unchanged when no engine is set up to do it."""
    over = [
        i
        for i, (scene, text) in enumerate(zip(scenes, texts, strict=True))
        if len(text) > budget(scene, language) * OVER_BUDGET
    ]
    if not over:
        return texts
    try:
        tightened = await translate.condense(
            [texts[i] for i in over],
            [budget(scenes[i], language) for i in over],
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
