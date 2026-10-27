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

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import quote

import structlog

from lumina.execution.compose import ffmpeg, fonts
from lumina.execution.compose.ffmpeg import MARK_FILE
from lumina.intelligence.languages import LanguagePack, get_pack

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class CaptionState:
    """One rendered still of a caption, and when it is on screen."""

    png: Path
    start_ms: int
    end_ms: int
    #: How tall the caption is drawn, in pixels — what a cover behind it must reach over.
    tall: float = 0.0


@dataclass(frozen=True, slots=True)
class Line:
    """A caption line, with the word timings alignment produced.

    `also` carries the same line in the other burnt-in languages, in the order they stack
    under the primary. A bilingual subtitle is one caption, not two overlapping ones: they
    share this line's window exactly, which is the point — a translation appears when the
    thing it translates is said.
    """

    text: str
    start_ms: int
    end_ms: int
    words: list[tuple[str, int]]  # (word, start offset within the line)
    #: Where the creator pressed Enter: word index -> how many line breaks come before it.
    #: Kept apart from the words so highlighting still steps one unit at a time.
    breaks: dict[int, int] = field(default_factory=dict)
    #: Units the text had a space before. A script written in runs — Burmese, Thai — is split
    #: into syllables to light one at a time and joined back with nothing, and still puts a
    #: space between its phrases: that space is the writer's, and stays.
    spaces: frozenset[int] = frozenset()
    #: (language, text) for each secondary track, primary first.
    also: list[tuple[str, str]] = field(default_factory=list)


#: Caption styles, keyed the way the Identity kit names them. CSS, because that is what the
#: design authors and what the preview in the browser already uses.
#:
#: Each style carries its own highlight: the colour the spoken word takes. A single global
#: highlight colour cannot work — the spoken word is the one thing a viewer must be able to
#: find, and "amber" is the right answer on a dark plate and completely invisible on an amber
#: pill, which is exactly the bug this replaced.
#:
#: The other words keep the style's own colour. They used to be dimmed to 42% so the spoken
#: one stood out by contrast, and that washed every preset out — the look on screen was not
#: the look that was picked. So each highlight must differ plainly from its style's own words,
#: which a test checks.
#:
#: One list for captions and text layers alike. They were two — a text layer had looks a caption
#: could not take — so a preset added for one was missing from the other.
@dataclass(frozen=True, slots=True)
class Style:
    #: What the editor's preset grid calls it.
    name: str
    base: str
    #: Applied to the word currently being spoken, on top of `base`.
    highlight: str


def _brush(fill: str = "#e0141e", opacity: float = 1.0) -> str:
    """A brush stroke, the "Red tag" preset's background: ragged ends, an uneven top and
    bottom edge, and two dry-brush slivers beside it. Stretched to whatever the words measure
    (`preserveAspectRatio="none"`), so one drawing serves a two-character label and a long
    title alike. A data URI fully percent-encoded and unquoted, because the CSS goes into a
    double-quoted `style` attribute here and through the editor's `;`/`:` split there.

    In any colour and opacity, so a creator recolouring the plate keeps the brush. The editor
    recolours its preview by rewriting the `fill`/`fill-opacity` pair, so keep it written
    exactly this way.
    """
    return "data:image/svg+xml," + quote(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 60" preserveAspectRatio="none">'
        f'<g fill="{fill}" fill-opacity="{opacity:.2f}">'
        '<path d="M7 15L19 9L41 12L63 7L91 10L119 6L147 10L171 7L189 11L197 17L193 26L199 35'
        'L192 45L181 51L151 48L123 54L95 50L67 53L39 49L17 53L4 45L9 36L2 27L8 21Z"/>'
        '<path d="M32 5L71 3L73 6L33 7Z"/><path d="M118 56L162 54L160 57L120 58Z"/>'
        "</g></svg>",
        safe="",
    )


_BRUSH = _brush()

#: The look a caption has until the creator picks another: white words with a thin dark edge,
#: no plate — readable on any picture without covering it, the short-video convention. The
#: amber plate ("Bold pop") that was the default is gone; a channel or layer still naming it
#: gets this.
DEFAULT_STYLE = "outline"

