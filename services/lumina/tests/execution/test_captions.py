"""Caption rendering.

The word-by-word highlight is the thing users actually want from captions, and it has a
failure mode that no type checker and no unit test on the timings can catch: a highlight
colour that matches its own background renders the spoken word invisible. That happened —
`pop`'s pill is #ffc36b and the global highlight was also #ffc36b, so the word the viewer was
meant to be reading disappeared. These tests are about that class of bug.
"""

from __future__ import annotations

import dataclasses
import itertools
import re

import pytest

from lumina.execution.compose import captions as c
from lumina.execution.compose.ffmpeg import ASPECTS
from lumina.intelligence.languages import get_pack

_HEX = re.compile(r"#([0-9a-fA-F]{3,8})")
_RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def _declared(css: str, prop: str) -> str | None:
    """The value of one CSS declaration, or None if the style does not set it."""
    for part in css.split(";"):
        name, _, value = part.partition(":")
        if name.strip() == prop:
            return value.strip()
    return None


def _rgb(value: str | None) -> tuple[int, int, int] | None:
    """A colour as RGB, from either notation.

    Both are parsed rather than just hex, so a style written with `rgba()` is checked instead
    of silently skipped — a skip here would let exactly the bug this file exists for through.
    """
    if not value:
        return None
    if (m := _RGB.search(value)) is not None:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if (h := _HEX.search(value)) is not None:
        digits = h.group(1)
        if len(digits) in (3, 4):
            digits = "".join(ch * 2 for ch in digits[:3])
        return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))
    return None


def _distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    """Manhattan distance in RGB. Crude, and enough: this is a smoke alarm for "these two are
    the same colour", not a contrast-ratio calculation."""
    return sum(abs(x - y) for x, y in zip(a, b, strict=True))


@pytest.mark.parametrize("name", sorted(c.STYLES))
def test_no_style_draws_its_highlight_in_its_own_plate_colour(name: str) -> None:
    """The spoken word is the one thing a viewer must be able to find.

    This is the exact bug that shipped: `pop`'s pill is #ffc36b and the single global
    highlight was `color:#ffc36b`, so the highlighted word rendered amber on amber and
    vanished — while still taking up layout width, which made the pill look mysteriously
    too wide. A per-style highlight is only a fix if something checks the pairing.
    """
    style = c.STYLES[name]
    plate = _rgb(_declared(style.base, "background"))
    ink = _rgb(_declared(style.highlight, "color"))

    if plate is None or ink is None:
        # No opaque plate (glow draws on the video itself) or no colour-based highlight.
        # Those styles rely on the opacity dimming, which the next test covers.
        pytest.skip(f"{name} has no plate/ink pair to compare")

    assert _distance(plate, ink) > 90, (
        f"{name}: highlight rgb{ink} is too close to the plate rgb{plate} to be seen"
    )


@pytest.mark.parametrize("name", sorted(c.STYLES))
def test_every_style_dims_the_words_that_are_not_being_spoken(name: str) -> None:
    """Opacity, not hue, is what makes the highlight robust across palettes: contrast against
    the plate is a property of the plate, and a new style could silently erase a hue-based
    highlight the way `pop` did."""
    css = c.caption_page(1080, 1920, style=name).css
    assert ".cappage .w{" in css and "opacity:.42" in css, "the page must dim non-spoken words"
    assert c.STYLES[name].highlight, f"{name} has no highlight at all"


def test_a_still_caption_dims_nothing() -> None:
    """With no word being spoken there is nothing to recede: dimming every word drew a whole
    still caption at 42% opacity, grey where the preview was solid."""
    css = c.caption_page(1080, 1920, style="paper").css
    assert ".cappage .still .w{opacity:1}" in css
    line = c.word_timings("one two", 0, 1_000, get_pack("en"))
    assert 'class="stack still"' in c.caption_html(line, -1, " ")
    assert 'class="stack"' in c.caption_html(line, 0, " ")
    assert 'class="w on"' in c.caption_html(line, 1, " ")


def test_the_editor_gets_the_renderers_own_rules() -> None:
    """One page builder for both, so the preview cannot drift from the export: the size, the
    position and the typography all come from the same numbers."""
    page = c.caption_page(1080, 1920, style="pop", language="my", bottom=0.1, scale=0.7)
    assert "width:1080px;height:1920px" in page.css
    assert "0 86px 192px" in page.css, "side padding 8% of the width, bottom 10% of the height"
    assert "font-size:38px" in page.css, "5% of the short edge times 0.7"
    assert page.joiner == "", "Burmese is written without spaces between units"
    assert "Noto Sans Myanmar" in page.css


