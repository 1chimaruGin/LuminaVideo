"""Where the picture sits inside an export shape.

A 16:9 video in a 9:16 frame can be shown whole with bands above and below (fit), or grown to
cover the frame and cropped (fill), and moved either way. These run the real ffmpeg filter on
a source whose halves are different colours, so "it kept the left side" or "the bands are
black" is a pixel read back from the output, not an assertion about a string.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import Framing, Size

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")

#: Small, so the encode is instant; same 16:9 -> 9:16 relationship as the real thing.
SOURCE = Size(320, 180)
OUT = Size(90, 160)
#: The zoom at which a 16:9 picture covers a 9:16 frame: (16/9) / (9/16).
FILL = (16 / 9) / (9 / 16)


def test_nothing_stored_is_a_centred_fit_on_black() -> None:
    assert Framing.of(None) == Framing(0.5, 0.5, 1.0, "black")
    assert Framing.of({}) == Framing()


def test_a_bad_value_degrades_to_the_default_rather_than_breaking_the_render() -> None:
    f = Framing.of({"x": "left", "y": float("nan"), "zoom": 99, "background": "plaid"})
    assert f == Framing(0.5, 0.5, Framing.MAX_ZOOM, "black")
    assert Framing.of({"x": -3, "y": 7, "zoom": 0.2}) == Framing(0.0, 1.0, 1.0)


def test_the_backdrop_blur_is_chosen_and_kept_in_range() -> None:
    """Older projects stored no blur, and get the one blur there was."""
    assert Framing.of({"background": "blur"}).blur == 40
    assert Framing.of({"background": "blur", "blur": 75}).blur == 75
    assert Framing.of({"blur": 400}).blur == 100
    assert Framing.of({"blur": "lots"}).blur == 40


def test_the_backdrop_blur_scales_the_exports_blur() -> None:
    def sigma(f: Framing) -> str:
        return ffmpeg.place(OUT, f).split("gblur=sigma=")[1].split(",")[0]

    assert sigma(Framing(background="blur")) == "6.00", "the default is the blur there was"
    assert sigma(Framing(background="blur", blur=80)) == "12.00"
    assert float(sigma(Framing(background="blur", blur=0))) > 0, "gblur refuses a sigma of 0"


async def _split_source(path: Path) -> Path:
    """Left half red, right half blue."""
    half = Size(SOURCE.w // 2, SOURCE.h)
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"color=c=red:s={half}:d=1",
        "-f", "lavfi", "-i", f"color=c=blue:s={half}:d=1",
        "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]",
        "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
    )  # fmt: skip
    return path


async def _pixel(video: Path, x: int, y: int) -> tuple[int, int, int]:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-i", str(video), "-frames:v", "1",
        "-vf", f"format=rgb24,crop=1:1:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, _ = await proc.communicate()
    return out[0], out[1], out[2]


def _reddish(rgb: tuple[int, int, int]) -> bool:
    return rgb[0] > 150 and rgb[2] < 100


def _bluish(rgb: tuple[int, int, int]) -> bool:
    return rgb[2] > 150 and rgb[0] < 100


def _black(rgb: tuple[int, int, int]) -> bool:
    return max(rgb) < 24


async def _cut(source: Path, out: Path, framing: Framing) -> Path:
    return await ffmpeg.cut(source, out, start_ms=0, end_ms=400, size=OUT, framing=framing)


@needs_ffmpeg
async def test_fit_shows_the_whole_picture_between_black_bands(tmp_path: Path) -> None:
    source = await _split_source(tmp_path / "src.mp4")
    out = await _cut(source, tmp_path / "fit.mp4", Framing())
    mid = OUT.h // 2
    assert _black(await _pixel(out, OUT.w // 2, 6)), "a band above"
    assert _black(await _pixel(out, OUT.w // 2, OUT.h - 6)), "a band below"
    assert _reddish(await _pixel(out, 4, mid)), "the left edge of the picture is in frame"
    assert _bluish(await _pixel(out, OUT.w - 5, mid)), "and so is the right"


@needs_ffmpeg
async def test_a_blurred_background_fills_the_bands_with_the_footage(tmp_path: Path) -> None:
    source = await _split_source(tmp_path / "src.mp4")
    out = await _cut(source, tmp_path / "blur.mp4", Framing(background="blur"))
    assert not _black(await _pixel(out, 4, 6)), "the band is picture, not black"


@needs_ffmpeg
async def test_zooming_to_fill_then_moving_chooses_what_the_export_keeps(tmp_path: Path) -> None:
    source = await _split_source(tmp_path / "src.mp4")
    mid = (OUT.w // 2, OUT.h // 2)
    left = await _cut(source, tmp_path / "left.mp4", Framing(x=0.0, zoom=FILL))
    right = await _cut(source, tmp_path / "right.mp4", Framing(x=1.0, zoom=FILL))
    assert _reddish(await _pixel(left, *mid)), "x=0 keeps the left edge"
    assert _bluish(await _pixel(right, *mid)), "x=1 keeps the right edge"
    assert not _black(await _pixel(left, mid[0], 4)), "filled: no band"


def test_mirroring_is_only_ever_asked_for_by_name() -> None:
    """Older projects stored no flip; anything but a plain true leaves the picture as it was."""
    assert Framing.of({}).flip is False
    assert Framing.of({"flip": True}).flip is True
    assert Framing.of({"flip": "yes"}).flip is False


@needs_ffmpeg
async def test_mirroring_puts_the_left_of_the_footage_on_the_right(tmp_path: Path) -> None:
    source = await _split_source(tmp_path / "src.mp4")
    mid = OUT.h // 2
    out = await _cut(source, tmp_path / "flip.mp4", Framing(flip=True))
    assert _bluish(await _pixel(out, 4, mid)), "the right of the footage is on the left"
    assert _reddish(await _pixel(out, OUT.w - 5, mid)), "and its left on the right"
    cropped = await _cut(source, tmp_path / "flipx.mp4", Framing(x=0.0, zoom=FILL, flip=True))
    assert _bluish(await _pixel(cropped, OUT.w // 2, mid)), "x is where the mirrored picture sits"


@needs_ffmpeg
async def test_the_export_is_always_exactly_the_shape_asked_for(tmp_path: Path) -> None:
    """Whatever the zoom, position and background — an odd scaled size or a crop past the edge
    is the usual way a framing filter fails, and it fails as an encoder error mid-render."""
    source = await _split_source(tmp_path / "src.mp4")
    cases = [
        Framing(),
        Framing(0.0, 1.0, 1.7),
        Framing(1.0, 0.0, 7.3),
        Framing(0.2, 0.8, 2.0, "blur"),
        Framing(0.5, 0.5, 1.0, "blur"),
        Framing(background="blur", blur=0),
        Framing(background="blur", blur=100),
        Framing(0.3, 0.6, 2.4, "blur", flip=True),
        Framing(background="color", color="#ff8800", flip=True),
    ]
    for i, f in enumerate(cases):
        out = await _cut(source, tmp_path / f"o{i}.mp4", f)
        probe = await ffmpeg.probe(out)
        assert (probe.width, probe.height) == (OUT.w, OUT.h), f


def test_layers_are_cut_wherever_one_starts_or_ends() -> None:
    """The picture only changes when a layer appears or goes, so that is where the track is cut
    — and a stretch with nothing on is left to the track's own transparent fill."""
    from lumina.execution.compose.captions import Layer, layer_windows

    a, b = Layer("A", 0.5, 0.1), Layer("B", 0.5, 0.9)
    windows = layer_windows([(a, 0, 10_000), (b, 2_000, 5_000)], 12_000)
    assert [(w[1], w[2], [x.text for x in w[0]]) for w in windows] == [
        (0, 2_000, ["A"]),
        (2_000, 5_000, ["A", "B"]),
        (5_000, 10_000, ["A"]),
    ]


