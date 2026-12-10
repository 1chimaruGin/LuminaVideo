"""The names a translation found are kept for the channel, so its next episode spells each
person as this one did — without anyone saving them by hand while editing."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from lumina.state import channels


class _Session:
    """Enough of a session for `remember_names`: a refresh that reads nothing new."""

    def __init__(self) -> None:
        self.locked = False

    async def refresh(self, obj: Any, attribute_names: Any = None, with_for_update: bool = False):
        self.locked = with_for_update


def _channel(glossary: list[Any]) -> Any:
    return SimpleNamespace(identity={"look": "kept", "glossary": glossary})


async def _remember(channel: Any, found: list[tuple[str, str]], target: str = "my") -> int:
    session = _Session()
    added = await channels.remember_names(session, channel, target, found)  # type: ignore[arg-type]
    assert session.locked or not found, "read again, locked, before writing back"
    return added


async def test_found_names_are_kept_and_read_back_for_the_next_episode() -> None:
    channel = _channel(["Computer"])
    added = await _remember(channel, [("顾淮安", "ကူဟွိုင်အန်"), ("沈玉", "ရှန်ယွီ")])
    assert added == 2
    assert channels.names_of(channel, "my") == {"顾淮安": "ကူဟွိုင်အန်", "沈玉": "ရှန်ယွီ"}
    assert channels.glossary_of(channel) == ["Computer"], "the kept terms are untouched"
    assert channel.identity["look"] == "kept", "and so is the rest of the kit"
    assert all(
        item.get("learned") for item in channel.identity["glossary"] if isinstance(item, dict)
    )


async def test_a_spelling_the_channel_has_is_never_replaced() -> None:
    """One the creator saved is theirs; one from an earlier episode is what it says."""
    channel = _channel([{"term": "沈玉", "as": {"my": "ရှန်ယူ"}}])
    assert await _remember(channel, [("沈玉", "ရှန်ယွီ")]) == 0
    assert channels.names_of(channel, "my") == {"沈玉": "ရှန်ယူ"}


async def test_a_name_spelled_in_another_language_gains_this_one() -> None:
    channel = _channel([{"term": "沈玉", "as": {"en": "Shen Yu"}}])
    assert await _remember(channel, [("沈玉", "ရှန်ယွီ")]) == 1
    (item,) = channel.identity["glossary"]
    assert item["as"] == {"en": "Shen Yu", "my": "ရှန်ယွီ"}


async def test_a_term_kept_untranslated_is_not_made_a_name() -> None:
    channel = _channel(["iPhone"])
    assert await _remember(channel, [("iphone", "အိုင်ဖုန်း")]) == 0
    assert channel.identity["glossary"] == ["iPhone"]


async def test_the_channel_keeps_no_more_names_than_it_reads() -> None:
    full = [{"term": f"名{i}", "as": {"my": f"အမည်{i}"}} for i in range(channels.NAMES_KEPT)]
    channel = _channel(full)
    assert await _remember(channel, [("顾淮安", "ကူဟွိုင်အန်")]) == 0
    assert len(channel.identity["glossary"]) == channels.NAMES_KEPT


async def test_nothing_found_writes_nothing() -> None:
    channel = _channel(["Computer"])
    before = channel.identity
    assert await _remember(channel, []) == 0
    assert channel.identity is before