def test_the_chosen_typeface_sets_every_track() -> None:
    """A serif choice changes the primary track's face and a bilingual second track's too —
    otherwise the second line stays in sans under a serif first one."""
    page = c.caption_page(1080, 1920, style="pop", language="en", typeface="serif")
    assert "Noto Serif" in page.css
    assert "Noto Sans" not in page.css.split("font-family:", 1)[1].split(";", 1)[0]
    line = c.word_timings("hi", 0, 1_000, get_pack("en"))
    line = dataclasses.replace(line, also=[("my", "x")])
    assert "Noto Serif Myanmar" in c.caption_html(line, -1, " ", "serif")
    assert "Noto Sans Myanmar" in c.caption_html(line, -1, " ")


def test_a_chosen_colour_and_weight_override_the_style() -> None:
    """Like a text layer's: the words take the creator's colour and weight, after the style's
    own rules so they win — and the spoken word keeps the style's highlight."""
    plain = c.caption_page(1080, 1920, style="outline").css
    own = c.caption_page(1080, 1920, style="outline", color="#ff3366", bold=True).css
    cap = own.split(".cappage .cap{", 1)[1].split("}", 1)[0]
    assert cap.index("color:#ff3366") > cap.index("color:#fff"), "after the style's colour"
    assert "font-weight:900" in cap
    assert "color:#ff3366" not in plain
    assert own.split(".cappage .on{", 1)[1] == plain.split(".cappage .on{", 1)[1]
    junk = c.caption_page(1080, 1920, style="outline", color="red;}body{x:1").css
    assert "red;" not in junk, "only a #rrggbb colour reaches the stylesheet"


def test_the_words_are_moved_onto_the_middle_of_the_plate() -> None:
    """A face's line box is centred on its declared metrics, not on its letters: Noto Serif
    Myanmar sat a Burmese line 0.28em high in a plate with an empty band below. Each pack
    says how far to move its words, per face."""
    serif = c.caption_page(1080, 1920, style="line", language="my", typeface="serif").css
    sans = c.caption_page(1080, 1920, style="line", language="my").css
    latin = c.caption_page(1080, 1920, style="line", language="en").css
    assert "top:0.285em" in serif and "top:0.005em" in sans
    assert "top:-0.125em" in latin, "Latin sits low in its box and moves up"


def test_a_typed_break_survives_the_shared_markup() -> None:
    line = c.word_timings("one\ntwo", 0, 1_000, get_pack("en"))
    assert "one</span><br><span" in c.caption_html(line, -1, " ")


def test_word_timings_weights_by_length_rather_than_splitting_evenly() -> None:
    """An even split visibly lags on long words, and a highlight drifting out of sync with
    the voice is the first thing anyone notices."""
    line = c.word_timings("a extraordinarily b", 0, 3000, get_pack("en"))
    offsets = [off for _, off in line.words]
    assert offsets[0] == 0
    long_word = offsets[2] - offsets[1]
    short_word = offsets[1] - offsets[0]
    assert long_word > short_word * 3, "the long word gets proportionally more time"


def test_word_timings_survives_an_empty_line() -> None:
    line = c.word_timings("   ", 0, 2000, get_pack("en"))
    assert line.words == []
    assert line.end_ms == 2000


def test_overlay_filter_uses_one_overlay_however_many_captions(tmp_path) -> None:
    """One overlay, always.

    Giving each still its own `overlay` gated by `enable` is O(n) filters: every frame of the
    video is pushed through every overlay in the chain whether that caption is showing or not.
    Measured on a real track — 554 stills over 200 seconds — the chained form cost 32.3s
    against 15.1s for this one, and the gap widens with the caption count. A half-hour video
    runs to thousands of stills, where chaining stops being slow and becomes unusable.
    """
    states = [
        c.CaptionState(png=tmp_path / f"{i}.png", start_ms=i * 500, end_ms=(i + 1) * 500)
        for i in range(3)
    ]
    inputs, graph = c.overlay_filter(states, tmp_path, (1080, 1920))

    assert graph.count("overlay=") == 1
    assert inputs[:2] == ["-f", "concat"], "the stills arrive as one timed track"
    assert graph.endswith("[vout]"), "compose maps [vout]"


def test_overlay_filter_fills_the_gaps_between_captions(tmp_path) -> None:
    """Concat plays its entries back to back and cannot leave a hole, so the stretches with
    nothing on screen need a transparent still or every caption lands early."""
    states = [
        c.CaptionState(png=tmp_path / "a.png", start_ms=500, end_ms=1500),
        c.CaptionState(png=tmp_path / "b.png", start_ms=3000, end_ms=4000),
    ]
    c.overlay_filter(states, tmp_path, (64, 64))
    listing = (tmp_path / "captions.txt").read_text()

    assert listing.count("cap-blank.png") == 2, "before the first caption, and between the two"
    assert "duration 0.500000" in listing, "the silence before the first line"
    assert "duration 1.500000" in listing, "the gap between them"
    #: The demuxer drops the last entry's duration, so the final file is named twice.
    assert listing.rstrip().endswith("b.png'")


