"""A video's filmstrip: evenly spaced frames, side by side in one small JPEG.

The editor's video lane draws its clips from it — each clip shows the frames of the stretch it
plays — so the timeline shows the footage rather than coloured bars. One image per video, made
once: a video's bytes never change (assets are content-addressed), so neither does its strip,
and every timeline after the first loads it from the cache.
"""

from __future__ import annotations

from pathlib import Path

from lumina.execution.compose import ffmpeg

#: How tall each frame is, in pixels. The lane draws them about 44px tall; twice that keeps
#: them sharp on a high-density screen.
FRAME_HEIGHT = 90

#: The fewest and most frames a strip may hold. Enough that a long clip zoomed in still changes
#: picture along its length; few enough that the image stays a few dozen kilobytes.
FRAMES_MIN, FRAMES_MAX = 8, 120

#: Past this length, only keyframes are decoded. Every frame of an hour-long upload would take
#: minutes to read for a picture a few pixels wide; the light copy has a keyframe every second,
#: and an original's keyframes are close enough apart at a strip's spacing.
KEYFRAMES_ONLY_AFTER_MS = 10 * 60 * 1000


async def make(source: Path, out: Path, *, frames: int, duration_ms: int) -> None:
    """Write `frames` evenly spaced frames of `source`, left to right, to `out` as a JPEG.

    Each frame keeps the video's shape at `FRAME_HEIGHT` tall, so the strip is
    `frames` frame widths wide, and a reader finds a frame's width as the image's width divided
    by `frames`. Frame `k` is from about `(k + ½) / frames` of the way through.
    """
    frames = max(FRAMES_MIN, min(FRAMES_MAX, int(frames)))
    seconds = max(0.1, duration_ms / 1000)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_suffix(".part.jpg")
    await ffmpeg.run(
        *(["-skip_frame", "nokey"] if duration_ms > KEYFRAMES_ONLY_AFTER_MS else []),
        "-i",
        str(source),
        "-vf",
        # Even spacing, each frame scaled to one height keeping its shape (an even width, as
        # the encoder wants), then laid out in one row.
        f"fps={frames}/{seconds:.3f},scale=-2:{FRAME_HEIGHT},tile={frames}x1",
        "-frames:v",
        "1",
        "-q:v",
        "6",
        str(partial),
    )
    # Renamed into place, so a reader never sees half a file — or a strip someone is still
    # writing when two timelines ask for the same video at once.
    partial.replace(out)


#: The widths a poster is made at: a card asks for the next one up from its size on screen, so
#: one video has a few posters at most, not one for every card size.
POSTER_WIDTHS = (240, 480, 720, 1080)


def poster_width(wanted: int) -> int:
    """The poster width that covers `wanted` pixels, or the largest."""
    return next((w for w in POSTER_WIDTHS if w >= wanted), POSTER_WIDTHS[-1])


async def poster(source: Path, out: Path, *, at_s: float, width: int, video: bool) -> None:
    """One frame of `source`, `at_s` seconds in (a picture is itself), `width` wide keeping its
    shape, as a JPEG — what a card shows in place of downloading the whole video."""
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_suffix(".part.jpg")
    await ffmpeg.run(
        *(["-ss", f"{max(0.0, at_s):.2f}"] if video else []),
        "-i",
        str(source),
        "-vf",
        f"scale='min({width},iw)':-2",
        "-frames:v",
        "1",
        "-q:v",
        "4",
        str(partial),
    )
    partial.replace(out)
