"""One caption drawn as a page: its width and place on the frame, its typeface, its HTML, and
the cover behind it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from lumina.execution.compose import ffmpeg, fonts
from lumina.execution.compose.captions._shared import _escape, _shot
from lumina.execution.compose.captions.lines import CaptionState, Line
from lumina.execution.compose.captions.styles import (
    _HEX,
    DEFAULT_STYLE,
    STYLES,
    _plate_css,
    _ring_css,
    _shadow_css,
    _stroke_css,
)
from lumina.intelligence.languages import get_pack

log = structlog.get_logger(__name__)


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
    size = text_size(width, height, scale)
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
    size = text_size(width, height, scale)
    return COVER_LINES * size * get_pack(language).typography.line_height + size, size * 0.5


def text_size(width: int, height: int, scale: float = 1.0) -> int:
    """A caption's font size in pixels: 5% of the frame's short edge, times the creator's
    scale — the same physical size in every shape the content is framed in."""
    return max(12, round(min(width, height) * 0.05 * scale))


#: Room a plate takes inside the caption box, in em: the widest style's padding either side
#: and its edge (`bar`: .7em each side and an .18em border), so a row that fits fits in all.
PLATE_EM = 1.6


def row_chars(
    width: int, height: int, *, language: str, scale: float = 1.0, box: float = CAPTION_WIDTH
) -> int:
    """How many characters of `language` fit on one row of a caption at this size, in this
    box — counted as `seen` counts them — for captions split onto one row (`one_row`).

    From the box's width and the script's measured width per character (`row_em`), not the
    reading norm `line_chars`: a one-row piece of 30 Burmese characters wrapped onto two."""
    size = text_size(width, height, scale)
    box = min(CAPTION_WIDTH_MAX, max(CAPTION_WIDTH_MIN, float(box)))
    room = width * box - PLATE_EM * size
    return max(4, int(room / (size * get_pack(language).typography.row_em)))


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


def family_css(language: str, typeface: str = "sans") -> str:
    """A language's caption font stack, as the CSS the editor's preview uses too."""
    return _family(language, typeface)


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
