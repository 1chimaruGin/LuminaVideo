"""Caption rasterization.

`DEVELOPMENT.md` rules out ffmpeg's `drawtext`, and rightly: it uses FreeType without
HarfBuzz shaping, so any script with stacked marks or contextual forms — Myanmar, Thai,
Devanagari, Arabic — comes out wrong. The two acceptable paths are libass, or rasterizing
caption states server-side and overlaying them.

This takes the second, using Chromium. It costs a browser in the render image, and buys:

  - correct shaping for every writing system, because it is the same engine the app renders
    in, so what the creator approved is what gets burned in;
  - caption styles expressed as CSS, which is how they are authored in the Identity kit;
  - highlight animation for free.

Crucially this rasterizes once per caption *state*, not per frame. A line with five highlight
steps is five PNGs, each gated by `enable='between(t,...)'` in the filter graph — not 150
images.
"""

from __future__ import annotations

from lumina.execution.compose.captions.layers import (
    LAYER_SIZE,
    LAYER_STYLES,
    Layer,
    layer_windows,
    rasterize_layers,
)
from lumina.execution.compose.captions.lines import (
    CaptionState,
    Line,
    one_row,
    row_text,
    word_timings,
)
from lumina.execution.compose.captions.overlay import (
    LOGO_HEIGHT,
    LOGO_MAX_WIDTH,
    MARK_INSET,
    MARK_WIDTH,
    overlay_filter,
)
from lumina.execution.compose.captions.page import (
    BOTTOM_MAX,
    BOTTOM_MIN,
    CAPTION_WIDTH,
    CAPTION_WIDTH_MAX,
    CAPTION_WIDTH_MIN,
    CAPTION_X,
    COVER_LINES,
    COVER_STRENGTH,
    CaptionPage,
    caption_html,
    caption_page,
    cover_box,
    cover_size,
    family_css,
    on_frame,
    rasterize,
    row_chars,
)
from lumina.execution.compose.captions.styles import (
    DEFAULT_STYLE,
    NONE,
    PLATE_OPACITY,
    RING_MAX,
    RING_MIN,
    RING_WIDTH,
    SHADOW_BLUR,
    STROKE_MAX,
    STROKE_MIN,
    STROKE_WIDTH,
    STYLES,
    Style,
    highlight_colour,
    style_defaults,
)

__all__ = [
    "BOTTOM_MAX",
    "BOTTOM_MIN",
    "CAPTION_WIDTH",
    "CAPTION_WIDTH_MAX",
    "CAPTION_WIDTH_MIN",
    "CAPTION_X",
    "COVER_LINES",
    "COVER_STRENGTH",
    "DEFAULT_STYLE",
    "LAYER_SIZE",
    "LAYER_STYLES",
    "LOGO_HEIGHT",
    "LOGO_MAX_WIDTH",
    "MARK_INSET",
    "MARK_WIDTH",
    "NONE",
    "PLATE_OPACITY",
    "RING_MAX",
    "RING_MIN",
    "RING_WIDTH",
    "SHADOW_BLUR",
    "STROKE_MAX",
    "STROKE_MIN",
    "STROKE_WIDTH",
    "STYLES",
    "CaptionPage",
    "CaptionState",
    "Layer",
    "Line",
    "Style",
    "caption_html",
    "caption_page",
    "cover_box",
    "cover_size",
    "family_css",
    "highlight_colour",
    "layer_windows",
    "on_frame",
    "one_row",
    "overlay_filter",
    "rasterize",
    "rasterize_layers",
    "row_chars",
    "row_text",
    "style_defaults",
    "word_timings",
]
