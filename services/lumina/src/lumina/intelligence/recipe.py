"""Make one like this: a creator's sample video read as a recipe, and episodes written in it.

A creator brings a short video they love. It is read — one frame for each of its shots, and
what its narrator says — and written down as a *recipe*: what kind of story it tells, its beats
and their share of the time, how fast it cuts, how it is told, the roles in it, its look. Never
its content: its characters, its words and its jokes are listed as what must not be copied.

A show made from the recipe then writes each episode in it, on the creator's own topic, in the
look they chose and with their cast. What was learned in the test that shaped this
(`research/recipe`): a recipe copied faithfully copies the sample's overload too, so the
writer here keeps the recipe's beats and pace but holds every episode to plain words, short
sentences and few numbers; and every picture is checked against its line.

Who does what, as everywhere in Lumina: Claude reads the sample, looks the facts up, writes
the script and checks the pictures; Gemini puts the words into other languages.
"""

from __future__ import annotations

import re
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field, create_model

from lumina.intelligence import director as dr
from lumina.intelligence import survive
from lumina.intelligence.languages import get_pack, prompt_name
from lumina.platform import ai
from lumina.platform.ai.vendors import anthropic

log = structlog.get_logger(__name__)

WRITER = ("claude",)
IMAGES: tuple[Literal["images"], ...] = ("images",)
TRANSLATOR = ("gemini",)
TIMEOUT_S = 240

#: A step that cannot go on, in words for the creator. The Series stage already turns this
#: into the reason an episode stopped.
RecipeError = survive.SurviveError

#: The looks a show can be drawn in, as the image model is told them. `sample` is described by
#: the recipe itself; the others are Lumina's own.
LOOKS: dict[str, str] = {
    "clay": "soft 3D clay-animation look, like a handmade stop-motion film: rounded clay "
    "characters with fingerprint texture, warm sunlight, shallow depth of field, rich but gentle "
    "colours",
    "water": "soft watercolour storybook illustration: loose washes on textured paper, warm "
    "muted colours, gentle ink outlines",
    "minimal": "minimal hand-drawn style: black ink pen lines on white paper, two or three flat "
    "accent colours, lots of white space, simple shapes",
    #: The drawing grammar of the Prehistoric style in stickman-video-director
    #: (`research/stickman-video-director`, MIT): the grammar is fixed, never one face, so each
    #: character is told apart by their cast card (hair, marks, one accessory).
    "cave": "deadpan 2D comedy cartoon: thin, slightly wobbly black outlines, flat colour with "
    "little shading; cave people with white filled round heads, messy spiky black hair, "
    "thick brows, stubble on the men only, and half-closed bored or sideways eyes, small "
    "bodies in spotted or brown animal-hide wraps, thin black stick arms and legs, small feet; "
    "pale earthy colours and soft warm daylight, the setting whatever the story needs, drawn "
    "simply; never cute, never saturated, never photo-real skin or glossy 3D",
    #: Origins' look (`intelligence.formats`), as its approved pilot was made.
    "collage": "handmade paper collage: torn and cut paper layers, black-and-white "
    "period-style photo cut-outs, strips of masking tape, plain paper tags, red marker circles "
    "and arrows, on a warm aged-paper background; flat and tactile, clearly an illustration "
    "made to look period, never a real archive photograph; no words or letters",
    #: One Day As…'s look: real people of the time, painted.
    #: A story's anime look (Create → Story).
    "anime": "modern 2D anime illustration: clean line art, soft cel shading, expressive faces, "
    "rich cinematic backgrounds and warm light, like a frame from a feature anime film",
    "painted": "cinematic oil painting: warm natural light, realistic adult people with real "
    "proportions and faces, never cartoon, visible painterly brushwork, rich period detail, "
    "dust and atmosphere in the air",
}
LookKey = Literal["sample", "clay", "water", "minimal", "cave", "collage", "painted", "anime"]

#: The "Who is 'you'?" pick, in a series made like a sample: the look every picture is drawn
#: in, and who "you" is in them — the show's main role. The others are drawn in that look.
#: The cartoon looks are the regular Series' (`survive.LOOKS`), except the caveman's, which is
#: the deadpan Prehistoric style the creator chose (6 Nov 2026), on any topic.
WHO_LOOK = {
    "stick": "sketch",
    "beanie": "pop",
    "cozy": "cozy",
    "historic": "history",
    "caveman": "cave",
    "custom": "cozy",
    "library": "cozy",
}
_STICK = (
    "a hand-drawn sketchbook stick figure: a hollow round head, one black ink line for the "
    "body, thin black line arms and legs — exactly two of each — no face details but two dots"
)
_CAVEMAN = (
    "a 2D cartoon caveman: a white filled round head, messy spiky black hair, thick brows, "
    "stubble, half-closed deadpan eyes, a spotted animal-hide wrap, thin black stick arms and "
    "legs — exactly two of each, small feet"
)


def who_look(character: survive.Character) -> str:
    """The look every picture is drawn in, from the pick: the preset's, or for one described
    or from the Library, the style the creator chose for them (the Cozy cartoon by default)."""
    if character.kind in ("custom", "library") and character.style in ("water", "clay"):
        return character.style
    return WHO_LOOK[character.kind]


def who_design(character: survive.Character) -> str:
    """Who "you" is in every picture of a series made like a sample."""
    if character.kind == "stick":
        return _STICK
    if character.kind == "caveman":
        return _CAVEMAN
    return character.design()


#: How everyone in the story is drawn in a look the pick chose: the regular Series' looks
#: say only the scenery, since "you" is its one character; a story here has several.
EVERYONE = {
    "sketch": "everyone a hand-drawn sketchbook stick figure: hollow round head, one ink line "
    "for the body, thin line arms and legs, two dots for eyes",
    "pop": "everyone a minimalist 2D cartoon stick figure with a white round head, two small "
    "black dot eyes and simple black stick arms and legs, in their own simple clothes",
    "cozy": "everyone a minimalist 2D cartoon character with a white filled round head, small "
    "dark oval eyes, a simple face and dark single-line arms and legs, in their own clothes",
    "history": "everyone a 2D cartoon person with a round white head on a short white neck, "
    "solid black oval eyes, thin black arms and legs ending in small black mitten hands, "
    "dressed for the time and place",
}


