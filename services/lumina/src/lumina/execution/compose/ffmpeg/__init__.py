"""ffmpeg composition.

The default routing tier is image-plus-motion: generated stills with Ken Burns, parallax and
transitions cost roughly one percent of premium video generation and are good enough for most
short-form. That makes this file, not a video model, the thing that renders most videos.

Two details that matter and are easy to get wrong:

  - `zoompan` computes its zoom per *output* frame but samples the input at the input's size,
    so panning a still at its native resolution produces visible stepping. Upscaling first
    and letting zoompan work inside the larger frame removes it.
  - Every clip is normalised to the same size, pixel format, frame rate and timebase before
    concatenation. The concat demuxer does not resample; mismatched inputs produce a file
    that plays for some viewers and not others.
"""

from __future__ import annotations

from lumina.execution.compose.ffmpeg.assemble import (
    stitch,
)
from lumina.execution.compose.ffmpeg.audio import (
    DUB_FADE_MS,
    DUB_JOIN_MS,
    MUSIC_FADE_OUT_MS,
    MUSIC_UNDER_VOICE,
    MusicBed,
    dub_under,
    music_bed,
    spoken_windows,
)
from lumina.execution.compose.ffmpeg.clips import (
    FADE_MS,
    MAX_STRETCH,
    bed,
    copy_span,
    cut,
    exact_span,
    extract_audio,
    fade_edges,
    frames,
    held,
    ken_burns,
    shot,
    silence,
    still,
    thumbnail,
    watchable,
)
from lumina.execution.compose.ffmpeg.frame import (
    ASPECTS,
    BACKGROUNDS,
    BLUR_REACH,
    BLUR_SHAPES,
    GBLUR_PER_CSS,
    MARK_FILE,
    ORIGINAL,
    OVERSAMPLE,
    SHAPES,
    Blur,
    Framing,
    Rect,
    Size,
    blur_chain,
    fill_zoom,
    own_logo,
    picture_rect,
    place,
    size_for,
)
from lumina.execution.compose.ffmpeg.holds import EDGE_MS as HOLD_EDGE_MS
from lumina.execution.compose.ffmpeg.holds import Hold, with_holds
from lumina.execution.compose.ffmpeg.holds import placed as holds_placed
from lumina.execution.compose.ffmpeg.probing import (
    Probe,
    keyframes,
    probe,
    probe_duration_ms,
)
from lumina.execution.compose.ffmpeg.process import (
    FPS,
    FfmpegError,
    Progress,
    available,
    run,
    video_codec,
)

__all__ = [
    "ASPECTS",
    "BACKGROUNDS",
    "BLUR_REACH",
    "BLUR_SHAPES",
    "DUB_FADE_MS",
    "DUB_JOIN_MS",
    "FADE_MS",
    "FPS",
    "GBLUR_PER_CSS",
    "HOLD_EDGE_MS",
    "MARK_FILE",
    "MAX_STRETCH",
    "MUSIC_FADE_OUT_MS",
    "MUSIC_UNDER_VOICE",
    "ORIGINAL",
    "OVERSAMPLE",
    "SHAPES",
    "Blur",
    "FfmpegError",
    "Framing",
    "Hold",
    "MusicBed",
    "Probe",
    "Progress",
    "Rect",
    "Size",
    "available",
    "bed",
    "blur_chain",
    "copy_span",
    "cut",
    "dub_under",
    "exact_span",
    "extract_audio",
    "fade_edges",
    "fill_zoom",
    "frames",
    "held",
    "holds_placed",
    "ken_burns",
    "keyframes",
    "music_bed",
    "own_logo",
    "picture_rect",
    "place",
    "probe",
    "probe_duration_ms",
    "run",
    "shot",
    "silence",
    "size_for",
    "spoken_windows",
    "still",
    "stitch",
    "thumbnail",
    "video_codec",
    "watchable",
    "with_holds",
]
