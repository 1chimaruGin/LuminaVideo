"""Series: formats a faceless channel makes episode after episode, and their episodes.

A show is set up once: its name, its format, who "you" is and the look that gives, its voice and
its languages. Its episodes start from all of that, so the creator brings only the topic. An
episode can also be made on its own, or like another one — everything copied but the topic.

An episode is made in checked steps (`execution.stages.series`): the facts are looked up and
the creator checks them; the script is written from them and the creator checks it; then its
pictures, voice, music and subtitles are made and the video drawn. Each step is a job, its
price held when it is asked for and refunded if it fails.

One format is made here so far, Could You Survive?; the others are shown, with the pilots made
for them, as coming.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any, Literal, get_args

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session, my_asset
from lumina.db.models import Episode, LibraryItem, Sample, Show
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.execution import speak
from lumina.execution.stages import autopilot, like
from lumina.execution.stages import series as series_stage
from lumina.intelligence import ads, survive
from lumina.intelligence import formats as built_in
from lumina.intelligence import longcon as lc
from lumina.intelligence import recipe as rc
from lumina.intelligence import topics as tp
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import (
    AD_BOARD,
    LONG_CON_BOARD,
    LONG_CON_MAKE,
    RECIPE_ANIMATE_PER_S,
    RECIPE_BOARD,
    RECIPE_CAST,
    RECIPE_ENGINE_PER_S,
    RECIPE_LANGUAGE,
    RECIPE_MAKE,
    RECIPE_REDRAW,
    RECIPE_STUDY,
    SERIES_MAKE,
    SERIES_MAKE_CAST,
    SERIES_RESEARCH,
    SERIES_WRITE,
)
from lumina.queue import Queue
from lumina.state.channels import own_voices
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/series", tags=["series"])


class HowStep(BaseModel):
    step: str
    says: str


class FormatOut(BaseModel):
    id: str
    name: str
    line: str
    look: str
    #: Whether episodes can be made here yet; the others are shown as coming.
    ready: bool
    ideas: list[str]
    #: The question its episodes answer, and an example topic for the box.
    question: str = ""
    placeholder: str = ""
    #: Whether the creator picks who "you" is, which sets the look; a format whose characters
    #: change with each topic is drawn in its own look (`formats.FORMAT_LOOK`).
    who: bool = True
    #: How an episode of it is made, step by step, as shown beside the work.
    how: list[HowStep] = []
    #: Shown among the formats to start a series from; a sample's recipe is started elsewhere.
    listed: bool = True


FORMATS = [
    FormatOut(
        id="survive",
        name="Could You Survive?",
        line=(
            "Dropped into an extreme situation, minute by minute: what gets you first, "
            "and how long you last."
        ),
        look="In the look of who \u201cyou\u201d are",
        ready=True,
        ideas=built_in.SURVIVE_IDEAS,
        question="An extreme situation, and the question: could you survive it?",
        placeholder="24 hours at the South Pole, in jeans",
        how=[
            HowStep(
                step="Topic", says="An extreme situation. Pick one of the ideas or type your own."
            ),
            HowStep(
                step="Facts",
                says=(
                    "Lumina searches the web and writes a fact sheet: the conditions, what happens "
                    "to the body minute by minute, the twist, and what must never be said. You "
                    "check it."
                ),
            ),
            HowStep(
                step="Script",
                says=(
                    "Short lines from the checked facts, with the survival clock, the health bar "
                    "and the verdict; a director checks a viewer would follow it. Change any line."
                ),
            ),
            HowStep(
                step="Storyboard",
                says=(
                    "A picture for every line, with \u201cyou\u201d in it, the same throughout. "
                    "Redraw any; nothing moves yet."
                ),
            ),
            HowStep(
                step="Motion & video",
                says=(
                    "The shots that matter move, by the engine you pick; then the voice, music, "
                    "subtitles and the video, ready to post."
                ),
            ),
        ],
    ),
    FormatOut(
        id="story",
        name="Your own story",
        line="Your script, told in your words: a picture for every line, in the look you choose.",
        look="In the look of who the story is about",
        ready=True,
        ideas=built_in.STORY_IDEAS,
        question="Paste your script; every line is told as you wrote it.",
        placeholder="What if there is no next life?",
        how=[
            HowStep(
                step="Script",
                says=(
                    "Paste your story. Lumina keeps every word and splits it into lines, a "
                    "sentence each."
                ),
            ),
            HowStep(
                step="Shots",
                says=(
                    "A director plans a shot for each line: who is in it, what moves, how the "
                    "camera goes. You can still change any line."
                ),
            ),
            HowStep(
                step="Storyboard",
                says="A picture for every line, the same person throughout. Redraw any.",
            ),
            HowStep(
                step="Motion & video",
                says=(
                    "The shots that matter move; then the voice, music, subtitles (in another "
                    "language if you like) and the video."
                ),
            ),
        ],
    ),
    FormatOut(
        id="recipe",
        name="Made like your sample",
        line="A series in the recipe of a video you love: its kind of story, its beats and pace.",
        look="The look you chose",
        ready=True,
        listed=False,
        ideas=[],
        question="A topic for your series, told the way your sample tells its story.",
        placeholder="Feeding monkeys at temples",
        how=[
            HowStep(step="Topic", says="Anything that fits your sample's recipe."),
            HowStep(
                step="Facts",
                says="Lumina searches the web and writes a fact sheet with its sources. You "
                "check it.",
            ),
            HowStep(
                step="Script",
                says="Written in your sample's beats and pace, short and plain, then put into "
                "your language. You approve every line.",
            ),
            HowStep(
                step="Storyboard",
                says="A picture for every line, drawn from your cast sheets and checked against "
                "its line. Redraw any of them: nothing moves yet, so it costs little.",
            ),
            HowStep(step="Animate", says="Every approved picture moves for as long as its line."),
            HowStep(
                step="Watch",
                says="The video in your language, and in each other language of the series.",
            ),
        ],
    ),
    FormatOut(
        id="long_con",
        name="The Long Con",
        line="A myth people still believe, followed step by step to whoever started it.",
        look="Crime drama with a recurring cast",
        ready=True,
        ideas=lc.IDEAS,
        question="What does everyone believe that someone set up, and got paid for?",
        placeholder="Breakfast is the most important meal of the day",
        who=False,
        how=[
            HowStep(step="Topic", says="A belief everyone repeats. Pick one or type your own."),
            HowStep(
                step="Facts",
                says=(
                    "Lumina searches the web for where it started, who gets paid and what is "
                    "true, and writes a fact sheet. You check it."
                ),
            ),
            HowStep(
                step="Script",
                says=(
                    "The room, the cast and the one thing the story follows; then the "
                    "dialogue: the rookies say the myth, the Boss answers. Change any line."
                ),
            ),
            HowStep(
                step="Storyboard",
                says="A picture for every line of the Boss's story, checked. Redraw any.",
            ),
            HowStep(
                step="Voices & video",
                says=(
                    "Everyone in their own voice, the room's score, subtitles, and the video, "
                    "about three minutes."
                ),
            ),
        ],
    ),
    FormatOut(
        id="origins",
        name="Origins",
        line="Why an everyday thing is the way it is: one person, one year, one problem.",
        look="Paper collage over old photographs",
        ready=True,
        ideas=built_in.ORIGINS_IDEAS,
        question="Why is an everyday thing the way it is?",
        placeholder="Why do jeans have a tiny pocket?",
        who=False,
        how=[
            HowStep(
                step="Topic",
                says="An everyday thing and its question. Pick one of the ideas or type your own.",
            ),
            HowStep(
                step="Facts",
                says=(
                    "Lumina searches the web and writes a fact sheet: the problem, who solved it, "
                    "the year, and how it spread. You check it."
                ),
            ),
            HowStep(
                step="Script",
                says=(
                    "Short lines from the checked facts, one thread from the problem to today, "
                    "ending And that\u2019s why. Change any line."
                ),
            ),
            HowStep(
                step="Storyboard",
                says=(
                    "A paper-collage picture for every line, the one who started it drawn the same"
                    " throughout. Redraw any."
                ),
            ),
            HowStep(
                step="Motion & video",
                says=(
                    "The shots that matter move, by the engine you pick; then the voice, music, "
                    "subtitles and the video, ready to post."
                ),
            ),
        ],
    ),
    FormatOut(
        id="one_day",
        name="One Day As\u2026",
        line="A day in history, lived in the second person, from dawn to night.",
        look="Painted, the same face in every scene",
        ready=True,
        ideas=built_in.ONE_DAY_IDEAS,
        question="Who are you, and where and when?",
        placeholder="A Roman legionary, AD 79",
        who=False,
        how=[
            HowStep(
                step="Topic",
                says="Who you are, where and when. Pick one of the ideas or type your own.",
            ),
            HowStep(
                step="Facts",
                says=(
                    "Lumina searches museum and historian sources and writes a fact sheet: your "
                    "work, food, pay and dangers. You check it."
                ),
            ),
            HowStep(
                step="Script",
                says=(
                    "Short lines in the second person, with the clock of your day and your pay. "
                    "Change any line."
                ),
            ),
            HowStep(
                step="Storyboard",
                says=(
                    "A painted picture for every line, you the same person throughout. Redraw any."
                ),
            ),
            HowStep(
                step="Motion & video",
                says=(
                    "The shots that matter move, by the engine you pick; then the voice, music, "
                    "subtitles and the video, ready to post."
                ),
            ),
        ],
    ),
]

PRICES = {"research": SERIES_RESEARCH, "write": SERIES_WRITE, "make": SERIES_MAKE}


class EngineOut(BaseModel):
    """A model the pictures can be moved with, as the storyboard offers it."""

    id: str
    name: str
    model: str
    line: str
    per_s: int


#: The engines, cheapest first; the first is what an episode moves with unless the creator
#: picks another.
ENGINES = [
    ("standard", "Standard", "HeyGen", "Good motion, the most for your credits"),
    ("premium", "Premium", "MiniMax H3 Turbo", "Smoother, steadier motion"),
    ("ultra", "Ultra", "MiniMax H3 Max", "The finest detail and motion"),
]


class AnimateIn(BaseModel):
    engine: Literal["standard", "premium", "ultra"] = "standard"


class PricesOut(BaseModel):
    research: int
    write: int
    #: Made like a sample: reading it, the cast, the storyboard, a picture drawn again, each
    #: second of moving video, the video, and each further language.
    study: int
    cast: int
    board: int
    redraw: int
    animate_per_s: int
    engines: list[EngineOut] = []
    finish: int
    language: int
    #: With Stick as "you", and with anyone drawn into the pictures.
    make: int
    make_cast: int
    #: The Long Con: its storyboard of 40-50 pictures, and its voices, score and video.
    long_con_board: int = 0
    long_con_make: int = 0
    #: An ad's shots: the creator's photo redrawn five to eight times (`intelligence.ads`).
    ad_board: int = 0


class CharacterIn(BaseModel):
    kind: Literal["stick", "beanie", "cozy", "historic", "caveman", "custom", "library"] = "stick"
    description: str = Field(default="", max_length=300)
    library_item_id: str | None = None
    #: One described or from the Library: drawn as the Cozy cartoon, in watercolour or in clay.
    style: Literal["", "cozy", "water", "clay"] = ""


class ToldIn(BaseModel):
    """How it is told: the language it is narrated in, its voice, and the line under it."""

    language: str = "en"
    voice: str = ""
    subtitles: str | None = None


class RoleIn(BaseModel):
    """A role of a series made like a sample: who fills it, said in words, and the picture
    they are drawn from when the creator has one (a Library character, an upload)."""

    id: str = Field(min_length=1, max_length=16, pattern=r"^[a-z0-9]+$")
    title: str = Field(min_length=1, max_length=60)
    line: str = Field(default="", max_length=200)
    when: Literal["every", "topic"] = "every"
    description: str = Field(default="", max_length=500)
    library_item_id: str | None = None
    asset_id: str | None = None


class StoryCharacterIn(BaseModel):
    """A character of a Story (Create → Story): who they are, and how they sound."""

    name: str = Field(min_length=1, max_length=40)
    description: str = Field(default="", max_length=300)
    sex: Literal["male", "female", "other"] = "other"
    #: A voice of the episode's language; empty to have one chosen for them.
    voice: str = ""
    library_item_id: str | None = None


#: How one made like a sample is drawn: "who" (in the look of who "you" is), "sample" (the
#: sample's own), or one of Lumina's looks by its key (`recipe.look_prompt`): Make one like this
#: offers the same looks as Story and Explainer (9 Nov 2026).
RecipeLook = Literal["who", "sample", "clay", "water", "minimal", "cave", "collage", "painted",
                     "anime", "cozy", "sketch"]  # fmt: skip


class ShowIn(ToldIn):
    name: str = Field(min_length=1, max_length=80)
    format: Literal[
        "survive", "story", "origins", "one_day", "long_con", "recipe", "explainer", "ad"
    ] = "survive"
    #: A Story made a series (Create → Story, "Make it a series"): its kind, characters, narrator
    #: and look, the same in every episode.
    kind: str = Field(default="", max_length=20)
    characters: list[StoryCharacterIn] = Field(default=[], max_length=4)
    narrator: bool = True
    story_look: str = Field(default="", max_length=20)
    #: A Story whose characters each speak in their own voice; otherwise one voice tells it all.
    own_voices: bool = False
    #: An Explainer (format `explainer`): how it is told, someone on screen ("you", from
    #: `character`) or a narrator alone, titles and numbers on screen, a little more detail, and
    #: the creator's own notes or link to explain.
    angle: str = Field(default="", max_length=20)
    host: bool = False
    titles: bool = True
    detail: bool = False
    material: str = Field(default="", max_length=12_000)
    #: Who "you" is in every episode; the look of the pictures follows from it.
    character: CharacterIn = CharacterIn()
    #: Made like a sample: which one, its recipe as the creator left it (the sample's when not
    #: sent), the look, the roles, the other languages, how much moves and how long it runs.
    sample_id: uuid.UUID | None = None
    recipe: dict[str, Any] | None = None
    #: Made like a sample: "who", drawn in the look of `character` (who "you" is, the show's
    #: main role), or "sample", in the sample's own. The others are kept for shows made before.
    look: RecipeLook = "who"
    roles: list[RoleIn] = Field(default=[], max_length=4)
    also: list[str] = Field(default=[], max_length=6)
    #: How much moves: every shot, some (animated and still pictures together), or none.
    motion: Literal["all", "some", "stills"] = "all"
    seconds: int = Field(default=60, ge=30, le=180)


class ShowEdit(BaseModel):
    """A show changed: what its next episodes start from. Episodes already made keep theirs."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    character: CharacterIn | None = None
    language: str | None = None
    voice: str | None = None
    subtitles: str | None = None
    #: Subtitles taken off (`subtitles: null` alone cannot say so).
    no_subtitles: bool = False
    #: How much of its next episodes moves.
    motion: Literal["all", "some", "stills"] | None = None