@needs_ffmpeg
async def test_a_text_layer_shows_only_inside_its_window(tmp_path: Path) -> None:
    """Drawn by Chromium and overlaid as a timed track: the title is in the top band while it
    is on, gone after it ends — not held on screen to the end of the video."""
    pytest.importorskip("playwright.async_api")
    from lumina.execution.compose import captions

    source = await _split_source(tmp_path / "src.mp4")
    size = Size(180, 320)
    layer = captions.Layer("TITLE", 0.5, 0.17, size=3.0, style="title")
    states = await captions.rasterize_layers(
        captions.layer_windows([(layer, 0, 400)], 1_000), tmp_path, width=180, height=320
    )
    inputs, graph = captions.overlay_filter(
        [],
        tmp_path,
        (size.w, size.h),
        base=ffmpeg.place(size, Framing()),
        layers=states,
        span_ms=1_000,
    )
    out = tmp_path / "layered.mp4"
    await ffmpeg.run(
        "-i", str(source), *inputs, "-filter_complex", graph, "-map", "[vout]",
        "-t", "1", "-pix_fmt", "yuv420p", str(out),
    )  # fmt: skip
    row = round(0.17 * size.h)

    async def lit_at(seconds: float) -> bool:
        still = tmp_path / f"at-{seconds}.mp4"
        await ffmpeg.run("-ss", str(seconds), "-i", str(out), "-frames:v", "1", str(still))
        return any([not _black(await _pixel(still, x, row)) for x in range(30, 150, 6)])

    assert await lit_at(0.1), "the title is drawn in the top band while it is on"
    assert not await lit_at(0.8), "and gone once its window ends"


