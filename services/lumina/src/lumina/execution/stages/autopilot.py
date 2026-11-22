"""Autopilot: an episode made from its topic to its video on its own.

The creator turns it on with the topic (`api.routers.series.start`); each step, when it
succeeds, queues the next one here, holding its price exactly as the creator's button would
(`hold_and_queue`, which the buttons use too, so the two never charge differently):

    research → write → board → animate → make (→ one render a language)

the same for every format: a sample's recipe, or a built-in one like Could You Survive?.

It stops, saying why on the episode, wherever the creator is needed: the director still lost
somewhere in the script, a picture that could not be drawn, or not enough credits for the
next step. The creator fixes it and presses that step's button; Autopilot,
still on, carries on from there. Turning it off stops it after the step that is running.

Several episodes of a show can be asked for at once (`api.routers.series.several`): the first
starts, and the others wait their turn (state `waiting`). When an episode of the show is ready,
the oldest one waiting starts (`next_in_line`) — one after another, so their prices are held
one step at a time, never all at once. One still on Autopilot and stopped for the creator
holds the line until it is ready.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

import structlog
from sqlalchemy import select

from lumina.db.models import Episode
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import recipe as rc
from lumina.intelligence.pricing import (
    AD_BOARD,
    LONG_CON_BOARD,
    LONG_CON_MAKE,
    RECIPE_BOARD,
    RECIPE_ENGINE_PER_S,
    RECIPE_LANGUAGE,
    RECIPE_MAKE,
    SERIES_RESEARCH,
    SERIES_WRITE,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)

#: What follows each step, by format.
NEXT = {"research": "write", "write": "board", "board": "animate", "animate": "make"}
#: The state an episode is in while each step runs.
WORKING = {
    "research": "researching",
    "write": "writing",
    "board": "drawing",
    "animate": "animating",
}
#: Each step, as the creator reads it when Autopilot stops before it.
NAMES = {
    "research": "the facts",
    "write": "the script",
    "board": "the storyboard",
    "animate": "moving the pictures",
    "make": "the video",
}


#: An episode of a show asked for with others, waiting for the one before it.
WAITING = "waiting"


def on(episode: Episode) -> bool:
    return bool((episode.character or {}).get("autopilot"))


def first_step(episode: Episode) -> tuple[str, str]:
    """The step an episode starts with, and its state while it runs: the facts looked up, or,
    for a story, an ad or the creator's own script, the script written straight away."""
    plan = episode.character or {}
    if plan.get("script") or plan.get("story") or episode.format == "ad":
        return "write", "writing"
    return "research", "researching"


def engine(episode: Episode) -> str:
    """The engine the episode moves its pictures with: the one picked with Autopilot, or the
    one it was last moved with, or Standard."""
    plan = episode.character or {}
    picked = (plan.get("autopilot") or {}).get("engine") or plan.get("engine")
    return str(picked) if picked in RECIPE_ENGINE_PER_S else "standard"


def moving_seconds(episode: Episode) -> int:
    """How many seconds of video will move, from the episode's length and how much of it moves
    — what the clips are held at before the voice gives each its exact length."""
    plan = episode.character or {}
    seconds = int(plan.get("seconds", 60))
    share = {"all": 1.0, "some": rc.SOME_MOVE, "stills": 0.0}.get(
        str(plan.get("motion", "all")), 1.0
    )
    #: Languages that run long run long: a minute planned is about 85 s in Burmese.
    stretch = 1.0 if episode.language == "en" else 1.45
    return math.ceil(seconds * share * stretch)


def price(episode: Episode, step: str, chosen: str | None = None) -> Cents:
    """What a step of this episode holds — the same for a button and for Autopilot."""
    plan = episode.character or {}
    if step == "research":
        return SERIES_RESEARCH
    if step == "write":
        return SERIES_WRITE
    if step == "board":
        if plan.get("ad"):
            return AD_BOARD
        return LONG_CON_BOARD if episode.format == "long_con" else RECIPE_BOARD
    if step == "animate":
        per_s = RECIPE_ENGINE_PER_S[chosen or engine(episode)]
        return Cents(int(per_s) * moving_seconds(episode))
    if step == "make" and episode.format == "long_con":
        return LONG_CON_MAKE
    if step == "make":
        others = [x for x in plan.get("also", []) if x != episode.language]
        return Cents(int(RECIPE_MAKE) + int(RECIPE_LANGUAGE) * len(others))
    raise ValueError(f"no price for {step!r}")


