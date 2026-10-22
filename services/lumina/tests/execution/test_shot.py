"""A generated shot fills its line without looping: slowed a little, or held at its end."""

from __future__ import annotations

import subprocess
from pathlib import Path

from lumina.execution.compose import ffmpeg


def _clip(path: Path, seconds: float) -> Path:
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         f"testsrc=size=360x640:rate=24:duration={seconds}", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )  # fmt: skip
    return path


def _frame_at(path: Path, t: float, out: Path) -> bytes:
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t}", "-i", str(path), "-frames:v", "1",
         "-vf", "scale=90:160", "-f", "rawvideo", "-pix_fmt", "gray", str(out)],
        check=True,
    )  # fmt: skip
    return out.read_bytes()


def _apart(a: bytes, b: bytes) -> float:
    """How different two grey frames are: the mean absolute difference of their pixels."""
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


async def test_a_short_shot_is_slowed_to_fill_its_line(tmp_path: Path) -> None:
    src = _clip(tmp_path / "s.mp4", 5)
    out = await ffmpeg.shot(src, tmp_path / "o.mp4", ms=6200, size=ffmpeg.ASPECTS["9:16"])
    assert abs(await ffmpeg.probe_duration_ms(out) - 6200) < 120
    # Not looped: the last moment is not the first again.
    first = _frame_at(out, 0.1, tmp_path / "a.raw")
    last = _frame_at(out, 6.0, tmp_path / "b.raw")
    assert first != last


async def test_a_much_shorter_shot_holds_its_last_frame(tmp_path: Path) -> None:
    src = _clip(tmp_path / "s.mp4", 2)
    out = await ffmpeg.shot(src, tmp_path / "o.mp4", ms=5000, size=ffmpeg.ASPECTS["9:16"])
    assert abs(await ffmpeg.probe_duration_ms(out) - 5000) < 120
    held = _apart(_frame_at(out, 3.9, tmp_path / "a.raw"), _frame_at(out, 4.8, tmp_path / "b.raw"))
    moving = _apart(
        _frame_at(out, 0.2, tmp_path / "c.raw"), _frame_at(out, 1.2, tmp_path / "d.raw")
    )
    #: Compared by how far apart, not byte for byte: an encoder may shift a few values even on
    #: a frame it holds, and by how much depends on its settings.
    assert held < 1.0 < moving, (held, moving)


async def test_a_long_shot_is_cut(tmp_path: Path) -> None:
    src = _clip(tmp_path / "s.mp4", 5)
    out = await ffmpeg.shot(src, tmp_path / "o.mp4", ms=3000, size=ffmpeg.ASPECTS["9:16"])
    assert abs(await ffmpeg.probe_duration_ms(out) - 3000) < 120
