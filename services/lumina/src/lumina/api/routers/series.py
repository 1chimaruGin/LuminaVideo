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

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.db.models import Episode, LibraryItem, Show
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.execution import speak
from lumina.intelligence import survive
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import (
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
    #: How an episode of it is made, step by step, as shown beside the work.
    how: list[HowStep] = []


FORMATS = [
    FormatOut(
        id="survive",
        name="Could You Survive?",
        line=(
            "Dropped into an extreme situation, minute by minute: what gets you first, "
            "and how long you last."
        ),
        look="Stickman on sketchbook paper",
        ready=True,
        ideas=[
            "24 hours at the South Pole, in jeans",
            "Lost in the Sahara with one bottle of water",
            "15 seconds in space without a suit",
            "Trapped in a lift for three days",
            "A week on a desert island with only coconuts",
            "A night on Everest's summit ridge",
            "Overboard in the North Atlantic in winter",
            "A heatwave at 50°C with no shade",
        ],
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
                    "Eight to ten lines from the checked facts, each with its own picture of what "
                    "it says, the survival clock and the health bar. You approve every line."
                ),
            ),
            HowStep(
                step="Pictures & voice",
                says=(
                    "A picture for every line in the show's look, with \u201cyou\u201d in it — "
                    "the same face throughout — then the narration in the show's voice, music, "
                    "and subtitles."
                ),
            ),
            HowStep(
                step="Watch", says="A vertical video of about a minute, ready to download and post."
            ),
        ],
    ),
    FormatOut(
        id="long_con",
        name="The Long Con",
        line="A myth people still believe, followed step by step to whoever started it.",
        look="Crime drama with a recurring cast",
        ready=False,
        ideas=[],
    ),
    FormatOut(
        id="origins",
        name="Origins",
        line="Why an everyday thing is the way it is: one person, one year, one problem.",
        look="Paper collage over old photographs",
        ready=False,
        ideas=[],
    ),
    FormatOut(
        id="one_day",
        name="One Day As…",
        line="A day in history, lived in the second person, from dawn to midnight.",
        look="Painted, the same face in every scene",
        ready=False,
        ideas=[],
    ),
]

PRICES = {"research": SERIES_RESEARCH, "write": SERIES_WRITE, "make": SERIES_MAKE}


class PricesOut(BaseModel):
    research: int
    write: int
    #: With Stick as "you", and with anyone drawn into the pictures.
    make: int
    make_cast: int


class CharacterIn(BaseModel):
    kind: Literal["stick", "beanie", "cozy", "historic", "caveman", "custom", "library"] = "stick"
    description: str = Field(default="", max_length=300)
    library_item_id: str | None = None


class ToldIn(BaseModel):
    """How it is told: the language it is narrated in, its voice, and the line under it."""

    language: str = "en"
    voice: str = ""
    subtitles: str | None = None


class ShowIn(ToldIn):
    name: str = Field(min_length=1, max_length=80)
    format: Literal["survive"] = "survive"
    #: Who "you" is in every episode; the look of the pictures follows from it.
    character: CharacterIn = CharacterIn()


class ShowEdit(BaseModel):
    """A show changed: what its next episodes start from. Episodes already made keep theirs."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    character: CharacterIn | None = None
    language: str | None = None
    voice: str | None = None
    subtitles: str | None = None
    #: Subtitles taken off (`subtitles: null` alone cannot say so).
    no_subtitles: bool = False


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
    #: The newest episode's title, and its video when it has one, for the show's card.
    latest: str | None
    latest_video_asset_id: str | None
    created_at: datetime
    updated_at: datetime


class EpisodeIn(ToldIn):
    format: Literal["survive"] = "survive"
    topic: str = Field(min_length=3, max_length=200)
    #: The show it belongs to: its format, "you", look, voice and languages are the show's,
    #: and what is sent for them here is not used.
    show_id: uuid.UUID | None = None
    #: Who "you" is; the look of the pictures follows from it.
    character: CharacterIn = CharacterIn()


class EpisodeEdit(BaseModel):
    """What the creator may change at a check: the facts, and the script's spoken lines."""

    facts: str | None = Field(default=None, max_length=12_000)
    beats: list[str] | None = None
    title: str | None = Field(default=None, max_length=120)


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
    )


@router.get("/formats", response_model=list[FormatOut])
async def formats(user: CurrentUser) -> list[FormatOut]:
    return FORMATS


@router.get("/prices", response_model=PricesOut)
async def prices(user: CurrentUser) -> PricesOut:
    return PricesOut(**{k: int(v) for k, v in PRICES.items()}, make_cast=int(SERIES_MAKE_CAST))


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


async def _show_out(session: Any, show: Show) -> ShowOut:
    rows = list(
        await session.scalars(
            select(Episode).where(Episode.show_id == show.id).order_by(Episode.created_at.desc())
        )
    )
    latest = rows[0] if rows else None
    return ShowOut(
        id=str(show.id),
        name=show.name,
        format=show.format,
        character=dict(show.character or {}),
        look=show.look,
        language=show.language,
        subtitles=show.subtitles,
        voice=show.voice,
        episodes=len(rows),
        latest=(latest.title or latest.topic) if latest else None,
        latest_video_asset_id=(
            str(latest.video_asset_id) if latest and latest.video_asset_id else None
        ),
        created_at=show.created_at,
        updated_at=show.updated_at,
    )