class ShowOut(BaseModel):
    id: str
    name: str
    format: str
    character: dict[str, Any]
    look: str
    language: str
    subtitles: str | None
    voice: str
    episodes: int
    #: Made like a sample (format `recipe`): its recipe, roles with their sheets, other
    #: languages, how much moves and how long an episode runs.
    sample_id: str | None = None
    recipe: dict[str, Any] = {}
    roles: list[dict[str, Any]] = []
    also: list[str] = []
    motion: str = "all"
    seconds: int = 60
    #: The newest episode's title, and its video when it has one, for the show's card.
    latest: str | None
    latest_video_asset_id: str | None
    created_at: datetime
    updated_at: datetime


class EpisodeIn(ToldIn):
    #: An episode on its own is Could You Survive?; in a show, the show's format (`recipe` for
    #: one made like a sample), which is only ever taken from the show.
    format: Literal[
        "survive", "story", "origins", "one_day", "long_con", "recipe", "explainer", "ad"
    ] = "survive"
    #: What it is about, for the writer; with a script of the creator's own, only its title.
    topic: str = Field(default="", max_length=200)
    #: The creator's own script, told in their words: no facts are looked up and nothing is
    #: written, the director only plans a shot for each line (`recipe.stage`).
    script: str = Field(default="", max_length=rc.OWN_CHARS)
    #: The show it belongs to: its format, "you", look, voice and languages are the show's,
    #: and what is sent for them here is not used.
    show_id: uuid.UUID | None = None
    #: Who "you" is; the look of the pictures follows from it.
    character: CharacterIn = CharacterIn()
    #: Made from the topic to the video on its own (`execution.stages.autopilot`), the
    #: pictures moved by `engine`. A show remembers the choice for its next episode.
    autopilot: bool = False
    engine: Literal["standard", "premium", "ultra"] = "standard"
    #: On its own (a show has its own): how much of it moves.
    motion: Literal["all", "some", "stills"] = "some"
    #: A Story (format `story` with characters): its kind, its characters, whether a narrator
    #: tells the parts nobody says aloud, its look and its length.
    kind: str = Field(default="", max_length=20)
    characters: list[StoryCharacterIn] = Field(default=[], max_length=4)
    narrator: bool = True
    look: str = Field(default="", max_length=20)
    seconds: int = Field(default=60, ge=20, le=120)
    #: A Story of the kind "joke": the joke itself, as the creator pasted it.
    joke: str = Field(default="", max_length=3000)
    #: A Story whose characters each speak in their own voice; otherwise one voice tells it all.
    own_voices: bool = False
    #: An Explainer (format `explainer`): how it is told, someone on screen ("you", from
    #: `character`) or a narrator alone, titles and numbers on screen, a little more detail, and
    #: the creator's own notes or link to explain.
    angle: str = Field(default="", max_length=20)
    host: bool = False
    titles: bool = True
    detail: bool = False
    material: str = Field(default="", max_length=12_000)
    #: One video made like a sample, on its own (Make one like this, 9 Nov 2026): the sample,
    #: its recipe as the creator left it, who fills each role, how it is drawn (`look`, as a
    #: show's: "who" with `character`), and the other languages it is also made in.
    sample_id: uuid.UUID | None = None
    recipe: dict[str, Any] | None = None
    roles: list[RoleIn] = Field(default=[], max_length=4)
    also: list[str] = Field(default=[], max_length=6)
    #: An ad (Create → Ads, format `ad`): the product's photos, its price and offer, how to
    #: order, how it sells and its fonts (`intelligence.ads`).
    ad: ads.AdIn | None = None