STYLES: dict[str, Style] = {
    "title": Style(
        name="Gold title",
        base=(
            "color:#ffc36b;font-weight:800;"
            "text-shadow:0 0 .32em rgba(255,150,40,.55),0 .05em .18em rgba(0,0,0,.85)"
        ),
        highlight="color:#fff3d6",
    ),
    "line": Style(
        name="Clean line",
        base=(
            "background:rgba(8,10,20,.82);color:#fff;padding:.26em .5em;border-radius:.16em;"
            "font-weight:650"
        ),
        highlight="color:#ffc36b",
    ),
    "glow": Style(
        name="Soft glow",
        base="color:#fff;font-weight:700;text-shadow:0 0 .5em rgba(150,200,255,.95)",
        highlight="color:#ffc36b;text-shadow:0 0 .6em rgba(255,195,107,.95)",
    ),
    #: A hard outline instead of a plate. Reads on any footage without covering it, which is
    #: the case a filled plate handles badly — a plate over a face hides the face.
    "outline": Style(
        name="Outline",
        base=(
            "color:#fff;font-weight:800;letter-spacing:-.01em;"
            "-webkit-text-stroke:.055em #05070f;paint-order:stroke fill;"
            # A soft shadow under the edge: the outline alone thins out over a bright sky.
            "text-shadow:0 .05em .32em rgba(0,0,0,.8)"
        ),
        highlight="color:#ffc36b",
    ),
    #: Documentary lower-third: quiet, wide, and clearly not trying to be a meme.
    "news": Style(
        name="Lower third",
        base=(
            "background:rgba(6,8,16,.9);color:#f2f5ff;padding:.32em .7em;border-radius:0;"
            "border-left:.18em solid #ffc36b;font-weight:550;letter-spacing:.005em"
        ),
        highlight="color:#ffc36b",
    ),
    #: The karaoke look this style exists for: the spoken word gets the plate, not the line.
    #: Only meaningful with word timing, and it degrades to plain white when held static.
    "spot": Style(
        name="Shadow",
        base="color:#fff;font-weight:800;letter-spacing:-.01em;text-shadow:0 .06em .3em #000",
        highlight=(
            "background:#ffc36b;color:#1d1204;padding:.1em .22em;border-radius:.18em;"
            "text-shadow:none"
        ),
    ),
    #: Amber words in a thin white outline, no plate — the look drama and story shorts
    #: reach for. The outline is what lets bright text sit on any footage.
    "gold": Style(
        name="Gold outline",
        base=(
            "color:#f7a600;font-weight:800;letter-spacing:-.01em;"
            "-webkit-text-stroke:.055em #fff;paint-order:stroke fill"
        ),
        # The words are already the accent; the spoken one lightens instead.
        highlight="color:#fff3c4",
    ),
    #: For footage that is already bright. A light plate is the one thing none of the others
    #: offer, and white video with white captions is the commonest unreadable combination.
    "paper": Style(
        name="Paper",
        base=(
            "background:rgba(248,248,245,.94);color:#14161c;padding:.28em .55em;"
            "border-radius:.22em;font-weight:700"
        ),
        highlight="color:#a4610d",
    ),
    #: The episode label of short drama: heavy white words, outlined in black, on a red brush
    #: stroke. The outline sits behind the fill, as `_stroke_css` does, so its weight does not
    #: eat into the letters. The padding is wider than a plate's so the ragged ends of the
    #: stroke never cut into the words.
    "tag": Style(
        name="Red tag",
        base=(
            f"background:url({_BRUSH}) center/100% 100% no-repeat;color:#fff;"
            "padding:.3em .75em;font-weight:900;"
            "-webkit-text-stroke:.1em #000;paint-order:stroke fill"
        ),
        # Yellow on the red: the words are white, so the spoken one takes the colour.
        highlight="color:#ffe14a",
    ),
    #: The fansub look: violet words in a thick white halo, a faint purple glow outside it,
    #: and no plate. The halo is the outline behind the fill, as Outline's is, so the violet
    #: letters keep their full weight.
    "halo": Style(
        name="Violet halo",
        base=(
            "color:#6a1bc9;font-weight:400;"
            "-webkit-text-stroke:.3em #fff;paint-order:stroke fill;"
            "text-shadow:0 0 .14em rgba(140,60,220,.75)"
        ),
        highlight="color:#c2187a",
    ),
}

_HEX = re.compile(r"#[0-9a-fA-F]{6}")


#: An outline, plate or shadow turned off, rather than left as the style's own (`None`).
NONE = "none"

#: Outline thickness the outlined styles use, and the range a creator may set, in em of the
#: text's own size — so an outline keeps its weight at every caption size and export shape.
STROKE_WIDTH = 0.055
#: Up to .4: Violet halo's own outline is .3, and the range has to reach past it to thicken it.
STROKE_MIN, STROKE_MAX = 0.02, 0.4


def _stroke_css(stroke: str | None, width: float | None = None) -> str:
    """An outline in the creator's colour and thickness, or nothing. Shared by captions and
    text layers so the two outline the same way. Checked here as well as at the API — it is
    written into a stylesheet.

    A thickness alone thickens the style's own outline (Outline, Gold outline) and does
    nothing on a style without one; with a colour, it is that colour's outline. `"none"` takes
    the style's own outline off — the editor's crossed-out swatch.
    """
    if stroke == NONE:
        return "-webkit-text-stroke:0;"
    w = min(STROKE_MAX, max(STROKE_MIN, float(width))) if width else None
    if stroke and _HEX.fullmatch(stroke):
        return f"-webkit-text-stroke:{w or STROKE_WIDTH:.3f}em {stroke};paint-order:stroke fill;"
    return f"-webkit-text-stroke-width:{w:.3f}em;" if w else ""


#: A background's opacity and a shadow's blur when only the colour is set — a readable plate
#: and a soft drop shadow to start from.
PLATE_OPACITY = 0.8
SHADOW_BLUR = 0.25


def _plate_css(background: str | None, opacity: float | None = None, base: str = "") -> str:
    """A plate behind the words in the creator's colour and opacity, or nothing. Opacity rather
    than an alpha colour so the swatch stays a plain colour. `"none"` takes the style's own
    plate off.

    `base` is the style's own CSS. Where the style has a plate, only its colour changes — its
    shape stays: Red tag keeps its brush, Lower third its accent bar, every plate its own
    padding and corners. Replacing the whole background swapped any of them for a generic
    rounded box the moment the colour was touched. Only a style with no plate gets one made.
    """
    if background == NONE:
        # The plate and its edge — Lower third draws its accent bar as a border.
        return "background:none;border:0;"
    if not background or not _HEX.fullmatch(background):
        return ""
    own = style_defaults(base)
    if opacity is not None:
        a = min(1.0, max(0.0, float(opacity)))
    else:
        #: The colour changed and the opacity did not: the preset's own, where it has a plate.
        a = own["background_opacity"] if own["background_opacity"] is not None else PLATE_OPACITY
    if "background:url(" in base:
        return f"background-image:url({_brush(background.lower(), a)});"
    r, g, b = (int(background[i : i + 2], 16) for i in (1, 3, 5))
    if own["background"] is not None:
        return f"background-color:rgba({r},{g},{b},{a:.2f});"
    return f"background:rgba({r},{g},{b},{a:.2f});padding:.22em .45em;border-radius:.18em;"


_COLOUR = r"#[0-9a-fA-F]{3,6}\b|rgba?\([^)]*\)"


