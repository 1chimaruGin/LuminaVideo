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

import re
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import structlog

from lumina.execution.compose import fonts
from lumina.intelligence.languages import LanguagePack, get_pack

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class CaptionState:
    """One rendered still of a caption, and when it is on screen."""

    png: Path
    start_ms: int
    end_ms: int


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
#: Each style carries its own highlight, and the highlight works by *dimming the other words*
#: rather than colouring the current one.
#:
#: That inversion is what makes it robust. A single global highlight colour cannot work — the
#: spoken word is the one thing a viewer must be able to find, and "amber" is the right answer
#: on a dark plate and completely invisible on an amber pill, which is exactly the bug this
#: replaced. Contrast against the plate is a property of the plate; opacity is not, so leaning
#: on opacity means a new style cannot silently erase its own highlight.
@dataclass(frozen=True, slots=True)
class Style:
    base: str
    #: Applied to the word currently being spoken, on top of `base`.
    highlight: str


STYLES: dict[str, Style] = {
    "pop": Style(
        base=(
            "background:#ffc36b;color:#1d1204;padding:.28em .5em;border-radius:.22em;"
            "font-weight:800;letter-spacing:-.01em"
        ),
        # Darkening rather than colouring: the plate is already the accent, so the spoken
        # word is picked out by weight and depth instead of by hue.
        highlight="color:#0b0600",
    ),
    "line": Style(
        base=(
            "background:rgba(8,10,20,.82);color:#fff;padding:.26em .5em;border-radius:.16em;"
            "font-weight:650"
        ),
        highlight="color:#ffc36b",
    ),
    "glow": Style(
        base="color:#fff;font-weight:700;text-shadow:0 0 .5em rgba(150,200,255,.95)",
        highlight="color:#ffc36b;text-shadow:0 0 .6em rgba(255,195,107,.95)",
    ),
    #: A hard outline instead of a plate. Reads on any footage without covering it, which is
    #: the case a filled plate handles badly — a plate over a face hides the face.
    "outline": Style(
        base=(
            "color:#fff;font-weight:800;letter-spacing:-.01em;"
            "-webkit-text-stroke:.055em #05070f;paint-order:stroke fill"
        ),
        highlight="color:#ffc36b",
    ),
    #: Documentary lower-third: quiet, wide, and clearly not trying to be a meme.
    "news": Style(
        base=(
            "background:rgba(6,8,16,.9);color:#f2f5ff;padding:.32em .7em;border-radius:0;"
            "border-left:.18em solid #ffc36b;font-weight:550;letter-spacing:.005em"
        ),
        highlight="color:#ffc36b",
    ),
    #: The karaoke look this style exists for: the spoken word gets the plate, not the line.
    #: Only meaningful with word timing, and it degrades to plain white when held static.
    "spot": Style(
        base="color:#fff;font-weight:800;letter-spacing:-.01em;text-shadow:0 .06em .3em #000",
        highlight=(
            "background:#ffc36b;color:#1d1204;padding:.1em .22em;border-radius:.18em;"
            "text-shadow:none"
        ),
    ),
    #: Amber words in a thin white outline, no plate — the look CapCut creators reach for
    #: on drama and story shorts. The outline is what lets bright text sit on any footage.
    "gold": Style(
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
        base=(
            "background:rgba(248,248,245,.94);color:#14161c;padding:.28em .55em;"
            "border-radius:.22em;font-weight:700"
        ),
        highlight="color:#a4610d",
    ),
}

_HEX = re.compile(r"#[0-9a-fA-F]{6}")


#: An outline, plate or shadow turned off, rather than left as the style's own (`None`).
NONE = "none"

#: Outline thickness the outlined styles use, and the range a creator may set, in em of the
#: text's own size — so an outline keeps its weight at every caption size and export shape.
STROKE_WIDTH = 0.055
STROKE_MIN, STROKE_MAX = 0.02, 0.2


def _stroke_css(stroke: str | None, width: float | None = None) -> str:
    """An outline in the creator's colour and thickness, or nothing. Shared by captions and
    text layers so the two outline the same way. Checked here as well as at the API — it is
    written into a stylesheet.

    A thickness alone thickens the style's own outline (Outline, Gold outline) and does
    nothing on a style without one; with a colour, it is that colour's outline. `"none"` takes
    the style's own outline off — CapCut's crossed-out swatch.
    """
    if stroke == NONE:
        return "-webkit-text-stroke:0;"
    w = min(STROKE_MAX, max(STROKE_MIN, float(width))) if width else None
    if stroke and _HEX.fullmatch(stroke):
        return f"-webkit-text-stroke:{w or STROKE_WIDTH:.3f}em {stroke};paint-order:stroke fill;"
    return f"-webkit-text-stroke-width:{w:.3f}em;" if w else ""


