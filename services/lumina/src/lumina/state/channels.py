"""What a channel keeps about itself that more than one place reads: its own voice, and the
terms and names its translations and recaps keep."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import Channel, User
from lumina.domain import voice as voice_names
from lumina.domain.voice import Quality
from lumina.platform.ai.vendors import house

#: Things made in the Voice studio a channel keeps, of each kind, newest first.
STUDIO_KEPT = 30


def studio_made(channel: Channel, key: str) -> list[dict[str, Any]]:
    """What the Voice studio has kept of one kind (`speech`, `music`), newest first."""
    return [x for x in (channel.identity or {}).get(key, []) if isinstance(x, dict)]


async def keep_studio_made(
    session: AsyncSession, channel: Channel, key: str, made: dict[str, Any]
) -> None:
    """Something made in the Voice studio added to the channel's list of its kind.

    The channel is read again, locked, just before: speech and music take a while to make,
    and writing back the copy read before would erase whatever was kept meanwhile — another
    track, a line spoken, a voice made or deleted."""
    await session.refresh(channel, attribute_names=["identity"], with_for_update=True)
    channel.identity = {
        **(channel.identity or {}),
        key: [made, *studio_made(channel, key)][:STUDIO_KEPT],
    }


async def change_studio_made(
    session: AsyncSession,
    channel: Channel,
    key: str,
    made_id: str,
    change: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """One thing the Voice studio keeps, changed in place: `change` gets a copy and returns
    the new one, or None to drop it. Read again and locked first, as `keep_studio_made` is.
    None when there is no such thing (any more)."""
    await session.refresh(channel, attribute_names=["identity"], with_for_update=True)
    kept = studio_made(channel, key)
    for i, x in enumerate(kept):
        if str(x.get("id") or x.get("asset_id")) == made_id:
            new = change(dict(x))
            kept = [*kept[:i], *([new] if new is not None else []), *kept[i + 1 :]]
            channel.identity = {**(channel.identity or {}), key: kept}
            return new
    return None


def clone_of(channel: Channel) -> dict[str, Any] | None:
    """The channel's made voice, or None."""
    made = (channel.identity or {}).get("voice_clone")
    return made if isinstance(made, dict) and made.get("id") else None


def clone_name(channel: Channel) -> str | None:
    """How the channel's voice is named wherever a voice is chosen: `eleven:<id>`."""
    made = clone_of(channel)
    return voice_names.named(str(made["id"]), Quality.PREMIUM) if made else None


async def house_speakers(
    session: AsyncSession, channel: Channel, language: str
) -> list[house.HouseSpeaker]:
    """The trained voices this channel's account may choose that speak `language` — none for
    an account `HOUSE_VOICES_FOR` does not list."""
    user = await session.get(User, channel.user_id)
    if user is None or not house.allowed(user.email):
        return []
    return house.speakers_for(language)


#: The language a creator's own trained voice is trained in (#65).
TRAINED_IN = "my"


def trained_versions(channel: Channel) -> list[str]:
    """Every version of the voice trained from this channel's own recordings, by name
    (`house:own-…`); the chosen one is `trained_name`."""
    st = (channel.identity or {}).get("training")
    if not isinstance(st, dict):
        return []
    return [str(v["voice"]) for v in st.get("versions") or [] if isinstance(v, dict)]


def trained_name(channel: Channel) -> str | None:
    """The version the creator chose as their trained voice, or None."""
    st = (channel.identity or {}).get("training")
    chosen = st.get("chosen") if isinstance(st, dict) else None
    return str(chosen) if chosen and chosen in trained_versions(channel) else None


async def own_voices(session: AsyncSession, channel: Channel, language: str) -> list[str]:
    """Every voice that is this channel's own to choose in `language`, by name: the one made in
    Lumina, the ones trained from its own recordings, and Lumina's trained voices its account
    is allowed. What `speak.is_voice` accepts beyond the library's."""
    made = clone_name(channel)
    trained = trained_versions(channel) if language == TRAINED_IN else []
    return (
        ([made] if made else [])
        + trained
        + [house.name_of(s) for s in await house_speakers(session, channel, language)]
    )


def glossary_of(channel: Channel) -> list[str]:
    """Terms this channel keeps untranslated, cleaned of anything unusable.

    Deduplicated case-insensitively and capped: the list goes into every translation prompt,
    and a thousand terms would cost more than the translation and dilute the instruction.
    """
    raw = channel.identity.get("glossary") if isinstance(channel.identity, dict) else None
    if not isinstance(raw, list):
        return []
    seen: dict[str, str] = {}
    for item in raw:
        # A plain string is a term kept as written. An object is a name with saved spellings
        # — see `names_of` — and is not kept as-is in a language it has no spelling for.
        if not isinstance(item, str):
            continue
        term = item.strip()
        if term and term.lower() not in seen:
            seen[term.lower()] = term
    return list(seen.values())[:200]


def names_of(channel: Channel, target: str) -> dict[str, str]:
    """Names this channel has a fixed spelling for in `target`: source term to spelling.

    Saved by the creator while editing an earlier episode — `{"term": "Kyaw Kyaw", "as":
    {"ja": "チョーチョー"}}` — so the next episode spells the same person the same way. A name
    with no spelling for this language is left to the translator rather than forced into
    its original script, which for a name in another alphabet is the worse of the two.
    """
    raw = channel.identity.get("glossary") if isinstance(channel.identity, dict) else None
    if not isinstance(raw, list):
        return {}
    out: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("as"), dict):
            continue
        term, spelled = str(item.get("term") or "").strip(), item["as"].get(target)
        if term and isinstance(spelled, str) and spelled.strip():
            out.setdefault(term, spelled.strip())
    return dict(list(out.items())[:200])