def _hex_alpha(colour: str) -> tuple[str, float]:
    """A CSS colour as the editor's swatch takes it: six-digit hex, and its alpha apart."""
    if colour.startswith("#"):
        h = colour[1:]
        return "#" + (h if len(h) == 6 else "".join(ch * 2 for ch in h)).lower(), 1.0
    parts = [float(x) for x in re.findall(r"[\d.]+", colour)]
    r, g, b = (round(x) for x in parts[:3])
    return f"#{r:02x}{g:02x}{b:02x}", parts[3] if len(parts) > 3 else 1.0


def style_defaults(css: str) -> dict[str, Any]:
    """A preset's own fill, outline, plate and shadow, as the values the Format menu shows.

    Read from the CSS rather than written down beside it, so they cannot drift from what the
    preset draws. The menu showed fixed defaults — a black plate, a black shadow, a white
    outline — whatever the preset was, and starting a plate's opacity or a glow's blur from
    those turned the preset's own colour black. None where the preset has no such thing.
    """
    rules = dict(
        (k.strip(), v.strip())
        for k, _, v in (rule.partition(":") for rule in css.split(";"))
        if v.strip()
    )
    out: dict[str, Any] = dict.fromkeys(
        (
            "color",
            "stroke",
            "stroke_width",
            "background",
            "background_opacity",
            "shadow",
            "shadow_blur",
        )
    )
    if m := re.fullmatch(_COLOUR, rules.get("color", "")):
        out["color"] = _hex_alpha(m.group())[0]
    if m := re.match(rf"([\d.]+)em\s+({_COLOUR})", rules.get("-webkit-text-stroke", "")):
        out["stroke_width"] = float(m.group(1))
        out["stroke"] = _hex_alpha(m.group(2))[0]
    background = rules.get("background", "")
    #: A drawn plate — Red tag's brush — is a picture, not a colour; its fill is the colour.
    if background.startswith("url(") and (m := re.search(r"%23([0-9a-fA-F]{6})", background)):
        out["background"], out["background_opacity"] = "#" + m.group(1).lower(), 1.0
    elif m := re.match(_COLOUR, background):
        out["background"], out["background_opacity"] = _hex_alpha(m.group())
    if m := _FIRST_SHADOW.match(rules.get("text-shadow", "")):
        out["shadow_blur"] = float(m.group(3))
        out["shadow"] = _hex_alpha(m.group(4))[0]
    return out


def highlight_colour(style: str) -> str | None:
    """The colour a style gives the spoken word, as the editor's swatch shows it; None where
    its highlight is not a colour."""
    chosen = STYLES.get(style)
    m = re.search(rf"(?:^|;)color:({_COLOUR})", chosen.highlight) if chosen else None
    return _hex_alpha(m.group(1))[0] if m else None


#: A style's first shadow: its x and y offsets, blur and colour. The first is the one that is
#: the look; Gold title's second is only depth.
_FIRST_SHADOW = re.compile(
    rf"\s*(-?[\d.]+(?:em|px)?)\s+(-?[\d.]+(?:em|px)?)\s+([\d.]+)(?:em|px)?\s+({_COLOUR})"
)


def _shadow_css(shadow: str | None, blur: float | None = None, base: str = "") -> str:
    """A shadow in the creator's colour, blurred by `blur` em of the text's size, or nothing.
    `"none"` takes the style's own shadow or glow off.

    `base` is the style's own CSS. Where the style has a shadow or glow, it is recoloured and
    reblurred in place: its offsets and its strength stay, and so does any shadow after it —
    Soft glow is still a glow, Gold title keeps its depth. Replacing it outright turned every
    glow into a drop shadow below the words. Only a style with none gets a drop shadow made.
    """
    if shadow == NONE:
        return "text-shadow:none;"
    if not shadow or not _HEX.fullmatch(shadow):
        return ""
    rules = dict(
        (k.strip(), v.strip())
        for k, _, v in (rule.partition(":") for rule in base.split(";"))
        if v.strip()
    )
    own = rules.get("text-shadow", "")
    if m := _FIRST_SHADOW.match(own):
        b = min(1.0, max(0.0, float(blur))) if blur is not None else float(m.group(3))
        r, g, bl = (int(shadow[i : i + 2], 16) for i in (1, 3, 5))
        #: The glow's own strength: a new colour, not a harder shadow.
        alpha = _hex_alpha(m.group(4))[1]
        rest = own[m.end() :]
        return (
            f"text-shadow:{m.group(1)} {m.group(2)} {b:.2f}em rgba({r},{g},{bl},{alpha:.2f}){rest};"
        )
    b = min(1.0, max(0.0, float(blur))) if blur is not None else SHADOW_BLUR
    return f"text-shadow:0 .06em {b:.2f}em {shadow};"


#: A second outline's thickness when only its colour is set, and the range a creator may set:
#: how far it reaches past the first outline, in em of the text's size.
RING_WIDTH = 0.08
RING_MIN, RING_MAX = 0.02, 0.3


def _ring_css(
    ring: str | None,
    width: float | None,
    stroke: str | None,
    stroke_width: float | None,
    base: str,
) -> str:
    """A second outline, outside the first — the fansub look of a thin colour inside a thick
    white — or nothing.

    CSS gives text one outline. The second is a copy of the words drawn behind them
    (`::before`, from each unit's `data-t`), outlined wider by twice `width` so the band past
    the first outline is `width` wide. Set here as custom properties the page's own rule
    reads, so the renderer and the editor preview draw it with the same rule. A ring of
    shadows was tried first: Chromium paints text shadows over the outline, so the second
    colour covered the first instead of sitting outside it.
    """
    if not ring or not _HEX.fullmatch(ring):
        return ""
    if stroke == NONE:
        first = 0.0
    elif stroke_width:
        first = min(STROKE_MAX, max(STROKE_MIN, float(stroke_width)))
    elif (own := style_defaults(base)["stroke_width"]) is not None:
        first = own
    else:
        first = STROKE_WIDTH if stroke else 0.0
    w = min(RING_MAX, max(RING_MIN, float(width))) if width else RING_WIDTH
    return f"--ring-d:block;--ring-c:{ring};--ring-w:{first + 2 * w:.3f}em;"


