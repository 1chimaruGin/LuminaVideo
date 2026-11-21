"""Stage handlers.

Stages are pure functions producing immutable artifacts. Each one is idempotent: re-running
with the same inputs produces the same artifact key and must not double-charge (invariant 3).

The dependencies a stage needs are passed in rather than imported, so a stage can be run in a
test against a fake provider and a temporary directory with no infrastructure at all. That is
what makes build-order step 1 — "prove a job runs end to end and produces a file" — testable.

Only the public names are here. A helper a test needs is imported from the module that defines
it (`stages.scenes._extra`, `stages._shared._progress`), not re-exported for it.
"""

from __future__ import annotations

#: Exposed as they were when this was one module: tests replace `stages.asyncio.sleep` and
#: `stages.captions_mod.rasterize`, which are the same module objects the stages use.
import asyncio

from lumina.execution.compose import captions as captions_mod
from lumina.execution.stages._shared import (
    ENCODE_PROGRESS,
    PREPARE_PROGRESS,
    Ctx,
    log,
    source_size,
)
from lumina.execution.stages.captions import (
    CAPTIONS_PROGRESS,
    captions,
)
from lumina.execution.stages.compose import (
    compose,
)
from lumina.execution.stages.context import (
    RejectedError,
)
from lumina.execution.stages.fetch import (
    AWAIT_TIMEOUT_S,
    MAGIC_MODALITY,
    MAX_OUTPUT_BYTES,
)
from lumina.execution.stages.generate import (
    generate,
)
from lumina.execution.stages.ingest import (
    PROXY_SHORT_SIDE,
    ingest,
    proxy,
)
from lumina.execution.stages.library import (
    cast_settled,
    queue_library_views,
    release_cast_scenes,
)
from lumina.execution.stages.listen import (
    analyze,
    prepare_audio,
    transcribe,
)
from lumina.execution.stages.plan import (
    plan,
)
from lumina.execution.stages.reading import (
    read_script,
)
from lumina.execution.stages.sequence import (
    line_for,
    placements,
    sequence_of,
)
from lumina.execution.stages.voice import (
    MADE_MUSIC_VOLUME,
    VOICE_ALLOWANCE,
    music,
    speak_lines,
    voice,
)

__all__ = [
    "AWAIT_TIMEOUT_S",
    "CAPTIONS_PROGRESS",
    "ENCODE_PROGRESS",
    "MADE_MUSIC_VOLUME",
    "MAGIC_MODALITY",
    "MAX_OUTPUT_BYTES",
    "PREPARE_PROGRESS",
    "PROXY_SHORT_SIDE",
    "VOICE_ALLOWANCE",
    "Ctx",
    "RejectedError",
    "analyze",
    "asyncio",
    "captions",
    "captions_mod",
    "cast_settled",
    "compose",
    "generate",
    "ingest",
    "line_for",
    "log",
    "music",
    "placements",
    "plan",
    "prepare_audio",
    "proxy",
    "queue_library_views",
    "read_script",
    "release_cast_scenes",
    "sequence_of",
    "source_size",
    "speak_lines",
    "transcribe",
    "voice",
]
