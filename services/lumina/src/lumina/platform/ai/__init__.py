"""Every AI vendor this product calls, behind one structure.

Each vendor is one module in `vendors/` — Anthropic, Google, OpenAI, ElevenLabs, Groq, and the
engines that run on this machine — holding everything that knows its API. Each offers some of
the kinds of work in `kinds`: answering text questions, speaking, hearing. The registry hands a
task the first engine, in the configured order (`order`), that this server has a key for.

For text, callers build an `Ask`, take `text(task)`, and read the `Answer`. Not covered, because
only Gemini has them and nothing else would use the abstraction: watching an uploaded video
(`intelligence.recap.Watching`) and searching the web (`intelligence.explainers`). Those use
`vendors.google.client()` directly.

Errors are the vendors' own, unwrapped. `platform.failures` reads every vendor's exceptions by
status; wrapping them here would hide what it reads.
"""

from lumina.platform.ai.kinds import (
    Answer,
    Ask,
    Image,
    Need,
    Part,
    SpeechEngine,
    TextModel,
    Tier,
)
from lumina.platform.ai.registry import (
    available,
    speaking,
    speech_engine,
    speech_engine_for,
    speech_engines,
    text,
    text_engines,
    voice_name,
    voice_named,
    voice_quality,
)

__all__ = [
    "Answer",
    "Ask",
    "Image",
    "Need",
    "Part",
    "SpeechEngine",
    "TextModel",
    "Tier",
    "available",
    "speaking",
    "speech_engine",
    "speech_engine_for",
    "speech_engines",
    "text",
    "text_engines",
    "voice_name",
    "voice_named",
    "voice_quality",
]
