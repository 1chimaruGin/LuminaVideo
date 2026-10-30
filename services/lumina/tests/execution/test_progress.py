"""An export's progress: what the delivery screen's percentage is made from.

Nearly all of an export's time is the final encode, so the number moves only if ffmpeg says how
far it has got — and it must only move forwards, and must reach the end, or the bar sits short
of full while the video is already there.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lumina.execution import stages
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import _progress

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")


@needs_ffmpeg
async def test_an_encode_reports_how_far_it_has_got(tmp_path: Path) -> None:
    seen: list[float] = []

    async def tell(share: float) -> None:
        seen.append(share)

    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=3"),
        *("-c:v", "libx264", "-preset", "ultrafast", str(tmp_path / "out.mp4")),
        total_ms=3000,
        on_progress=tell,
    )

    assert seen, "nothing was reported"
    assert seen == sorted(seen), "progress went backwards"
    assert seen[-1] == pytest.approx(1.0, abs=0.05), "the encode finished short of the end"


@needs_ffmpeg
async def test_without_a_listener_an_encode_runs_as_before(tmp_path: Path) -> None:
    out = tmp_path / "out.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=1"),
        *("-c:v", "libx264", "-preset", "ultrafast", str(out)),
    )
    assert out.stat().st_size > 0


def test_the_stages_share_the_bar_in_order() -> None:
    """Captions, then the preparation, then the encode — each starting where the last ended,
    and the encode stopping short of 100, which only a finished render is."""
    start, end = stages.CAPTIONS_PROGRESS
    first, last = stages.ENCODE_PROGRESS
    assert 0 == start < end <= stages.PREPARE_PROGRESS <= first < last < 100


def test_no_render_means_no_reporter() -> None:
    """A captions or compose job started outside a delivery has nothing to report to."""
    assert _progress(None, 0, 10) is None