def look_prompt(key: str, recipe: Recipe | None = None) -> str:
    """How every picture of a show is drawn, in the image model's words."""
    if key == "sample" and recipe is not None and recipe.look.strip():
        return recipe.look.strip()
    if key == "product":
        #: Create → Ads: the creator's product, photographed (`intelligence.ads`).
        from lumina.intelligence import ads

        return ads.LOOK
    if key in LOOKS:
        return LOOKS[key]
    if key in survive.LOOKS:
        return f"{survive.LOOKS[key].rstrip('.')}; {EVERYONE.get(key, '')}".rstrip("; ")
    return LOOKS["clay"]


# ------------------------------------------------------------------------- the recipe


class Beat(BaseModel):
    name: str = Field(description="A short name for this part, e.g. 'The hook'.")
    share: int = Field(description="Its rough share of the video, in percent.")
    does: str = Field(description="What it does for the viewer, in a few plain words.")


class Role(BaseModel):
    id: str = Field(description="A short lowercase id, e.g. 'animal'.")
    title: str = Field(description="The role as the creator reads it, e.g. 'The animal'.")
    line: str = Field(description="What the role does in the story, in one short sentence.")
    when: Literal["every", "topic"] = Field(
        description="'every': the same character in every episode (a host, a recurring face). "
        "'topic': changes with each episode's topic (the animal the story is about)."
    )
    description: str = Field(
        default="",
        description="A NEW character for this role, different from the sample's own: who they "
        "are (species or kind of person, age, clothes, colours, props), never how they are "
        "drawn. Never the sample's character, their look, their clothes or their name. Empty "
        "for a role that changes with the topic.",
    )


class Recipe(BaseModel):
    format: str = Field(description="One sentence: what kind of video this is.")
    summary: str = Field(
        description="The same for the creator, plain and short, e.g. 'A narrated cartoon "
        "explainer: why a kind-looking habit really hurts a wild animal.'"
    )
    language: str = Field(description="The narration's language, as a code: 'my', 'en', 'ja'.")
    length_s: float
    shots: int
    seconds_per_shot: float
    beats: list[Beat]
    hook: str = Field(description="How the first 3 seconds stop the scroll.")
    narration: str = Field(description="One narrator or voices; tone; sentence length.")
    on_screen_text: str = Field(description="Subtitles, labels, bubbles: where and how.")
    motion: str = Field(description="Stills, camera moves or animated clips, and how often.")
    sound: str
    claims: str = Field(description="How many facts and numbers, and how they land.")
    ending: str = Field(description="How it ends: advice, a question, a call to action.")
    look: str = Field(description="The visual style in words an image model can follow.")
    roles: list[Role] = Field(description="2-4 roles: who appears and what each does.")
    ideas: list[str] = Field(
        description="4 new topics that fit this format, each a few words, none the sample's."
    )
    avoid: list[str] = Field(
        description="What is this creator's own and must never be copied: their named or "
        "recognisable characters, their topic, their lines, their jokes, their channel name — "
        "each in a few plain words. Never the look, the drawing style, the era or the kind of "
        "setting (cavemen, a farm, space): those are a genre anyone may use."
    )


_STUDY = """You study a short video a creator liked, so that a studio can make NEW videos like it:
the same kind of story, the same beats in the same order, the same pace and way of telling, but
on other topics, with other characters, in a look the creator chooses. Write down the recipe,
never the content. You get one frame for each of its shots (each labelled with its number and
the second it starts), the list of its shots, and what its narrator says (machine-heard, with
times; it may be in any language).

Be exact about what you can see and hear: count the shots, time the beats from the transcript.
Roles are generic ("the animal", "the visitor", "the expert"), never the sample's own
characters, and each role's description is a NEW character a creator could use — never the
sample's own (not its suited visitor, not its bear). What must not be copied is this creator's
content; a genre — cavemen, a cartoon farm, space — and a drawing style are not theirs to keep.
A role that is the story's subject changes
with the topic ('topic'); a recurring figure who could be the same every week is 'every'.
The ideas are new topics in the same format, plain and safe: nothing about real people who
died, wars, self-harm or medicine. Never quote the sample's lines anywhere in the recipe, not
even its hook: say what kind of line it is ("a tempting question about easy money"), because a
quoted line is one the writer will copy.
Everything you write is for a creator who is not a film-maker: short, plain words."""


async def study(frames: list[bytes], shots: str, transcript: str, length_s: float) -> Recipe:
    """The sample read as a recipe, by Claude, from its frames and its narration."""
    model = ai.text(only=WRITER, needs=IMAGES)
    if model is None:
        raise RecipeError("Samples are read with Claude, which this server does not have.")
    parts: list[ai.Part] = [ai.Image(f) for f in frames]
    parts.append(
        f"Length: {length_s:.1f} s.\n\nShots (start-end, seconds):\n{shots}\n\n"
        f"What the narrator says:\n{transcript or '(no narration was heard)'}"
    )
    try:
        answer = await model.structured(
            ai.Ask(parts=parts, system=[_STUDY], max_tokens=8_000, think=True, timeout_s=TIMEOUT_S),
            Recipe,
        )
    except Exception as exc:
        log.warning("recipe.study_failed", exc_info=True)
        raise RecipeError("Could not read that video just now. Try again.") from exc
    if answer.value is None or not answer.value.beats:
        raise RecipeError("Could not read that video just now. Try again.")
    recipe = answer.value
    #: Ids the stage and the page can rely on: short, lowercase, unique.
    seen: set[str] = set()
    for k, role in enumerate(recipe.roles[:4]):
        rid = re.sub(r"[^a-z0-9]+", "", role.id.lower())[:16] or f"role{k + 1}"
        while rid in seen:
            rid += str(k)
        seen.add(rid)
        role.id = rid
    recipe.roles = recipe.roles[:4]
    return recipe