class EpisodeEdit(BaseModel):
    """What the creator may change at a check: the facts, and the script's spoken lines."""

    facts: str | None = Field(default=None, max_length=12_000)
    beats: list[str] | None = None
    #: An episode made like a sample: its lines as they are said, in its language.
    lines: list[str] | None = None
    #: Autopilot turned off: it stops after the step that is running.
    autopilot: bool | None = None
    title: str | None = Field(default=None, max_length=120)
    #: A Story's voices, by who speaks ("" is the narrator), changed before they are recorded.
    voices: dict[str, str] | None = None


class MakeIn(ToldIn):
    voice: str


class EpisodeOut(BaseModel):
    id: str
    show_id: str | None
    format: str
    title: str
    topic: str
    state: str
    language: str
    subtitles: str | None
    voice: str
    character: dict[str, Any]
    look: str
    facts: str
    sources: list[str]
    film: dict[str, Any]
    video_asset_id: str | None
    problem: str | None
    created_at: datetime
    updated_at: datetime
    #: Made like a sample: the stored pictures and clips by name (`pic_3`, `clip_3`, sheets),
    #: the storyboard's checks, and the video in each other language.
    files: dict[str, Any] = {}
    board: list[dict[str, Any]] = []
    versions: dict[str, Any] = {}
    #: How long each line is said for, once the voice is made: what a clip made again costs.
    lengths: list[float] = []
    #: Seconds of video that will move, as the moving step holds them (`autopilot.price`):
    #: the storyboard's price is this times the engine's price a second.
    moving_seconds: int = 0


def _out(e: Episode) -> EpisodeOut:
    return EpisodeOut(
        id=str(e.id),
        show_id=str(e.show_id) if e.show_id else None,
        format=e.format,
        title=e.title,
        topic=e.topic,
        state=e.state,
        language=e.language,
        subtitles=e.subtitles,
        voice=e.voice,
        character=dict(e.character or {}),
        look=e.look,
        facts=e.facts,
        sources=list(e.sources or []),
        film=dict(e.film or {}),
        video_asset_id=str(e.video_asset_id) if e.video_asset_id else None,
        problem=e.problem,
        created_at=e.created_at,
        updated_at=e.updated_at,
        files=dict(e.files or {}) if like.made_like(e) else {},
        board=list((e.timing or {}).get("board") or []) if like.made_like(e) else [],
        versions=dict(e.versions or {}),
        lengths=list((e.timing or {}).get("lengths") or []) if like.made_like(e) else [],
        moving_seconds=autopilot.moving_seconds(e) if like.made_like(e) else 0,
    )


@router.get("/formats", response_model=list[FormatOut])
async def formats(user: CurrentUser) -> list[FormatOut]:
    return FORMATS


class AngleOut(BaseModel):
    id: str
    name: str
    summary: str
    #: The look it starts in when none is picked, and topics it suits, for the "Try:" row.
    look: str
    ideas: list[str]


@router.get("/angles", response_model=list[AngleOut])
async def angles(user: CurrentUser) -> list[AngleOut]:
    """The ways an Explainer is told (Create → Explainer), each with ideas that suit it."""
    return [
        AngleOut(id=k, name=name, summary=recipe.summary,
                 look=built_in.ANGLE_LOOK.get(k, "collage"), ideas=list(recipe.ideas[:6]))
        for k, (name, recipe, _rules, _extras) in built_in.ANGLES.items()
    ]  # fmt: skip


@router.get("/prices", response_model=PricesOut)
async def prices(user: CurrentUser) -> PricesOut:
    return PricesOut(
        **{k: int(v) for k, v in PRICES.items()},
        make_cast=int(SERIES_MAKE_CAST),
        study=int(RECIPE_STUDY),
        cast=int(RECIPE_CAST),
        board=int(RECIPE_BOARD),
        redraw=int(RECIPE_REDRAW),
        animate_per_s=int(RECIPE_ANIMATE_PER_S),
        engines=[
            EngineOut(id=k, name=n, model=m, line=line, per_s=int(RECIPE_ENGINE_PER_S[k]))
            for k, n, m, line in ENGINES
        ],
        finish=int(RECIPE_MAKE),
        language=int(RECIPE_LANGUAGE),
        long_con_board=int(LONG_CON_BOARD),
        long_con_make=int(LONG_CON_MAKE),
        ad_board=int(AD_BOARD),
    )