#: A background's opacity and a shadow's blur when only the colour is set — the plate and the
#: drop shadow CapCut starts from.
PLATE_OPACITY = 0.8
SHADOW_BLUR = 0.25


def _plate_css(background: str | None, opacity: float | None = None) -> str:
    """A plate behind the words in the creator's colour, replacing the style's own, or
    nothing. Opacity rather than an alpha colour so the swatch stays a plain colour.
    `"none"` takes the style's own plate off."""
    if background == NONE:
        # The plate and its edge — Lower third draws its accent bar as a border.
        return "background:none;border:0;"
    if not background or not _HEX.fullmatch(background):
        return ""
    a = min(1.0, max(0.0, float(opacity))) if opacity is not None else PLATE_OPACITY
    r, g, b = (int(background[i : i + 2], 16) for i in (1, 3, 5))
    return f"background:rgba({r},{g},{b},{a:.2f});padding:.22em .45em;border-radius:.18em;"


def _shadow_css(shadow: str | None, blur: float | None = None) -> str:
    """A drop shadow in the creator's colour, replacing the style's own (a glow included), or
    nothing. Offset down a little and blurred by `blur` em of the text's size. `"none"`
    takes the style's own shadow or glow off."""
    if shadow == NONE:
        return "text-shadow:none;"
    if not shadow or not _HEX.fullmatch(shadow):
        return ""
    b = min(1.0, max(0.0, float(blur))) if blur is not None else SHADOW_BLUR
    return f"text-shadow:0 .06em {b:.2f}em {shadow};"


#: How present the mark is. Legible on any footage, and not competing with the video: this is
#: a signature, not a badge.
MARK_OPACITY = 0.72

#: The caption page's rules, scoped to `.cappage` so the same text can be dropped into the
#: editor — which draws its preview from exactly these rules (`GET /caption-layout`), at
#: export size, so the preview breaks lines where the render does.
_PAGE_CSS = """.cappage{{width:{w}px;height:{h}px;display:flex;align-items:flex-end;
justify-content:center;padding:0 {pad}px {bottom}px;box-sizing:border-box;
font-family:{family};-webkit-font-smoothing:antialiased}}
.cappage .stack{{display:flex;flex-direction:column;align-items:center;gap:{stack_gap}px;
max-width:100%}}
.cappage .cap{{max-width:100%;text-align:center;font-size:{size}px;line-height:{lh};
letter-spacing:{tracking}em;text-wrap:balance;{style}}}
.cappage .cap.sub{{font-size:{sub_size}px;opacity:.88}}
.cappage .w{{display:inline-block;margin:0 {gap};opacity:.42;position:relative;top:{shift}em}}
.cappage .on{{opacity:1;{highlight}}}
.cappage .still .w{{opacity:1}}"""