#: A text layer's copy of its words, drawn behind them and outlined in the second outline's
#: colour. Hidden until `_ring_css` sets `--ring-d`. Its own `isolation` keeps the copy above
#: the plate and below the words; the shadow is the words' alone, so a glow is not drawn twice.
#:
#: Captions do not use this: see `.cap>.ring` in `_PAGE_CSS`.
_RING_RULE = (
    "{sel}{{isolation:isolate}}"
    "{sel}::before{{content:attr(data-t);display:var(--ring-d,none);position:absolute;"
    "inset:0;z-index:-1;pointer-events:none;color:var(--ring-c);text-shadow:none;"
    "-webkit-text-stroke:var(--ring-w) var(--ring-c);paint-order:stroke fill}}"
)


#: How wide a caption may run before it wraps, as a share of the frame's width, and where its
#: middle sits. 0.84 centred is the 8% margin each side captions always had; the creator
#: changes both by resizing and dragging the caption's box on the preview.
CAPTION_WIDTH = 0.84
CAPTION_WIDTH_MIN = 0.3
CAPTION_WIDTH_MAX = 0.96
CAPTION_X = 0.5

#: The caption page's rules, scoped to `.cappage` so the same text can be dropped into the
#: editor — which draws its preview from exactly these rules (`GET /caption-layout`), at
#: export size, so the preview breaks lines where the render does.
_PAGE_CSS = """.cappage{{width:{w}px;height:{h}px;display:flex;align-items:flex-end;
justify-content:center;padding:0 {right}px {bottom}px {left}px;box-sizing:border-box;
font-family:{family};-webkit-font-smoothing:antialiased}}
.cappage .stack{{display:flex;flex-direction:column;align-items:center;gap:{stack_gap}px;
max-width:100%}}
.cappage .cap{{max-width:100%;text-align:center;font-size:{size}px;line-height:{lh};
letter-spacing:{tracking}em;text-wrap:balance;font-synthesis-weight:none;{style}}}
.cappage .cap.sub{{font-size:{sub_size}px;opacity:.88}}
.cappage .w{{display:inline-block;margin:0 {gap};position:relative;top:{shift}em}}
.cappage .run{{display:inline-block;max-width:100%}}
.cappage .on{{{highlight}}}
.cappage .cap:not(.sub){{display:grid}}
.cappage .cap>.ln{{grid-area:1/1}}
.cappage .cap>.ring{{display:var(--ring-d,none);color:var(--ring-c);text-shadow:none;
-webkit-text-stroke:var(--ring-w) var(--ring-c);paint-order:stroke fill}}
.cappage .cap>.ln:last-child{{-webkit-text-stroke:0!important;text-shadow:none!important}}"""

#: A secondary track is smaller and quieter: it is a translation of the line above, and
#: drawing both at full weight makes neither the one being read. The primary's words are all
#: drawn in the style's own colour; only the spoken one changes (`.on`).
_PAGE = """<!doctype html><meta charset="utf-8">
<style>html,body{{margin:0;padding:0;background:transparent}}{css}</style>
<div class="cappage">{html}</div>"""


@dataclass(frozen=True, slots=True)
class CaptionPage:
    """The caption page for one export size and look: its rules, and how its units join."""

    css: str
    joiner: str


def caption_page(
    width: int,
    height: int,
    *,
    style: str = DEFAULT_STYLE,
    language: str = "en",
    bottom: float = 0.16,
    scale: float = 1.0,
    typeface: str = "sans",
    color: str | None = None,
    bold: bool = False,
    italic: bool = False,
    background: str | None = None,
    background_opacity: float | None = None,
    shadow: str | None = None,
    shadow_blur: float | None = None,
    stroke: str | None = None,
    stroke_width: float | None = None,
    ring: str | None = None,
    ring_width: float | None = None,
    highlight: str | None = None,
    box: float = CAPTION_WIDTH,
    x: float = CAPTION_X,
) -> CaptionPage:
    """The rules a caption is drawn with — by the renderer, and by the editor's preview.

    Typography comes from the language pack: the face, the line height, the tracking, and
    whether units are separated by a space, all properties of the writing system.

    Sized from the frame's SHORT edge, which does not change when the same content is
    reframed — so a caption stays the same physical size across every export.

    `color`, `bold`, `italic`, `stroke` and `stroke_width` override the style's own text
    colour, weight, slant and outline, the way a text layer's do. Only the words: the plate
    stays the style's unless `background` replaces it, and so does the spoken word's
    highlight, which is how it is still found in a line drawn in the creator's colour.
    `shadow` replaces the style's own shadow or glow. `ring` adds a second outline outside the
    first (`_ring_css`), and `highlight` colours the spoken word over the style's own.

    `box` is how wide the caption may run before it wraps, as a share of the frame's width,
    and `x` where its middle sits, as a share from the left — the box the creator drags and
    resizes on the preview. A box that would run off an edge is moved back inside the frame,
    so a caption can never be cut by it.
    """
    chosen = STYLES.get(style, STYLES[DEFAULT_STYLE])
    #: After the style's rules in the same block, so they win. A colour is checked here as
    #: well as at the API — it is written into a stylesheet.
    own = (
        (f"color:{color};" if color and _HEX.fullmatch(color) else "")
        + ("font-weight:900;" if bold else "")
        + ("font-style:italic;" if italic else "")
        + _stroke_css(stroke, stroke_width)
        + _plate_css(background, background_opacity, chosen.base)
        + _shadow_css(shadow, shadow_blur, chosen.base)
        + _ring_css(ring, ring_width, stroke, stroke_width, chosen.base)
    )
    type_ = get_pack(language).typography
    size = max(12, round(min(width, height) * 0.05 * scale))
    left, right = _sides(width, box, x)
    css = _PAGE_CSS.format(
        w=width,
        h=height,
        left=left,
        right=right,
        bottom=round(height * bottom),
        family=_family(language, typeface),
        size=size,
        sub_size=round(size * 0.72),
        stack_gap=round(size * 0.22),
        lh=type_.line_height,
        tracking=type_.letter_spacing_em,
        # Continuous scripts get no inter-unit margin: `inline-block` with a margin draws a
        # visible gap between syllables that should touch.
        gap=".12em" if type_.space_between_units else "0",
        #: The words onto the middle of the line — and of the plate. See `ink_shift`.
        shift=fonts.ink_shift(language, typeface),
        style=chosen.base + (";" + own if own else ""),
        #: The creator's colour for the spoken word, after the style's own highlight so it wins.
        highlight=chosen.highlight
        + (f";color:{highlight}" if highlight and _HEX.fullmatch(highlight) else ""),
    )
    return CaptionPage(css=css, joiner=" " if type_.space_between_units else "")


