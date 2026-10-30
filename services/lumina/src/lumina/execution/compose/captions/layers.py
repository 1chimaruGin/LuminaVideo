"""Text layers: titles and labels drawn over the video, each with its own window."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import structlog

from lumina.execution.compose import fonts
from lumina.execution.compose.captions._shared import _attr, _css_stack, _escape, _shot
from lumina.execution.compose.captions.lines import CaptionState
from lumina.execution.compose.captions.styles import (
    _RING_RULE,
    STYLES,
    _plate_css,
    _ring_css,
    _shadow_css,
    _stroke_css,
)
from lumina.intelligence.languages import get_pack

log = structlog.get_logger(__name__)


#: Text layer looks: exactly the caption styles, so a preset added there is a text layer look
#: too, and a text layer and a caption in "outline" are the same outline. Served to the editor
#: (`GET /projects/text-styles`) for both, so the preview draws with exactly this CSS.
LAYER_STYLES: dict[str, tuple[str, str]] = {
    key: (style.name, style.base) for key, style in STYLES.items()
}

#: A layer's size at 1x, as a share of the frame's short edge — the caption's own rule, so a
#: layer keeps its physical size across all three exports.
LAYER_SIZE = 0.05

_LAYER_PAGE = """<!doctype html><meta charset="utf-8">
<style>
  html,body{{margin:0;padding:0;background:transparent}}
  body{{width:{w}px;height:{h}px;position:relative;-webkit-font-smoothing:antialiased}}
  .t{{position:absolute;max-width:{wrap}px;width:max-content;transform:translate(-50%,-50%);
      text-align:center;text-wrap:balance;white-space:pre-wrap;box-sizing:border-box;
      font-synthesis-weight:none}}
  .t>span{{display:inline-block;position:relative}}
  {ring}
</style>
{html}"""


@dataclass(frozen=True, slots=True)
class Layer:
    """One text layer as it is drawn: what it says, where its centre sits (shares of the frame),
    how big (multiplier on `LAYER_SIZE`), its look, and the language it is written in."""

    text: str
    x: float
    y: float
    size: float = 1.0
    style: str = "title"
    color: str | None = None
    bold: bool = False
    italic: bool = False
    #: Outline colour and thickness over the style's own, as for captions.
    stroke: str | None = None
    stroke_width: float | None = None
    #: Plate and drop shadow over the style's own, as for captions.
    background: str | None = None
    background_opacity: float | None = None
    shadow: str | None = None
    shadow_blur: float | None = None
    language: str = "en"
    #: "sans" or "serif" — which family the language pack names for that (`fonts.stack`).
    typeface: str = "sans"
    #: A second outline outside the first, and how far past it — see `_ring_css`.
    ring: str | None = None
    ring_width: float | None = None


def _layer_html(layer: Layer, short: int) -> str:
    css = LAYER_STYLES.get(layer.style, LAYER_STYLES["title"])[1]
    extra = ""
    if layer.color:
        extra += f"color:{layer.color};"
    if layer.bold:
        extra += "font-weight:900;"
    if layer.italic:
        extra += "font-style:italic;"
    extra += _stroke_css(layer.stroke, layer.stroke_width)
    extra += _plate_css(layer.background, layer.background_opacity, css)
    extra += _shadow_css(layer.shadow, layer.shadow_blur, css)
    extra += _ring_css(layer.ring, layer.ring_width, layer.stroke, layer.stroke_width, css)
    type_ = get_pack(layer.language).typography
    #: The words onto the middle of the plate, as captions do — see `ink_shift`. On the words
    #: rather than the box, so the plate stays where it is and the ink moves inside it.
    shift = fonts.ink_shift(layer.language, layer.typeface)
    return (
        f'<div class="t" style="{css};left:{layer.x * 100:.3f}%;top:{layer.y * 100:.3f}%;'
        f"font-size:{round(short * LAYER_SIZE * layer.size)}px;"
        f"font-family:{_css_stack(fonts.stack(layer.language, layer.typeface))};"
        f'line-height:{type_.line_height};{extra}">'
        f'<span style="top:{shift}em" data-t="{_attr(layer.text)}">{_escape(layer.text)}</span>'
        "</div>"
    )


async def rasterize_layers(
    windows: list[tuple[list[Layer], int, int]], out_dir: Path, *, width: int, height: int
) -> list[CaptionState]:
    """Draw each stretch of time's text layers onto one transparent frame-sized PNG.

    A stretch is a window in which the same set of layers is on screen, so the picture only
    changes when a layer appears or goes — the same rule as caption states, and fed to the same
    single-overlay track. Through Chromium for the reason captions are: Burmese in `drawtext`
    comes out with its stacked marks in the wrong places.
    """
    from playwright.async_api import async_playwright

    for code, typeface in {(x.language, x.typeface) for group, _, _ in windows for x in group}:
        fonts.require(code, typeface)

    short = min(width, height)
    states: list[CaptionState] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--force-color-profile=srgb"], env=fonts.env())
        page = await browser.new_page(viewport={"width": width, "height": height})
        for i, (group, start, end) in enumerate(windows):
            html = "".join(_layer_html(layer, short) for layer in group if layer.text.strip())
            await page.set_content(
                _LAYER_PAGE.format(
                    w=width,
                    h=height,
                    wrap=round(width * 0.9),
                    html=html,
                    ring=_RING_RULE.format(sel=".t>span"),
                )
            )
            await page.evaluate("document.fonts.ready")
            png = out_dir / f"layer-{i:03d}.png"
            await _shot(page, png)
            states.append(CaptionState(png=png, start_ms=start, end_ms=end))
        await browser.close()
    log.info("captions.layers", windows=len(windows))
    return states


def layer_windows(
    timed: list[tuple[Layer, int, int]], span_ms: int
) -> list[tuple[list[Layer], int, int]]:
    """Cut the timeline wherever a layer starts or ends, and say what is on screen in each piece.

    Pieces with nothing on are left out — the overlay track fills its own gaps — and a layer
    whose window lies outside the video is dropped rather than drawn at the wrong time.
    """
    cuts = {0, span_ms}
    for _, start, end in timed:
        cuts.update(t for t in (start, end) if 0 < t < span_ms)
    edges = sorted(cuts)
    out: list[tuple[list[Layer], int, int]] = []
    for a, b in pairwise(edges):
        on = [layer for layer, start, end in timed if start <= a and end >= b]
        if on:
            out.append((on, a, b))
    return out
