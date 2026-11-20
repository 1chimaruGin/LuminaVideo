"""The captions, layers, stickers and mark put over the video: the filter graph, and the brand
mark's size and place.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.captions.lines import CaptionState
from lumina.execution.compose.ffmpeg import MARK_FILE
from lumina.execution.compose.stickers import Placed


def overlay_filter(
    states: list[CaptionState],
    work: Path,
    size: tuple[int, int],
    *,
    fps: int = 30,
    base: str = "",
    watermark: Path | None = None,
    layers: list[CaptionState] | None = None,
    span_ms: int | None = None,
    cover: dict[str, Any] | None = None,
    stickers: list[Placed] | None = None,
    video: str = "0:v",
) -> tuple[list[str], str]:
    """Build the ffmpeg inputs and filter graph that burn the captions in.

    `video` is the picture they go on: the first input's, or an edited video's pieces joined
    in the same graph (`ffmpeg.JOINED`), whose first input is then their sound alone.

    **One overlay, fed by a timed sequence** — not one overlay per caption.

    The obvious construction gives each still its own input and its own `overlay` gated with
    `enable='between(t,...)'`, and it is what this did. It is also O(n) filters: every frame of
    the video is pushed through every overlay in the chain, whether or not that caption is
    showing. Measured on a real track of 554 stills over a 200-second video, that chain costs
    32.3s against 15.1s for the version below — and the gap widens with the caption count,
    because one side grows and the other does not. A half-hour video runs to thousands of
    stills, where the chained form stops being slow and starts being unusable.

    Instead the stills are handed to the concat demuxer as a *video track* with a duration per
    frame, and composited in a single overlay.

    The track is NOT resampled to the video's frame rate. Overlay already holds a still until
    the next one arrives, and an `fps` filter here turned each full-frame still into thirty
    copies a second that ffmpeg queued far ahead of the video: on a 7:24 video the compose
    reached 5 GB and was still climbing when it took the machine's memory with it. Kept in
    `yuva420p` rather than `rgba` for the same reason — the format the overlay works in, at
    under two thirds of the size. Measured on 30s of real footage: 2.5 GB down to under 1 GB.

    Gaps between captions are filled with a transparent still, because concat plays its
    entries back to back and cannot leave a hole.

    `base` is filtering applied to the video before the captions land — scaling and cropping to
    the export shape. Doing it here rather than in an earlier pass is what lets a subtitling
    render encode once instead of twice.

    `layers` are the project's text layers (`rasterize_layers`), timed the same way captions
    are and laid as a second track under them: one overlay however many layers there are.

    `stickers` move, so they cannot join that track of stills: each is its own input and its
    own overlay (`stickers.Placed`), over the text layers and under the captions.

    Input order is fixed whatever is present — video 0, then the caption track, then the
    layer, then each sticker, then the mark — and each stage reads the index it was actually
    given.
    """
    if not states and not layers and not stickers:
        # No captions. Still a graph when there is reframing or a mark to apply — otherwise a
        # video with no cues would stream-copy straight through and come out in the source's
        # shape, unbranded.
        if not base and not watermark:
            return [], ""
        head = f"[{video}]{base}[plain]" if base else f"[{video}]null[plain]"
        brand, tail = _brand("[plain]", watermark, size, 1)
        return brand, f"{head};{tail}" if tail else f"{head.replace('[plain]', '[vout]')}"

    inputs: list[str] = []
    parts: list[str] = []
    label = f"[{video}]"
    stream = 1
    if base:
        parts.append(f"[{video}]{base}[base]")
        label = "[base]"
    #: The footage's own subtitles, blurred out under where ours go — on the framed picture,
    #: so it sits exactly behind the caption box whatever the source's shape.
    hidden = ffmpeg.Blur.of(cover) if cover and states else None
    if hidden is not None:
        parts.append(f"{label}{ffmpeg.blur_chain([hidden], size[0], size[1])}")
        label = "[fbo]"

    cap_stream: int | None = None
    if states:
        #: Padded to the end too, or the last caption stays up after its line is over.
        listing = _track(states, work, size, fps, until_ms=span_ms)
        inputs += ["-f", "concat", "-safe", "0", "-i", str(listing)]
        cap_stream = stream
        stream += 1

    if layers:
        #: Padded to the end of the video: overlay holds a track's last frame once it runs
        #: out, so a layer that ends early would otherwise stay on screen to the end.
        listing = _track(layers, work, size, fps, name="layers", until_ms=span_ms)
        inputs += ["-f", "concat", "-safe", "0", "-i", str(listing)]
        # Under the captions: text layers are furniture, a caption is the thing being read.
        parts.append(
            f"[{stream}:v]format=yuva420p[lyr];{label}[lyr]overlay=0:0:shortest=0[layered]"
        )
        label = "[layered]"
        stream += 1

    for n, sticker in enumerate(stickers or []):
        inputs += sticker.inputs()
        parts.append(sticker.chain(stream, label, f"[stk{n}]", ffmpeg.Size(*size)))
        label = f"[stk{n}]"
        stream += 1

    out = "[vout]" if watermark is None else "[capped]"
    if cap_stream is not None:
        parts.append(
            f"[{cap_stream}:v]format=yuva420p[cap];{label}[cap]overlay=0:0:shortest=0{out}"
        )
    else:
        # A layer or sticker was the last thing drawn; it is what the mark (or the output)
        # reads.
        parts[-1] = parts[-1].removesuffix(label) + out

    mark_inputs, mark = _brand("[capped]", watermark, size, stream)
    graph = ";".join(parts) + (f";{mark}" if mark else "")
    return inputs + mark_inputs, graph


def _track(
    states: list[CaptionState],
    work: Path,
    size: tuple[int, int],
    fps: int,
    name: str = "captions",
    until_ms: int | None = None,
) -> Path:
    """Lay timed stills end to end as a concat listing, with the gaps filled transparent.

    Each still ends where the next one starts, if that is sooner. Concat plays its entries one
    after another, so a still that overlapped the next pushed the next — and everything after
    it — later by the overlap. Two copies of a joined video's lines did that 48 times: the track
    ran 113 seconds longer than the video, every caption after the first pair was late, and the
    last ones came after the picture had ended. Clipped, the track stays on the video's clock
    whatever the windows say: a still with no time left before the next is not shown at all,
    and the next one is.
    """
    blank = work / "cap-blank.png"
    if not blank.exists():
        blank.write_bytes(_transparent(*size))
    #: The stills laid end to end with the gaps filled, which is the only shape concat accepts.
    rows: list[tuple[Path, float]] = []
    at = 0
    ordered = sorted(states, key=lambda x: x.start_ms)
    for i, state in enumerate(ordered):
        start = max(state.start_ms, at)
        end = state.end_ms if i + 1 == len(ordered) else min(state.end_ms, ordered[i + 1].start_ms)
        #: Shorter than a frame, it would never be seen — and given one anyway, it is a frame
        #: the rest of the track is late by.
        if (end - start) * fps < 1000:
            continue
        if start > at:
            rows.append((blank, (start - at) / 1000))
        rows.append((state.png, (end - start) / 1000))
        at = end
    if until_ms is not None and until_ms > at:
        rows.append((blank, (until_ms - at) / 1000))
    if not rows:
        #: Nothing long enough to show: a track that shows nothing, rather than no track.
        rows.append((blank, 1 / fps))
    listing = work / f"{name}.txt"
    listing.write_text(
        "".join(f"file '{png.resolve()}'\nduration {secs:.6f}\n" for png, secs in rows)
        # The concat demuxer drops the final entry's duration, so the last file is named twice:
        # once with its length, once to be the frame that ends the track.
        + f"file '{rows[-1][0].resolve()}'\n"
    )
    return listing


#: The mark's size and place, as shares of the frame's short edge — the Identity kit's
#: preview, which draws it in a 270 px frame: Lumina's mark 54 px wide (orb and word) and 12 px
#: in from the corner; a creator's own logo 20 px tall, at most 64 px wide.
MARK_WIDTH = 0.208
LOGO_HEIGHT = 0.074
LOGO_MAX_WIDTH = 0.237
MARK_INSET = 0.042


def _brand(
    label: str, logo: Path | None, size: tuple[int, int], stream: int
) -> tuple[list[str], str]:
    """The mark in the corner, if there is one: bottom right, as every export has it.

    Sized from the frame's *short* edge for the same reason the caption is: it is the dimension
    that does not change when one video is exported in three shapes, so the mark stays the same
    physical size on all of them instead of shrinking on the wide one. Lumina's own mark and a
    creator's logo are each sized as the Identity kit shows them, so what is previewed there is
    what every video carries.
    """
    if logo is None:
        return [], ""
    #: `stream` because the logo's input index depends on what came before it: the video is
    #: always 0, the caption track is 1 when there is one, and the mark follows. Hardcoding it
    #: put the mark on input 2 even when nothing occupied input 1, and ffmpeg then read the
    #: caption track's slot as the logo.
    short = min(size)
    inset = round(short * MARK_INSET)
    if logo.name == MARK_FILE:
        fit = f"scale={round(short * MARK_WIDTH)}:-1"
    else:
        tall, wide = round(short * LOGO_HEIGHT), round(short * LOGO_MAX_WIDTH)
        fit = f"scale={wide}:{tall}:force_original_aspect_ratio=decrease"
    return (
        ["-i", str(logo)],
        f"[{stream}:v]{fit},format=rgba[mark];{label}[mark]overlay=W-w-{inset}:H-h-{inset}[vout]",
    )


def _transparent(width: int, height: int) -> bytes:
    """A fully transparent PNG, for the stretches with no caption on screen."""
    import struct
    import zlib

    raw = b"".join(b"\x00" + b"\x00\x00\x00\x00" * width for _ in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