async def _edit_voices(
    session: Any, channel: Any, episode: Episode, voices: dict[str, str]
) -> None:
    """Who speaks in which voice, changed at the script or the storyboard — before the voices
    are recorded. The narrator's ('') is the episode's own voice."""
    if episode.state not in ("script", "board"):
        raise HTTPException(status.HTTP_409_CONFLICT, "voices are changed before they are recorded")
    own = await own_voices(session, channel, episode.language)
    if any(v and not speak.is_voice(episode.language, v, own=own) for v in voices.values()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that voice does not speak this language")
    plan = dict(episode.character or {})
    kept = dict(plan.get("voices") or {})
    for who, voice in voices.items():
        if who == "":
            if voice:
                episode.voice = voice
        elif voice:
            kept[who] = voice
        else:
            kept.pop(who, None)
    episode.character = {**plan, "voices": kept}


#: How a Story's pictures move: all still, or a mix — the moments that matter move, the rest
#: are stills with camera moves.
STORY_MOTION = ("stills", "some")


def _story_motion(body: BaseModel) -> str:
    """The motion a Story was asked for; one not sent, or every shot moving, is all stills."""
    motion = getattr(body, "motion", "stills")
    return motion if "motion" in body.model_fields_set and motion in STORY_MOTION else "stills"


async def _story_plan(
    session: Any,
    channel: Any,
    language: str,
    kind: str,
    characters: list[StoryCharacterIn],
    narrator: bool,
    look: str,
    seconds: int,
    joke: str = "",
    *,
    motion: str = "stills",
    each_own: bool = False,
) -> dict[str, Any]:
    """A Story's plan: its characters, each voice one this language speaks (or left to be
    chosen), told in one voice unless `each_own`, its pictures still or a few of them moving
    (`motion` "some"), and a Library character's picture as the one they are drawn from."""
    own = await own_voices(session, channel, language)

    async def voice_of(c: StoryCharacterIn) -> str:
        #: Each their own: the voice picked here, else the one kept with them in the Library.
        picked = c.voice
        if not picked and each_own and c.library_item_id:
            try:
                item = await session.get(LibraryItem, uuid.UUID(c.library_item_id))
            except ValueError:
                item = None
            if item is not None and item.channel_id == channel.id:
                picked = item.voice or ""
        return picked if picked and speak.is_voice(language, picked, own=own) else ""

    cast = [{**c.model_dump(), "voice": await voice_of(c)} for c in characters]
    plan = built_in.story_plan(kind, cast, narrator=narrator, look=look,
                               motion=motion if motion in STORY_MOTION else "stills",
                               seconds=seconds, joke=joke, own_voices=each_own)  # fmt: skip
    for role, c in zip(plan["roles"], characters, strict=False):
        if c.library_item_id:
            role["ref"] = await _role_picture(
                session, channel,
                RoleIn(id=role["id"], title=role["title"], library_item_id=c.library_item_id),
            )  # fmt: skip
    return plan


async def _explainer_plan(session: Any, channel: Any, body: Any, look: str) -> dict[str, Any]:
    """An Explainer's plan: the angle and look picked, "you" on screen when asked for (one of
    the creator's Library characters drawn from its own picture), the creator's material."""
    host = await _character(session, channel, body.character) if body.host else None
    plan = built_in.explainer_plan(
        body.angle, look=look, host=host, motion=_story_motion(body), seconds=body.seconds,
        titles=body.titles, detail=body.detail, material=getattr(body, "material", ""),
    )  # fmt: skip
    if host is not None and host.kind == "library":
        plan["roles"][0]["ref"] = await _role_picture(
            session, channel,
            RoleIn(id="you", title="You", library_item_id=host.library_item_id),
        )  # fmt: skip
    return plan


async def _character(session: Any, channel: Any, character: CharacterIn) -> survive.Character:
    """Who "you" is, checked: a described one says who, a Library one is the creator's and is
    drawn; the Library character's own words go to the writer."""
    if character.kind == "custom" and len(character.description.strip()) < 3:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "say who they are")
    if character.kind == "library":
        try:
            item_id = uuid.UUID(character.library_item_id or "")
        except ValueError:
            item_id = None
        item = await session.get(LibraryItem, item_id) if item_id else None
        if item is None or item.channel_id != channel.id or item.kind != "person":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick one of your characters")
        if not any(item.views or []):
            raise HTTPException(status.HTTP_409_CONFLICT, "that character is still being drawn")
        character = character.model_copy(update={"description": f"{item.name}: {item.description}"})
    return survive.Character.model_validate(character.model_dump())


async def _told(session: Any, channel: Any, told: ToldIn, *, strict: bool) -> ToldIn:
    """The language, voice and subtitles, checked. Strict: a wrong one is refused. Otherwise
    it is only a start — what is not offered is dropped, to be chosen at the script."""
    try:
        get_pack(told.language)
    except Exception as exc:
        if strict:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "that language is not offered"
            ) from exc
        return ToldIn()
    subtitles = told.subtitles if told.subtitles and told.subtitles != told.language else None
    if subtitles:
        try:
            get_pack(subtitles)
        except Exception as exc:
            if strict:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, "that language is not offered"
                ) from exc
            subtitles = None
    voice = told.voice
    if voice:
        own = await own_voices(session, channel, told.language)
        if not speak.is_voice(told.language, voice, own=own):
            if strict:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, "that voice does not speak this language"
                )
            voice = ""
    return ToldIn(language=told.language, voice=voice, subtitles=subtitles)


async def _shown(session: Any, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, Any]]:
    """For each show: how many episodes it has, and its newest (title, topic and video only)
    — two queries for any number of shows, never the episodes themselves."""
    if not ids:
        return {}
    counts = dict(
        (
            await session.execute(
                select(Episode.show_id, func.count())
                .where(Episode.show_id.in_(ids))
                .group_by(Episode.show_id)
            )
        ).all()
    )
    newest = {
        row.show_id: row
        for row in (
            await session.execute(
                select(Episode.show_id, Episode.title, Episode.topic, Episode.video_asset_id)
                #: One still waiting its turn is not yet the show's latest.
                .where(Episode.show_id.in_(ids), Episode.state != autopilot.WAITING)
                .order_by(Episode.show_id, Episode.created_at.desc())
                .distinct(Episode.show_id)
            )
        ).all()
    }
    return {i: (int(counts.get(i, 0)), newest.get(i)) for i in ids}


async def _show_out(session: Any, show: Show, shown: tuple[int, Any] | None = None) -> ShowOut:
    episodes, latest = shown if shown is not None else (await _shown(session, [show.id]))[show.id]
    return ShowOut(
        id=str(show.id),
        name=show.name,
        format=show.format,
        character=dict(show.character or {}),
        look=show.look,
        language=show.language,
        subtitles=show.subtitles,
        voice=show.voice,
        episodes=episodes,
        sample_id=str(show.sample_id) if show.sample_id else None,
        recipe=dict(show.recipe or {}),
        roles=list(show.roles or []),
        also=list(show.also or []),
        motion=show.motion,
        seconds=show.seconds,
        latest=(latest.title or latest.topic) if latest else None,
        latest_video_asset_id=(
            str(latest.video_asset_id) if latest and latest.video_asset_id else None
        ),
        created_at=show.created_at,
        updated_at=show.updated_at,
    )


