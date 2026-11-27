"""Stages and jobs.

Stages are pure functions producing immutable artifacts. Re-running a stage with the same
inputs must produce the same artifact key and must not double-charge (invariant 3).
"""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Any


class Stage(StrEnum):
    """One step of work, run as one job. Which steps a recipe runs, and in which phase, is
    `domain.recipes.RECIPES`."""

    INGEST = "ingest"
    #: An upload's speech made ready to hear: decoded, measured for where someone speaks, and
    #: cut into pieces the engine takes — ffmpeg and numpy. Always followed by `TRANSCRIBE`.
    AUDIO = "audio"
    #: The pieces `AUDIO` made sent to the engine that hears them.
    TRANSCRIBE = "transcribe"
    #: Finds the moments worth keeping in a long video (Clip).
    ANALYZE = "analyze"
    #: Writes the words: a recap over a video, or a creator's script split and grown.
    WRITE = "write"
    PLAN = "plan"
    #: Lines put into the languages the creator asked for.
    TRANSLATE = "translate"
    #: The creator's own pictures matched to the lines (Narrate).
    PICTURES = "pictures"
    GENERATE = "generate"  # per scene
    #: The voice's lines spoken and stored, one request each — nothing put together. Always
    #: followed by `VOICE`; see `execution.dubtrack`.
    SPEAK = "speak"
    #: The voice put together from lines `SPEAK` stored: placed, paced, levelled — ffmpeg.
    VOICE = "voice"
    #: An upload's voices taken out of its sound, once, for a dub to keep the rest under its
    #: voice (`execution.separate`). First in the voice phase of a recipe that dubs an upload.
    SEPARATE = "separate"
    CAPTIONS = "captions"
    COMPOSE = "compose"
    #: A light copy of an upload for the editor to play — see `stages.proxy`. Not part of any
    #: recipe: it runs beside the work, once per upload, and nothing waits on it.
    PROXY = "proxy"
    #: Music made for a video — see `stages.music`. Beside the work, like `PROXY`.
    MUSIC = "music"
    #: A dub spoken so a voice can be heard before it is chosen — see `stages.speaking.preview`.
    #: Beside the work, like `PROXY`: free, and kept for the voice phase to reuse. Speaks the
    #: lines, as `SPEAK` does, and is followed by `AUDITION`.
    PREVIEW = "preview"
    #: The preview's track put together from the lines `PREVIEW` spoke, as `VOICE` is.
    AUDITION = "audition"
    #: A Series episode's research, writing and making (`execution.stages.series`).
    SERIES = "series"
    #: A Series episode drawn by its composition (Remotion, in Chromium).
    EPISODE = "episode"
    #: A long upload measured for cutting into episodes: its pauses and keyframes — see
    #: `stages.split`. Beside the work, like `PROXY`: no recipe, no credits.
    SPLIT_SCAN = "split_scan"
    #: The episodes written as files of their own, by stream copy.
    SPLIT_CUT = "split_cut"
    #: Several videos joined into one, to make into a task — see `stages.combine`. Beside the
    #: work, like `PROXY`: no recipe, no credits.
    COMBINE = "combine"
    #: Where a voice track is silent, for the editor to cut a recap's dead air — see
    #: `stages.quiet`. Beside the work, like `PROXY`: no recipe, no credits.
    QUIET = "quiet"
    #: Files left behind by something deleted — a project, a split, an account — removed
    #: unless something else still uses them (`retention.drop_unused`). A job, not part of the
    #: request: a long dub is a thousand files, each checked against every row that could
    #: name it.
    DROP_FILES = "drop_files"


#: Which worker pool runs each stage. Mixing these is the classic mistake that triples cost.
class Pool(StrEnum):
    LIGHT = "light"
    CPU_RENDER = "cpu-render"
    #: Listening: an upload decoded and cut for the engine that hears it, and heard here when
    #: that engine runs on this machine (Paraformer, Qwen3-ASR). Its own pool so a local model's
    #: minutes and gigabytes never hold up an export, nor an export a creator's "Listening" —
    #: and so it can move to a server of its own with no change but where its worker runs.
    ASR = "asr"
    GPU = "gpu"  # unused in v1: nothing is self-hosted yet