# -------------------------------------------------------------------------- facts


_RESEARCH = """You research the facts for one episode of a short explainer video in this format:
{format} Its parts, in order: {beats}.
Search the web. Rely on government agencies, universities, scientific and medical bodies,
encyclopedias and newspapers — never forums, blogs or videos.
Answer with the fact sheet only — no introduction, no closing remarks — in English, as plain
lines starting with '- ', in the order of the parts, each with the number reliable sources give
where there is one. Then a line starting 'Never say:' listing what the video must not claim.
Last, a line 'Sources:' and under it, one per line, the address of every page you actually took
a fact from. Leave out anything you cannot confirm. If the topic is about a real person who
died, a current war, self-harm, or anything that would teach someone to hurt people, answer
only: REFUSED: and one short reason."""


async def research(topic: str, recipe: Recipe, material: str = "") -> survive.Facts:
    """The web searched for the topic by Claude, in the recipe's parts — from the creator's own
    notes or link first, when they gave one (Explainer → "From my notes or a link")."""
    if not anthropic.has_key():
        raise RecipeError("Facts are looked up with Claude, which this server does not have.")
    system = _RESEARCH.format(
        format=recipe.format, beats="; ".join(f"{b.name} ({b.does})" for b in recipe.beats)
    )
    try:
        sheet, urls = await anthropic.research(
            system, f"Search the web, then write the fact sheet. Topic: {topic}" + _given(material)
        )
    except anthropic.RefusedError:
        return survive.Facts(sheet="", sources=[], refused="That topic is not one we cover.")
    except Exception as exc:
        log.warning("recipe.research_failed", exc_info=True)
        raise RecipeError("Could not look the facts up just now. Try again.") from exc
    if sheet.upper().startswith("REFUSED"):
        reason = sheet.split(":", 1)[-1].strip() or "That topic is not one we cover."
        return survive.Facts(sheet="", sources=[], refused=reason)
    sheet, used = survive._sources_of(sheet, urls)
    if not sheet or not used:
        raise RecipeError("Nothing reliable was found on that. Try another topic.")
    return survive.Facts(sheet=sheet, sources=used[:12])


def _given(material: str) -> str:
    """The creator's notes or link, as the research is told to use them: first, but checked."""
    if not material.strip():
        return ""
    return (
        "\n\nThe creator gave this to explain — a link to read, or their own notes. Use it as "
        "the main source, check each claim in it against other reliable sources, and leave out "
        "or correct what they do not support:\n<material>\n"
        f"{material.strip()[:12_000]}\n</material>"
    )


# ------------------------------------------------------------------------- script


class Card(BaseModel):
    kicker: str
    big: str
    small: str = ""


class Stat(BaseModel):
    big: str
    small: str


class Shot(BaseModel):
    say: str = Field(description="One whole sentence said over this shot.")
    things: list[str] = Field(
        default=[],
        description="Ids of the things (objects and places) seen in this picture.",
    )
    speaker: str = Field(
        default="",
        description="Who says this line aloud: '' for the narrator; a character's id when they "
        "say it themselves, in their own voice. Always '' unless this format's rules let "
        "characters speak.",
    )
    who: list[str] = Field(
        default=[],
        description="Ids of everyone and everything with a card in this picture: the roles and "
        "the other characters in 'cast'. No one appears who is not listed here.",
    )
    picture: str = Field(description="What the first frame shows: composition, who, where.")
    size: dr.Size = Field(default="medium", description="How close the camera is.")
    move: dr.Move = Field(default="push_in", description="How the camera moves through the shot.")
    motion: str = Field(
        description="ONE simple action in the next seconds (someone grabs a bag, steps back), "
        "and any gentle camera move, in one short line. Never a cut."
    )
    place: str = Field(
        default="",
        description="Where each one in 'who' stands and which way they face, e.g. 'the farmer "
        "on the left facing right; the painter on the right at the wall facing left; open "
        "ground between them'. With two or more people, always the space between them.",
    )
    steps: list[str] = Field(
        default=[],
        description="The motion as 2 or 3 small physical actions, in order, each a few words "
        "(he lifts the pot; sparkles flicker on it; the painter blinks). Concrete body actions, "
        "never one shape turning into another.",
    )
    props: str = Field(
        default="",
        description="Who holds each object at the start and at the end, e.g. 'one blue pot, in "
        "the farmer's right hand throughout'. Empty when no object matters.",
    )
    ends: str = Field(default="", description="What the last moment shows: where everyone is.")
    rule: str = Field(
        default="",
        description="The one thing that must stay true the whole time, e.g. 'exactly two "
        "people, who never touch'.",
    )
    #: On-screen extras, filled only when the format's rules ask (`intelligence.formats`).
    clock: str = Field(default="", description="Only if the format asks: the clock, HH:MM.")
    health: float | None = Field(default=None, ge=0, le=1, description="Only if asked.")
    card: Card | None = Field(default=None, description="Only if asked.")
    stat: Stat | None = Field(default=None, description="Only if asked.")
    verdict: str = Field(default="", description="Only if asked.")
    moves: bool = Field(
        default=True,
        description="When only some shots move: true where something happens that a still "
        "picture cannot show (an action, an arrival, a reaction); false where a still with a "
        "slow camera move says it as well.",
    )


class Cast(BaseModel):
    id: str
    sex: Literal["male", "female", "other"] = Field(
        default="other",
        description="For the voice they speak in: 'male', 'female', or 'other' for a creature "
        "or a thing.",
    )
    description: str = Field(
        description="A card that tells this character apart from every other: species or kind "
        "of person, age, build, hair, eyebrows and eyes, any facial mark, clothes and colours, "
        "and one accessory of their own (a spear, a bone in the hair). Never how they are drawn."
    )