async def _my_show(session: Any, channel: Any, show_id: uuid.UUID) -> Show:
    show: Show | None = await session.get(Show, show_id)
    if show is None or show.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such show")
    return show


@router.get("/shows", response_model=list[ShowOut])
async def shows(session: Session, channel: CurrentChannel) -> list[ShowOut]:
    rows = list(
        await session.scalars(
            select(Show).where(Show.channel_id == channel.id).order_by(Show.updated_at.desc())
        )
    )
    shown = await _shown(session, [x.id for x in rows])
    return [await _show_out(session, x, shown[x.id]) for x in rows]


@router.post("/shows", response_model=ShowOut, status_code=status.HTTP_201_CREATED)
async def new_show(
    body: ShowIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> ShowOut:
    """A show set up. Nothing is charged until its first episode — except, for one made like a
    sample, drawing its cast's sheets, which starts at once."""
    told = await _told(session, channel, body, strict=True)
    if body.format == "recipe":
        show = await _recipe_show(session, channel, body, told)
        session.add(show)
        await session.flush()
        await _hold(session, user, RECIPE_CAST, {"step": "cast", "show_id": str(show.id)})
        await session.commit()
        await session.refresh(show)
        return await _show_out(session, show)
    if body.format == "story" and (body.characters or body.kind in built_in.KINDS):
        story = await _story_plan(
            session, channel, told.language, body.kind, body.characters, body.narrator,
            body.story_look, body.seconds, motion=_story_motion(body),
            each_own=body.own_voices,
        )  # fmt: skip
        show = Show(
            channel_id=channel.id,
            name=body.name.strip(),
            format="story",
            character=story,
            look=story["look"],
            language=told.language,
            voice=told.voice,
            subtitles=told.subtitles,
            motion=story["motion"],
        )
        session.add(show)
        await session.commit()
        await session.refresh(show)
        return await _show_out(session, show)
    if body.format == "explainer":
        plan = await _explainer_plan(session, channel, body, body.story_look)
        show = Show(
            channel_id=channel.id,
            name=body.name.strip(),
            format="explainer",
            character=plan,
            look=plan["look"],
            language=told.language,
            voice=told.voice,
            subtitles=told.subtitles,
            motion=plan["motion"],
        )
        session.add(show)
        await session.commit()
        await session.refresh(show)
        return await _show_out(session, show)
    chosen = await _character(session, channel, body.character)
    show = Show(
        channel_id=channel.id,
        name=body.name.strip(),
        format=body.format,
        character=chosen.model_dump(),
        look=built_in.FORMAT_LOOK.get(body.format) or rc.who_look(chosen),
        language=told.language,
        voice=told.voice,
        subtitles=told.subtitles,
        motion=body.motion,
    )
    session.add(show)
    await session.commit()
    await session.refresh(show)
    return await _show_out(session, show)


async def _recipe_show(session: Any, channel: Any, body: ShowIn, told: ToldIn) -> Show:
    """A show made like a sample: the recipe checked, each role's own picture found."""
    plan = await _recipe_plan(session, channel, body, told)
    return Show(
        channel_id=channel.id,
        name=body.name.strip(),
        format="recipe",
        character={"kind": "recipe", **({"you": plan["you"]} if plan["you"] else {})},
        look=plan["look"],
        language=told.language,
        voice=told.voice,
        subtitles=told.subtitles,
        sample_id=plan["sample_id"],
        recipe=plan["recipe"],
        roles=plan["roles"],
        also=plan["also"],
        motion=body.motion,
        seconds=body.seconds,
    )


async def _recipe_plan(
    session: Any, channel: Any, body: ShowIn | EpisodeIn, told: ToldIn
) -> dict[str, Any]:
    """What is made like a sample, a show or one video on its own: the sample studied, its
    recipe checked, the look, and each role with the picture it is drawn from."""
    sample = await session.get(Sample, body.sample_id) if body.sample_id else None
    if sample is None or sample.channel_id != channel.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick a sample you studied")
    if sample.state != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "that sample is still being read")
    try:
        recipe = rc.Recipe.model_validate(body.recipe or sample.recipe)
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that recipe is not complete") from exc
    if not body.roles:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "say who is in it")
    look: str = body.look or "sample"
    if look not in get_args(RecipeLook):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that look is not offered")
    you = None
    if look == "who":
        you = await _character(session, channel, body.character)
        look = rc.who_look(you)
    roles = []
    main = next((r.id for r in body.roles if r.when == "every"), None)
    for role in body.roles:
        if you is not None and role.id == main:
            #: "You": who the pick says, drawn from the Library character when it is one.
            role = role.model_copy(
                update={
                    "description": rc.who_design(you),
                    "library_item_id": you.library_item_id if you.kind == "library" else None,
                    "asset_id": None,
                }
            )
        if (
            role.when == "every"
            and len(role.description.strip()) < 3
            and not (role.library_item_id or role.asset_id)
        ):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"say who {role.title} is")
        out = role.model_dump(exclude={"library_item_id", "asset_id"})
        out["ref"] = await _role_picture(session, channel, role)
        roles.append(out)
    for lang in body.also:
        try:
            get_pack(lang)
        except Exception as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{lang} is not offered") from exc
    return {
        "sample_id": sample.id,
        "you": you.model_dump() if you else None,
        "look": look,
        "recipe": recipe.model_dump(),
        "roles": roles,
        "also": [x for x in dict.fromkeys(body.also) if x != told.language],
    }


async def _role_picture(session: Any, channel: Any, role: RoleIn) -> str | None:
    """The picture a role is drawn from, when the creator gave one: a drawn Library
    character's full body, or an image they uploaded."""
    if role.library_item_id:
        try:
            item = await session.get(LibraryItem, uuid.UUID(role.library_item_id))
        except ValueError:
            item = None
        views = [v for v in (item.views or []) if v] if item else []
        if item is None or item.channel_id != channel.id or not views:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick one of your characters")
        return str(item.views[2] if len(item.views) > 2 and item.views[2] else views[0])
    if role.asset_id:
        try:
            asset = await my_asset(session, uuid.UUID(role.asset_id), channel)
        except ValueError:
            asset = None
        if asset is None or not str(asset.mime).startswith("image/"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "upload a picture of them")
        return str(asset.id)
    return None


async def _hold(session: Any, user: Any, price: Cents, payload: dict[str, Any]) -> None:
    """Hold a price and queue the Series step that spends it; refunded if the step fails."""
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits for this step", price, available)
    job = await Queue(session).enqueue(
        Stage.SERIES, {**payload, "user_id": str(user.id), "asked": uuid.uuid4().hex}
    )
    await ledger.reserve(user.id, price, job_id=job)


# ------------------------------------------------------------------------- samples


class SampleIn(BaseModel):
    """A video the creator uploaded (`/uploads`), to be read as a recipe."""

    asset_id: uuid.UUID
    name: str = Field(default="", max_length=200)


class SampleOut(BaseModel):
    id: str
    name: str
    state: str
    video_asset_id: str | None
    recipe: dict[str, Any]
    strip: list[dict[str, Any]]
    problem: str | None
    created_at: datetime


def _sample_out(x: Sample) -> SampleOut:
    return SampleOut(
        id=str(x.id),
        name=x.name,
        state=x.state,
        video_asset_id=str(x.video_asset_id) if x.video_asset_id else None,
        recipe=dict(x.recipe or {}),
        strip=list(x.strip or []),
        problem=x.problem,
        created_at=x.created_at,
    )


#: A sample longer than this is not a short video's recipe; reading it would cost for nothing.
SAMPLE_MAX_MS = 6 * 60 * 1000


