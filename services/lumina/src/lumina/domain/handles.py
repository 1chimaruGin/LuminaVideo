"""A character's @name: how the creator calls them up while writing — `@kichi`, `@မောင်မောင်`.

One per character in a channel, compared without case. Letters and numbers of any script, with
the marks that write Burmese, Thai and the rest, and `_`; nothing that ends a word in a sentence,
so `@kichi,` and `@kichi.` still find Kichi.
"""

from __future__ import annotations

import unicodedata

#: Long enough for a name of a few words run together; short enough to type.
MAX = 30


def _ok(ch: str) -> bool:
    return ch == "_" or ch.isalnum() or unicodedata.category(ch).startswith("M")


def clean(text: str) -> str:
    """The @name as typed, without its `@` and folded to one case; empty when it has nothing
    a name can hold."""
    return unicodedata.normalize("NFC", text.strip().lstrip("@")).casefold()


def valid(handle: str) -> bool:
    return 0 < len(handle) <= MAX and all(_ok(ch) for ch in handle)


def from_name(name: str) -> str:
    """An @name made from a name: its words run together, in one case — "The Boss" → `theboss`."""
    kept = "".join(ch for ch in clean(name) if _ok(ch))
    return kept[:MAX] or "character"


def free(name: str, taken: set[str]) -> str:
    """`from_name`, with a number after it when another character has it already."""
    base = from_name(name)
    if base not in taken:
        return base
    n = 2
    while True:
        tail = str(n)
        candidate = base[: MAX - len(tail)] + tail
        if candidate not in taken:
            return candidate
        n += 1