def _sides(width: int, box: float, x: float) -> tuple[int, int]:
    """The page's left and right padding for a caption box `box` wide centred at `x`, both
    shares of `width` — moved back inside the frame where it would cross an edge."""
    box = min(CAPTION_WIDTH_MAX, max(CAPTION_WIDTH_MIN, float(box)))
    x = min(1.0, max(0.0, float(x)))
    left = min(1.0 - box, max(0.0, x - box / 2))
    return round(width * left), round(width * (1.0 - box - left))


#: How low and how high a caption's bottom may sit, as a share of the frame's height — the
#: range the editor drags it in.
BOTTOM_MIN, BOTTOM_MAX = 0.02, 0.85


def on_frame(pic_x: float, pic_bottom: float, rect: ffmpeg.Rect) -> tuple[float, float]:
    """A caption pinned to the picture, as `(x, bottom)` shares of this frame.

    The creator puts a caption on a spot of the picture — under a face, over the footage's own
    subtitles — and the picture sits elsewhere in every shape: letterboxed in 9:16, filling
    16:9, wherever its framing moved it. Kept as a share of the frame, the caption stayed put
    while the picture moved under it. `pic_x` and `pic_bottom` are shares of the picture (its
    middle, and up from its bottom edge); a spot off the frame is brought back to its edge.
    """
    x = rect.left + pic_x * rect.w
    bottom = 1.0 - (rect.top + (1.0 - pic_bottom) * rect.h)
    return min(1.0, max(0.0, x)), min(BOTTOM_MAX, max(BOTTOM_MIN, bottom))


#: How hard each cover blurs, as a blur region's strength (`ffmpeg.Blur`).
COVER_STRENGTH = {"soft": 20.0, "medium": 45.0, "hard": 90.0}
#: Lines of caption a cover is tall enough for, at least. One: two was twice the height of a
#: one-line caption, a band of blur over the picture with the words in its middle. A caption
#: that wraps takes the cover with it (`cover_box`'s `drawn`).
COVER_LINES = 1


def cover_size(width: int, height: int, *, language: str, scale: float) -> tuple[float, float]:
    """A cover's height, and how far below the caption's bottom it reaches, in pixels:
    `COVER_LINES` of this language at this size, with half a line's margin under and over."""
    size = max(12, round(min(width, height) * 0.05 * scale))
    return COVER_LINES * size * get_pack(language).typography.line_height + size, size * 0.5


def cover_box(
    width: int,
    height: int,
    *,
    cover: str,
    language: str = "en",
    bottom: float = 0.16,
    scale: float = 1.0,
    box: float = CAPTION_WIDTH,
    x: float = CAPTION_X,
    drawn: float = 0.0,
) -> dict[str, Any] | None:
    """Where the blur that hides the footage's own subtitles goes, as a blur region in shares
    of the frame — the caption box, sized and placed by the same rules as the caption
    (`caption_page`), so moving the captions moves it. One line tall at least, and taller
    when the video's tallest caption is (`drawn`, in pixels): a three-line caption must not
    stand half out of its own blur. None for no cover."""
    strength = COVER_STRENGTH.get(cover)
    if strength is None:
        return None
    tall, below = cover_size(width, height, language=language, scale=scale)
    tall = max(tall, drawn + 2 * below)
    left, right = _sides(width, box, x)
    low = height - round(height * bottom) + below
    top = max(0.0, low - tall)
    return {
        "x": left / width,
        "y": top / height,
        "w": (width - left - right) / width,
        "h": (min(float(height), low) - top) / height,
        "shape": "rounded",
        "strength": strength,
    }


def caption_html(line: Line, lit: int, joiner: str, typeface: str = "sans") -> str:
    """One caption state: which unit is lit (-1: none — a still caption), as page markup.

    A script written in runs (Burmese, Thai: no joiner) has each phrase — the units between
    the writer's spaces — held in one box, so a line breaks at a space and not between two
    syllables of a word: every unit is its own box, and a box boundary is somewhere a line may
    break, which split "လေယာဉ်" and "၂၀၀၀" across lines. A phrase wider than the whole line
    still breaks inside, rather than running off the frame.
    """
    steps = line.words or [(line.text, 0)]
    runs = not joiner and len(steps) > 1
    html = "".join(
        (
            "<br>" * line.breaks[j]
            if j in line.breaks
            else (joiner or (" " if j in line.spaces else ""))
            if j
            else ""
        )
        + (
            '<span class="run">'
            if runs and (j == 0 or j in line.breaks or j in line.spaces)
            else ""
        )
        + f'<span class="w{" on" if j == lit else ""}">{_escape(w)}</span>'
        + (
            "</span>"
            if runs and (j + 1 == len(steps) or j + 1 in line.breaks or j + 1 in line.spaces)
            else ""
        )
        for j, (w, _) in enumerate(steps)
    )
    # Secondary tracks under the primary, each in its own script's face and line-height. A
    # Burmese gloss under an English caption needs the Myanmar font and the taller box
    # whatever the primary is set in.
    subs = "".join(
        f'<div class="cap sub" style="font-family:{_family(code, typeface)};'
        f'line-height:{get_pack(code).typography.line_height}">'
        f"{_escape(_tidied(code, text)).replace(chr(10), '<br>')}</div>"
        for code, text in line.also
        if text.strip()
    )
    still = " still" if lit < 0 else ""
    #: The line three times, in one grid cell: a copy that draws the second outline when there
    #: is one (`_ring_css`), a copy that draws the style's own outline and shadow, and the
    #: words' fill alone on top. Whole copies of the line rather than one per unit, so every
    #: unit's outlines are painted before any unit's words — per unit, a syllable's outline
    #: covered the letters of the one before it, and Burmese syllables touch: Violet halo's
    #: thick white edge ate into the violet of the syllable beside it.
    return (
        f'<div class="stack{still}"><div class="cap">'
        f'<div class="ln ring" aria-hidden="true">{html}</div>'
        f'<div class="ln edge" aria-hidden="true">{html}</div><div class="ln">{html}</div>'
        f"</div>{subs}</div>"
    )


