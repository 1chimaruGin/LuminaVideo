"""Blurring regions of the creator's footage — an old subtitle, a logo, a username.

Checked on a 4px checkerboard: a sharp pixel is black or white, a blurred one is grey, so
"this is blurred" and "this is untouched" are each one pixel read back from a real render.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import Blur, blur_chain

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")
W, H = 320, 180


def test_a_region_is_clamped_into_the_picture_or_dropped() -> None:
    b = Blur.of({"x": 0.8, "y": 0.9, "w": 0.5, "h": 0.5, "shape": "star", "strength": 500})
    assert b is not None
    assert (round(b.w, 3), round(b.h, 3), b.shape, b.strength) == (0.2, 0.1, "rect", 100.0)
    assert Blur.of({"x": 0.2, "y": 0.2, "w": 0, "h": 0.1}) is None, "covers nothing"
    assert Blur.of({"x": 0.2, "y": 0.2, "w": 0.1, "h": 0.1, "start_ms": 900, "end_ms": 100}) is None
    assert Blur.of("nonsense") is None


def test_no_regions_is_no_filter() -> None:
    assert blur_chain([], W, H) == ""


def test_a_clip_cut_from_the_middle_times_its_regions_in_the_sources_clock() -> None:
    region = Blur(0.1, 0.1, 0.2, 0.2, start_ms=5_000, end_ms=8_000)
    assert "between(t+12.000,5.000,8.000)" in blur_chain([region], W, H, offset_ms=12_000)


async def _board(path: Path) -> Path:
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:d=1:r=10",
        "-vf", "format=gray,geq=lum='255*mod(floor(X/4)+floor(Y/4),2)',format=yuv420p",
        "-c:v", "libx264", "-qp", "0", str(path),
    )  # fmt: skip
    return path


async def _grey(video: Path, x: int, y: int, at: float = 0.2) -> int:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-ss", str(at), "-i", str(video), "-frames:v", "1",
        "-vf", f"format=gray,crop=1:1:{x}:{y}", "-f", "rawvideo", "-",
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, _ = await proc.communicate()
    return out[0]


def _blurred(v: int) -> bool:
    return 60 < v < 195


async def _apply(source: Path, out: Path, regions: list[Blur]) -> Path:
    await ffmpeg.run(
        "-i", str(source), "-vf", blur_chain(regions, W, H) + ";[fbo]null",
        "-c:v", "libx264", "-qp", "0", str(out),
    )  # fmt: skip
    return out


@needs_ffmpeg
async def test_inside_a_region_is_blurred_and_outside_is_untouched(tmp_path: Path) -> None:
    source = await _board(tmp_path / "board.mp4")
    out = await _apply(source, tmp_path / "rect.mp4", [Blur(0.25, 0.25, 0.5, 0.5, strength=60)])
    assert _blurred(await _grey(out, W // 2 + 1, H // 2 + 1)), "the middle of the region"
    assert _blurred(await _grey(out, round(W * 0.26), round(H * 0.26))), "its corner too"
    assert not _blurred(await _grey(out, 10, 10)), "outside it"


@needs_ffmpeg
async def test_an_oval_leaves_the_corners_of_its_box_sharp(tmp_path: Path) -> None:
    source = await _board(tmp_path / "board.mp4")
    region = Blur(0.25, 0.25, 0.5, 0.5, shape="ellipse", strength=60)
    out = await _apply(source, tmp_path / "oval.mp4", [region])
    assert _blurred(await _grey(out, W // 2 + 1, H // 2 + 1)), "inside the oval"
    assert not _blurred(await _grey(out, round(W * 0.26), round(H * 0.26))), "the box corner"


@needs_ffmpeg
async def test_a_region_blurs_only_inside_its_time_window(tmp_path: Path) -> None:
    source = await _board(tmp_path / "board.mp4")
    region = Blur(0.25, 0.25, 0.5, 0.5, strength=60, start_ms=0, end_ms=500)
    out = await _apply(source, tmp_path / "timed.mp4", [region])
    assert _blurred(await _grey(out, W // 2 + 1, H // 2 + 1, at=0.2))
    assert not _blurred(await _grey(out, W // 2 + 1, H // 2 + 1, at=0.8)), "after it ends"


@needs_ffmpeg
async def test_several_regions_and_the_framing_compose_into_one_export(tmp_path: Path) -> None:
    """Blurred on the source, then fitted into the shape: the export is still exactly the size
    asked for, whatever the regions and the background."""
    source = await _board(tmp_path / "board.mp4")
    regions = [
        Blur(0.0, 0.0, 0.3, 0.2, shape="rounded"),
        Blur(0.6, 0.7, 0.4, 0.3, shape="ellipse", start_ms=200),
        Blur(0.4, 0.4, 0.1, 0.1),
    ]
    for bg in ("black", "blur"):
        out = tmp_path / f"framed-{bg}.mp4"
        pre = blur_chain(regions, W, H)
        await ffmpeg.cut(
            source, out, start_ms=0, end_ms=600, size=ffmpeg.Size(90, 160),
            framing=ffmpeg.Framing(background=bg), pre=pre,
        )  # fmt: skip
        probe = await ffmpeg.probe(out)
        assert (probe.width, probe.height) == (90, 160)