class Thing(BaseModel):
    """An object or a place the story shows more than once: drawn the same every time."""

    id: str = Field(description="A short lowercase id, e.g. 'lighter', 'cave'.")
    kind: Literal["object", "place"]
    description: str = Field(
        description="ONE exact description, used word for word in every picture: what it is, "
        "material, colour, size and shape, and anything that tells it apart (a brass lighter "
        "the size of a thumb, square, with a flip lid). Never how it is drawn."
    )


class Script(BaseModel):
    title: str
    outline: dr.Outline | None = Field(
        default=None, description="The story before its lines: written first, the lines follow it."
    )
    point: str = Field(description="The one thing the viewer learns, in one sentence.")
    limit: str = Field(default="", description="Only if the format asks: the clock's end.")
    cast: list[Cast] = Field(
        default=[],
        description="A card for each role that changes with the topic, and for every other "
        "person or animal who appears in any picture (a short new id, e.g. 'painter').",
    )
    things: list[Thing] = Field(
        default=[],
        description="Every object and place that appears in two or more shots, or that the "
        "story turns on, each described once, exactly.",
    )
    shots: list[Shot]


class _CardAsked(BaseModel):
    kicker: str
    big: str = Field(description="Empty when this shot has no card.")
    small: str


class _StatAsked(BaseModel):
    big: str = Field(description="Empty when this shot has no number.")
    small: str


#: The extras as Claude is asked for them: every part required, empty when unused.
_EXTRAS_ASKED: dict[str, tuple[Any, str]] = {
    "clock": (str, "The clock, HH:MM."),
    "health": (float, "Health, from 1.0 down to 0.0."),
    "card": (_CardAsked, "A card; its 'big' empty when this shot has none."),
    "stat": (_StatAsked, "A big number; its 'big' empty when this shot has none."),
    "verdict": (str, "The verdict; empty on every other shot."),
}
_ASKED: dict[frozenset[str], type[BaseModel]] = {}


def _asked(extras: list[str] | None) -> type[BaseModel]:
    """The script as Claude is asked to write it: the same fields, every one required, and only
    the extras this format shows. The API refuses a schema with many optional fields as "too
    complex" (7 Nov 2026: the Shot with all five extras failed after three minutes, every
    time; with each field required it answers in seconds)."""
    keep = frozenset(x for x in extras or [] if x in _EXTRAS_ASKED)
    if keep not in _ASKED:
        shot: dict[str, Any] = {
            k: (v.annotation, Field(..., description=v.description))
            for k, v in Shot.model_fields.items()
            if k not in _EXTRAS_ASKED
        }
        for k in sorted(keep):
            kind, says = _EXTRAS_ASKED[k]
            shot[k] = (kind, Field(..., description=says))
        script: dict[str, Any] = {
            k: (v.annotation, Field(..., description=v.description))
            for k, v in Script.model_fields.items()
            if k != "limit" or "clock" in keep
        }
        script["shots"] = (list[create_model("Shot", **shot)], ...)  # type: ignore[misc]
        _ASKED[keep] = create_model("Script", **script)
    return _ASKED[keep]


def _as_script(asked: BaseModel) -> Script:
    """Claude's answer as a script: an empty card or number is none, health kept in range."""
    data = asked.model_dump()
    for shot in data["shots"]:
        for part in ("card", "stat"):
            if part in shot and not (shot[part] or {}).get("big", "").strip():
                shot[part] = None
        if shot.get("health") is not None:
            shot["health"] = min(1.0, max(0.0, float(shot["health"])))
    return Script.model_validate(data)


_WRITE = """You write one episode of a vertical video series, following the recipe below, which was
taken from a video the creator liked. Keep its beats in the same order with roughly their share
of the time, its hook style, its single offscreen narrator and its ending. New topic, nothing of
the original's characters, lines or jokes (see "avoid"): never reuse a line, a phrase or a name
quoted anywhere in the recipe — write your own.

The recipe describes the sample's own telling: take the kind of each part (a tempting question,
a promise, a twist), never its words or the shape of its lines.

Write the outline first, then the shots from it. The outline: name everyone who appears and
give each ONE job (a farmer farms, a painter paints) — the roles' characters and at most
{extra} more, because each one needs a line to be introduced; the ONE thing the story is
about and who offers it to whom; the chain of {steps} steps, each "who does what to whom,
and so what", each caused by the one before; the ending, and which step sets it up; and
the whole story in two sentences a child could repeat. Then the shots show every step of the
chain, in order:
- a character is introduced, by name and with their job, in the line where they first appear
  ("Zog, who ran the Shell Club, ..."); the narration calls them by that name, and their job
  never changes
- one thing on offer, one club, one price: never two products or two schemes
- never lecture or define a term like a textbook ("A pyramid scheme is…", "This is called…",
  "Studies show…"); but do say WHY things happen, in plain words, tied to the character
  ("Dunk's body clock dips after midday, lunch or no lunch") — the viewer must hear the real
  reason; never invent a cause to avoid saying it
- an ending or a twist follows from a step the viewer already saw; if the recipe ends on a
  twist, plant its reason earlier
- money, food or anything of value is seen moving: from whose hands to whose

Simple above all: one clear point; plain everyday words; each shot is ONE whole sentence of at
most 12 words; at most 3 numbers in the whole episode; tell it as what happens to the
characters, never "a study found"; no list of facts — choose the 3 or 4 that matter. Use only
facts from the fact sheet, and nothing it says never to say.

"""

