"""What a channel keeps about itself that more than one place reads: its own voice, and the
terms and names its translations and recaps keep."""

from __future__ import annotations

from typing import Any

from lumina.db.models import Channel
from lumina.domain import voice as voice_names
from lumina.domain.voice import Quality


def clone_of(channel: Channel) -> dict[str, Any] | None:
    """The channel's made voice, or None."""
    made = (channel.identity or {}).get("voice_clone")
    return made if isinstance(made, dict) and made.get("id") else None


def clone_name(channel: Channel) -> str | None:
    """How the channel's voice is named wherever a voice is chosen: `eleven:<id>`."""
    made = clone_of(channel)
    return voice_names.named(str(made["id"]), Quality.PREMIUM) if made else None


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
