"""How good a voice is, and so what it costs.

Three qualities, chosen by the creator, each a different engine:

- **Basic** — Gemini for Burmese, OpenAI for the languages it reads well. The cheapest voice
  that still sounds like a person; what every dub used before the other two existed.
- **Standard** — ElevenLabs v4 Turbo. Natural, and on Burmese the native speakers of the
  ElevenLabs library rather than a general voice reading Burmese.
- **Premium** — ElevenLabs v4, the same voices at their most natural.

The quality is part of the voice's name, the way an OpenAI voice already is (`openai:coral`):
`eleven-turbo:<id>` is Standard, `eleven:<id>` is Premium, anything else is Basic. So a
project stores one string, the price follows from it with nothing else to keep in step, and
the per-line speech cache — keyed by that string — never reuses a Standard line in a Premium
dub. A Standard and a Premium voice with the same id are the same person on two models, which
is what lets the picker switch quality without changing who is speaking.

Which prefix means which engine, model and quality, each engine declares (`ai.kinds.Speaks`);
the registry reads a name by them (`ai.voice_named`, `ai.voice_quality`). This module keeps
only what is no engine's to say: the qualities themselves, and ElevenLabs's two names.
"""

from __future__ import annotations

from enum import StrEnum


class Quality(StrEnum):
    #: No charge: voices that cost nothing to speak — Microsoft Edge's (`ai.vendors.edge`).
    #: Their own tier rather than Basic, so they sit beside Basic's voices instead of taking
    #: their place, and each is spoken by the voice it names.
    FREE = "free"
    BASIC = "basic"
    STANDARD = "standard"
    PREMIUM = "premium"


#: The name prefix of each ElevenLabs quality, and the model it speaks with.
ELEVEN: dict[Quality, tuple[str, str]] = {
    Quality.STANDARD: ("eleven-turbo", "eleven_v4_turbo"),
    Quality.PREMIUM: ("eleven", "eleven_v4"),
}


def named(voice_id: str, quality: Quality) -> str:
    """The name an ElevenLabs voice goes by at a quality: `eleven:<id>` or `eleven-turbo:<id>`."""
    return f"{ELEVEN[quality][0]}:{voice_id}"