def _tidied(language: str, text: str) -> str:
    """A secondary track's text in its script's storage order, line by line — as the primary's
    is, so Burmese typed in visual order is drawn right under a caption too. Text the pack
    refuses (Zawgyi) is drawn as it came rather than failing the render."""
    pack = get_pack(language)
    try:
        return "\n".join(pack.normalize(part) for part in text.strip().split("\n"))
    except ValueError:
        return text.strip()


def _family(language: str, typeface: str = "sans") -> str:
    """A language's font stack as a CSS value — its own faces, then every other script's, so a
    mixed line draws each character in a real face. The editor uses the same stack."""
    return ",".join(f"'{f}'" if " " in f else f for f in fonts.stack(language, typeface))


def _css_stack(families: list[str]) -> str:
    """A family list as a CSS value, quoting the names that need it."""
    return ",".join(f"'{f}'" if " " in f else f for f in families)


def family_css(language: str, typeface: str = "sans") -> str:
    """A language's caption font stack, as the CSS the editor's preview uses too."""
    return _family(language, typeface)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _attr(text: str) -> str:
    """Text for a double-quoted attribute: escaped as text, and its quotes too."""
    return _escape(text).replace('"', "&quot;")


async def _shot(page: Any, png: Path) -> None:
    """Screenshot the page, once more if Chromium refuses the first time.

    `Page.captureScreenshot` fails now and then with "Unable to capture screenshot" on a page
    that shoots fine a moment later. Nothing retried it, so one refusal out of hundreds of
    states failed the whole export.
    """
    from playwright.async_api import Error

    try:
        await page.screenshot(path=str(png), omit_background=True)
    except Error:
        log.warning("captions.screenshot_retry", png=png.name)
        await asyncio.sleep(0.5)
        await page.screenshot(path=str(png), omit_background=True)


async def rasterize(
    lines: list[Line],
    out_dir: Path,
    *,
    width: int,
    height: int,
    style: str = DEFAULT_STYLE,
    language: str = "en",
    bottom: float = 0.16,
    scale: float = 1.0,
    karaoke: bool = True,
    typeface: str = "sans",
    color: str | None = None,
    bold: bool = False,
    italic: bool = False,
    background: str | None = None,
    background_opacity: float | None = None,
    shadow: str | None = None,
    shadow_blur: float | None = None,
    stroke: str | None = None,
    stroke_width: float | None = None,
    ring: str | None = None,
    ring_width: float | None = None,
    highlight: str | None = None,
    box: float = CAPTION_WIDTH,
    x: float = CAPTION_X,
    on_progress: Callable[[float], Awaitable[None]] | None = None,
) -> list[CaptionState]:
    """Render every caption state to a transparent PNG.

    One state per highlighted unit: the picture only changes when the highlight moves, so
    that is the only time a new image is needed.

    `karaoke=False` draws each line once, whole and unhighlighted, and holds it for the line's
    duration. Not every video wants the word-by-word treatment — it is the convention on
    short-form, and it is a distraction on a documentary or anything a viewer is reading
    rather than skimming. It is also far cheaper: a forty-word line is one image instead of
    forty, and one entry in the overlay graph instead of forty.

    Typography comes from the language pack, not from a default argument. The face, the line
    height, the tracking and — most importantly — whether units are separated by a space are
    all properties of the writing system. The stack used to be a hardcoded default listing
    Myanmar and Thai faces it never actually selected, and units were always joined with a
    space, which in a continuously-written script inserts word breaks the language does not
    have.
    """
    from playwright.async_api import async_playwright

    # Before the browser starts, not after a hundred stills have been drawn as empty boxes.
    # Every language on screen, not just the primary: a bilingual caption whose second track
    # has no face draws that track as boxes while the first looks perfect.
    for code in {language, *(c for line in lines for c, _ in line.also)}:
        fonts.require(code, typeface)

    page_rules = caption_page(
        width,
        height,
        style=style,
        language=language,
        bottom=bottom,
        scale=scale,
        typeface=typeface,
        color=color,
        bold=bold,
        italic=italic,
        background=background,
        background_opacity=background_opacity,
        shadow=shadow,
        shadow_blur=shadow_blur,
        stroke=stroke,
        stroke_width=stroke_width,
        ring=ring,
        ring_width=ring_width,
        highlight=highlight,
        box=box,
        x=x,
    )
    states: list[CaptionState] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--force-color-profile=srgb"], env=fonts.env())
        page = await browser.new_page(viewport={"width": width, "height": height})

        for li, line in enumerate(lines):
            steps = line.words or [(line.text, 0)]
            #: Each state as (which unit is lit, when it appears, when it goes).
            #:
            #: Spelled out rather than derived from the loop index, because the static case has
            #: no index to derive from: a sentinel of -1 fed straight back into the "where does
            #: the next unit start" lookup, which answered *the first one* — so a still caption
            #: was on screen for the 60ms floor and gone. It flashed, and nothing failed.
            if karaoke:
                plan = [
                    (
                        wi,
                        line.start_ms + offset,
                        line.start_ms + steps[wi + 1][1] if wi + 1 < len(steps) else line.end_ms,
                    )
                    for wi, (_, offset) in enumerate(steps)
                ]
            else:
                #: One picture, nothing lit, held for the whole line.
                plan = [(-1, line.start_ms, line.end_ms)]

            for si, (wi, start, end) in enumerate(plan):
                await page.set_content(
                    _PAGE.format(
                        css=page_rules.css,
                        html=caption_html(line, wi, page_rules.joiner, typeface),
                    )
                )
                # Fonts must be present before the shot or the first frames render in a
                # fallback face — the exact failure this whole approach exists to avoid.
                await page.evaluate("document.fonts.ready")

                png = out_dir / f"cap-{li:03d}-{si:03d}.png"
                await _shot(page, png)
                #: Measured once a line: lighting a word does not change its size.
                if si == 0:
                    tall = float(
                        await page.evaluate(
                            "(document.querySelector('.cappage .stack')"
                            " || document.querySelector('.cappage .cap'))"
                            "?.getBoundingClientRect().height || 0"
                        )
                    )

                states.append(
                    CaptionState(png=png, start_ms=start, end_ms=max(end, start + 60), tall=tall)
                )

            if on_progress is not None:
                await on_progress((li + 1) / len(lines))

        await browser.close()

    log.info("captions.rasterize", lines=len(lines), states=len(states))
    return states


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