#: How the shots are planned, the same for a script the writer writes and one of the creator's
#: own (`stage`): who is in them, how each moves, and the director's sizes and camera moves.
_SHOTS = """\
Exactly {shots} shots. Every picture is a living moment that can move: "motion" is ONE simple
action that happens in a few seconds. {moving}
"speaker" is '' for every shot unless this format's own rules let characters speak.
Everything must stay the same from shot to shot. List in "things" every object and place that
appears in two or more shots, or that the story turns on (the lighter, the cave, the bowl),
with ONE exact description each; name them in each shot's "things" wherever they are seen, and
never change what they are (a lighter stays that lighter; it never becomes a torch or a stone).
Use the roles' ids in "who". For each role that changes with the topic ({topic_roles}),
describe the character this topic needs in "cast". The characters that stay ({every_roles})
are as described. Anyone else who appears, even once (a passer-by, a painter), gets a card in
"cast" with an id of their own, and is named in "who" wherever they appear.

A video model moves each picture knowing only what you write, so for every shot that moves
also write where everyone stands ("place"), the motion as 2 or 3 small "steps", who holds what
("props"), how it "ends", and the one "rule" that stays true. Keep it simple enough to move
cleanly: the motion belongs to one character while the others only react where they stand;
people never touch, lean into or cross each other, and keep open space between them; nobody
enters or leaves. A shot that needs two people to meet is two shots, or a still.

You are also the director. For each shot choose its "size" (wide, medium, close) and the
camera's "move" (still, push_in, pull_out, pan_left, pan_right, tilt_up, tilt_down). Open on
the hook close or medium; a new place opens wide; a reaction, a decision or a key object is
close; never the same size three shots running. A shot that moves keeps the camera still or
pushes in (the characters carry the motion); a still picture gets the move that suits its
mood. Keep each character on the same side of the frame from shot to shot unless they cross."""

_WRITE += _SHOTS

#: About how long one shot's sentence takes to say, with its pause, as measured in the runs of
#: 5-6 Nov 2026: M1 Burmese 4.9 s a line (69 s for 14), the English narrator 4.9 s (98 s for 20).
SECONDS_PER_SHOT = {"en": 4.6}
SLOW_SECONDS_PER_SHOT = 4.9


#: When only some shots move: about this share of them, the opening always among them.
SOME_MOVE = 0.35

_MOVING = {
    "all": "Every shot moves; set 'moves' true for all of them.",
    "some": "Only some shots move, about a third: set 'moves' true for the opening and for the "
    "shots where something happens that a still cannot show (an action, an arrival, a "
    "reaction); false for the rest, which are stills with a slow camera move.",
    "stills": "No shot moves; set 'moves' false for all of them.",
}


def shots_for(seconds: int, language: str) -> int:
    """How many shots an episode of this length has in this language."""
    per = SECONDS_PER_SHOT.get(language, SLOW_SECONDS_PER_SHOT)
    return max(6, min(40, round(seconds / per)))


_NUMBER = re.compile(r"\d[\d,.]*")


def joke_shots(joke: str) -> int:
    """How many lines a joke takes: its own length, never cut to fit a time."""
    return max(6, min(40, round(len(joke.split()) / JOKE_WORDS_PER_SHOT)))


def problems(script: Script, shots: int, roles: list[Role], *, joke: bool = False) -> list[str]:
    """What breaks the simplicity rules, said so the writer can fix it. A joke keeps all its
    numbers, people and steps: its own shape comes before them."""
    out: list[str] = []
    if abs(len(script.shots) - shots) > 2:
        out.append(f"There are {len(script.shots)} shots; write exactly {shots}.")
    for k, s in enumerate(script.shots):
        n = len(s.say.split())
        if n > 12:
            out.append(f'Shot {k + 1} has {n} words: "{s.say}". Make it 12 or fewer.')
    numbers = sum(len(_NUMBER.findall(s.say)) for s in script.shots)
    if numbers > 3 and not joke:
        out.append(f"The narration has {numbers} numbers; keep 3 at most.")
    ids = {r.id for r in roles} | {c.id for c in script.cast}
    for k, s in enumerate(script.shots):
        strange = [w for w in s.who if w not in ids]
        if strange:
            out.append(f"Shot {k + 1} names roles that do not exist: {strange}.")
        if s.moves and not (s.place and s.steps):
            out.append(f"Shot {k + 1} moves: give its 'place' and 2 or 3 'steps'.")
    if script.outline is not None and not joke:
        people = len(script.outline.people)
        #: As the writer is told: every role's character, those that change with the topic too.
        most = len(roles) + EXTRA_PEOPLE
        if people > most:
            out.append(
                f"The outline has {people} people; {shots} short lines can introduce {most} at "
                "most. Cut the others, or give their part to someone already there."
            )
        if len(script.outline.chain) > chain_most(shots):
            out.append(
                f"The chain has {len(script.outline.chain)} steps; {shots} lines tell "
                f"{chain_most(shots)} at most. Keep the steps that matter."
            )
    wanted = {r.id for r in roles if r.when == "topic"}
    given = {c.id for c in script.cast}
    if wanted - given:
        out.append(f"Describe these roles for this topic in 'cast': {sorted(wanted - given)}.")
    return out


