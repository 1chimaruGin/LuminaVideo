"""Words the voice says another way, in every task (#66).

A creator tells Lumina how a word should be said — "Kichi" as ကေချီ — once, in the Voice
studio, and every voice their videos speak says it that way: Text to Speech, the Voice
Changer, a dub, a narration, a Series episode, an ad. Only the voice's copy changes; the
script, captions and downloads keep the creator's spelling.

The words are the channel's, and the job knows its channel, so the worker sets them for the
length of each job (`using`, from `words_for`) and `speak.say` reads them. The cache keys of
spoken lines are made from the words as said (`said`), so adding a word speaks again only the
lines it is in, and nothing else.
"""

from __future__ import annotations

import contextlib
import re
import uuid
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

#: The words in force for the work being done now: (language, as written, as said).
_WORDS: ContextVar[tuple[tuple[str, str, str], ...]] = ContextVar("lumina_words", default=())

_LATIN = re.compile(r"[A-Za-z0-9' -]+")


def parse(identity: dict[str, Any] | None) -> tuple[tuple[str, str, str], ...]:
    """A channel's words, from what it keeps (`identity["words"]`), cleaned."""
    raw = (identity or {}).get("words")
    if not isinstance(raw, list):
        return ()
    return tuple(
        (str(w["language"]), str(w["written"]).strip(), str(w["say"]).strip())
        for w in raw
        if isinstance(w, dict)
        and w.get("language")
        and str(w.get("written") or "").strip()
        and str(w.get("say") or "").strip()
    )


def apply(text: str, words: list[tuple[str, str]]) -> str:
    """`text` as the voice is given it. A word in Latin letters is matched whole and in any
    case ("Kichi", "kichi"); in a script without spaces between words, wherever it appears.
    Longest first, so a word inside a longer one does not change it."""
    for written, say in sorted(words, key=lambda w: -len(w[0])):
        if _LATIN.fullmatch(written):
            text = re.sub(rf"\b{re.escape(written)}\b", say, text, flags=re.IGNORECASE)
        else:
            text = text.replace(written, say)
    return text


def said(text: str, language: str) -> str:
    """`text` as the voice in force now says it."""
    words = [(w, s) for lang, w, s in _WORDS.get() if lang == language]
    return apply(text, words) if words else text


@contextlib.contextmanager
def using(words: tuple[tuple[str, str, str], ...]) -> Iterator[None]:
    """These words for the work done inside."""
    token = _WORDS.set(words)
    try:
        yield
    finally:
        _WORDS.reset(token)


async def words_for(
    session: AsyncSession, payload: dict[str, Any]
) -> tuple[tuple[str, str, str], ...]:
    """The words of the channel a job's work belongs to, found from what the job names: its
    channel, project, plan, scene or Series episode. None for work that names none."""
    from lumina.db.models import Channel, Episode, Plan, Project, Scene

    def ref(name: str) -> uuid.UUID | None:
        value = payload.get(name)
        try:
            return uuid.UUID(str(value)) if value else None
        except ValueError:
            return None

    channel_id = ref("channel_id")
    if channel_id is None and (episode := ref("episode_id")):
        channel_id = await session.scalar(select(Episode.channel_id).where(Episode.id == episode))
    project_id = ref("project_id")
    if channel_id is None and project_id is None and (plan := ref("plan_id")):
        project_id = await session.scalar(select(Plan.project_id).where(Plan.id == plan))
    if channel_id is None and project_id is None and (scene := ref("scene_id")):
        project_id = await session.scalar(
            select(Plan.project_id).join(Scene, Scene.plan_id == Plan.id).where(Scene.id == scene)
        )
    if channel_id is None and project_id is not None:
        channel_id = await session.scalar(
            select(Project.channel_id).where(Project.id == project_id)
        )
    if channel_id is None:
        return ()
    identity = await session.scalar(select(Channel.identity).where(Channel.id == channel_id))
    return parse(identity)
