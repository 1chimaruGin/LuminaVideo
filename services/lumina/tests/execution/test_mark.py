"""Every export carries Lumina's mark as the Identity kit shows it — or the creator's logo, or
nothing — bottom right, sized from the frame's short edge."""

from __future__ import annotations

from pathlib import Path

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.captions.overlay import _brand


def test_the_mark_is_the_orb_and_the_word_from_the_identity_kit() -> None:
    mark = ffmpeg.own_logo()
    assert mark is not None and mark.name == "lumina-mark.png"


def test_lumina_s_mark_is_sized_and_placed_as_the_identity_kit_previews_it() -> None:
    mark = ffmpeg.own_logo()
    assert mark is not None
    inputs, graph = _brand("[v]", mark, (1080, 1920), 1)
    assert inputs == ["-i", str(mark)]
    assert "scale=225:-1" in graph, "a fifth of the short edge: 54 px of a 270 px frame"
    assert "overlay=W-w-45:H-h-45" in graph, "bottom right, the preview's 12 px of 270"
    wide = _brand("[v]", mark, (1920, 1080), 1)[1]
    assert "scale=225:-1" in wide, "the same size on every shape"


def test_a_creator_s_logo_is_as_tall_as_the_identity_kit_shows_it() -> None:
    graph = _brand("[v]", Path("/tmp/their-logo.png"), (1080, 1920), 1)[1]
    assert "scale=256:80:force_original_aspect_ratio=decrease" in graph
    assert "overlay=W-w-45:H-h-45" in graph


def test_none_is_no_mark() -> None:
    assert _brand("[v]", None, (1080, 1920), 1) == ([], "")
