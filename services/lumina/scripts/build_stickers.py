"""Describe the stickers in `stickers/` for the editor and the renderer: `stickers/index.json`.

Run after adding a sticker (`make stickers`). For each `kind/style.webm` or `.png` it records
how long the sticker runs, its size, and the box its visible part sits in over every frame —
measured from the alpha channel, because downloaded stickers sit in a wide transparent margin
that would otherwise count towards their size and their centre.

A GIF with no WebM beside it is converted to one first; the GIF itself is left alone. It is
converted as it is: a green-screen GIF has to be keyed out by hand, since guessing which
colour is the background is how a sticker loses its own green.

Fails on a name that is not lowercase and hyphenated, and on a format a sticker cannot be,
rather than leaving it out: a sticker that silently does not appear is harder to notice than
a script that stops.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from lumina.execution.compose import stickers

#: `kind` and `style` alike: what a project stores, so it must stay a plain, stable key.
_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

#: Not stickers: the notes, the index this writes, and git's placeholder for an empty folder.
_IGNORED = {stickers.INDEX, "LICENSE.md", ".gitkeep"}

#: An alpha above this counts as drawn: VP9 leaves faint noise in a transparent margin.
_ALPHA_FLOOR = 8


def _run(*args: str) -> str:
    """Run a tool and return what it printed, failing loudly with its own words."""
    done = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if done.returncode != 0:
        sys.exit(f"{args[0]} failed on {args[-1]}:\n{done.stderr[-2000:]}")
    return done.stdout + done.stderr


def _decoder(path: Path) -> list[str]:
    """libvpx for WebM: ffmpeg's own VP9 decoder drops the alpha, and every box is the frame."""
    return ["-c:v", "libvpx-vp9"] if path.suffix == ".webm" else []


def _convert(gif: Path, webm: Path) -> None:
    _run(
        "ffmpeg", "-v", "error", "-y", "-i", str(gif),
        "-vf", "format=yuva420p", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
        "-auto-alt-ref", "0", "-b:v", "0", "-crf", "30", "-an", str(webm),
    )  # fmt: skip
    print(f"converted {gif.relative_to(stickers.DIR)} -> {webm.name}")


def _probe(path: Path) -> tuple[int, int, int]:
    """Width, height and length in ms. A still's length is 0."""
    out = _run(
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path),
    )  # fmt: skip
    data = json.loads(out)
    stream = data["streams"][0]
    seconds = float(data.get("format", {}).get("duration") or 0)
    return int(stream["width"]), int(stream["height"]), round(seconds * 1000)


def _box(path: Path, width: int, height: int) -> list[int]:
    """The smallest box holding every drawn pixel of every frame, from the alpha channel.

    `cropdetect` on the extracted alpha, never reset (`reset=0`) so it grows to the union of
    every frame, and with no frames skipped (`skip=0`) — its default ignores the first two,
    which in a sticker is where it is often smallest. Its last report is the answer.
    """
    out = _run(
        "ffmpeg", "-hide_banner", *_decoder(path), "-i", str(path),
        "-vf", f"alphaextract,cropdetect=limit={_ALPHA_FLOOR}:round=2:reset=0:skip=0",
        "-f", "null", "-",
    )  # fmt: skip
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", out)
    if not found:
        return [0, 0, width, height]
    w, h, x, y = (int(v) for v in found[-1])
    if w <= 0 or h <= 0:
        sys.exit(f"{path.relative_to(stickers.DIR)} has nothing drawn in it")
    return [x, y, w, h]


def main() -> None:
    folder = stickers.DIR
    if not folder.is_dir():
        sys.exit(f"no stickers folder at {folder}")

    rows: list[dict[str, object]] = []
    for kind in sorted(p for p in folder.iterdir() if p.is_dir()):
        if not _NAME.match(kind.name):
            sys.exit(f"{kind.name}/: a kind is lowercase and hyphenated")
        for gif in sorted(kind.glob("*.gif")):
            webm = gif.with_suffix(".webm")
            if not webm.exists():
                _convert(gif, webm)
        for path in sorted(kind.iterdir()):
            if path.name in _IGNORED or path.suffix == ".gif":
                continue
            where = path.relative_to(folder)
            if path.suffix not in stickers.FORMATS:
                sys.exit(f"{where}: a sticker is .webm (moving) or .png (still)")
            if not _NAME.match(path.stem):
                sys.exit(f"{where}: a style is lowercase and hyphenated")
            key = f"{kind.name}/{path.stem}"
            if any(r["key"] == key for r in rows):
                sys.exit(f"{key}: one file per style — a .webm and a .png share the name")
            width, height, ms = _probe(path)
            rows.append(
                {
                    "key": key,
                    "file": str(where),
                    "animated": stickers.FORMATS[path.suffix],
                    "duration_ms": ms,
                    "width": width,
                    "height": height,
                    "box": _box(path, width, height),
                }
            )

    index = folder / stickers.INDEX
    index.write_text(json.dumps({"stickers": rows}, indent=2) + "\n")
    print(f"{len(rows)} stickers -> {index}")


if __name__ == "__main__":
    main()