def overlay_filter(
    states: list[CaptionState],
    work: Path,
    size: tuple[int, int],
    *,
    fps: int = 30,
    base: str = "",
    watermark: Path | None = None,
    layers: list[CaptionState] | None = None,
    span_ms: int | None = None,
    cover: dict[str, Any] | None = None,
) -> tuple[list[str], str]:
    """Build the ffmpeg inputs and filter graph that burn the captions in.

    **One overlay, fed by a timed sequence** — not one overlay per caption.

    The obvious construction gives each still its own input and its own `overlay` gated with
    `enable='between(t,...)'`, and it is what this did. It is also O(n) filters: every frame of
    the video is pushed through every overlay in the chain, whether or not that caption is
    showing. Measured on a real track of 554 stills over a 200-second video, that chain costs
    32.3s against 15.1s for the version below — and the gap widens with the caption count,
    because one side grows and the other does not. A half-hour video runs to thousands of
    stills, where the chained form stops being slow and starts being unusable.

    Instead the stills are handed to the concat demuxer as a *video track* with a duration per
    frame, and composited in a single overlay.

    The track is NOT resampled to the video's frame rate. Overlay already holds a still until
    the next one arrives, and an `fps` filter here turned each full-frame still into thirty
    copies a second that ffmpeg queued far ahead of the video: on a 7:24 video the compose
    reached 5 GB and was still climbing when it took the machine's memory with it. Kept in
    `yuva420p` rather than `rgba` for the same reason — the format the overlay works in, at
    under two thirds of the size. Measured on 30s of real footage: 2.5 GB down to under 1 GB.

    Gaps between captions are filled with a transparent still, because concat plays its
    entries back to back and cannot leave a hole.

    `base` is filtering applied to the video before the captions land — scaling and cropping to
    the export shape. Doing it here rather than in an earlier pass is what lets a subtitling
    render encode once instead of twice.

    `layers` are the project's text layers (`rasterize_layers`), timed the same way captions
    are and laid as a second track under them: one overlay however many layers there are.

    Input order is fixed whatever is present — video 0, then the caption track, then the
    layer, then the mark — and each stage reads the index it was actually given.
    """
    if not states and not layers:
        # No captions. Still a graph when there is reframing or a mark to apply — otherwise a
        # video with no cues would stream-copy straight through and come out in the source's
        # shape, unbranded.
        if not base and not watermark:
            return [], ""
        head = f"[0:v]{base}[plain]" if base else "[0:v]null[plain]"
        brand, tail = _brand("[plain]", watermark, size, 1)
        return brand, f"{head};{tail}" if tail else f"{head.replace('[plain]', '[vout]')}"

    inputs: list[str] = []
    parts: list[str] = []
    label = "[0:v]"
    stream = 1
    if base:
        parts.append(f"[0:v]{base}[base]")
        label = "[base]"
    #: The footage's own subtitles, blurred out under where ours go — on the framed picture,
    #: so it sits exactly behind the caption box whatever the source's shape.
    hidden = ffmpeg.Blur.of(cover) if cover and states else None
    if hidden is not None:
        parts.append(f"{label}{ffmpeg.blur_chain([hidden], size[0], size[1])}")
        label = "[fbo]"

    cap_stream: int | None = None
    if states:
        #: Padded to the end too, or the last caption stays up after its line is over.
        listing = _track(states, work, size, fps, until_ms=span_ms)
        inputs += ["-f", "concat", "-safe", "0", "-i", str(listing)]
        cap_stream = stream
        stream += 1

    if layers:
        #: Padded to the end of the video: overlay holds a track's last frame once it runs
        #: out, so a layer that ends early would otherwise stay on screen to the end.
        listing = _track(layers, work, size, fps, name="layers", until_ms=span_ms)
        inputs += ["-f", "concat", "-safe", "0", "-i", str(listing)]
        # Under the captions: text layers are furniture, a caption is the thing being read.
        parts.append(
            f"[{stream}:v]format=yuva420p[lyr];{label}[lyr]overlay=0:0:shortest=0[layered]"
        )
        label = "[layered]"
        stream += 1

    out = "[vout]" if watermark is None else "[capped]"
    if cap_stream is not None:
        parts.append(
            f"[{cap_stream}:v]format=yuva420p[cap];{label}[cap]overlay=0:0:shortest=0{out}"
        )
    else:
        # The layer was the last thing drawn; it is what the mark (or the output) reads.
        parts[-1] = parts[-1].removesuffix("[layered]") + out

    mark_inputs, mark = _brand("[capped]", watermark, size, stream)
    graph = ";".join(parts) + (f";{mark}" if mark else "")
    return inputs + mark_inputs, graph