@router.post("/samples", response_model=SampleOut, status_code=status.HTTP_201_CREATED)
async def new_sample(
    body: SampleIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> SampleOut:
    """A sample to be read: its recipe is written by a job, and the page asks until it is."""
    asset = await my_asset(session, body.asset_id, channel)
    if asset is None or not str(asset.mime).startswith("video/"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "upload a video")
    if (asset.duration_ms or 0) > SAMPLE_MAX_MS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a sample can be up to 6 minutes long")
    sample = Sample(channel_id=channel.id, video_asset_id=asset.id, name=body.name.strip()[:200])
    session.add(sample)
    await session.flush()
    await _hold(session, user, RECIPE_STUDY, {"step": "study", "sample_id": str(sample.id)})
    await session.commit()
    await session.refresh(sample)
    return _sample_out(sample)


@router.get("/samples/{sample_id}", response_model=SampleOut)
async def one_sample(sample_id: uuid.UUID, session: Session, channel: CurrentChannel) -> SampleOut:
    sample = await session.get(Sample, sample_id)
    if sample is None or sample.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such sample")
    return _sample_out(sample)


@router.get("/shows/{show_id}", response_model=ShowOut)
async def one_show(show_id: uuid.UUID, session: Session, channel: CurrentChannel) -> ShowOut:
    return await _show_out(session, await _my_show(session, channel, show_id))


@router.patch("/shows/{show_id}", response_model=ShowOut)
async def edit_show(
    show_id: uuid.UUID, body: ShowEdit, session: Session, channel: CurrentChannel
) -> ShowOut:
    show = await _my_show(session, channel, show_id)
    if body.name is not None and body.name.strip():
        show.name = body.name.strip()
    if body.motion is not None:
        show.motion = body.motion
    #: A show made like a sample keeps its own: its look, its cast and who "you" is were set
    #: with its recipe, and a "you" sent here would make it a Stick show.
    if body.character is not None and show.format != "recipe":
        chosen = await _character(session, channel, body.character)
        show.character = chosen.model_dump()
        show.look = built_in.FORMAT_LOOK.get(show.format) or rc.who_look(chosen)
    if body.language is not None or body.voice is not None or body.subtitles or body.no_subtitles:
        told = await _told(
            session,
            channel,
            ToldIn(
                language=body.language if body.language is not None else show.language,
                voice=(
                    body.voice
                    if body.voice is not None
                    else ("" if body.language not in (None, show.language) else show.voice)
                ),
                subtitles=None if body.no_subtitles else (body.subtitles or show.subtitles),
            ),
            strict=True,
        )
        show.language, show.voice, show.subtitles = told.language, told.voice, told.subtitles
    await session.commit()
    await session.refresh(show)
    return await _show_out(session, show)


def _brief(show: Show) -> tuple[str, list[str]]:
    """What a show is, for the topic writer, and the kind of topic it takes."""
    angle = ((show.character or {}).get("explainer") or {}).get("angle")
    if show.format == "recipe":
        recipe = show.recipe or {}
        what = " ".join(str(recipe.get(k) or "") for k in ("summary", "format")).strip()
        return what or "A short video series.", [str(x) for x in recipe.get("ideas") or []]
    if angle in built_in.ANGLES:
        name, told, _rules, _extras = built_in.ANGLES[angle]
        return f"An explainer, told as {name}: {told.summary}", list(told.ideas)
    f = next((x for x in FORMATS if x.id == show.format), None)
    if f is None:
        return "A short video series.", []
    return f"{f.name}: {f.line} {f.question}".strip(), list(f.ideas)


async def _made(session: Any, show_id: uuid.UUID) -> list[str]:
    """The topics a show's episodes have had, oldest first."""
    rows = (
        await session.execute(
            select(Episode.topic, Episode.title)
            .where(Episode.show_id == show_id)
            .order_by(Episode.created_at)
        )
    ).all()
    return [x for row in rows for x in dict.fromkeys((row.topic, row.title)) if x]


@router.post("/shows/{show_id}/ideas", response_model=ShowOut)
async def new_ideas(show_id: uuid.UUID, session: Session, channel: CurrentChannel) -> ShowOut:
    """New topic ideas for the show, none it has made and none it was offered before: kept on
    the show (`character.ideas`) and offered for its next episodes until it asks again."""
    show = await _my_show(session, channel, show_id)
    what, examples = _brief(show)
    offered = [str(x) for x in (show.character or {}).get("ideas") or []]
    try:
        got = await tp.ideas(
            show=show.name, what=what, examples=[*examples, *offered],
            made=await _made(session, show.id),
        )  # fmt: skip
    except tp.TopicsError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    show.character = {**(show.character or {}), "ideas": got}
    await session.commit()
    await session.refresh(show)
    return await _show_out(session, show)


@router.delete("/shows/{show_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_show(show_id: uuid.UUID, session: Session, channel: CurrentChannel) -> None:
    """The show goes; its episodes stay, each on its own."""
    show = await _my_show(session, channel, show_id)
    await session.delete(show)
    await session.commit()


@router.get("/episodes", response_model=list[EpisodeOut])
async def episodes(session: Session, channel: CurrentChannel) -> list[EpisodeOut]:
    rows = await session.scalars(
        select(Episode)
        .where(Episode.channel_id == channel.id)
        .order_by(Episode.updated_at.desc())
        .limit(100)
    )
    return [_out(e) for e in rows]


async def _mine(session: Any, channel: Any, episode_id: uuid.UUID) -> Episode:
    episode: Episode | None = await session.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such episode")
    return episode


@router.get("/episodes/{episode_id}", response_model=EpisodeOut)
async def episode(episode_id: uuid.UUID, session: Session, channel: CurrentChannel) -> EpisodeOut:
    return _out(await _mine(session, channel, episode_id))


async def _step(
    session: Any,
    user: Any,
    episode: Episode,
    step: str,
    working: str,
    price: Cents | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Hold the step's price, move the episode on, and queue the step — as Autopilot does."""
    if not like.made_like(episode):
        raise HTTPException(status.HTTP_409_CONFLICT, series_stage.OLD_WAY)
    if price is None:
        price = autopilot.price(episode, step)
    short = await autopilot.hold_and_queue(session, user.id, episode, step, working, price, extra)
    if short is not None:
        raise holds.short_of_credits("not enough credits for this step", price, short)


@router.post("/episodes", response_model=EpisodeOut, status_code=status.HTTP_201_CREATED)
async def start(
    body: EpisodeIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """A new episode from a topic: its facts are looked up first. In a show, everything but
    the topic is the show's; on its own, it is what was sent (a voice or language that is not
    offered is left to be chosen at the script)."""
    episode = await _new_episode(session, channel, body)
    await _step(session, user, episode, *autopilot.first_step(episode))
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


async def _new_episode(session: Any, channel: Any, body: EpisodeIn) -> Episode:
    """The episode asked for, added and flushed, before its first step is asked for."""
    topic = body.topic.strip()
    title, lines = rc.own_lines(body.script) if body.script.strip() else ("", [])
    if body.script.strip():
        if not lines:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "the script has no lines")
        if len(lines) > rc.OWN_LINES:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"the script is {len(lines)} lines; keep it to {rc.OWN_LINES} (about three "
                "minutes)",
            )
        topic = topic or title or lines[0]
    elif len(topic) < 3 and not (body.format == "ad" and body.ad is not None):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick or type a topic")
    if body.show_id:
        show = await _my_show(session, channel, body.show_id)
        fmt, character, look = show.format, dict(show.character or {}), show.look
        told = ToldIn(language=show.language, voice=show.voice, subtitles=show.subtitles)
        if show.format == "recipe":
            #: The show's plan, copied: a show changed later never changes an episode under way.
            character = {"kind": "recipe", "look": show.look, "recipe": dict(show.recipe),
                         "roles": list(show.roles), "also": list(show.also),
                         "motion": show.motion, "seconds": show.seconds}  # fmt: skip
    elif body.format == "ad":
        #: Create → Ads: the creator's product photos, each one of theirs and a picture.
        if body.ad is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "add a photo of the product")
        for asset_id in body.ad.photo_asset_ids:
            await _role_picture(
                session, channel, RoleIn(id="product", title="Product", asset_id=asset_id)
            )
        told = await _told(session, channel, body, strict=False)
        fmt, character, look = "ad", ads.plan(body.ad, told.language), "product"
        topic = topic if len(topic) >= 3 else body.ad.product
    elif body.format == "recipe":
        #: One video made like a sample, on its own: the plan a show would keep, kept here.
        told = await _told(session, channel, body, strict=False)
        plan = await _recipe_plan(session, channel, body, told)
        fmt, look = "recipe", plan["look"]
        character = {"kind": "recipe", "look": look, "recipe": plan["recipe"],
                     "roles": plan["roles"], "also": plan["also"], "motion": body.motion,
                     "seconds": body.seconds, "sample_id": str(plan["sample_id"])}  # fmt: skip
    else:
        chosen = await _character(session, channel, body.character)
        fmt, character, look = body.format, chosen.model_dump(), rc.who_look(chosen)
        told = await _told(session, channel, body, strict=False)
    if fmt == "long_con" and lines:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "The Long Con is written from its facts, not a script"
        )
    #: A Story is made from its kind alone too: with no characters, Lumina casts it itself
    #: (Create → Story, 9 Nov 2026: "Let Lumina cast it"); a joke needs the joke.
    story_wanted = body.characters or (
        body.kind in built_in.KINDS and (body.kind != "joke" or body.joke.strip())
    )
    if fmt == "story" and story_wanted and not body.show_id:
        #: Create → Story: the creator's characters, who talk in their own voices.
        character = await _story_plan(
            session, channel, told.language, body.kind, body.characters, body.narrator,
            body.look, body.seconds, body.joke, motion=_story_motion(body),
            each_own=body.own_voices,
        )  # fmt: skip
        look = character["look"]
    elif fmt == "explainer" and not body.show_id:
        #: Create → Explainer: the angle, the look, who is on screen, the creator's material.
        character = await _explainer_plan(session, channel, body, body.look)
        look = character["look"]
    elif body.show_id and (show.character or {}).get("explainer"):
        #: An episode of an Explainer series: the series' angle, look and host, copied.
        character = {k: v for k, v in show.character.items() if k not in ("autopilot", "material")}
        look = show.look
    elif body.show_id and (show.character or {}).get("story"):
        #: An episode of a Story series: the series' characters, voices and look, copied.
        character = {k: v for k, v in show.character.items() if k != "autopilot"}
        look = show.look
    elif fmt == "long_con":
        #: Its own steps (`execution.stages.longcon`); nothing moves, and its cast is its own.
        character = {"kind": "longcon", "motion": "stills"}
        look = "longcon"
    elif fmt in built_in.BUILT_IN and not (fmt == "story" and story_wanted):
        #: A built-in format is a recipe too: made the same way as one made like a sample.
        you = survive.Character.model_validate(character)
        motion = show.motion if body.show_id else body.motion
        character = built_in.plan(fmt, you, motion=motion)
        look = character["look"]
        if you.kind == "library" and built_in.picks_you(fmt):
            character["roles"][0]["ref"] = await _role_picture(
                session,
                channel,
                RoleIn(id="you", title="You", library_item_id=you.library_item_id),
            )
    if lines and character.get("story"):
        #: A story's own script: "Grug: I made fire." is Grug's line, said in his voice.
        lines, speakers = built_in.speakers_of(lines, character["roles"])
        character = {**character, "speakers": speakers}
    if lines:
        #: Told in the creator's words; its length is theirs, about 2.6 words a second.
        words = sum(len(x.split()) for x in lines)
        character = {**character, "script": lines, "title": topic[:120],
                     "seconds": max(10, math.ceil(words / 2.6))}  # fmt: skip
    if body.autopilot:
        character = {**character, "autopilot": {"engine": body.engine}}
    if body.show_id:
        #: The show remembers how its last episode was started.
        show.character = {
            **(show.character or {}),
            "autopilot": {"on": body.autopilot, "engine": body.engine},
        }
    episode = Episode(
        channel_id=channel.id,
        show_id=body.show_id,
        format=fmt,
        topic=topic,
        title=topic[:120],
        language=told.language,
        subtitles=told.subtitles,
        voice=told.voice,
        #: A Story is fiction, and an ad is the creator's own words: written straight away,
        #: with no facts to look up.
        state="writing" if lines or character.get("story") or fmt == "ad" else "researching",
        character=character,
        look=look,
    )
    session.add(episode)
    await session.flush()
    return episode


