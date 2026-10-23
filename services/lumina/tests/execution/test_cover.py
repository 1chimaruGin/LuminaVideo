"""Covering the subtitles a video came with: the picture blurred behind our caption box.

Manual and per video — the creator moves the captions onto the old ones and picks how hard to
blur. The blur itself is `ffmpeg.blur_chain`, pixel-tested in test_blur; this is where it goes.
"""

from __future__ import annotations

from pathlib import Path

from lumina.execution.compose.captions import (
    COVER_STRENGTH,
    CaptionState,
    cover_box,
    overlay_filter,
)


def test_no_cover_is_no_box() -> None:
    assert cover_box(1080, 1920, cover="off") is None
    assert cover_box(1080, 1920, cover="nonsense") is None


def test_it_sits_behind_the_caption_box_and_moves_with_it() -> None:
    low = cover_box(1080, 1920, cover="soft", bottom=0.1)
    high = cover_box(1080, 1920, cover="soft", bottom=0.4)
    assert low is not None and high is not None
    assert high["y"] < low["y"], "captions dragged up take the blur with them"
    assert low["y"] + low["h"] <= 1.0
    narrow = cover_box(1080, 1920, cover="soft", box=0.5)
    assert narrow is not None and abs(narrow["w"] - 0.5) < 0.01
    assert abs(narrow["x"] - 0.25) < 0.01, "centred, as the caption is"


def test_burmese_gets_a_taller_cover_than_english() -> None:
    """Its lines are taller: two of them need more room to hide."""
    en = cover_box(1080, 1920, cover="soft", language="en")
    my = cover_box(1080, 1920, cover="soft", language="my")
    assert en is not None and my is not None and my["h"] > en["h"]


def test_harder_blurs_harder() -> None:
    assert COVER_STRENGTH["soft"] < COVER_STRENGTH["medium"] < COVER_STRENGTH["hard"]
    box = cover_box(1080, 1920, cover="hard")
    assert box is not None and box["strength"] == COVER_STRENGTH["hard"]


def test_the_blur_goes_on_before_the_captions(tmp_path: Path) -> None:
    cap = tmp_path / "c.png"
    cap.write_bytes(b"x")
    box = cover_box(1080, 1920, cover="medium")
    _, graph = overlay_filter(
        [CaptionState(png=cap, start_ms=0, end_ms=500)],
        tmp_path,
        (1080, 1920),
        base="scale=1080:1920",
        cover=box,
    )
    assert "gblur" in graph
    assert graph.index("gblur") < graph.index("[cap]overlay"), "under the words, not over"
    assert "[fbo][cap]overlay" in graph


def test_no_captions_no_cover(tmp_path: Path) -> None:
    """With the subtitles turned off there is nothing to sit on: the blur is left out."""
    _, graph = overlay_filter(
        [],
        tmp_path,
        (1080, 1920),
        base="scale=1080:1920",
        cover=cover_box(1080, 1920, cover="hard"),
    )
    assert "gblur" not in graph