STAGE_POOL: dict[Stage, Pool] = {
    Stage.INGEST: Pool.LIGHT,
    #: Decoding a whole upload and measuring it: ffmpeg and numpy. An engine that runs on this
    #: machine (Paraformer, Qwen3-ASR, local Whisper, Seamless) hears it here too — up to ten
    #: minutes and 3.5 GB for a long Chinese upload, which is why it is not the render pool's.
    Stage.AUDIO: Pool.ASR,
    # Transcription is a model call, not local compute: the ASR runs behind an adapter like
    # any other provider, so this pool waits on IO rather than saturating a core.
    Stage.TRANSCRIBE: Pool.LIGHT,
    Stage.ANALYZE: Pool.LIGHT,
    Stage.WRITE: Pool.LIGHT,  # a model call
    Stage.PLAN: Pool.LIGHT,
    Stage.TRANSLATE: Pool.LIGHT,  # a model call
    Stage.PICTURES: Pool.LIGHT,  # stills are small; the matching is a model call
    Stage.GENERATE: Pool.LIGHT,  # we poll a vendor; we do not compute
    Stage.SPEAK: Pool.LIGHT,  # a request per line to a speech engine
    #: ffmpeg retimes, fits and levels the lines; a 274-line dub is hundreds of encodes.
    Stage.VOICE: Pool.CPU_RENDER,
    #: A model over the whole upload's sound (Spleeter): with the other models that listen to
    #: an upload, not in an export's way.
    Stage.SEPARATE: Pool.ASR,
    Stage.CAPTIONS: Pool.CPU_RENDER,  # chromium rasterization
    Stage.COMPOSE: Pool.CPU_RENDER,  # ffmpeg
    Stage.PROXY: Pool.CPU_RENDER,  # ffmpeg
    Stage.MUSIC: Pool.LIGHT,  # a model call
    Stage.PREVIEW: Pool.LIGHT,  # speaks, as SPEAK does
    Stage.AUDITION: Pool.CPU_RENDER,  # puts together, as VOICE does
    Stage.SERIES: Pool.LIGHT,  # model and provider calls
    Stage.EPISODE: Pool.CPU_RENDER,  # chromium drawing every frame
    Stage.SPLIT_SCAN: Pool.CPU_RENDER,  # decodes a whole upload: ffmpeg and numpy
    Stage.SPLIT_CUT: Pool.CPU_RENDER,  # ffmpeg, though a copy, not an encode
    Stage.COMBINE: Pool.CPU_RENDER,  # ffmpeg: a copy when the parts match, an encode when not
    #: A wav's raw samples read with numpy, nothing decoded: about a second for an hour. The
    #: editor waits on it, so not behind an export in the render pool.
    Stage.QUIET: Pool.LIGHT,
    Stage.DROP_FILES: Pool.LIGHT,  # queries and storage deletes
}


#: Work nobody is waiting on, claimed only when nothing else in its pool is queued. The render
#: pool runs one job at a time, and taking jobs in order put a split's proxies — one per
#: episode, up to three minutes each — ahead of the next project's listening, when listening was
#: still the render pool's: 5 to 8 minutes of a creator watching "Listening" for a job that takes
#: a second. Listening has its own pool now; an export still should not wait on a proxy. A proxy
#: only makes the editor play lighter; until it exists the editor plays the upload itself.
#: Not `SPLIT_SCAN` or `SPLIT_CUT`: the split screen shows their progress while the creator waits.
BACKGROUND_STAGES: frozenset[Stage] = frozenset({Stage.PROXY, Stage.DROP_FILES})


class JobStatus(StrEnum):
    """Where a job is. Queued → running → succeeded, failed or cancelled. Running goes back to
    queued when a worker dies mid-flight (a redelivery, not a retry), and failed goes back to
    queued only on an explicit retry. The queue's SQL is what moves a job between them."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset({JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED})


def idempotency_key(stage: Stage, inputs: dict[str, Any]) -> str:
    """Content-address the *work*, not the request.

    Two enqueues with identical inputs collapse to one job via a unique constraint on this
    key. `sort_keys` is load-bearing: an unsorted dict produces a different digest for
    identical work and silently re-runs — and re-charges — the stage.
    """
    payload = json.dumps(inputs, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(f"{stage.value}:{payload}".encode()).hexdigest()
    return f"{stage.value}:{digest[:32]}"
