"""Stickers over the video: the catalogue, their size and place, and the overlay that burns
them in — down to the pixels of a real encode, because the timing bugs here only showed in one.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.captions import CaptionState, overlay_filter
from lumina.execution.compose.stickers import STICKER_SIZE, Placed, Sticker, load

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")


def _sticker(
    path: Path, *, animated: bool = True, box: tuple[int, int, int, int] = (24, 126, 588, 108)
) -> Sticker:
    return Sticker(
        key="like-comment-subscribe-bell/bar",
        path=path,
        animated=animated,
        duration_ms=3850,
        width=640,
        height=360,
        box=box,
    )


def _placed(sticker: Sticker, **kw: object) -> Placed:
    args: dict[str, object] = {"x": 0.5, "y": 0.5, "size": 1.0, "start_ms": 1000, "end_ms": 3000}
    args.update(kw)
    return Placed(sticker=sticker, **args)  # type: ignore[arg-type]


def test_the_catalogue_leaves_out_a_sticker_whose_file_is_gone(tmp_path: Path) -> None:
    """One missing file must not take every other sticker away."""
    (tmp_path / "bell").mkdir()
    (tmp_path / "bell" / "neon.png").write_bytes(b"x")
    rows = [
        {"key": "bell/neon", "file": "bell/neon.png", "animated": False, "duration_ms": 0,
         "width": 512, "height": 512, "box": [10, 20, 300, 400]},
        {"key": "like/red", "file": "like/red.webm", "animated": True, "duration_ms": 2000,
         "width": 512, "height": 288, "box": [0, 0, 512, 288]},
    ]  # fmt: skip
    (tmp_path / "index.json").write_text(json.dumps({"stickers": rows}))

    found = load(tmp_path)

    assert list(found) == ["bell/neon"]
    assert found["bell/neon"].box == (10, 20, 300, 400)
    assert (found["bell/neon"].kind, found["bell/neon"].style) == ("bell", "neon")


def test_no_index_is_no_stickers(tmp_path: Path) -> None:
    assert load(tmp_path) == {}


def test_a_sticker_is_sized_by_its_visible_part_on_the_short_edge(tmp_path: Path) -> None:
    """The same physical size in every export shape, and measured without the transparent
    margin a downloaded sticker sits in — the bar is 588 of the file's 640 pixels wide."""
    placed = _placed(_sticker(tmp_path / "bar.webm"))

    tall = placed.drawn(ffmpeg.Size(1080, 1920))
    wide = placed.drawn(ffmpeg.Size(1920, 1080))

    assert tall == wide
    assert tall[0] == round(STICKER_SIZE * 1080), "the longer side is the base size"
    assert tall[0] % 2 == 0 and tall[1] % 2 == 0, "even, for yuva420p"
    assert abs(tall[1] / tall[0] - 108 / 588) < 0.01, "keeps its shape"


def test_its_input_decodes_the_alpha_and_loops_only_when_asked(tmp_path: Path) -> None:
    looping = _placed(_sticker(tmp_path / "bar.webm")).inputs()
    once = _placed(_sticker(tmp_path / "bar.webm"), loop=False).inputs()
    still = _placed(_sticker(tmp_path / "bar.png", animated=False)).inputs()

    assert looping[:2] == ["-stream_loop", "-1"]
    assert looping.index("libvpx-vp9") < looping.index("-i"), "a decoder option, before -i"
    assert "-stream_loop" not in once
    assert still[:2] == ["-loop", "1"] and "libvpx-vp9" not in still
    for args in (looping, once, still):
        assert args[args.index("-t") + 1] == "2.000", "bounded to its window"


def test_stickers_alone_still_make_a_graph(tmp_path: Path) -> None:
    """With no captions and no reframing, a video with a sticker must still be re-encoded —
    the early return would otherwise stream-copy it through with nothing on it."""
    inputs, graph = overlay_filter(
        [], tmp_path, (1080, 1920), stickers=[_placed(_sticker(tmp_path / "bar.webm"))]
    )

    assert inputs.count("-i") == 1
    assert "[1:v]setpts=" in graph
    assert graph.endswith("[vout]")


def test_stickers_sit_over_the_layers_under_the_captions_before_the_mark(tmp_path: Path) -> None:
    """Input order is video, captions, layers, each sticker, mark — and each reads the index it
    was given, the mistake `_brand`'s comment records."""
    cap = tmp_path / "c.png"
    logo = tmp_path / "logo.png"
    bar = _sticker(tmp_path / "bar.webm")
    inputs, graph = overlay_filter(
        [CaptionState(png=cap, start_ms=0, end_ms=500)],
        tmp_path,
        (1080, 1920),
        layers=[CaptionState(png=cap, start_ms=0, end_ms=500)],
        stickers=[_placed(bar), _placed(bar, x=0.2)],
        watermark=logo,
    )

    assert inputs.count("-i") == 5
    assert "[3:v]setpts=" in graph and "[4:v]setpts=" in graph
    assert "[5:v]scale=" in graph, "the mark follows the stickers"
    order = [graph.index(s) for s in ("[lyr]overlay", "[stk0s]overlay", "[stk1s]overlay")]
    assert order == sorted(order)
    assert graph.index("[stk1s]overlay") < graph.index("[cap]overlay") < graph.index("[mark]")
    assert graph.endswith("[vout]")


