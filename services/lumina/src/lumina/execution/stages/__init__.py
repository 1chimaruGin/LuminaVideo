"""Stage handlers.

Stages are pure functions producing immutable artifacts. Each one is idempotent: re-running
with the same inputs produces the same artifact key and must not double-charge (invariant 3).

The dependencies a stage needs are passed in rather than imported, so a stage can be run in a
test against a fake provider and a temporary directory with no infrastructure at all. That is
what makes build-order step 1 — "prove a job runs end to end and produces a file" — testable.
"""

from __future__ import annotations

#: Exposed as they were when this was one module: tests replace `stages.asyncio.sleep` and
#: `stages.captions_mod.rasterize`, which are the same module objects the stages use.
import asyncio

from lumina.execution.compose import captions as captions_mod
from lumina.execution.stages._shared import (
    _PALETTE,
    ENCODE_PROGRESS,
    PREPARE_PROGRESS,
    Ctx,
    _plan_project,
    _progress,
    _voice_of,
    log,
    source_size,
)
from lumina.execution.stages.captions import (
    CAPTIONS_PROGRESS,
    captions,
)
from lumina.execution.stages.compose import (
    _caption_overlay,
    _has_purchased,
    _text_track,
    _watermark,
    compose,
)
from lumina.execution.stages.context import (
    RejectedError,
    _completed,
    _remember,
)
from lumina.execution.stages.fetch import (
    AWAIT_TIMEOUT_S,
    EFFECT_MODALITY,
    MAGIC_MODALITY,
    MAX_OUTPUT_BYTES,
    _aspect,
    _await,
    _download,
    _inline,
    _link,
    _magic_refs,
    _materialise,
    _media,
    _ref,
    _spoken,
    _still,
    _tool,
    _uri,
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
    transcribe,
)
from lumina.execution.stages.plan import (
    plan,
)
from lumina.execution.stages.scenes import (
    _attach,
    _extra,
    _held,
)
from lumina.execution.stages.sequence import (
    line_for,
    placements,
    sequence_of,
)
from lumina.execution.stages.voice import (
    MADE_MUSIC_VOLUME,
    VOICE_ALLOWANCE,
    _laid_end_to_end,
    _speech,
    _track_length,
    _voice,
    music,
    voice,
)

__all__ = [
    "AWAIT_TIMEOUT_S",
    "CAPTIONS_PROGRESS",
    "EFFECT_MODALITY",
    "ENCODE_PROGRESS",
    "MADE_MUSIC_VOLUME",
    "MAGIC_MODALITY",
    "MAX_OUTPUT_BYTES",
    "PREPARE_PROGRESS",
    "PROXY_SHORT_SIDE",
    "VOICE_ALLOWANCE",
    "_PALETTE",
    "Ctx",
    "RejectedError",
    "_aspect",
    "_attach",
    "_await",
    "_caption_overlay",
    "_completed",
    "_download",
    "_extra",
    "_has_purchased",
    "_held",
    "_inline",
    "_laid_end_to_end",
    "_link",
    "_magic_refs",
    "_materialise",
    "_media",
    "_plan_project",
    "_progress",
    "_ref",
    "_remember",
    "_speech",
    "_spoken",
    "_still",
    "_text_track",
    "_tool",
    "_track_length",
    "_uri",
    "_voice",
    "_voice_of",
    "_watermark",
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
    "proxy",
    "queue_library_views",
    "release_cast_scenes",
    "sequence_of",
    "source_size",
    "transcribe",
    "voice",
]