def test_overlay_filter_with_no_captions_and_no_reframe_is_empty(tmp_path) -> None:
    """Written as an early return because the ternary form binds to the second element and
    silently produces a tuple inside a tuple."""
    inputs, graph = c.overlay_filter([], tmp_path, (64, 64))
    assert inputs == [] and graph == ""


def test_overlay_filter_with_no_captions_still_reframes(tmp_path) -> None:
    """A video with no cues must still come out in the shape that was asked for — without a
    graph it would stream-copy straight through in the source's shape."""
    _, graph = c.overlay_filter([], tmp_path, (64, 64), base="scale=1080:1920")
    assert graph == "[0:v]scale=1080:1920[vout]"


@pytest.mark.anyio
async def test_rasterize_makes_one_png_per_state_with_transparency() -> None:
    """One state per highlighted word: the picture only changes when the highlight moves."""
    playwright = pytest.importorskip("playwright.async_api")
    assert playwright is not None

    import tempfile
    from pathlib import Path

    line = c.word_timings("Black holes are", 0, 2000, get_pack("en"))
    size = ASPECTS["9:16"]

    with tempfile.TemporaryDirectory() as tmp:
        states = await c.rasterize([line], Path(tmp), width=size.w, height=size.h, style="pop")
        assert len(states) == 3, "one state per word"
        assert all(s.png.is_file() and s.png.stat().st_size > 0 for s in states)
        # Transparent PNGs, or the overlay paints a black box over the video.
        assert all(s.png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for s in states)
        # Windows are ordered and non-overlapping.
        for a, b in itertools.pairwise(states):
            assert a.end_ms <= b.start_ms, "states must not overlap or two show at once"


def test_a_typed_line_break_is_kept_while_highlighting_still_steps_by_word() -> None:
    """Enter is a decision about how the caption looks. `normalize` folds newlines into spaces,
    so the line is split first — the units are unchanged, and the break is remembered."""
    line = c.word_timings("one two\nthree", 0, 1_000, get_pack("en"))
    assert [w for w, _ in line.words] == ["one", "two", "three"]
    assert line.breaks == {2: 1}
    assert c.word_timings("a\n\nb", 0, 1_000, get_pack("en")).breaks == {1: 2}, "a blank line"
    assert c.word_timings("\nedges\n", 0, 1_000, get_pack("en")).breaks == {}


@pytest.mark.anyio
async def test_a_typed_line_break_renders_as_a_second_line(tmp_path) -> None:
    """The same words, with and without Enter between them: the broken one is taller."""
    pytest.importorskip("playwright.async_api")
    import asyncio

    async def height(text: str, name: str) -> int:
        out = tmp_path / name
        out.mkdir()
        line = c.word_timings(text, 0, 1_000, get_pack("en"))
        states = await c.rasterize(
            [line], out, width=400, height=400, style="line", language="en", karaoke=False
        )
        # The drawn rows, read off the alpha channel: everything else is transparent.
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-v", "error", "-i", str(states[0].png), "-vf", "alphaextract",
            "-f", "rawvideo", "-pix_fmt", "gray", "-",
            stdout=asyncio.subprocess.PIPE,
        )  # fmt: skip
        alpha, _ = await proc.communicate()
        rows = [y for y in range(400) if any(alpha[y * 400 : (y + 1) * 400])]
        return rows[-1] - rows[0]

    one = await height("short words", "one")
    two = await height("short\nwords", "two")
    assert two > one * 1.6


@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("my", "နေကောင်းလား ဘာလုပ်နေလဲ"),
        ("th", "สวัสดีครับ วันนี้อากาศดี"),
        ("zh", "你好 世界"),
        ("en", "Hello there."),
    ],
)
def test_the_spaces_a_line_was_written_with_are_kept_on_the_video(code: str, text: str) -> None:
    """Burmese and Thai run their syllables together and still put a space between phrases;
    split into units to light one at a time and joined back with nothing, the caption lost
    those spaces — "နေကောင်းလားဘာလုပ်နေလဲ" — while every syllable stayed in place."""
    from lumina.execution.compose.captions import caption_html, word_timings
    from lumina.intelligence.languages import get_pack

    pack = get_pack(code)
    line = word_timings(text, 0, 2000, pack)
    joiner = " " if pack.typography.space_between_units else ""
    drawn = re.sub(r"<[^>]+>", "", caption_html(line, -1, joiner))
    assert drawn == text
    assert all(w == w.strip() for w, _ in line.words), "a space was left inside a unit"


