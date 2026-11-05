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

#: How the pictures of an episode are drawn, one look for all of them. The cartoon looks and
#: their characters are adapted from kaomei/stickman-video-director (MIT, styles 2B, 3, 4 and
#: 5), which tested them on video models; Stick's sketchbook is the show's own.
LOOKS = {
    "sketch": (
        "Hand-drawn illustration in black ink on warm off-white paper: loose, confident pen lines, "
        "a little pale grey wash, a single pale watercolour accent. Calm and clean, like a page "
        "from an illustrator's sketchbook. No text or letters, no border or frame; the picture "
        "fills the whole frame edge to edge."
    ),
    "pop": (
        "Full-colour 2D cartoon story scene, like a frame from a modern animated short: rich "
        "cinematic environment, warm volumetric light, soft depth of field, smooth clean vector "
        "shapes."
    ),
    "cozy": (
        "Full-colour 2D cartoon story environment with clear cartoon contours, gentle atmospheric "
        "light and depth, cinematic framing; warm, calm colours."
    ),
    "history": (
        "Polished 2D cel-shaded historical cartoon: clean thick black outlines, softly shaded "
        "period clothing and props, sunlit full-colour painterly landscapes and architecture of "
        "the time and place."
    ),
    "cave": (
        "Bold hand-drawn 2D cartoon with earthy prehistoric surroundings — rock, grass, fire, "
        "animal hides — warm fire accents, expressive comic staging."
    ),
}
Look = Literal["sketch", "pop", "cozy", "history", "cave"]
#: Said of every cartoon picture: what the video models get wrong when not told.
CARTOON_AVOID = (
    "No visible text, letters, numbers, logos or watermarks; no speech bubbles; no photorealistic "
    "faces or skin; no 3D CGI; no extra limbs; no duplicate or extra characters; no border or "
    "frame — the picture fills the whole frame edge to edge."
)
#: Said of every picture in an episode whose "you" is Stick: he is drawn on top by code.
NOBODY = "No people and no animals in the picture."
#: Where the words sit, said of every scene: the top and the bottom stay calm.
CALM = (
    "Keep the top quarter and the bottom third of the picture simple and uncluttered: the "
    "subject sits in the middle."
)


@dataclass(frozen=True, slots=True)
class Cast:
    """A ready-made "you": the design repeated in every picture of them, and their look."""

    name: str
    look: Look
    design: str
    #: Whether the writer dresses them for the story's time and place.
    dressed: bool = False


CASTS: dict[str, Cast] = {
    "beanie": Cast(
        "Red Beanie",
        "pop",
        "a minimalist 2D cartoon stick figure with a white round head and two small black dot "
        "eyes, wearing a bright red beanie (smooth rounded knit, no pom-pom) and a yellow "
        "T-shirt, dark shorts, simple black stick arms and legs — exactly two of each",
    ),
    "cozy": Cast(
        "Cozy",
        "cozy",
        "a minimalist 2D cartoon character with a white filled round head, two small dark oval "
        "eyes, simple eyebrow strokes and a short curved mouth; a slim white tapered torso with "
        "a dark outline; dark single-line arms and legs, exactly two of each, small dark rounded "
        "hands and feet; no hair or clothing accessories",
    ),
    "historic": Cast(
        "Historical",
        "history",
        "a 2D cartoon man with a round white head joined to his clothed shoulders by a short "
        "white neck, about four head-heights tall; two solid black vertical oval eyes, simple "
        "eyebrows and mouth, subtle cheek shading; thin black arms and legs, exactly two of "
        "each, each ending in a small solid black mitten-shaped palm with no fingers",
        dressed=True,
    ),
    "caveman": Cast(
        "Caveman",
        "cave",
        "a 2D cartoon caveman with a white filled round head, an expressive cartoon face, "
        "bold hand-drawn outlines, black stick arms and legs — exactly two of each",
        dressed=True,
    ),
}