async def hold_and_queue(
    session: Any,
    user_id: uuid.UUID,
    episode: Episode,
    step: str,
    working: str,
    held: Cents,
    extra: dict[str, Any] | None = None,
) -> int | None:
    """Hold a step's price, move the episode on and queue the step. None when it is queued;
    the credits available when there are too few to hold it (nothing is changed then)."""
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user_id)
    if held > available:
        return int(available)
    episode.state = working
    episode.problem = None
    job = await Queue(session).enqueue(
        Stage.SERIES,
        {
            "episode_id": str(episode.id),
            "user_id": str(user_id),
            "step": step,
            #: Asking for a step again is new work, not the same job queued twice.
            "asked": uuid.uuid4().hex,
            **(extra or {}),
        },
    )
    await ledger.reserve(user_id, held, job_id=job)
    return None


def _stop(episode: Episode, done: str) -> str | None:
    """Why Autopilot waits for the creator after `done`, in their words; None to go on."""
    film = episode.film or {}
    if done == "write":
        heard = film.get("director") or {}
        if heard.get("lost"):
            return (
                "the director still has notes on the script. Read them, change any line, "
                "then draw the storyboard."
            )
    if done == "board":
        files = episode.files or {}
        missing = [k for k in range(len(film.get("shots", []))) if f"pic_{k}" not in files]
        if missing:
            return (
                f"{len(missing)} picture{'s' if len(missing) > 1 else ''} could not be drawn. "
                "Draw them again, then move the pictures."
            )
    return None


async def advance(ctx: Ctx, episode: Episode, done: str, user_id: str | None) -> None:
    """After `done` succeeded: the next step queued, or why Autopilot waits."""
    if not on(episode) or not user_id:
        return
    following = NEXT.get(done)
    if following is None:
        return
    why = _stop(episode, done)
    if why is None:
        working = WORKING.get(following, "rendering")
        chosen = engine(episode)
        held = price(episode, following, chosen)
        extra = {"engine": chosen} if following == "animate" else None
        short = await hold_and_queue(
            ctx.session, uuid.UUID(user_id), episode, following, working, held, extra
        )
        if short is None:
            log.info("autopilot.next", episode=str(episode.id), step=following)
            return
        why = f"{NAMES[following]} needs {int(held)} credits and you have {short}."
    episode.problem = f"Autopilot stopped: {why}"
    log.info("autopilot.stopped", episode=str(episode.id), after=done, why=why)


async def begin(session: Any, user_id: uuid.UUID, episode: Episode) -> int | None:
    """A waiting episode started: its first step held and queued. None when it is queued;
    the credits available when there are too few (it keeps waiting, saying so)."""
    step, working = first_step(episode)
    held = price(episode, step)
    short = await hold_and_queue(session, user_id, episode, step, working, held)
    if short is not None:
        needs = "need" if step == "research" else "needs"
        episode.problem = (
            f"Autopilot stopped: {NAMES[step]} {needs} {int(held)} credits and you have {short}."
        )
    return short


async def _line(session: Any, show_id: uuid.UUID) -> list[Episode]:
    """The show's episodes not yet ready, oldest first, as this session has them."""
    #: The episode just finished, or just deleted, as the query must see it.
    await session.flush()
    return list(
        (
            await session.execute(
                select(Episode)
                .where(Episode.show_id == show_id, Episode.state != "ready")
                .order_by(Episode.created_at)
            )
        )
        .scalars()
        .all()
    )


def _held(line: list[Episode]) -> bool:
    return any(on(e) and e.state != WAITING for e in line)


async def busy(session: Any, show_id: uuid.UUID) -> bool:
    """Whether one of the show's episodes is still being made on Autopilot — its turn, which
    the episodes waiting after it wait for (even while it waits for the creator)."""
    return _held(await _line(session, show_id))


async def next_in_line(session: Any, show_id: uuid.UUID, user_id: uuid.UUID) -> Episode | None:
    """The show's oldest episode waiting its turn, started — unless one of its episodes is
    still being made on Autopilot, whose turn it still is."""
    line = await _line(session, show_id)
    waiting = [e for e in line if e.state == WAITING]
    if _held(line) or not waiting:
        return None
    await begin(session, user_id, waiting[0])
    log.info("autopilot.next_episode", show=str(show_id), episode=str(waiting[0].id))
    return waiting[0]


__all__ = [
    "WAITING",
    "advance",
    "begin",
    "busy",
    "engine",
    "first_step",
    "hold_and_queue",
    "moving_seconds",
    "next_in_line",
    "on",
    "price",
]
