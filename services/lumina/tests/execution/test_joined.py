"""An edited video's pieces, cut and joined in the final pass rather than encoded one by one.

The pieces used to be encoded each on its own and then again to be joined — on a five-minute
dub, 82 of 168 seconds spent on an encode the final pass threw away (20 November). These pin
what the one-pass join has to keep: every piece's framing and blurs in one graph without their
labels colliding, and the sound cut apart from the picture still lasting exactly as long.
"""

from __future__ import annotations

import re
from pathlib import Path

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import Framing, Size
from lumina.execution.compose.ffmpeg.assemble import _joined, _own_labels


async def _video(path: Path, colour: str, size: str, seconds: int, sound: bool) -> Path:
    args = ["-f", "lavfi", "-i", f"color=c={colour}:s={size}:d={seconds}:r=30"]
    if sound:
        args += ["-f", "lavfi", "-i", f"sine=d={seconds}:sample_rate=44100", "-c:a", "aac"]
    await ffmpeg.run(*args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path))
    return path


def _blurred(width: int, height: int) -> str:
    """A blur-backed framing with a blurred region on it: the chain with the most labels."""
    region = ffmpeg.Blur(x=0.1, y=0.1, w=0.3, h=0.2)
    return ffmpeg.place(
        Size(640, 360), Framing(background="blur"), ffmpeg.blur_chain([region], width, height)
    )


def test_each_piece_names_its_own_labels_and_leaves_inputs_alone() -> None:
    chain = _blurred(640, 360)
    mine = _own_labels(chain, 3)
    assert "[fbo]" in chain and "[fbo]" not in mine
    assert "[fbo_p3]" in mine
    assert _own_labels("[0:v]null[x]", 1) == "[0:v]null[x_p1]", "an input's stream is not a label"


def test_two_blurred_pieces_share_no_label() -> None:
    pieces = [
        ffmpeg.Piece(path=Path("a.mp4"), start_ms=0, end_ms=1000, chain=_blurred(640, 360)),
        ffmpeg.Piece(path=Path("b.mp4"), start_ms=0, end_ms=1000, chain=_blurred(480, 360)),
    ]
    graph = _joined(pieces, 1, "joined")
    #: Each label is written once where it is made and once where it is read; a third use is
    #: two pieces' filters on one pad, which ffmpeg refuses.
    for label in set(re.findall(r"\[([A-Za-z_]\w*)\]", graph)):
        assert graph.count(f"[{label}]") <= 2, label


async def test_blurred_pieces_of_two_uploads_render_in_one_pass(tmp_path: Path) -> None:
    red = await _video(tmp_path / "red.mp4", "red", "640x360", 3, sound=True)
    blue = await _video(tmp_path / "blue.mp4", "blue", "480x360", 3, sound=False)
    cuts = [(red, 500, 2000, True), (blue, 0, 1000, False), (red, 2000, 3000, True)]
    pieces, sounds = [], []
    for n, (path, a, b, has_sound) in enumerate(cuts):
        w, h = (640, 360) if path == red else (480, 360)
        pieces.append(ffmpeg.Piece(path=path, start_ms=a, end_ms=b, chain=_blurred(w, h)))
        sounds.append(
            await ffmpeg.cut_sound(
                path, tmp_path / f"s{n}.wav", start_ms=a, end_ms=b, silent=not has_sound
            )
        )

    out = await ffmpeg.stitch(sounds, None, tmp_path / "out.mp4", tmp_path, pieces=pieces)

    probe = await ffmpeg.probe(out)
    assert (probe.width, probe.height) == (640, 360)
    assert probe.has_audio, "the silent upload's piece got silence, not a gap in the join"
    assert abs(await ffmpeg.probe_duration_ms(out) - 3500) < 120, "1.5 s + 1 s + 1 s"