# --- burnt in, for real --------------------------------------------------------------------

_W, _H = 320, 240


def _ffmpeg(*args: str) -> bytes:
    done = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True, check=False)
    assert done.returncode == 0, done.stderr.decode()[-1500:]
    return done.stdout


def _colour_at(video: Path, seconds: float) -> tuple[int, int, int]:
    """The centre pixel of the frame at `seconds`."""
    raw = _ffmpeg(
        "-ss", f"{seconds:.3f}", "-i", str(video), "-frames:v", "1",
        "-vf", f"crop=2:2:{_W // 2 - 1}:{_H // 2 - 1},scale=1:1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    )  # fmt: skip
    r, g, b = raw[:3]
    return r, g, b


def _burn(tmp_path: Path, placed: Placed) -> Path:
    background = tmp_path / "bg.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", f"color=c=0x808080:s={_W}x{_H}:r=30:d=5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(background),
    )  # fmt: skip
    inputs, graph = overlay_filter([], tmp_path, (_W, _H), stickers=[placed])
    out = tmp_path / "out.mp4"
    _ffmpeg(
        "-i", str(background), *inputs, "-filter_complex", graph, "-map", "[vout]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", "5", str(out),
    )  # fmt: skip
    return out


def _is(colour: tuple[int, int, int], want: str) -> bool:
    r, g, b = colour
    return {
        "grey": all(abs(c - 128) < 24 for c in colour),
        "red": r > 180 and g < 70 and b < 70,
        "blue": b > 180 and r < 70 and g < 70,
    }[want]


@needs_ffmpeg
def test_a_looping_sticker_shows_every_frame_of_its_window_then_goes(tmp_path: Path) -> None:
    """Half a second red, half a second blue, in a transparent margin, looping from 1 s to 3.5 s.

    The window cuts the third loop after its first frame (red, from 3.0 s) — the stream's final
    frame, which is the one that went missing: ffmpeg gives it no length, and the sticker
    vanished the moment it arrived.
    """
    webm = tmp_path / "flash.webm"
    _ffmpeg(
        "-filter_complex",
        "color=c=red:s=64x64:r=2:d=0.5,format=yuva420p[a];"
        "color=c=blue:s=64x64:r=2:d=0.5,format=yuva420p[b];"
        "[a][b]concat=n=2:v=1,pad=128:128:32:32:color=black@0",
        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", str(webm),
    )  # fmt: skip
    sticker = Sticker(
        key="test/flash", path=webm, animated=True, duration_ms=1000, width=128, height=128,
        box=(32, 32, 64, 64),
    )  # fmt: skip
    out = _burn(tmp_path, Placed(sticker, x=0.5, y=0.5, size=1.0, start_ms=1000, end_ms=3500))

    assert _is(_colour_at(out, 0.5), "grey"), "nothing before its window"
    assert _is(_colour_at(out, 1.2), "red")
    assert _is(_colour_at(out, 1.7), "blue")
    assert _is(_colour_at(out, 2.2), "red"), "starts over"
    assert _is(_colour_at(out, 3.2), "red"), "the third loop, cut by its window"
    assert _is(_colour_at(out, 4.0), "grey"), "gone once its window ends"


@needs_ffmpeg
def test_a_sticker_that_plays_once_holds_its_last_frame(tmp_path: Path) -> None:
    webm = tmp_path / "flash.webm"
    _ffmpeg(
        "-filter_complex",
        "color=c=red:s=64x64:r=2:d=0.5,format=yuva420p[a];"
        "color=c=blue:s=64x64:r=2:d=0.5,format=yuva420p[b];[a][b]concat=n=2:v=1",
        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0", str(webm),
    )  # fmt: skip
    sticker = Sticker(
        key="test/flash", path=webm, animated=True, duration_ms=1000, width=64, height=64,
        box=(0, 0, 64, 64),
    )  # fmt: skip
    placed = Placed(sticker, x=0.5, y=0.5, size=1.0, start_ms=500, end_ms=4000, loop=False)
    out = _burn(tmp_path, placed)

    assert _is(_colour_at(out, 0.7), "red")
    assert _is(_colour_at(out, 1.2), "blue")
    assert _is(_colour_at(out, 3.8), "blue"), "held, not started over and not gone"
    assert _is(_colour_at(out, 4.5), "grey")


@needs_ffmpeg
def test_a_still_sticker_shows_for_its_window(tmp_path: Path) -> None:
    png = tmp_path / "dot.png"
    _ffmpeg(
        "-f", "lavfi", "-i", "color=c=red:s=64x64,format=rgba,pad=96:96:16:16:color=black@0",
        "-frames:v", "1", str(png),
    )  # fmt: skip
    sticker = Sticker(
        key="test/dot", path=png, animated=False, duration_ms=0, width=96, height=96,
        box=(16, 16, 64, 64),
    )  # fmt: skip
    out = _burn(tmp_path, Placed(sticker, x=0.5, y=0.5, size=1.0, start_ms=1000, end_ms=2000))

    assert _is(_colour_at(out, 0.5), "grey")
    assert _is(_colour_at(out, 1.5), "red")
    assert _is(_colour_at(out, 2.5), "grey")
