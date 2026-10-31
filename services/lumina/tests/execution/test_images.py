"""The production images carry the files the code reaches for outside `src`.

The mark is found on disk at run time (`ffmpeg.own_logo`), and a missing one is not an error —
a render goes out unmarked rather than failing. So when the mark became `lumina-mark.png` and
the images still copied the old disc, nothing failed anywhere: every production export simply
lost its mark. Nothing but this reads the Dockerfiles and the code together.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import frame

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "infra" / "docker").is_dir())


@pytest.mark.parametrize("image", ["api.Dockerfile", "render.Dockerfile"])
def test_each_image_carries_the_mark_the_renderer_looks_for(image: str) -> None:
    dockerfile = (ROOT / "infra" / "docker" / image).read_text()
    copies = [
        line.split()[1]
        for line in dockerfile.splitlines()
        if line.startswith("COPY ") and line.split()[-1].rstrip("/").endswith("logo")
    ]
    assert f"logo/{ffmpeg.MARK_FILE}" in copies, f"{image} copies {copies}"
    assert (ROOT / "logo" / ffmpeg.MARK_FILE).is_file(), "and the file is in the repository"


def test_the_mark_is_found_where_the_images_put_it(tmp_path: Path, monkeypatch) -> None:
    """In the image the code is at /app/src and the mark at /app/logo: four levels up, not the
    repository's six. Found by searching, so both work."""
    app = tmp_path / "app"
    module = app / "src" / "lumina" / "execution" / "compose" / "ffmpeg" / "frame.py"
    module.parent.mkdir(parents=True)
    (app / "logo").mkdir()
    (app / "logo" / ffmpeg.MARK_FILE).write_bytes(b"png")
    monkeypatch.setattr(frame, "__file__", str(module))
    assert frame._find_own_logo() == app / "logo" / ffmpeg.MARK_FILE
