"""Series: formats a faceless channel makes episode after episode, and their episodes.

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
from lumina.db.models import Episode, LibraryItem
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


class FormatOut(BaseModel):
    id: str
    name: str
    line: str
    look: str
    #: Whether episodes can be made here yet; the others are shown as coming.
    ready: bool
    ideas: list[str]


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
    kind: Literal["stick", "person", "historic", "library"] = "stick"
    description: str = Field(default="", max_length=300)
    library_item_id: str | None = None


class EpisodeIn(BaseModel):
    format: Literal["survive"] = "survive"
    topic: str = Field(min_length=3, max_length=200)
    #: Who "you" is, and the look the pictures are drawn in.
    character: CharacterIn = CharacterIn()
    look: Literal["sketch", "painted", "photo"] = "sketch"


class EpisodeEdit(BaseModel):
    """What the creator may change at a check: the facts, and the script's spoken lines."""

    facts: str | None = Field(default=None, max_length=12_000)
    beats: list[str] | None = None
    title: str | None = Field(default=None, max_length=120)


class MakeIn(BaseModel):
    """How it is told: the language it is narrated in, its voice, and the line under it."""

    language: str = "en"
    voice: str
    subtitles: str | None = None


class EpisodeOut(BaseModel):
    id: str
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
    """A new episode from a topic: its facts are looked up first."""
    topic = body.topic.strip()
    character = body.character
    if character.kind in ("person", "historic") and len(character.description.strip()) < 3:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "say who they are")
    if character.kind == "library":
        item = (
            await session.get(LibraryItem, uuid.UUID(character.library_item_id))
            if character.library_item_id
            else None
        )
        if item is None or item.channel_id != channel.id or item.kind != "person":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "pick one of your characters")
        if not any(item.views or []):
            raise HTTPException(status.HTTP_409_CONFLICT, "that character is still being drawn")
        #: Who they are, in their own words, for the writer.
        character = character.model_copy(update={"description": f"{item.name}: {item.description}"})
    episode = Episode(
        channel_id=channel.id,
        format=body.format,
        topic=topic,
        title=topic[:120],
        language="en",
        state="researching",
        character=survive.Character.model_validate(character.model_dump()).model_dump(),
        look=body.look,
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
    try:
        get_pack(body.language)
        if body.subtitles:
            get_pack(body.subtitles)
    except Exception as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that language is not offered") from exc
    own = await own_voices(session, channel, body.language)
    if not speak.is_voice(body.language, body.voice, own=own):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that voice does not speak this language")
    #: A new voice or language is a new narration; the pictures and music stay.
    if (body.language, body.voice) != (episode.language, episode.voice):
        episode.files = {k: v for k, v in (episode.files or {}).items() if k != "voice"}
    episode.language = body.language
    episode.voice = body.voice
    episode.subtitles = body.subtitles if body.subtitles != body.language else None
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
