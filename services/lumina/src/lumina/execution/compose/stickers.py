"""Stickers: the built-in pictures a creator puts over the video — like, subscribe, the bell.

The files live in the repository's `stickers/` folder, one folder per kind and one file per
style (`subscribe/neon.webm`), and `stickers/index.json` describes them: how long each runs,
how big it is, and where its visible part sits inside the frame (`scripts/build_stickers.py`
writes it, `make stickers`). The API reads the index rather than probing files, so serving the
catalogue never starts a subprocess in a request.

Unlike text layers, a sticker is not drawn by Chromium into the layer track: that track is a
sequence of stills, and a sticker moves. Each one is its own ffmpeg input, laid over the video
for its window. That is one overlay per sticker — the cost `overlay_filter` warns about for
captions — which is why a project holds at most `MAX_PER_PROJECT` of them.

A file here is never changed or renamed once projects use it, the way an asset is never
overwritten: a project stores `kind/style`, and a re-export must draw what was placed.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from pathlib import Path

import structlog

from lumina.execution.compose.ffmpeg import Size

log = structlog.get_logger(__name__)

#: The description of every sticker, beside them in the folder.
INDEX = "index.json"

#: A project holds this many at most: each is its own overlay, and every frame of the video
#: passes through every one of them whether it is showing or not.
MAX_PER_PROJECT = 10

#: A sticker's longer visible side at size 1, as a share of the frame's short edge — the
#: dimension that does not change between the three export shapes, so a sticker is the same
#: physical size on all of them, as a caption and a text layer are.
STICKER_SIZE = 0.4

#: The formats a sticker may be: transparent VP9 WebM when it moves, PNG when it does not.
#: A GIF is converted by `make stickers` — its edges are one bit of alpha and look rough.
FORMATS = {".webm": True, ".png": False}


def _find_dir() -> Path:
    """The nearest `stickers/` folder above this file.

    Searched for, like `logo/`: in the repository it is six levels up, in the image it is
    copied to `/app/stickers`, four (`ffmpeg.frame._find_own_logo` says why counting broke).
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "stickers"
        if candidate.is_dir():
            return candidate
    return here.parent / "stickers"  # absent: the catalogue is then empty


DIR = _find_dir()


@dataclass(frozen=True, slots=True)
class Sticker:
    """One sticker as the index describes it.

    `box` is the part of the frame anything is ever drawn in, over every frame of the file:
    downloaded stickers sit in a wide transparent margin, and sizing by the whole frame made
    the visible part small and off-centre from where it was placed.
    """

    key: str
    path: Path
    animated: bool
    duration_ms: int
    width: int
    height: int
    #: x, y, width, height in the file's pixels.
    box: tuple[int, int, int, int]

    @property
    def kind(self) -> str:
        return self.key.split("/", 1)[0]

    @property
    def style(self) -> str:
        return self.key.split("/", 1)[1]


def load(folder: Path) -> dict[str, Sticker]:
    """Every sticker the index in `folder` lists, keyed by `kind/style`.

    An entry whose file is gone is left out and logged rather than failing the catalogue:
    one missing file must not take every other sticker away from every creator.
    """
    index = folder / INDEX
    if not index.is_file():
        log.warning("stickers.no_index", folder=str(folder))
        return {}
    found: dict[str, Sticker] = {}
    for row in json.loads(index.read_text())["stickers"]:
        path = folder / row["file"]
        if not path.is_file():
            log.warning("stickers.missing", key=row["key"])
            continue
        x, y, w, h = row["box"]
        found[row["key"]] = Sticker(
            key=row["key"],
            path=path,
            animated=bool(row["animated"]),
            duration_ms=int(row["duration_ms"]),
            width=int(row["width"]),
            height=int(row["height"]),
            box=(int(x), int(y), int(w), int(h)),
        )
    return found


@functools.cache
def catalogue() -> dict[str, Sticker]:
    """The built-in stickers. Read once: the folder only changes with a deploy."""
    return load(DIR)


@dataclass(frozen=True, slots=True)
class Placed:
    """A sticker as one render draws it: where its centre sits (shares of the frame), how big
    (a multiplier on `STICKER_SIZE`), its window on the finished video, and whether it starts
    over when it runs out or holds its last frame."""

    sticker: Sticker
    x: float
    y: float
    size: float
    start_ms: int
    end_ms: int
    loop: bool = True

    def drawn(self, frame: Size) -> tuple[int, int]:
        """Its visible part's size on this frame, in even pixels for `yuva420p`."""
        _, _, bw, bh = self.sticker.box
        longest = STICKER_SIZE * min(frame.w, frame.h) * self.size
        scale = longest / max(bw, bh)
        return max(2, round(bw * scale / 2) * 2), max(2, round(bh * scale / 2) * 2)

    def inputs(self) -> list[str]:
        """Its ffmpeg input: bounded to its window, so a long video does not decode a looping
        sticker from start to end for the few seconds it shows."""
        window = f"{(self.end_ms - self.start_ms) / 1000:.3f}"
        if not self.sticker.animated:
            return ["-loop", "1", "-t", window, "-i", str(self.sticker.path)]
        again = ["-stream_loop", "-1"] if self.loop else []
        #: libvpx, not ffmpeg's own VP9 decoder: the native one drops the alpha channel, and
        #: the transparent margin comes out black.
        return [*again, "-t", window, "-c:v", "libvpx-vp9", "-i", str(self.sticker.path)]

    def chain(self, stream: int, below: str, out: str, frame: Size) -> str:
        """The filters that lay it over `below`, ending in `out`.

        Shifted to its start with `setpts`, not `-itsoffset`: with the offset, `-t` counted
        from the shifted time and a looping sticker lost its last half second.

        Padded with a clone of its last frame (`tpad`) and shown by `enable` alone. ffmpeg gives
        a stream's final frame no length, so without the pad the sticker vanished the moment
        that frame arrived, a frame before its window ended; and a sticker that plays once
        holds its last frame until its window does.
        """
        bx, by, bw, bh = self.sticker.box
        w, h = self.drawn(frame)
        start, end = self.start_ms / 1000, self.end_ms / 1000
        hold = end - start if self.sticker.animated and not self.loop else 1.0
        left = round(self.x * frame.w - w / 2)
        top = round(self.y * frame.h - h / 2)
        name = out.strip("[]")
        return (
            f"[{stream}:v]setpts=PTS-STARTPTS+{start:.3f}/TB,"
            f"tpad=stop_mode=clone:stop_duration={hold:.3f},"
            f"crop={bw}:{bh}:{bx}:{by},scale={w}:{h},format=yuva420p[{name}s];"
            f"{below}[{name}s]overlay=x={left}:y={top}:eof_action=pass"
            f":enable='between(t,{start:.3f},{end:.3f})'{out}"
        )