async def write(
    topic: str,
    sheet: str,
    recipe: Recipe,
    roles: list[Role],
    seconds: int,
    language: str,
    motion: str = "all",
    rules: str = "",
    extras: list[str] | None = None,
    joke: str = "",
) -> tuple[Script, dr.Review | None]:
    """The episode's script, in the recipe, from the checked fact sheet, and what the director
    made of it: written again while it breaks the simplicity rules, copies the sample, cuts
    flat or loses the director (at most DRAFTS times), then tidied. The last review is kept
    either way, so the creator sees what is still unclear before anything is drawn. A joke is
    as long as it needs to be and is checked against itself, so no step of it is lost."""
    model = ai.text(only=WRITER)
    if model is None:
        raise RecipeError("Scripts are written with Claude, which this server does not have.")
    #: A joke is as long as it is: never cut to fit a time, never padded to fill one.
    shots = joke_shots(joke) if joke else shots_for(seconds, language)
    system = _WRITE.format(
        shots=shots,
        extra=EXTRA_PEOPLE,
        steps=f"{CHAIN_MIN} to {chain_most(shots)}",
        moving=_MOVING.get(motion, _MOVING["all"]),
        topic_roles=", ".join(r.id for r in roles if r.when == "topic") or "none",
        every_roles=", ".join(r.id for r in roles if r.when == "every") or "none",
    )
    if rules:
        system += f"\n\nThis format's own rules, which come before the recipe's:\n{rules}"
    else:
        system += (
            "\n\nLeave clock, health, card, stat, verdict and limit empty: this format shows "
            "none of them."
        )
    ask = (
        f"Recipe:\n{recipe.model_dump_json(indent=1)}\n\n"
        f"Roles:\n"
        + "\n".join(f"- {r.id} ({r.title}, {r.when}): {r.line} {r.description}" for r in roles)
        + f"\n\nTopic: {topic}\n\nFact sheet (checked):\n{sheet}"
    )
    sample = _sample_words(recipe)
    base = ask
    #: The last draft that kept the rules, with what the director made of it: kept when a
    #: later draft fails or breaks the rules again, so a rewrite never loses a good draft.
    kept: tuple[Script, dr.Review | None] | None = None
    last: Script | None = None
    for attempt in range(DRAFTS):
        try:
            answer = await model.structured(
                ai.Ask(parts=[ask], system=[system], max_tokens=WRITE_TOKENS, think=True,
                       timeout_s=TIMEOUT_S),
                _asked(extras),
            )  # fmt: skip
            draft = _as_script(answer.value) if answer.value is not None else None
        except Exception as exc:
            log.warning("recipe.write_failed", attempt=attempt, exc_info=True)
            if last is None:
                raise RecipeError("Could not write the script just now. Try again.") from exc
            break
        if draft is None or not draft.shots:
            if last is None:
                raise RecipeError("Could not write the script just now. Try again.")
            break
        last = draft
        lines = [s.say for s in draft.shots]
        wrong = [
            *problems(draft, shots, roles, joke=bool(joke)),
            *dr.copied(lines, sample),
            *dr.rhythm([s.size for s in draft.shots]),
        ]
        if not wrong and joke:
            #: A joke first keeps every step of itself, in its lines and its pictures; only then
            #: is it worth the ear.
            seen = [f"{s.say} [picture: {s.picture}]" for s in draft.shots]
            wrong = await dr.faithful(seen, joke)
        if not wrong:
            #: Only a draft that keeps the rules is worth the director's ear.
            heard = (
                await dr.listen(lines, draft.point, sample, joke=True)
                if joke
                else await dr.listen(lines, draft.point, sample)
            )
            kept = (draft, heard)
            if heard is None or heard.ok or not heard.lost:
                break
            wrong = dr.notes(heard)
        log.info("recipe.write_again", problems=wrong[:6], attempt=attempt)
        #: The draft goes back with its notes, so the next one fixes it rather than starting
        #: over and making new mistakes.
        ask = (
            f"{base}\n\nYour last draft:\n{draft.model_dump_json()}\n\nIt has these problems. "
            "Fix them, keep what works, and write the whole script again:\n- " + "\n- ".join(wrong)
        )
    script, review = kept if kept is not None else (last, None)
    assert script is not None
    return _tidy(script, roles, extras), review


def _tidy(script: Script, roles: list[Role], extras: list[str] | None) -> Script:
    """A script as it is kept: the cast it names, at most 3 steps a shot, the camera calm
    where the picture moves, and only the extras the format shows."""
    ids = {r.id for r in roles} | {c.id for c in script.cast}
    keep = set(extras or [])
    for s in script.shots:
        s.who = [w for w in s.who if w in ids][:3]
        #: A line said by someone the story does not have is the narrator's.
        s.speaker = s.speaker if s.speaker in ids else ""
        s.things = [t for t in s.things if t in {x.id for x in script.things}]
        s.steps = s.steps[:3]
        s.move = dr.settle(s.move, s.moves)
        #: Only the extras the format shows; a writer's stray clock never reaches the screen.
        s.clock = s.clock if "clock" in keep else ""
        s.health = s.health if "health" in keep else None
        s.card = s.card if "card" in keep else None
        s.stat = s.stat if "stat" in keep else None
        s.verdict = s.verdict if "verdict" in keep else ""
    if "clock" not in keep:
        script.limit = ""
    return script


#: People beyond the show's own who can be introduced in one short episode, and the steps
#: of the story: each step takes about three lines to show (13 lines tell 4 steps).
EXTRA_PEOPLE = 1
#: About this many of a joke's words go in one line, so its lines stay short and none is cut.
JOKE_WORDS_PER_SHOT = 9
CHAIN_MIN = 3