def _track(
    states: list[CaptionState],
    work: Path,
    size: tuple[int, int],
    fps: int,
    name: str = "captions",
    until_ms: int | None = None,
) -> Path:
    """Lay timed stills end to end as a concat listing, with the gaps filled transparent."""
    blank = work / "cap-blank.png"
    if not blank.exists():
        blank.write_bytes(_transparent(*size))
    #: The stills laid end to end with the gaps filled, which is the only shape concat accepts.
    rows: list[tuple[Path, float]] = []
    at = 0
    for state in sorted(states, key=lambda x: x.start_ms):
        if state.start_ms > at:
            rows.append((blank, (state.start_ms - at) / 1000))
        rows.append((state.png, max(1 / fps, (state.end_ms - state.start_ms) / 1000)))
        at = max(at, state.end_ms)
    if until_ms is not None and until_ms > at:
        rows.append((blank, (until_ms - at) / 1000))
    listing = work / f"{name}.txt"
    listing.write_text(
        "".join(f"file '{png.resolve()}'\nduration {secs:.6f}\n" for png, secs in rows)
        # The concat demuxer drops the final entry's duration, so the last file is named twice:
        # once with its length, once to be the frame that ends the track.
        + f"file '{rows[-1][0].resolve()}'\n"
    )
    return listing


#: The mark's size and place, as shares of the frame's short edge — the Identity kit's
#: preview, which draws it in a 270 px frame: Lumina's mark 54 px wide (orb and word) and 12 px
#: in from the corner; a creator's own logo 20 px tall, at most 64 px wide.
MARK_WIDTH = 0.208
LOGO_HEIGHT = 0.074
LOGO_MAX_WIDTH = 0.237
MARK_INSET = 0.042


def _brand(
    label: str, logo: Path | None, size: tuple[int, int], stream: int
) -> tuple[list[str], str]:
    """The mark in the corner, if there is one: bottom right, as every export has it.

    Sized from the frame's *short* edge for the same reason the caption is: it is the dimension
    that does not change when one video is exported in three shapes, so the mark stays the same
    physical size on all of them instead of shrinking on the wide one. Lumina's own mark and a
    creator's logo are each sized as the Identity kit shows them, so what is previewed there is
    what every video carries.
    """
    if logo is None:
        return [], ""
    #: `stream` because the logo's input index depends on what came before it: the video is
    #: always 0, the caption track is 1 when there is one, and the mark follows. Hardcoding it
    #: put the mark on input 2 even when nothing occupied input 1, and ffmpeg then read the
    #: caption track's slot as the logo.
    short = min(size)
    inset = round(short * MARK_INSET)
    if logo.name == MARK_FILE:
        fit = f"scale={round(short * MARK_WIDTH)}:-1"
    else:
        tall, wide = round(short * LOGO_HEIGHT), round(short * LOGO_MAX_WIDTH)
        fit = f"scale={wide}:{tall}:force_original_aspect_ratio=decrease"
    return (
        ["-i", str(logo)],
        f"[{stream}:v]{fit},format=rgba[mark];{label}[mark]overlay=W-w-{inset}:H-h-{inset}[vout]",
    )


def _transparent(width: int, height: int) -> bytes:
    """A fully transparent PNG, for the stretches with no caption on screen."""
    import struct
    import zlib

    raw = b"".join(b"\x00" + b"\x00\x00\x00\x00" * width for _ in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def word_timings(text: str, start_ms: int, duration_ms: int, pack: LanguagePack) -> Line:
    """Distribute a line's duration across its highlightable units.

    A stand-in for forced alignment. Weighting by length rather than splitting evenly matters
    even here: an even split visibly lags on long units, and the highlight drifting out of
    sync with the voice is the first thing anyone notices.

    The units come from the pack, not from `str.split`. Splitting on whitespace is invariant
    1's exact failure: Burmese and Thai are written continuously, so a whole caption is one
    "word" and the highlight never moves at all.
    """
    #: Line by line, because `normalize` folds every run of whitespace — newlines included —
    #: into one space, and a break the creator typed is a decision about how the caption looks,
    #: not whitespace to tidy. Each line is normalized and tokenized on its own, and where the
    #: next line starts is remembered as a break before that unit.
    units: list[str] = []
    breaks: dict[int, int] = {}
    spaces: set[int] = set()
    newlines = 0
    for i, raw in enumerate(text.split("\n")):
        newlines += 1 if i else 0
        norm = pack.normalize(raw)
        #: Each unit as written, and whether the text had a space before it — found by walking
        #: the line, since a tokenizer may hang the space on a unit ("လား ") or drop it.
        found: list[tuple[str, bool]] = []
        pos, spaced = 0, False
        for token in pack.tokenize(norm):
            core = token.text.strip()
            if not core:
                spaced = True
                continue
            at = norm.find(core, pos)
            if at < 0:
                at = pos
            if at > pos and not norm[pos:at].strip():
                spaced = True
            found.append((core, spaced and bool(found)))
            pos, spaced = at + len(core), False
        if not found:
            continue
        #: Before the first unit there is nothing to break from; a blank line in between is
        #: two breaks, and kept.
        if units:
            breaks[len(units)] = newlines
        for unit, before in found:
            if before:
                spaces.add(len(units))
            units.append(unit)
        newlines = 0
    if not units:
        return Line(text=text, start_ms=start_ms, end_ms=start_ms + duration_ms, words=[])

    total = sum(len(u) for u in units)
    timed: list[tuple[str, int]] = []
    offset = 0
    for u in units:
        timed.append((u, offset))
        offset += round(duration_ms * (len(u) / total))
    return Line(
        text=text,
        start_ms=start_ms,
        end_ms=start_ms + duration_ms,
        words=timed,
        breaks=breaks,
        spaces=frozenset(spaces),
    )
