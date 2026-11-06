"""Autopilot: an episode made from its topic to its video on its own.

The creator turns it on with the topic (`api.routers.series.start`); each step, when it
succeeds, queues the next one here, holding its price exactly as the creator's button would
(`hold_and_queue`, which the buttons use too, so the two never charge differently):

    made like a sample   research → write → board → animate → make (→ one render a language)
    Could You Survive?   research → write → make (→ render)

It stops, saying why on the episode, wherever the creator is needed: the director still lost
somewhere in the script, a picture that could not be drawn, a voice not chosen, or not enough
credits for the next step. The creator fixes it and presses that step's button; Autopilot,
still on, carries on from there. Turning it off stops it after the step that is running.
"""

from __future__ import annotations

import math
import uuid
from typing import Any

import structlog

from lumina.db.models import Episode
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.execution.stages import like
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import recipe as rc
from lumina.intelligence.pricing import (
    RECIPE_BOARD,
    RECIPE_ENGINE_PER_S,
    RECIPE_LANGUAGE,
    RECIPE_MAKE,
    SERIES_MAKE,
    SERIES_MAKE_CAST,
    SERIES_RESEARCH,
    SERIES_WRITE,
)
from lumina.queue import Queue
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)

#: What follows each step, by format.
NEXT = {
    "recipe": {"research": "write", "write": "board", "board": "animate", "animate": "make"},
    "survive": {"research": "write", "write": "make"},
}
#: The state an episode is in while each step runs.
WORKING = {
    "research": "researching",
    "write": "writing",
    "board": "drawing",
    "animate": "animating",
}
#: Each step, as the creator reads it when Autopilot stops before it.
NAMES = {
    "write": "the script",
    "board": "the storyboard",
    "animate": "moving the pictures",
    "make": "the video",
}


def _flow(episode: Episode) -> str:
    """Made in a recipe (a sample's or a built-in format's), or the old Could You Survive?"""
    return "recipe" if like.made_like(episode) else "survive"


def on(episode: Episode) -> bool:
    return bool((episode.character or {}).get("autopilot"))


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
        return RECIPE_BOARD
    if step == "animate":
        per_s = RECIPE_ENGINE_PER_S[chosen or engine(episode)]
        return Cents(int(per_s) * moving_seconds(episode))
    if step == "make" and like.made_like(episode):
        others = [x for x in plan.get("also", []) if x != episode.language]
        return Cents(int(RECIPE_MAKE) + int(RECIPE_LANGUAGE) * len(others))
    if step == "make":
        #: Anyone but Stick is drawn into the pictures from a portrait: a cast costs more.
        return SERIES_MAKE_CAST if plan.get("kind", "stick") != "stick" else SERIES_MAKE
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
    if done == "write" and like.made_like(episode):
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
    goes_to_make = NEXT[_flow(episode)].get(done) == "make"
    if goes_to_make and not like.made_like(episode) and not episode.voice:
        return "pick a voice, then make the video."
    return None


async def advance(ctx: Ctx, episode: Episode, done: str, user_id: str | None) -> None:
    """After `done` succeeded: the next step queued, or why Autopilot waits."""
    if not on(episode) or not user_id:
        return
    following = NEXT[_flow(episode)].get(done)
    if following is None:
        return
    why = _stop(episode, done)
    if why is None:
        working = WORKING.get(following, "rendering" if like.made_like(episode) else "making")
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


__all__ = ["advance", "engine", "hold_and_queue", "moving_seconds", "on", "price"]