class Character(BaseModel):
    """Who "you" is in an episode: Stick, drawn by code, or someone drawn in the pictures."""

    kind: Literal["stick", "beanie", "cozy", "historic", "caveman", "custom", "library"] = "stick"
    #: Who they are, for one the creator describes: "a girl with a ponytail and a green coat".
    description: str = ""
    #: A character of the creator's Library, drawn already.
    library_item_id: str | None = None

    @property
    def drawn(self) -> bool:
        """Whether they appear in the pictures — everyone but Stick, who is drawn on top."""
        return self.kind != "stick"

    @property
    def look(self) -> Look:
        if self.kind == "stick":
            return "sketch"
        return CASTS[self.kind].look if self.kind in CASTS else "cozy"

    def design(self, costume: str = "") -> str:
        """Who they are, as every picture of them says it — and dressed for the story."""
        if self.kind in CASTS:
            cast = CASTS[self.kind]
            dress = f", dressed as {costume.strip()}" if cast.dressed and costume.strip() else ""
            return cast.design + dress
        #: Described by the creator, drawn in the cozy cartoon's grammar so it never turns
        #: into an uncanny realistic person.
        who = self.description.strip() or "an ordinary person"
        return (
            f"a minimalist 2D cartoon character — {who} — with a white filled round head, two "
            "small dark oval eyes and a simple expressive face, dark single-line arms and legs, "
            "exactly two of each"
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
    bg: str = Field(description="The picture for this beat, by name.")
    you: bool = Field(
        default=True,
        description="Whether 'you' is in this shot: false for a close-up of a thing.",
    )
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
    name: str = Field(description="A short lowercase name: p1, p2, … for the beats' pictures.")
    kind: Literal["scene", "prop"]
    prompt: str = Field(description="What to draw, in one or two plain sentences.")
    you: bool = Field(
        default=False, description="Whether 'you' appears in this picture, doing what it shows."
    )


class Film(BaseModel):
    title: str
    setting: str = Field(
        default="",
        description="Where and when it all happens, said with every picture: 'Giza, Egypt, "
        "around 2560 BC', 'open space above Earth, today'.",
    )
    costume: str = Field(
        default="",
        description="What 'you' wears in this story, when the writer is asked to dress them.",
    )
    music: str = Field(description="The score, in one sentence for a music model.")
    limit: str = Field(description="The clock's end, as HH:MM — e.g. 24:00.")
    wind: bool = Field(description="Wind under the whole episode: somewhere cold or stormy.")
    beats: list[str]
    shots: list[Shot]
    pictures: list[Picture]


_WRITE = (
    'You write one episode of "Could You Survive?", a 45 to 60 second vertical video. A '
    "calm, dry narrator drops YOU into the situation and says, minute by minute, what happens "
    "to you and why. The humour is in the understatement.\n"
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
    "PICTURES ARE THE STORY. Every beat has its own picture showing exactly what that line "
    "says — the place, the thing, what happens to you: never an empty page. Two beats in a row "
    "may share a picture only when they show the same moment. Name them p1, p2, … in order.\n"
    "- A wide picture shows the place with you in it (you: true), doing what the line says.\n"
    "- A close-up shows the thing the line is about — a tongue, lungs, a gauge, a bottle, "
    "Earth from orbit — with you: false.\n"
    "- Describe each picture in one or two plain sentences: what is in it, where, and what is "
    "happening. Never describe the art style, and never describe what 'you' looks like — both "
    "are added for you. A dark place (space, night, the deep sea) is drawn as it is.\n"
    "For each beat write one shot (same order, same count):\n"
    "- bg: that beat's picture; you: whether you are in the shot (false for a close-up);\n"
    "- clock: the survival clock at that beat, HH:MM, never going back; health: 1.0 at the "
    "start, falling as things get worse, never rising;\n"
    "- card {kicker, big, small} on the hook and the last beat; stat {big, small} for the "
    "conditions and at most two threats ('-28°C' / 'summer · light wind'); verdict: two to "
    "five words on the verdict beat ('Hours, not a day');\n"
    "{stick}"
    "setting: where and when it all happens, in a few words ('Giza, Egypt, around 2560 BC'); "
    "it is said with every picture, so a picture never drifts to another place or time.\n"
    "music: one sentence for a music model, matching the place and the dry humour. limit: the "
    "clock's end (24:00 for a day, 01:00 for an hour, 00:15 for fifteen seconds). wind: true "
    "only somewhere cold or stormy. title: the situation in a few words ('24 hours at the South "
    "Pole, in jeans')."
)

#: Only when "you" is Stick: he is drawn by code over the pictures, so the shots also say how.
_STICK = (
    "YOU are Stick, a stickman drawn on top of every picture where you is true; the pictures "
    "themselves never contain a person — leave the lower middle open where he stands. For each "
    "shot also give:\n"
    "- stick: his pose — stand, hug (arms round himself), hunch, brace (against wind), diagram "
    "(arms out, large, for explaining the body), shiver, toss (throwing something), sit (giving "
    "up), shrug;\n"
    "- effects, only where the words say so: breath (cold breath clouds), wind (streaks), blood "
    "(blood pulled from hands to the chest), dizzy (question marks), drops (water or sweat "
    "falling), heat (heat waves over the head);\n"
    "- layer: whether he wears an extra layer (a coat, a hoodie); hands: 'cold' or 'hot' when "
    "the words are about his hands; legs: 'wet' once his clothes are soaked.\n"
)


def _you(character: Character) -> str:
    """Who "you" is, for the writer, when it is not Stick."""
    cast = CASTS.get(character.kind)
    who = (
        f"a cartoon character ({cast.name})"
        if cast
        else character.description.strip() or "an ordinary person"
    )
    dress = (
        "costume: one sentence on what they wear for this story's time and place — period "
        "clothing, headwear, one recognisable accessory (for a caveman, animal hides).\n"
        if cast and cast.dressed
        else ""
    )
    return (
        f"YOU are {who}. They appear in every picture where you is true, doing what the line "
        "says (shivering, gasping, sitting down) — the same character throughout; never "
        "describe what they look like. Leave stick as 'stand' and every effect false: the "
        "pictures show it all.\n" + dress
    )


async def write(topic: str, sheet: str, character: Character | None = None) -> Film:
    """The script, from the checked fact sheet, for whoever "you" is."""
    character = character or Character()
    system = _WRITE.replace("{stick}", _STICK if not character.drawn else _you(character))
    model = ai.text(only=WRITER)
    if model is None:
        raise SurviveError("This needs its engine (Claude to write, Gemini to translate).")
    try:
        answer = await model.structured(
            ai.Ask(
                parts=[f"Situation: {topic}\n\nFacts (checked):\n{sheet}"],
                system=[system],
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


_NAME = re.compile(r"[^a-z0-9]+")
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
        names[name] = Picture(name=name, kind=p.kind, prompt=p.prompt.strip(), you=p.you)
    scenes = [n for n, p in names.items() if p.kind == "scene"]
    props = {n for n, p in names.items() if p.kind == "prop"}
    #: The pictures in order, so a shot whose picture is unknown takes its own beat's.
    ordered = [n for n, p in names.items() if p.kind == "scene"]
    shots = list(film.shots[: len(film.beats)])
    while len(shots) < len(film.beats):
        shots.append(
            (
                shots[-1] if shots else Shot(bg="paper", clock="00:00", health=1, stick="stand")
            ).model_copy()
        )
    clock, health, out = "00:00", 1.0, []
    for k, s in enumerate(shots):
        bg = _NAME.sub("", s.bg.lower())
        if bg not in scenes and bg != "paper":
            bg = ordered[min(k, len(ordered) - 1)] if ordered else "paper"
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
