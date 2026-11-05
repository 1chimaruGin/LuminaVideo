"""Could You Survive?: the writing of an episode — its fact sheet, then its script.

The format (research/series/formats.md): Stick, a stickman drawn by code, is dropped into an
extreme situation; a calm, dry narrator says minute by minute what happens to him and why, with
one real number per threat; a twist nobody expects; a verdict stamped at the end, and a question
to the viewer. Never gory: harm is the health bar and the clock, never an injury.

Two steps, each checked by the creator before the next runs, because the facts are what keeps a
faceless channel honest (and inside YouTube's rules on mass-produced content):

1. `research` — the web searched, and a fact sheet written from what reliable sources agree on:
   only these numbers and claims may be used, and what must never be said.
2. `write` — the script from the checked sheet, as the shots the composition draws
   (`services/motion/src/Survive.tsx`): poses, effects, the clock and the health bar, the
   pictures to sketch.

Then `localize` puts the spoken words and the words on screen into the language it is narrated
in, and `subtitle` writes the line under each beat in a second language — both in the
translation order (`platform.ai.order`: Gemini first, measured best on Burmese), while the
script itself is written in the writing order.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import structlog
from pydantic import BaseModel, Field

from lumina.intelligence.languages import get_pack, prompt_name
from lumina.platform import ai
from lumina.platform.ai.vendors import anthropic

log = structlog.get_logger(__name__)

TIMEOUT_S = 120

POSES = ("stand", "hug", "hunch", "brace", "diagram", "shiver", "toss", "sit", "shrug")
Pose = Literal["stand", "hug", "hunch", "brace", "diagram", "shiver", "toss", "sit", "shrug"]

#: How every picture of the format is drawn: one sketchbook, so episodes look like one show.
SKETCH = (
    "Hand-drawn illustration in black ink on warm off-white paper: loose, confident pen lines, a "
    "little pale grey wash, a single pale watercolour accent, lots of empty paper. Minimal, calm "
    "and clean, like a page from an illustrator's sketchbook. Even night, space, caves or deep "
    "water are drawn as ink lines on light paper: never a dark, black or filled-in background. "
    "Keep the top third and the lower third mostly empty paper; the drawing sits in the middle. "
    "No people, no animals, no text or letters, no border or frame; the paper fills the whole "
    "picture edge to edge."
)
#: Said first when a scene came back dark: the picture must be ink on light paper.
ON_PAPER = (
    "IMPORTANT: draw this as thin black ink lines on plain white paper, the paper left white "
    "everywhere — the sky, the night or the dark is shown only by a few ink lines, never filled in."
)
PROP = (
    "A single object drawn in black ink with a light grey wash and pale colour accents, like an "
    "illustrator's sketchbook drawing, alone in the middle of plain warm off-white paper with "
    "nothing else around it. No text, no people."
)


#: Who does what, by the creator's rule (5 Nov 2026): Claude checks the facts and writes the
#: story, the script and every prompt; Gemini translates — measured best on Burmese
#: (`platform.ai.order`). Pinned, so neither falls back to the other.
WRITER = ("claude",)
TRANSLATOR = ("gemini",)


class SurviveError(Exception):
    """Why an episode could not be written, in words for the creator."""


# --------------------------------------------------------------------------- facts


@dataclass(frozen=True, slots=True)
class Facts:
    sheet: str
    sources: list[str]
    refused: str | None = None


_RESEARCH = (
    'You research the facts for a short, calm, dry-humoured explainer called "Could You '
    'Survive?": a person is dropped into an extreme situation, and the video says, minute by '
    "minute, what happens to their body and why. Search the web. Rely on medical and "
    "science sources, government agencies, encyclopedias, universities and newspapers — never "
    "forums, blogs or videos.\n"
    "Answer with the fact sheet only — no introduction, no closing remarks — in English, as "
    "plain lines starting with '- ':\n"
    "- the conditions, with exact numbers (temperature, depth, time, distance);\n"
    "- what happens to the body, in time order, each with the number reliable sources give;\n"
    "- one surprising thing most people do not know (the twist);\n"
    "- how long a person would last, if reliable sources say; if they do not agree, say so — "
    "the verdict then gives a range in words, never an invented number.\n"
    "Then a line starting 'Never say:' listing what the video must not claim. Last, a line "
    "'Sources:' and under it, one per line, the address of every page you actually took a fact "
    "from — never a page you set aside as unreliable. Leave out "
    "anything you cannot confirm. Nothing gory. If the topic is about a real person who died, "
    "a current war, self-harm, or anything that would teach someone to hurt people, answer only: "
    "REFUSED: and one short reason."
)


async def research(topic: str) -> Facts:
    """The web searched for the topic by Claude, and a fact sheet written from what it read."""
    if not anthropic.has_key():
        raise SurviveError("Facts are looked up with Claude, which this server does not have.")
    try:
        sheet, urls = await anthropic.research(
            _RESEARCH, f"Search the web, then write the fact sheet. Situation: {topic}"
        )
    except anthropic.RefusedError:
        return Facts(sheet="", sources=[], refused="That topic is not one we cover.")
    except Exception as exc:
        log.warning("survive.research_failed", exc_info=True)
        raise SurviveError("Could not look the facts up just now. Try again.") from exc
    if sheet.upper().startswith("REFUSED"):
        reason = sheet.split(":", 1)[-1].strip() or "That topic is not one we cover."
        return Facts(sheet="", sources=[], refused=reason)
    sheet, used = _sources_of(sheet, urls)
    if not sheet or not used:
        raise SurviveError("Nothing reliable was found on that. Try another situation.")
    log.info("survive.researched", topic=topic, sources=len(used), searched=len(urls))
    return Facts(sheet=sheet, sources=used[:10])


_URL = re.compile(r"https?://[^\s)>\]]+")


def _sources_of(sheet: str, searched: list[str]) -> tuple[str, list[str]]:
    """The sheet without its closing 'Sources:' list, and the pages that list names — only
    those the searches really returned, so an address the writer made up never shows."""
    head, _, tail = sheet.partition("\nSources:")
    named = [u.rstrip(".,;") for u in _URL.findall(tail)]
    seen = set(searched)
    used = [u for u in dict.fromkeys(named) if u in seen or u.rstrip("/") in seen]
    return head.strip(), used


# -------------------------------------------------------------------------- script


class Card(BaseModel):
    kicker: str
    big: str
    small: str = ""


class Stat(BaseModel):
    big: str
    small: str


class PropUse(BaseModel):
    name: str
    #: Standing on the ground beside Stick, shown large beside him, or thrown from his hand.
    place: Literal["stand", "show", "throw"]


class Shot(BaseModel):
    bg: str = Field(description="A scene picture's name, or 'paper' for plain paper.")
    clock: str = Field(description="The survival clock at this beat, as HH:MM.")
    health: float = Field(ge=0, le=1)
    stick: Pose
    card: Card | None = None
    stat: Stat | None = None
    props: list[PropUse] = []
    breath: bool = False
    wind: bool = False
    blood: bool = False
    dizzy: bool = False
    drops: bool = False
    heat: bool = False
    verdict: str | None = None
    layer: bool = False
    hands: Literal["", "cold", "hot"] = ""
    legs: Literal["", "wet"] = ""


class Picture(BaseModel):
    name: str = Field(description="A short lowercase name, letters only.")
    kind: Literal["scene", "prop"]
    prompt: str = Field(description="What to draw, in one or two plain sentences.")


class Film(BaseModel):
    title: str
    music: str = Field(description="The score, in one sentence for a music model.")
    limit: str = Field(description="The clock's end, as HH:MM — e.g. 24:00.")
    wind: bool = Field(description="Wind under the whole episode: somewhere cold or stormy.")
    beats: list[str]
    shots: list[Shot]
    pictures: list[Picture]


_WRITE = (
    'You write one episode of "Could You Survive?", a 45 to 60 second vertical video. A '
    "calm, dry narrator drops Stick (a stickman) into the situation and says, minute by minute, "
    "what happens to him and why. The humour is in the understatement.\n"
    "Use ONLY the facts given: every number and claim must come from them, and nothing on the "
    "'Never say' line may appear. Never gory, never grim: harm is shown by the health bar and "
    "the clock, and the words dead, die, death, kill and body (meaning a corpse) are never "
    "said — the verdict is how long you would last, not what happens after.\n"
    "Keep it light to watch: AT MOST THREE NUMBERS in the whole script, the most striking "
    "ones; everything else said in plain words ('your mouth goes dry', 'you stop sweating'). "
    "Short lines, said the way a friend tells it, never the way a textbook reads.\n"
    "Structure, 8 to 10 beats, each at most 20 words:\n"
    "1. the hook: 'Could you survive …?' (a title card);\n"
    "2. the conditions, with one number (a stat);\n"
    "3. three or four threats in time order, each starting with its clock stamp in words "
    "('Minute five.', 'Hour one.') — the numbers you keep go here;\n"
    "4. the twist: the thing nobody expects;\n"
    "5. the verdict: 'Verdict: …' — a range in words when the facts give no exact time;\n"
    "6. the question to the viewer: 'What's the one thing you'd bring? Tell me below.'\n"
    "For each beat write one shot (same order, same count):\n"
    "- bg: a scene picture's name, or 'paper' for a plain page (good for a diagram beat);\n"
    "- clock: the survival clock at that beat, HH:MM, never going back; health: 1.0 at the "
    "start, falling as things get worse, never rising;\n"
    "- stick: his pose — stand, hug (arms round himself), hunch, brace (against wind), "
    "diagram (arms out, large, for explaining the body), shiver, toss (throwing something), sit "
    "(giving up), shrug;\n"
    "- card {kicker, big, small} on the hook and the last beat; stat {big, small} for the "
    "conditions and at most two threats ('-28°C' / 'summer · light wind'); verdict: two to "
    "five words on the verdict beat ('Hours, not a day');\n"
    "- effects, only where the words say so: breath (cold breath clouds), wind (streaks), "
    "blood (blood pulled from hands to the chest), dizzy (question marks), drops (water or "
    "sweat falling), heat (heat waves over the head);\n"
    "- layer: whether he is wearing an extra layer (a coat, a hoodie) at this beat; hands: "
    "'cold' (blue) or 'hot' (red) when the words are about his hands; legs: 'wet' once his "
    "clothes are soaked;\n"
    "- props: at most one per shot, by a prop picture's name, placed 'stand' (a thing on the "
    "ground beside him), 'show' (an object shown large beside him while it is explained) or "
    "'throw' (thrown from his hand).\n"
    "pictures: two or three scenes (the wide place; a closer view; any other place) and at "
    "most three props. Every scene is a pen sketch on light paper — night, space, caves and the "
    "deep sea too, drawn as ink lines, never as a dark picture. Describe each plainly — what it "
    "is and what is around it; the "
    "sketchbook style is added for you, so say nothing about style.\n"
    "music: one sentence for a music model, matching the place and the dry humour. limit: the "
    "clock's end (24:00 for a day, 01:00 for an hour). wind: true only somewhere cold or "
    "stormy. title: the situation in a few words ('24 hours at the South Pole, in jeans')."
)


async def write(topic: str, sheet: str) -> Film:
    """The script, from the checked fact sheet."""
    model = ai.text(only=WRITER)
    if model is None:
        raise SurviveError("This needs its engine (Claude to write, Gemini to translate).")
    try:
        answer = await model.structured(
            ai.Ask(
                parts=[f"Situation: {topic}\n\nFacts (checked):\n{sheet}"],
                system=[_WRITE],
                max_tokens=8_000,
                think=True,
                timeout_s=TIMEOUT_S,
            ),
            Film,
        )
    except Exception as exc:
        log.warning("survive.write_failed", exc_info=True)
        raise SurviveError("Could not write the script just now. Try again.") from exc
    if answer.value is None:
        raise SurviveError("Could not write the script just now. Try again.")
    return tidy(answer.value)


_NAME = re.compile(r"[^a-z]+")
_CLOCK = re.compile(r"^\d{1,2}:\d{2}$")


def tidy(film: Film) -> Film:
    """The script made safe to draw, whatever the writer got slightly wrong: as many shots as
    beats, picture names the composition can load, every shot's picture one that will be drawn,
    the clock only going forward and the health bar only going down."""
    if not film.beats:
        raise SurviveError("The script came back empty. Try again.")
    names: dict[str, Picture] = {}
    for p in film.pictures:
        name = _NAME.sub("", p.name.lower())[:24] or f"pic{len(names)}"
        #: `paper` is the plain page, never a picture to draw.
        if name == "paper" or name in names:
            continue
        names[name] = Picture(name=name, kind=p.kind, prompt=p.prompt.strip())
    scenes = [n for n, p in names.items() if p.kind == "scene"]
    props = {n for n, p in names.items() if p.kind == "prop"}
    shots = list(film.shots[: len(film.beats)])
    while len(shots) < len(film.beats):
        shots.append(
            (
                shots[-1] if shots else Shot(bg="paper", clock="00:00", health=1, stick="stand")
            ).model_copy()
        )
    clock, health, out = "00:00", 1.0, []
    for s in shots:
        bg = _NAME.sub("", s.bg.lower())
        bg = bg if bg in scenes or bg == "paper" else (scenes[0] if scenes else "paper")
        stamp = s.clock if _CLOCK.match(s.clock) and _minutes(s.clock) >= _minutes(clock) else clock
        clock = stamp.zfill(5)
        health = min(health, max(0.02, s.health))
        used = [p for p in s.props if _NAME.sub("", p.name.lower()) in props][:1]
        out.append(
            s.model_copy(
                update={
                    "bg": bg,
                    "clock": clock,
                    "health": round(health, 2),
                    "props": [
                        PropUse(name=_NAME.sub("", p.name.lower()), place=p.place) for p in used
                    ],
                }
            )
        )
    limit = film.limit if _CLOCK.match(film.limit) else "24:00"
    return film.model_copy(
        update={
            "beats": [b.strip() for b in film.beats],
            "shots": out,
            "pictures": list(names.values()),
            "limit": limit.zfill(5),
            "title": film.title.strip()[:120] or "Could you survive?",
        }
    )


def _minutes(clock: str) -> int:
    h, m = clock.split(":")
    return int(h) * 60 + int(m)


# ------------------------------------------------------------- other languages


class Screen(BaseModel):
    """The words of an episode in another language: what is said, and what is on screen."""

    beats: list[str]
    #: Per shot, in the same order: its card, stat and verdict words, where it has them.
    cards: list[Card | None]
    stats: list[Stat | None]
    verdicts: list[str | None]
    clock: str = Field(description="'SURVIVAL CLOCK' in the language.")
    last: str = Field(description='"YOU\'D LAST" in the language.')


async def localize(film: Film, language: str) -> Screen:
    """The episode said and shown in `language`: the beats as a native narrator would say
    them, and the words on screen to match."""
    model = ai.text("translate", only=TRANSLATOR)
    if model is None:
        raise SurviveError("This needs its engine (Claude to write, Gemini to translate).")
    shots = [
        {
            "card": s.card.model_dump() if s.card else None,
            "stat": s.stat.model_dump() if s.stat else None,
            "verdict": s.verdict,
        }
        for s in film.shots
    ]
    system = (
        f"Put this episode of a calm, dry-humoured explainer into {prompt_name(language)}, as a "
        "native narrator would say it: natural everyday spoken language, never a word-for-word "
        "translation, keeping every fact and number exactly. In the beats, which are read aloud, "
        "write every number as words, the way it is said; on screen (cards, stats, verdicts) "
        "numbers stay digits. Translate the meaning of an idiom, not its words. Keep the same "
        "number of beats and shots, in order; "
        "where a shot has no card, stat or verdict, give null. Words on screen stay short. "
        f"{_style(language)}"
    )
    answer = await model.structured(
        ai.Ask(
            parts=[f"Beats:\n{_numbered(film.beats)}\n\nOn screen, per shot:\n{shots}"],
            system=[system],
            max_tokens=8_000,
            timeout_s=TIMEOUT_S,
        ),
        Screen,
    )
    out = answer.value
    if out is None or len(out.beats) != len(film.beats):
        raise SurviveError("Could not put it into that language just now. Try again.")
    n = len(film.shots)
    return out.model_copy(
        update={
            "cards": (out.cards + [None] * n)[:n],
            "stats": (out.stats + [None] * n)[:n],
            "verdicts": (out.verdicts + [None] * n)[:n],
        }
    )


class _Lines(BaseModel):
    lines: list[str]


async def subtitle(beats: list[str], language: str) -> list[str]:
    """The line under each beat, in `language`: short, easy to read at a glance."""
    model = ai.text("translate", only=TRANSLATOR)
    if model is None:
        raise SurviveError("This needs its engine (Claude to write, Gemini to translate).")
    system = (
        f"Write the {prompt_name(language)} subtitle for each numbered line of a calm, "
        "dry-humoured explainer, as a native subtitler would: natural everyday language, short "
        "and easy to read at a glance, keeping every fact and number exactly (numbers as "
        "digits). Translate the meaning, never the words. One subtitle per line, same order. "
        f"{_style(language)}"
    )
    answer = await model.structured(
        ai.Ask(parts=[_numbered(beats)], system=[system], max_tokens=4_000, timeout_s=TIMEOUT_S),
        _Lines,
    )
    lines = answer.value.lines if answer.value else []
    if len(lines) != len(beats):
        raise SurviveError("Could not write the subtitles just now. Try again.")
    return [x.strip() for x in lines]


def _style(language: str) -> str:
    """How the language is written for listeners and readers, from its pack."""
    return get_pack(language).llm_profile.for_translation


def _numbered(lines: list[str]) -> str:
    return "\n".join(f"{k}: {line}" for k, line in enumerate(lines))