async def _my_show(session: Any, channel: Any, show_id: uuid.UUID) -> Show:
    show = await session.get(Show, show_id)
    if show is None or show.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such show")
    return show


@router.get("/shows", response_model=list[ShowOut])
async def shows(session: Session, channel: CurrentChannel) -> list[ShowOut]:
    rows = await session.scalars(
        select(Show).where(Show.channel_id == channel.id).order_by(Show.updated_at.desc())
    )
    return [await _show_out(session, x) for x in rows]


@router.post("/shows", response_model=ShowOut, status_code=status.HTTP_201_CREATED)
async def new_show(body: ShowIn, session: Session, channel: CurrentChannel) -> ShowOut:
    """A show set up: nothing is made or charged until its first episode."""
    chosen = await _character(session, channel, body.character)
    told = await _told(session, channel, body, strict=True)
    show = Show(
        channel_id=channel.id,
        name=body.name.strip(),
        format=body.format,
        character=chosen.model_dump(),
        look=chosen.look,
        language=told.language,
        voice=told.voice,
        subtitles=told.subtitles,
    )
    session.add(show)
    await session.commit()
    await session.refresh(show)
    return await _show_out(session, show)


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
    if body.character is not None:
        chosen = await _character(session, channel, body.character)
        show.character = chosen.model_dump()
        show.look = chosen.look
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
    episode = await session.get(Episode, episode_id)
    if episode is None or episode.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such episode")
    return episode


@router.get("/episodes/{episode_id}", response_model=EpisodeOut)
async def episode(episode_id: uuid.UUID, session: Session, channel: CurrentChannel) -> EpisodeOut:
    return _out(await _mine(session, channel, episode_id))


async def _step(session: Any, user: Any, episode: Episode, step: str, working: str) -> None:
    """Hold the step's price, move the episode on, and queue the step."""
    price: Cents = PRICES[step]
    #: Anyone but Stick is drawn into the pictures from a portrait: a cast costs more.
    if step == "make" and (episode.character or {}).get("kind", "stick") != "stick":
        price = SERIES_MAKE_CAST
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if price > available:
        raise holds.short_of_credits("not enough credits for this step", price, available)
    episode.state = working
    episode.problem = None
    job = await Queue(session).enqueue(
        Stage.SERIES,
        {
            "episode_id": str(episode.id),
            "user_id": str(user.id),
            "step": step,
            #: Asking for a step again is new work, not the same job queued twice.
            "asked": uuid.uuid4().hex,
        },
    )
    await ledger.reserve(user.id, price, job_id=job)


@router.post("/episodes", response_model=EpisodeOut, status_code=status.HTTP_201_CREATED)
async def start(
    body: EpisodeIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> EpisodeOut:
    """A new episode from a topic: its facts are looked up first. In a show, everything but
    the topic is the show's; on its own, it is what was sent (a voice or language that is not
    offered is left to be chosen at the script)."""
    topic = body.topic.strip()
    if body.show_id:
        show = await _my_show(session, channel, body.show_id)
        fmt, character, look = show.format, dict(show.character or {}), show.look
        told = ToldIn(language=show.language, voice=show.voice, subtitles=show.subtitles)
    else:
        chosen = await _character(session, channel, body.character)
        fmt, character, look = body.format, chosen.model_dump(), chosen.look
        told = await _told(session, channel, body, strict=False)
    episode = Episode(
        channel_id=channel.id,
        show_id=body.show_id,
        format=fmt,
        topic=topic,
        title=topic[:120],
        language=told.language,
        subtitles=told.subtitles,
        voice=told.voice,
        state="researching",
        character=character,
        look=look,
    )
    session.add(episode)
    await session.flush()
    await _step(session, user, episode, "research", "researching")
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
    if body.title is not None and body.title.strip():
        episode.title = body.title.strip()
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
    if episode.state not in ("facts", "script", "ready") or not episode.facts.strip():
        raise HTTPException(status.HTTP_409_CONFLICT, "the facts come first")
    #: A new script draws new pictures: the old ones showed the old lines.
    keep = {"voice", "music", "you"}
    episode.files = {k: v for k, v in (episode.files or {}).items() if k in keep}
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
    """The script is checked: pictures, voice, music and subtitles made, then the video."""
    episode = await _mine(session, channel, episode_id)
    if episode.state not in ("script", "ready"):
        raise HTTPException(status.HTTP_409_CONFLICT, "the script comes first")
    told = await _told(session, channel, body, strict=True)
    if not told.voice:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick a voice")
    #: A new voice or language is a new narration; the pictures and music stay.
    #: (Only a voice that was made: a voice set at the start has made nothing yet.)
    if (told.language, told.voice) != (episode.language, episode.voice):
        episode.files = {k: v for k, v in (episode.files or {}).items() if k != "voice"}
    episode.language = told.language
    episode.voice = told.voice
    episode.subtitles = told.subtitles
    episode.video_asset_id = None
    await _step(session, user, episode, "make", "making")
    await session.commit()
    await session.refresh(episode)
    return _out(episode)


@router.delete("/episodes/{episode_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(episode_id: uuid.UUID, session: Session, channel: CurrentChannel) -> None:
    episode = await _mine(session, channel, episode_id)
    if episode.state in ("researching", "writing", "making", "rendering"):
        raise HTTPException(status.HTTP_409_CONFLICT, "wait for the step that is running")
    await session.delete(episode)
    await session.commit()