#: A secondary track is smaller and quieter: it is a translation of the line above, and
#: drawing both at full weight makes neither the one being read. Everything not being spoken
#: recedes — except in a still caption, which has no word being spoken, so nothing recedes:
#: dimming every word there drew a whole caption at 42% opacity.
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
    style: str = "pop",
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
    `shadow` replaces the style's own shadow or glow.
    """
    chosen = STYLES.get(style, STYLES["pop"])
    #: After the style's rules in the same block, so they win. A colour is checked here as
    #: well as at the API — it is written into a stylesheet.
    own = (
        (f"color:{color};" if color and _HEX.fullmatch(color) else "")
        + ("font-weight:900;" if bold else "")
        + ("font-style:italic;" if italic else "")
        + _stroke_css(stroke, stroke_width)
        + _plate_css(background, background_opacity)
        + _shadow_css(shadow, shadow_blur)
    )
    type_ = get_pack(language).typography
    size = max(12, round(min(width, height) * 0.05 * scale))
    css = _PAGE_CSS.format(
        w=width,
        h=height,
        pad=round(width * 0.08),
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
        shift=type_.serif_ink_shift if typeface == "serif" else type_.ink_shift,
        style=chosen.base + (";" + own if own else ""),
        highlight=chosen.highlight,
    )
    return CaptionPage(css=css, joiner=" " if type_.space_between_units else "")


def caption_html(line: Line, lit: int, joiner: str, typeface: str = "sans") -> str:
    """One caption state: which unit is lit (-1: none — a still caption), as page markup."""
    steps = line.words or [(line.text, 0)]
    html = "".join(
        (
            "<br>" * line.breaks[j]
            if j in line.breaks
            else (joiner or (" " if j in line.spaces else ""))
            if j
            else ""
        )
        + f'<span class="w{" on" if j == lit else ""}">{_escape(w)}</span>'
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
    return f'<div class="stack{still}"><div class="cap">{html}</div>{subs}</div>'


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


async def rasterize(
    lines: list[Line],
    out_dir: Path,
    *,
    width: int,
    height: int,
    style: str = "pop",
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
                await page.screenshot(path=str(png), omit_background=True)

                states.append(CaptionState(png=png, start_ms=start, end_ms=max(end, start + 60)))

        await browser.close()

    log.info("captions.rasterize", lines=len(lines), states=len(states))
    return states


#: Text layer looks: every caption style, plus the warm lit title creators put over a
#: letterboxed short. The caption styles are reused rather than copied so a text layer and a
#: caption in "pop" are the same pop. Served to the editor (`GET /projects/text-styles`), so the
#: preview draws with exactly this CSS.
LAYER_STYLES: dict[str, tuple[str, str]] = {
    "title": (
        "Gold title",
        "color:#ffc36b;font-weight:800;"
        "text-shadow:0 0 .32em rgba(255,150,40,.55),0 .05em .18em rgba(0,0,0,.85)",
    ),
    "pop": ("Bold pop", STYLES["pop"].base),
    "line": ("Clean line", STYLES["line"].base),
    "glow": ("Soft glow", STYLES["glow"].base),
    "outline": ("Outline", STYLES["outline"].base),
    "news": ("Lower third", STYLES["news"].base),
    "spot": ("Shadow", STYLES["spot"].base),
    "paper": ("Paper", STYLES["paper"].base),
    "gold": ("Gold outline", STYLES["gold"].base),
}

#: A layer's size at 1x, as a share of the frame's short edge — the caption's own rule, so a
#: layer keeps its physical size across all three exports.
LAYER_SIZE = 0.05

_LAYER_PAGE = """<!doctype html><meta charset="utf-8">
<style>
  html,body{{margin:0;padding:0;background:transparent}}
  body{{width:{w}px;height:{h}px;position:relative;-webkit-font-smoothing:antialiased}}
  .t{{position:absolute;max-width:{wrap}px;width:max-content;transform:translate(-50%,-50%);
      text-align:center;text-wrap:balance;white-space:pre-wrap;box-sizing:border-box}}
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
    extra += _plate_css(layer.background, layer.background_opacity)
    extra += _shadow_css(layer.shadow, layer.shadow_blur)
    return (
        f'<div class="t" style="{css};left:{layer.x * 100:.3f}%;top:{layer.y * 100:.3f}%;'
        f"font-size:{round(short * LAYER_SIZE * layer.size)}px;"
        f"font-family:{_css_stack(fonts.stack(layer.language, layer.typeface))};"
        f'line-height:{get_pack(layer.language).typography.line_height};{extra}">'
        f"{_escape(layer.text)}</div>"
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
                _LAYER_PAGE.format(w=width, h=height, wrap=round(width * 0.9), html=html)
            )
            await page.evaluate("document.fonts.ready")
            png = out_dir / f"layer-{i:03d}.png"
            await page.screenshot(path=str(png), omit_background=True)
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


def _brand(
    label: str, logo: Path | None, size: tuple[int, int], stream: int
) -> tuple[list[str], str]:
    """The mark in the corner, if there is one.

    Sized from the frame's *short* edge for the same reason the caption is: it is the dimension
    that does not change when one video is exported in three shapes, so the mark stays the same
    physical size on all of them instead of shrinking on the wide one.

    Bottom right, inset by a margin of its own width. Away from the caption, which sits at the
    bottom centre, and away from the corners every platform puts its own furniture in — a
    TikTok handle goes bottom-left, a YouTube timestamp bottom-right of the *player*, not of
    the frame.
    """
    if logo is None:
        return [], ""
    #: `stream` because the logo's input index depends on what came before it: the video is
    #: always 0, the caption track is 1 when there is one, and the mark follows. Hardcoding it
    #: put the mark on input 2 even when nothing occupied input 1, and ffmpeg then read the
    #: caption track's slot as the logo.
    short = min(size)
    width = max(48, round(short * 0.11))
    inset = round(short * 0.045)
    return (
        ["-i", str(logo)],
        f"[{stream}:v]scale={width}:-1,format=rgba,"
        f"colorchannelmixer=aa={MARK_OPACITY}[mark];"
        f"{label}[mark]overlay=W-w-{inset}:H-h-{inset}[vout]",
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