def chain_most(shots: int) -> int:
    return max(CHAIN_MIN + 1, min(7, shots // 3))


#: Drafts the writer gets: the first, and two more with the rules' and the director's notes.
DRAFTS = 3
#: Room for thinking and a whole script: just under what the SDK sends without streaming.
WRITE_TOKENS = 20_000


def _sample_words(recipe: Recipe) -> str:
    """Everything the recipe says about the sample's own telling, which quotes its lines."""
    return " ".join(
        [recipe.format, recipe.summary, recipe.hook, recipe.narration, recipe.on_screen_text,
         recipe.claims, recipe.ending, *recipe.avoid, *(b.does for b in recipe.beats)]
    )  # fmt: skip


# ------------------------------------------------------------- the creator's own script

#: A script of the creator's own is told in their words, at most this long: about three
#: minutes, said.
OWN_LINES = 40
OWN_CHARS = 6_000
#: A line this short joins the next ("You die." alone would flash by); one this long is cut at
#: the pause nearest its middle.
OWN_SHORTEST = 4
OWN_LONGEST = 24

_END = re.compile(
    '(?:(?<=[.!?\u2026\u104b])|(?<=[.!?\u2026\u104b]["\u201d\u2019\u00bb)]))\\s+(?![a-z])'
)
_PAUSE = re.compile("[,;:\u2014\u2013]\\s+")
_MARKS = re.compile(r"[*_`]+")


def own_lines(text: str) -> tuple[str, list[str]]:
    """A script the creator wrote, as its title (a first '# heading', or none) and the lines
    it is told in: a sentence each, a very short one kept with its neighbour in the same
    paragraph ("No heaven. No next life. No you."), a paragraph that is only a short line
    joined to the next ("You die." then "And then… nothing."), and a very long one cut at a
    pause. Its words are never changed, only where it breaks; the marks of a Markdown page
    (headings, rules, emphasis, quotes, bullets) are taken off."""
    title, paragraphs = "", []
    for raw in text.splitlines():
        row = raw.strip()
        if not row or re.fullmatch(r"[-*_=\s]{3,}", row):
            continue
        if row.startswith("#"):
            title = title or _MARKS.sub("", row.lstrip("#")).strip()
            continue
        row = _MARKS.sub("", re.sub(r"^(?:>\s*|[-•]\s+|\d+[.)]\s+)", "", row)).strip()
        said: list[str] = []
        for sentence in (x.strip() for x in _END.split(row) if x.strip()):
            if said and (_short(said[-1]) or _short(sentence)):
                said[-1] = f"{said[-1]} {sentence}"
            else:
                said.append(sentence)
        if said:
            paragraphs.append(said)
    lines: list[str] = []
    carry = ""
    for said in paragraphs:
        said = [f"{carry} {said[0]}".strip(), *said[1:]] if carry else said
        carry = ""
        if len(said) == 1 and _short(said[0]):
            carry = said[0]
            continue
        lines += said
    if carry:
        if lines:
            lines[-1] = f"{lines[-1]} {carry}"
        else:
            lines.append(carry)
    out: list[str] = []
    for line in lines:
        out += _halves(line)
    return title, out


def _short(line: str) -> bool:
    return len(line.split()) < OWN_SHORTEST


def _halves(line: str) -> list[str]:
    """A line too long for one shot, cut at the pause nearest its middle, and again."""
    words = line.split()
    if len(words) <= OWN_LONGEST:
        return [line]
    middle = len(line) / 2
    cuts = sorted(_PAUSE.finditer(line), key=lambda m: abs(m.end() - middle))
    if not cuts:
        return [line]
    at = cuts[0].end()
    head, tail = line[:at].strip(), line[at:].strip()
    if len(head.split()) < OWN_SHORTEST or len(tail.split()) < OWN_SHORTEST:
        return [line]
    return [*_halves(head), *_halves(tail)]


def in_latin(text: str) -> bool:
    """Whether a script is written in a Latin alphabet (English, most likely), or in the
    episode's own script (Burmese, Thai, Japanese)."""
    letters = [c for c in text if c.isalpha()]
    return not letters or sum(c.isascii() for c in letters) / len(letters) > 0.6


_STAGE = """You direct a vertical video of the creator's own script. The narration is theirs and is
fixed: the numbered lines below, in order, ONE shot each — never change, add, drop, join, split
or reorder a line, and never write another; copy each line into "say" exactly as it is. Your
work is everything else: who appears, the pictures, the motion and the camera, so a viewer
sees what each line says. Leave "outline" empty. "point" is the one thing the script leaves the
viewer with, in one sentence; "title" is a short title for it.

The recipe below is how the video is shown (its look, its pace, its sound); the story is the
creator's, so never add a beat, a joke or a fact of the recipe's. A line that is a thought, a
question or a number still gets a living picture: the character in a moment that shows it.

"""


def _own_problems(script: Script, lines: list[str], roles: list[Role]) -> list[str]:
    out: list[str] = []
    if len(script.shots) != len(lines):
        out.append(f"There are {len(script.shots)} shots; there must be exactly {len(lines)}, "
                   "one for each line, in order.")  # fmt: skip
    ids = {r.id for r in roles} | {c.id for c in script.cast}
    for k, s in enumerate(script.shots):
        strange = [w for w in s.who if w not in ids]
        if strange:
            out.append(f"Shot {k + 1} names roles that do not exist: {strange}.")
        if s.moves and not (s.place and s.steps):
            out.append(f"Shot {k + 1} moves: give its 'place' and 2 or 3 'steps'.")
    wanted = {r.id for r in roles if r.when == "topic"}
    given = {c.id for c in script.cast}
    if wanted - given:
        out.append(f"Describe these roles for this script in 'cast': {sorted(wanted - given)}.")
    return out


async def stage(
    lines: list[str],
    recipe: Recipe,
    roles: list[Role],
    motion: str = "all",
    rules: str = "",
    extras: list[str] | None = None,
) -> Script:
    """A shot for each line of the creator's own script: the director's work only — who is in
    each picture, what moves and how the camera goes. The lines are theirs and stay word for
    word, whatever the draft says."""
    model = ai.text(only=WRITER)
    if model is None:
        raise RecipeError("Shots are planned with Claude, which this server does not have.")
    system = _STAGE + _SHOTS.format(
        shots=len(lines),
        moving=_MOVING.get(motion, _MOVING["all"]),
        topic_roles=", ".join(r.id for r in roles if r.when == "topic") or "none",
        every_roles=", ".join(r.id for r in roles if r.when == "every") or "none",
    )
    if rules:
        system += (
            "\n\nThis format's own rules, for what is shown on screen only (the lines stay as "
            f"they are):\n{rules}"
        )
    else:
        system += (
            "\n\nLeave clock, health, card, stat, verdict and limit empty: this format shows "
            "none of them."
        )
    base = (
        f"Recipe:\n{recipe.model_dump_json(indent=1)}\n\nRoles:\n"
        + "\n".join(f"- {r.id} ({r.title}, {r.when}): {r.line} {r.description}" for r in roles)
        + "\n\nThe script, one shot a line:\n"
        + "\n".join(f"{k + 1}. {x}" for k, x in enumerate(lines))
    )
    ask, last = base, None
    for attempt in range(DRAFTS):
        try:
            answer = await model.structured(
                ai.Ask(parts=[ask], system=[system], max_tokens=WRITE_TOKENS, think=True,
                       timeout_s=TIMEOUT_S),
                _asked(extras),
            )  # fmt: skip
            draft = _as_script(answer.value) if answer.value is not None else None
        except Exception:
            log.warning("recipe.stage_failed", attempt=attempt, exc_info=True)
            continue
        if draft is None or not draft.shots:
            continue
        wrong = [
            *_own_problems(draft, lines, roles),
            *dr.rhythm([s.size for s in draft.shots]),
        ]
        if len(draft.shots) == len(lines):
            last = draft
        if not wrong:
            break
        log.info("recipe.stage_again", problems=wrong[:6], attempt=attempt)
        ask = (
            f"{base}\n\nYour last plan:\n{draft.model_dump_json()}\n\nIt has these problems. "
            "Fix them, keep what works, and give the whole plan again:\n- " + "\n- ".join(wrong)
        )
    if last is None:
        raise RecipeError("Could not plan the shots just now. Try again.")
    for shot, line in zip(last.shots, lines, strict=True):
        shot.say = line
    return _tidy(last, roles, extras)


# --------------------------------------------------------------------- languages


async def localize(lines: list[str], language: str, *, mixed: bool = False) -> list[str]:
    """The narration as a native narrator says it in `language`: by Gemini, pinned. Numbers are
    written as words, because these lines are read aloud and shown as they are said. Lines are
    the writer's English, so English needs nothing — unless some are the creator's own words in
    another language (`mixed`)."""
    if language == "en" and not mixed:
        return lines
    model = ai.text("translate", only=TRANSLATOR)
    if model is None:
        raise RecipeError("This needs Gemini to put it into another language.")
    style = get_pack(language).llm_profile.for_translation
    system = (
        f"Put each line of this narration into natural, everyday spoken {prompt_name(language)}, "
        "as a native documentary narrator would say it: calm, short, the meaning and not the "
        "words. Write every number as words, as it is said. Keep the same number of lines, in "
        f"order. {style}"
    )

    class Lines(BaseModel):
        lines: list[str]

    try:
        answer = await model.structured(
            ai.Ask(
                parts=["\n".join(f"{k + 1}. {x}" for k, x in enumerate(lines))],
                system=[system],
                max_tokens=8_000,
                timeout_s=TIMEOUT_S,
            ),
            Lines,
        )
    except Exception as exc:
        log.warning("recipe.localize_failed", exc_info=True)
        raise RecipeError("Could not put it into that language just now. Try again.") from exc
    out = answer.value.lines if answer.value else []
    if len(out) != len(lines):
        raise RecipeError("Could not put it into that language just now. Try again.")
    return [re.sub(r"^\s*\d+[.)]\s*", "", x).strip() for x in out]


# ------------------------------------------------------------------------- checks


#: What makes a picture wrong enough to draw again. Anything else (the framing, a build, a
#: prop's shape, a colour, the background) is left alone: a check that failed pictures for
#: "not stocky enough" redrew 7 of 13 in the First Boss storyboard and doubled its cost.
Problem = Literal[
    "none",
    "wrong_moment",
    "wrong_character",
    "wrong_object",
    "wrong_style",
    "extra_people",
    "text",
    "anatomy",
    "unfinished",
]


class Verdict(BaseModel):
    problem: Problem = Field(
        default="none",
        description="'wrong_moment': it shows something other than what the line says happens; "
        "'wrong_character': a character in the line is missing, or looks like someone else; "
        "'wrong_object': a named object or place is missing, or is not what its description "
        "says (another kind of thing, material, colour or shape); "
        "'wrong_style': anyone or anything drawn in a different style from the look (a "
        "realistic person among cartoon characters, another kind of face); "
        "'extra_people': people who should not be there, or one character twice; 'text': "
        "readable words, letters or numbers; 'anatomy': broken bodies, extra limbs, two bodies "
        "merged; 'unfinished': part of the frame left blank, faded out or empty (a body that "
        "ends above a plain strip). 'none' for anything smaller.",
    )
    why: str = Field(default="", description="One sentence, only when there is a problem.")
    picture: str = Field(default="", description="A corrected description, when it is wrong.")

    @property
    def ok(self) -> bool:
        return self.problem == "none"


CHECK_TOKENS = 4_000


def image_type(data: bytes) -> str | None:
    """A picture's type from its first bytes — providers draw PNG, JPEG or WebP, and Claude
    refuses a picture labelled as something it is not."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


async def check(
    image: bytes,
    say: str,
    picture: str,
    cast: dict[str, str],
    things: dict[str, str] | None = None,
    look: str = "",
) -> Verdict:
    """Claude looks at a picture beside its line and names what is wrong with it, from a short
    list of things worth drawing again for; anything smaller passes. Asked twice when its
    answer comes back broken; a check that still cannot run passes the picture — a missing
    check must never stop an episode."""
    model = ai.text(only=WRITER, needs=IMAGES)
    mime = image_type(image)
    if model is None or mime is None:
        #: No picture to look at (the fake provider's), or one of a kind Claude cannot read.
        return Verdict()
    question = (
        f'Narration while this picture is on screen: "{say}". It should show: {picture}. '
        f"Characters: {cast}. "
        + (
            f"Objects and places that must be exactly as described, in every picture: {things}. "
            if things
            else ""
        )
        + (
            f"The whole picture, and every character in it, must be drawn in this one style: "
            f"{look}. Anyone drawn in another style (realistic proportions or a realistic face "
            "among cartoon characters, a different kind of face or head) is 'wrong_style'. "
            if look
            else ""
        )
        + "Name the ONE problem worth drawing it again for, or 'none'. Be lenient about what is "
        "not named: framing, shot size, build, clothes details, the background and the style "
        "are never problems. Strict about what is named: a named object or place that is "
        "missing, or another kind of thing (a torch where a lighter should be), is "
        "'wrong_object'. Otherwise only: it shows a different moment from the line; a character "
        "from the line is missing or looks like someone else; extra people or someone twice; "
        "readable text; broken or merged bodies; a blank, faded or empty strip across the "
        "frame, or a body cut off above one ('unfinished')."
    )
    for attempt in range(2):
        try:
            answer = await model.structured(
                ai.Ask(
                    parts=[ai.Image(image, mime), question],
                    tier="fast",
                    max_tokens=CHECK_TOKENS,
                    timeout_s=120,
                ),
                Verdict,
            )
            return answer.value or Verdict()
        except Exception:
            log.warning("recipe.check_failed", attempt=attempt, exc_info=True)
    return Verdict()