def test_an_outline_colour_overrides_the_style_and_rejects_junk() -> None:
    """CapCut's "Stroke": the outline in the creator's colour, on any style."""
    own = c.caption_page(1080, 1920, style="outline", stroke="#ffffff").css
    assert "-webkit-text-stroke:0.055em #ffffff" in own
    assert "paint-order:stroke fill" in own
    # Written into a stylesheet, so anything that is not a colour never gets there.
    junk = c.caption_page(1080, 1920, style="outline", stroke="red;}body{x:1").css
    assert "body{x" not in junk
    assert junk == c.caption_page(1080, 1920, style="outline").css


def test_gold_outline_is_its_own_style() -> None:
    """Amber words in a white outline — not the `pop` a style the renderer does not know falls
    back to."""
    css = c.caption_page(1080, 1920, style="gold").css
    assert "#f7a600" in css and "-webkit-text-stroke:.055em #fff" in css
    assert c.LAYER_STYLES["gold"][1] == c.STYLES["gold"].base


def test_a_text_layer_takes_an_outline_colour() -> None:
    plain = c._layer_html(c.Layer(text="Hi", x=0.5, y=0.5, style="gold"), 1080)
    own = c._layer_html(c.Layer(text="Hi", x=0.5, y=0.5, style="gold", stroke="#05070f"), 1080)
    assert "#05070f" not in plain
    assert "-webkit-text-stroke:0.055em #05070f" in own


def test_an_outline_thickness_applies_with_a_colour_or_to_the_style_s_own() -> None:
    """CapCut's stroke thickness. With a colour it is that outline's width; alone it thickens
    the outline the style already has."""
    both = c.caption_page(1080, 1920, style="line", stroke="#ffffff", stroke_width=0.12).css
    assert "-webkit-text-stroke:0.120em #ffffff" in both
    alone = c.caption_page(1080, 1920, style="gold", stroke_width=0.12).css
    assert "-webkit-text-stroke-width:0.120em" in alone
    # Clamped as well as validated at the API: it is written into a stylesheet.
    huge = c.caption_page(1080, 1920, style="gold", stroke_width=9).css
    assert f"-webkit-text-stroke-width:{c.STROKE_MAX:.3f}em" in huge
    layer = c._layer_html(c.Layer(text="Hi", x=0.5, y=0.5, style="gold", stroke_width=0.1), 1080)
    assert "-webkit-text-stroke-width:0.100em" in layer


def test_italic_slants_captions_and_text_layers() -> None:
    assert "font-style:italic" not in c.caption_page(1080, 1920, style="gold").css
    assert "font-style:italic" in c.caption_page(1080, 1920, style="gold", italic=True).css
    layer = c._layer_html(c.Layer(text="Hi", x=0.5, y=0.5, italic=True), 1080)
    assert "font-style:italic" in layer


def test_a_background_replaces_the_plate_at_its_opacity() -> None:
    """CapCut's "Background": a plate in the creator's colour, see-through by `opacity`."""
    css = c.caption_page(1080, 1920, style="gold", background="#102030").css
    assert f"background:rgba(16,32,48,{c.PLATE_OPACITY:.2f})" in css
    faint = c.caption_page(1080, 1920, style="pop", background="#000000", background_opacity=0.3)
    assert "background:rgba(0,0,0,0.30)" in faint.css
    junk = c.caption_page(1080, 1920, style="gold", background="red;}x{").css
    assert junk == c.caption_page(1080, 1920, style="gold").css


def test_a_shadow_replaces_the_style_s_own() -> None:
    css = c.caption_page(1080, 1920, style="glow", shadow="#000000", shadow_blur=0.5).css
    assert "text-shadow:0 .06em 0.50em #000000" in css
    layer = c._layer_html(
        c.Layer(text="Hi", x=0.5, y=0.5, shadow="#ff0000", background="#ffffff"), 1080
    )
    assert f"text-shadow:0 .06em {c.SHADOW_BLUR:.2f}em #ff0000" in layer
    assert "background:rgba(255,255,255," in layer


def test_none_turns_the_style_s_own_outline_plate_and_shadow_off() -> None:
    """CapCut's crossed-out swatch: not the style's own (`None`), but nothing at all."""
    css = c.caption_page(
        1080, 1920, style="gold", stroke="none", background="none", shadow="none"
    ).css
    assert "-webkit-text-stroke:0;" in css
    assert "background:none;border:0;" in css
    assert "text-shadow:none;" in css
    # A thickness cannot bring back an outline that was turned off.
    off = c.caption_page(1080, 1920, style="gold", stroke="none", stroke_width=0.1).css
    assert "-webkit-text-stroke-width" not in off