class SeveralIn(BaseModel):
    #: Their topics, in the order they are made.
    topics: list[str] = Field(min_length=2, max_length=5)
    engine: Literal["standard", "premium", "ultra"] = "standard"


@router.post(
    "/shows/{show_id}/episodes",
    response_model=list[EpisodeOut],
    status_code=status.HTTP_201_CREATED,
)
async def several(
    show_id: uuid.UUID,
    body: SeveralIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
) -> list[EpisodeOut]:
    """Several episodes of a show at once, all on Autopilot, made one after another: the
    first starts now (after any of the show's still being made on Autopilot), and each of the
    others when the one before it is ready (`autopilot.next_in_line`)."""
    show = await _my_show(session, channel, show_id)
    asked = [" ".join(t.split()) for t in body.topics]
    if any(len(t) < 3 for t in asked):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "every episode needs a topic")
    if len(tp.fresh(asked, [])) < len(asked):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "two of the topics are the same")
    made = []
    for topic in asked:
        episode = await _new_episode(
            session,
            channel,
            EpisodeIn(topic=topic, show_id=show.id, autopilot=True, engine=body.engine),
        )
        episode.state = autopilot.WAITING
        made.append(episode)
    if not await autopilot.busy(session, show.id):
        await _step(session, user, made[0], *autopilot.first_step(made[0]))
    await session.commit()
    for episode in made:
        await session.refresh(episode)
    return [_out(e) for e in made]


