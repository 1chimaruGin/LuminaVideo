"""The caption looks: each style's CSS, and the stroke, plate, shadow and ring a creator can
change on it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote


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