@needs_ffmpeg
async def test_serif_and_sans_are_drawn_in_different_faces(tmp_path: Path) -> None:
    """The typeface reaches the renderer: the same words in Serif are a different picture."""
    pytest.importorskip("playwright.async_api")
    from lumina.execution.compose import captions, fonts

    if not all(fonts.has(f) for f in fonts.wanted().values()):
        pytest.skip("faces not fetched — run `make fonts`")
    shots = []
    for typeface in ("sans", "serif"):
        layer = captions.Layer("Ag ကြောင့်", 0.5, 0.5, size=4.0, typeface=typeface)
        out = tmp_path / typeface
        out.mkdir()
        states = await captions.rasterize_layers([([layer], 0, 500)], out, width=320, height=320)
        shots.append(states[0].png.read_bytes())
    assert shots[0] != shots[1]


def test_a_picked_colour_is_kept_and_a_bad_one_falls_back_to_black() -> None:
    f = Framing.of({"background": "color", "color": "#12ab9F"})
    assert (f.background, f.color) == ("color", "#12ab9F")
    assert Framing.of({"background": "color", "color": "red"}).color == "#000000"
    assert "color=0x12ab9F" in ffmpeg.place(Size(90, 160), f)


@needs_ffmpeg
async def test_the_bands_are_the_colour_that_was_picked(tmp_path: Path) -> None:
    source = await _split_source(tmp_path / "src.mp4")
    out = await _cut(source, tmp_path / "pink.mp4", Framing(background="color", color="#ff00ff"))
    r, g, b = await _pixel(out, OUT.w // 2, 6)
    assert r > 200 and g < 60 and b > 200, "magenta above the picture"
    assert _reddish(await _pixel(out, 4, OUT.h // 2)), "the picture itself is untouched"


def test_the_original_shape_keeps_the_footages_ratio_at_the_usual_size() -> None:
    """The footage's own shape ("Original aspect ratio"), 1080 on its short side like every
    fixed shape — and even on both sides, which H.264 in yuv420p requires."""
    from lumina.execution.compose.ffmpeg import ORIGINAL, Size, size_for

    assert size_for(ORIGINAL, Size(1280, 720)) == Size(1920, 1080)
    assert size_for(ORIGINAL, Size(720, 1280)) == Size(1080, 1920)
    odd = size_for(ORIGINAL, Size(1000, 750))
    assert odd is not None and odd.h == 1080 and odd.w % 2 == 0 and odd.h % 2 == 0
    assert size_for(ORIGINAL, Size(8000, 1000)) == Size(3840, 480), "a panorama is capped"
    assert size_for(ORIGINAL, None) == Size(1920, 1080), "no footage: the widest common shape"
    assert size_for("4:3") == Size(1440, 1080)
    assert size_for("5:4") is None


@needs_ffmpeg
async def test_the_picture_rect_is_where_the_export_puts_the_picture(tmp_path: Path) -> None:
    """`picture_rect` is the number a caption is pinned by, so it has to be where the frame
    really shows the picture: its top edge against the band, and the line between its halves."""
    source = await _split_source(tmp_path / "src.mp4")
    framing = Framing(x=0.2, y=0.25, zoom=1.7)
    out = await _cut(source, tmp_path / "moved.mp4", framing)
    rect = ffmpeg.picture_rect(OUT, SOURCE, framing)
    top = rect.top * OUT.h
    middle = (rect.left + rect.w / 2) * OUT.w
    row = round(top + 8)
    assert _black(await _pixel(out, OUT.w // 2, round(top - 3))), "the band is above the top"
    assert not _black(await _pixel(out, OUT.w // 2, round(top + 3))), "the picture below it"
    assert _reddish(await _pixel(out, round(middle - 4), row)), "left of its middle is the left"
    assert _bluish(await _pixel(out, round(middle + 4), row)), "right of it, the right half"


def test_the_picture_rect_fits_letterboxes_and_fills() -> None:
    wide = Size(1920, 1080)
    tall = ffmpeg.picture_rect(Size(1080, 1920), wide)
    assert (tall.left, tall.w) == (0, 1)
    assert tall.h == pytest.approx(9 / 16 * 9 / 16) and tall.top == pytest.approx((1 - tall.h) / 2)
    assert ffmpeg.picture_rect(wide, wide) == ffmpeg.Rect(0, 0, 1, 1)
    filled = ffmpeg.picture_rect(Size(1080, 1920), wide, Framing(x=0.0, zoom=FILL))
    assert filled.left == 0 and filled.h == pytest.approx(1) and filled.w == pytest.approx(FILL)