@router.post("/episodes/{episode_id}/begin", response_model=EpisodeOut)
async def begin_now(
    episode_id: uuid.UUID, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """An episode waiting its turn, started now, without waiting for the one before it."""
    episode = await _mine(session, channel, episode_id)
    if episode.state != autopilot.WAITING:
        raise HTTPException(status.HTTP_409_CONFLICT, "it has already started")
    await _step(session, user, episode, *autopilot.first_step(episode))
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.patch("/episodes/{episode_id}", response_model=EpisodeOut)
async def edit(
    episode_id: uuid.UUID, body: EpisodeEdit, session: Session, channel: CurrentChannel
) -> EpisodeOut:
    """The creator's corrections at a check — the facts before the script is written, the
    spoken lines before the voice is made."""
    episode = await _mine(session, channel, episode_id)
    if body.facts is not None:
        if episode.state != "facts":
            raise HTTPException(status.HTTP_409_CONFLICT, "the facts are checked before the script")
        episode.facts = body.facts.strip()
    if body.beats is not None:
        if episode.state != "script":
            raise HTTPException(status.HTTP_409_CONFLICT, "the script is checked before the voice")
        film = dict(episode.film or {})
        if len(body.beats) != len(film.get("beats", [])) or any(not b.strip() for b in body.beats):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "every line needs its words")
        film["beats"] = [b.strip()[:300] for b in body.beats]
        episode.film = film
    if body.lines is not None:
        _edit_lines(episode, body.lines)
    if body.autopilot is False and autopilot.on(episode):
        episode.character = {k: v for k, v in (episode.character or {}).items() if k != "autopilot"}
        if episode.problem and episode.problem.startswith("Autopilot stopped"):
            episode.problem = None
    if body.title is not None and body.title.strip():
        episode.title = body.title.strip()
    if body.voices is not None:
        await _edit_voices(session, channel, episode, body.voices)
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.post("/episodes/{episode_id}/research", response_model=EpisodeOut)
async def research_again(
    episode_id: uuid.UUID, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """The facts looked up again: after a failed look-up, or to start the sheet over."""
    episode = await _mine(session, channel, episode_id)
    if episode.state not in ("failed", "facts"):
        raise HTTPException(status.HTTP_409_CONFLICT, "it is already being worked on")
    await _step(session, user, episode, "research", "researching")
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.post("/episodes/{episode_id}/write", response_model=EpisodeOut)
async def write(
    episode_id: uuid.UUID, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """The facts are checked: the script written from them (or written again)."""
    episode = await _mine(session, channel, episode_id)
    later = ("facts", "script", "board", "clips", "ready")
    #: A script of the creator's own has no facts: its shots are planned again from it.
    if (episode.character or {}).get("script") or (episode.character or {}).get("story"):
        ready = episode.state in (*later, "failed")
    else:
        ready = episode.state in later and bool(episode.facts.strip())
    if not ready:
        raise HTTPException(status.HTTP_409_CONFLICT, "the facts come first")
    await _step(session, user, episode, "write", "writing")
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.post("/episodes/{episode_id}/make", response_model=EpisodeOut)
async def make(
    episode_id: uuid.UUID,
    body: MakeIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
) -> EpisodeOut:
    """The clips are approved: the video, in its language and the show's others."""
    episode = await _mine(session, channel, episode_id)
    if not like.made_like(episode):
        raise HTTPException(status.HTTP_409_CONFLICT, series_stage.OLD_WAY)
    return await _finish(session, user, episode)


# ------------------------------------------------------- made like a sample: the rest


#: The states in which a step is running.
WORKING = ("researching", "writing", "making", "rendering", "drawing", "animating")


def _plan(episode: Episode) -> dict[str, Any]:
    if not like.made_like(episode):
        raise HTTPException(status.HTTP_409_CONFLICT, "only a series made like a sample does this")
    return dict(episode.character or {})


@router.post("/episodes/{episode_id}/board", response_model=EpisodeOut)
async def board(
    episode_id: uuid.UUID, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """The script is checked: a picture for every line, drawn and checked."""
    episode = await _mine(session, channel, episode_id)
    _plan(episode)
    if episode.state not in ("script", "board") or not (episode.film or {}).get("shots"):
        raise HTTPException(status.HTTP_409_CONFLICT, "the script comes first")
    await _step(session, user, episode, "board", "drawing", autopilot.price(episode, "board"))
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


class RedrawIn(BaseModel):
    change: str = Field(default="", max_length=300)


@router.post("/episodes/{episode_id}/pictures/{shot}", response_model=EpisodeOut)
async def redraw(
    episode_id: uuid.UUID,
    shot: int,
    body: RedrawIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
) -> EpisodeOut:
    """One picture of the storyboard drawn again, with the creator's change."""
    episode = await _mine(session, channel, episode_id)
    _plan(episode)
    if episode.state != "board" or not 0 <= shot < len((episode.film or {}).get("shots", [])):
        raise HTTPException(status.HTTP_409_CONFLICT, "pictures are changed on the storyboard")
    await _step(session, user, episode, "redraw", "drawing", RECIPE_REDRAW,
                {"shot": shot, "change": body.change.strip() or None})  # fmt: skip
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.post("/episodes/{episode_id}/animate", response_model=EpisodeOut)
async def animate(
    episode_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
    body: AnimateIn | None = None,
) -> EpisodeOut:
    """The storyboard is approved: the narration spoken, and every picture that moves moved, by
    the engine the creator picked (Standard unless they picked another)."""
    episode = await _mine(session, channel, episode_id)
    _plan(episode)
    if episode.state != "board":
        raise HTTPException(status.HTTP_409_CONFLICT, "the storyboard comes first")
    engine = (body or AnimateIn()).engine
    price = autopilot.price(episode, "animate", engine)
    await _step(session, user, episode, "animate", "animating", price, {"engine": engine})
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.post("/episodes/{episode_id}/clips/{shot}", response_model=EpisodeOut)
async def reclip(
    episode_id: uuid.UUID, shot: int, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """One shot moved again."""
    episode = await _mine(session, channel, episode_id)
    _plan(episode)
    lengths = (episode.timing or {}).get("lengths") or []
    if episode.state != "clips" or not 0 <= shot < len(lengths):
        raise HTTPException(status.HTTP_409_CONFLICT, "clips are made again once they are made")
    #: Made again by the engine the rest were last made with — what the clip is made by
    #: (`like._clip_again`) and what the page shows — not the one Autopilot started with.
    engine = (episode.character or {}).get("engine")
    per_s = RECIPE_ENGINE_PER_S[engine if engine in RECIPE_ENGINE_PER_S else "standard"]
    price = Cents(int(per_s) * math.ceil(lengths[shot] + 0.4))
    await _step(session, user, episode, "reclip", "animating", price, {"shot": shot})
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


def _edit_lines(episode: Episode, lines: list[str]) -> None:
    """The creator's own words for an episode made like a sample, before anything is drawn:
    they are what is said and shown in its language. The lines changed are marked, so its
    other languages are put from these words rather than from the writer's English."""
    if episode.state != "script":
        raise HTTPException(status.HTTP_409_CONFLICT, "lines are changed before the storyboard")
    film = dict(episode.film or {})
    shots = [dict(x) for x in film.get("shots", [])]
    if len(lines) != len(shots) or any(not x.strip() for x in lines):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "every line needs its words")
    spoken = list(film.get("spoken") or [x["say"] for x in shots])
    edited = set(film.get("edited") or [])
    for k, line in enumerate(lines):
        line = line.strip()[:300]
        if line != spoken[k]:
            spoken[k] = line
            edited.add(k)
            if episode.language == "en":
                shots[k]["say"] = line
    film.update(shots=shots, spoken=spoken, edited=sorted(edited))
    episode.film = film


async def _finish(session: Any, user: Any, episode: Episode) -> EpisodeOut:
    """The clips are approved: the video, in its language and the show's others."""
    _plan(episode)
    if episode.state not in ("clips", "ready"):
        raise HTTPException(status.HTTP_409_CONFLICT, "the clips come first")
    await _step(session, user, episode, "make", "rendering", autopilot.price(episode, "make"))
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.delete("/episodes/{episode_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(
    episode_id: uuid.UUID, session: Session, user: CurrentUser, channel: CurrentChannel
) -> None:
    episode = await _mine(session, channel, episode_id)
    if episode.state in WORKING:
        raise HTTPException(status.HTTP_409_CONFLICT, "wait for the step that is running")
    #: One on Autopilot that the show's next episodes were waiting for: the next one starts.
    holding = (
        episode.show_id
        if autopilot.on(episode) and episode.state not in ("ready", autopilot.WAITING)
        else None
    )
    await session.delete(episode)
    if holding:
        await autopilot.next_in_line(session, holding, user.id)
    await session.commit()
