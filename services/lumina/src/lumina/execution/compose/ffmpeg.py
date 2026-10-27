"""ffmpeg composition.

The default routing tier is image-plus-motion: generated stills with Ken Burns, parallax and
transitions cost roughly one percent of premium video generation and are good enough for most
short-form. That makes this file, not a video model, the thing that renders most videos.

Two details that matter and are easy to get wrong:

  - `zoompan` computes its zoom per *output* frame but samples the input at the input's size,
    so panning a still at its native resolution produces visible stepping. Upscaling first
    and letting zoompan work inside the larger frame removes it.
  - Every clip is normalised to the same size, pixel format, frame rate and timebase before
    concatenation. The concat demuxer does not resample; mismatched inputs produce a file
    that plays for some viewers and not others.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from lumina.config import get_settings

log = structlog.get_logger(__name__)

FPS = 30

#: Stills are upscaled by this before zoompan, so the per-frame zoom step lands on a
#: sub-pixel boundary in source space and the pan does not visibly stair-step.
#:
#: 1.5 is enough for a 1.14 maximum zoom. It was 2.0, which made every frame a 2160x3840
#: resample — nearly four times the pixels for no visible gain, and it took the render from
#: seconds to minutes.
OVERSAMPLE = 1.5


@dataclass(frozen=True, slots=True)
class Size:
    w: int
    h: int

    def __str__(self) -> str:
        """`WxH`, the form scale/zoompan's `s=` option expects."""
        return f"{self.w}x{self.h}"

    @property
    def wh(self) -> str:
        """`W:H` — crop and several other filters take colon-separated arguments, and
        silently fail to parse the `WxH` form with a confusing expression error."""
        return f"{self.w}:{self.h}"


#: Lumina's mark as every export carries it: the orb and the word, exactly as the Identity
#: kit previews it (`logo/lumina-mark.png`, rendered from that design at four times its size).
MARK_FILE = "lumina-mark.png"


def _find_own_logo() -> Path:
    """The nearest `logo/lumina-mark.png` above this file.

    Searched for rather than counted: in the repository it is six levels up, in the image it
    is copied to `/app/logo`, four. A fixed `parents[6]` raised `IndexError` at import in the
    container, and since the API imports this module, the API never started.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "logo" / MARK_FILE
        if candidate.is_file():
            return candidate
    return here.parent / MARK_FILE  # absent: `own_logo` then answers None


#: Our own mark, resolved at import for the same reason the Seamless worker is: `resolve`
#: touches the filesystem, and doing that inside a coroutine is the habit that matters in a
#: worker. Overridden by `WATERMARK_LOGO` where the file lives somewhere else.
_OWN_LOGO = _find_own_logo()


def own_logo() -> Path | None:
    """The mark burnt in when a channel has not asked for something else."""
    configured = get_settings().watermark_logo
    path = Path(configured) if configured else _OWN_LOGO
    return path if path.is_file() else None


def video_codec() -> list[str]:
    """The encoder settings every render shares.

    Measured on a 3:21 720p source scaled to 1080x1920, which is the shape of the real work:

        veryfast crf 20   66.0s   137 MB    (what this was)
        veryfast crf 23   67.7s   102 MB
        superfast crf 20  35.8s   193 MB
        superfast crf 23  34.3s   140 MB    (what this is)

    So: the same file size in a little over half the time. The preset is what buys the speed —
    `crf` barely moves it — and raising `crf` alongside gives the size back that a faster
    preset costs. Quality per bit is slightly lower than `veryfast` at the same size; on video
    every platform re-encodes on upload anyway, that is the right side of the trade.

    Two things that looked promising and were not, both measured rather than reasoned about:
    copying the audio instead of re-encoding it saved 0.1s, and not upscaling a 720p source to
    1080p saved 14% — decode and scaling dominate, not the pixel count of the output.

    Settable, because the right point on this curve depends on hardware nobody has measured yet.
    """
    settings = get_settings()
    return [
        "-c:v",
        "libx264",
        "-preset",
        settings.ffmpeg_preset,
        "-crf",
        str(settings.ffmpeg_crf),
    ]


#: What fills the frame around a picture that does not cover it.
BACKGROUNDS = ("black", "blur", "color")

#: A colour as the editor's picker gives it.
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass(frozen=True, slots=True)
class Framing:
    """Where the picture sits inside the export shape.

    `zoom` is measured from **fit**: at 1 the whole picture is visible and the rest of the
    frame is `background` (black bars, or a blurred enlargement of the same footage). Zooming
    in grows it until it covers the frame — that is "fill", and it is just a zoom, so there is
    one control rather than two modes that disagree. Past fill it crops.

    `x` and `y` say where the picture sits along whatever room is left over — or, once it
    overflows, which part of it is kept. Both are 0 at the left/top, 1 at the right/bottom,
    0.5 centred. One formula covers both cases: the picture's offset is `(frame - picture) * x`,
    negative when it overflows.

    The browser computes the same numbers (`Captions.tsx`, `framed`), which is what makes the
    preview the export.
    """

    x: float = 0.5
    y: float = 0.5
    zoom: float = 1.0
    background: str = "black"
    #: The fill when `background` is "color" — any colour the creator picks.
    color: str = "#000000"
    #: How blurred the backdrop is when `background` is "blur", 0 (barely) to 100. The default
    #: is the one blur there was before it could be chosen, so older projects look the same.
    blur: float = 40.0

    #: How far in a creator can go, measured from fit. A 16:9 source needs about 3.2 to fill a
    #: 9:16 frame, so this leaves room to crop in tighter than that.
    MAX_ZOOM = 10.0
    #: `blur` 40 is `gblur` sigma 6 on the eighth-size backdrop, and it scales from there.
    BACKDROP_SIGMA_AT_40 = 6.0

    @classmethod
    def of(cls, raw: object) -> Framing:
        """From whatever is stored, clamped — a bad value degrades to the default, never to a
        filter graph ffmpeg refuses half way through a render."""
        if not isinstance(raw, dict):
            return cls()

        def num(key: str, default: float, lo: float, hi: float) -> float:
            try:
                value = float(raw.get(key, default))
            except (TypeError, ValueError):
                return default
            if value != value:  # NaN
                return default
            return min(hi, max(lo, value))

        background = raw.get("background")
        return cls(
            x=num("x", 0.5, 0.0, 1.0),
            y=num("y", 0.5, 0.0, 1.0),
            zoom=num("zoom", 1.0, 1.0, cls.MAX_ZOOM),
            background=background if background in BACKGROUNDS else "black",
            color=str(raw.get("color")) if _HEX.match(str(raw.get("color", ""))) else "#000000",
            blur=num("blur", 40.0, 0.0, 100.0),
        )

    @property
    def backdrop_sigma(self) -> float:
        """The `gblur` sigma for the backdrop — never 0, which `gblur` refuses."""
        return max(0.3, self.BACKDROP_SIGMA_AT_40 * self.blur / 40)


#: The shapes a blur region can take.
BLUR_SHAPES = ("rect", "rounded", "ellipse")

#: A region's blur at full strength, as a share of the picture's short side. Set so the default
#: (40) makes ordinary burnt-in subtitle text unreadable; the editor uses the same number.
BLUR_REACH = 0.06

#: How much larger `gblur`'s sigma has to be to look like a browser's `blur()` of the same
#: radius. Measured, not derived: on the same strip of burnt-in text, CSS `blur(11.5px)` matched
#: `gblur` between sigma 17 and 23. Without this the preview hid a subtitle the export showed.
GBLUR_PER_CSS = 1.5


@dataclass(frozen=True, slots=True)
class Blur:
    """A region of the creator's footage to blur — an old subtitle, a logo, a username.

    Positioned on the **source picture**, as shares of its width and height from the top-left,
    not on the export frame: what it covers is in the footage, so it stays on it in every shape
    and however the picture is framed. `strength` 1-100 sets the blur radius as a share of the
    picture's short side, so the same setting looks the same on 720p and 4K.
    """

    x: float
    y: float
    w: float
    h: float
    shape: str = "rect"
    strength: float = 40.0
    start_ms: int = 0
    end_ms: int | None = None
    #: Which upload it is on, when a project joins several. None is the project's own.
    asset_id: str | None = None

    @classmethod
    def of(cls, raw: object) -> Blur | None:
        """From whatever is stored, clamped into the picture — or None if it covers nothing."""
        if not isinstance(raw, dict):
            return None
        try:
            x = min(1.0, max(0.0, float(raw.get("x", 0))))
            y = min(1.0, max(0.0, float(raw.get("y", 0))))
            w = min(1.0 - x, max(0.0, float(raw.get("w", 0))))
            h = min(1.0 - y, max(0.0, float(raw.get("h", 0))))
            strength = min(100.0, max(1.0, float(raw.get("strength", 40))))
            start = max(0, int(raw.get("start_ms") or 0))
            end = raw.get("end_ms")
            end_ms = None if end is None else int(end)
        except (TypeError, ValueError):
            return None
        if w <= 0 or h <= 0 or (end_ms is not None and end_ms <= start):
            return None
        shape = raw.get("shape")
        asset = raw.get("asset_id")
        return cls(
            x,
            y,
            w,
            h,
            shape if shape in BLUR_SHAPES else "rect",
            strength,
            start,
            end_ms,
            str(asset) if asset else None,
        )


def _even(v: float) -> int:
    return max(2, int(v) // 2 * 2)


def blur_chain(blurs: list[Blur], width: int, height: int, offset_ms: int = 0) -> str:
    """A filter chain that blurs each region of a `width`x`height` source, or "".

    One input, one output — labelled `[fbo]` — so it can be put ahead of any other chain.
    Each region is cut out with a margin, blurred, cut back to its own size and laid back on
    the picture: blurring the region alone would leave its edges sharp, because the blur would
    have nothing outside them to spread into, and text crossing the edge would stay readable.

    Rounded and oval regions get an alpha mask drawn once (a single frame, which the merge
    repeats) rather than computed on every frame of the video. Edges are feathered a couple of
    pixels so the shape does not look cut out with scissors.

    `offset_ms` is where this stretch starts in the source, for a clip cut out of the middle:
    a region's window is in the source's time, and a cut clip's own clock starts at zero.
    """
    if not blurs:
        return ""
    parts: list[str] = []
    current = ""
    for i, b in enumerate(blurs):
        x, y = _even(b.x * width) if b.x else 0, _even(b.y * height) if b.y else 0
        w = min(_even(b.w * width), _even(width - x))
        h = min(_even(b.h * height), _even(height - y))
        sigma = max(1.0, b.strength / 100 * BLUR_REACH * min(width, height) * GBLUR_PER_CSS)
        margin = int(sigma * 2) + 2
        ox, oy = max(0, x - margin), max(0, y - margin)
        ow = _even(min(width, x + w + margin) - ox)
        oh = _even(min(height, y + h + margin) - oy)

        parts.append(f"{current}split=2[fb{i}m][fb{i}s]")
        cut = (
            f"[fb{i}s]crop={ow}:{oh}:{ox}:{oy},gblur=sigma={sigma:.1f},"
            f"crop={w}:{h}:{x - ox}:{y - oy}"
        )
        if b.shape == "rect":
            parts.append(f"{cut}[fb{i}b]")
        else:
            cx, cy = (w - 1) / 2, (h - 1) / 2
            if b.shape == "ellipse":
                edge = f"(1-sqrt(pow((X-{cx:.1f})/{w / 2:.1f},2)+pow((Y-{cy:.1f})/{h / 2:.1f},2)))"
                feather = 3 / min(w, h) * 2
                alpha = f"255*clip({edge}/{feather:.4f},0,1)"
            else:
                r = min(w, h) * 0.25
                dx = f"max(abs(X-{cx:.1f})-{w / 2 - r:.1f},0)"
                dy = f"max(abs(Y-{cy:.1f})-{h / 2 - r:.1f},0)"
                alpha = f"255*clip(({r:.1f}-hypot({dx},{dy}))/2,0,1)"
            parts.append(f"{cut},format=yuva420p[fb{i}c]")
            parts.append(f"color=c=black:s={w}x{h}:d=0.04,format=gray,geq=lum='{alpha}'[fb{i}k]")
            parts.append(f"[fb{i}c][fb{i}k]alphamerge[fb{i}b]")

        clock = f"t+{offset_ms / 1000:.3f}" if offset_ms else "t"
        if b.end_ms is not None:
            enable = f":enable='between({clock},{b.start_ms / 1000:.3f},{b.end_ms / 1000:.3f})'"
        elif b.start_ms:
            enable = f":enable='gte({clock},{b.start_ms / 1000:.3f})'"
        else:
            enable = ""
        out = "[fbo]" if i == len(blurs) - 1 else f"[fb{i}o]"
        parts.append(f"[fb{i}m][fb{i}b]overlay={x}:{y}{enable}{out}")
        current = out
    return ";".join(parts)


def _after(pre: str, chain: str) -> str:
    """`chain`, run on the output of `pre` when there is one."""
    return f"{pre};[fbo]{chain}" if pre else chain


def place(size: Size, framing: Framing | None = None, pre: str = "") -> str:
    """The filter that puts footage into an export shape: fit, zoom, position, background.

    Written against `iw`/`ih` rather than probed dimensions, so the same string serves any
    source and nothing has to be measured first. `ceil(…/2)*2` keeps sides even, which x264
    needs.

    Black is pad-then-crop, so it is a plain chain. Blur splits the footage: one copy is
    covered, shrunk, blurred, darkened and scaled back up as the backdrop — blurring at an
    eighth of the size is the same picture at a sixty-fourth of the cost — and the other is
    the picture, overlaid at its offset. Overlay clips whatever hangs past the frame, so the
    same graph covers fit and crop alike.
    """
    f = framing or Framing()
    w, h = size.w, size.h
    scale = f"min({w}/iw,{h}/ih)*{f.zoom:.4f}"
    picture = f"scale=w='ceil(iw*{scale}/2)*2':h='ceil(ih*{scale}/2)*2'"

    if f.background == "blur":
        bw, bh = max(2, round(w / 8 / 2) * 2), max(2, round(h / 8 / 2) * 2)
        cover = f"max({bw}/iw,{bh}/ih)"
        return _after(
            pre,
            "split=2[fr_b][fr_f];"
            f"[fr_b]scale=w='ceil(iw*{cover}/2)*2':h='ceil(ih*{cover}/2)*2',crop={bw}:{bh},"
            f"gblur=sigma={f.backdrop_sigma:.2f},eq=brightness=-0.12,scale={w}:{h}[fr_bg];"
            f"[fr_f]{picture}[fr_fg];"
            f"[fr_bg][fr_fg]overlay=x='(W-w)*{f.x:.4f}':y='(H-h)*{f.y:.4f}',setsar=1",
        )

    #: Black, or the colour the creator picked — ffmpeg takes it as 0xRRGGBB.
    fill = f"0x{f.color[1:]}" if f.background == "color" else "black"
    return _after(
        pre,
        f"{picture},"
        f"pad=w='max(iw,{w})':h='max(ih,{h})':x='(ow-iw)*{f.x:.4f}':y='(oh-ih)*{f.y:.4f}'"
        f":color={fill},"
        f"crop={size.wh}:x='(iw-{w})*{f.x:.4f}':y='(ih-{h})*{f.y:.4f}',"
        "setsar=1",
    )


@dataclass(frozen=True, slots=True)
class Rect:
    """Where the picture sits in the frame, as shares of the frame — `left` and `top` negative
    and `w`/`h` past 1 where it is cropped."""

    left: float
    top: float
    w: float
    h: float


def picture_rect(size: Size, source: Size, framing: Framing | None = None) -> Rect:
    """The picture's place in the frame: `place`'s arithmetic, as numbers. The browser's
    `framed` is the same, so a caption pinned to the picture lands on the same spot of it in
    the preview and the export."""
    f = framing or Framing()
    scale = min(size.w / source.w, size.h / source.h) * f.zoom
    w, h = source.w * scale / size.w, source.h * scale / size.h
    return Rect(left=(1 - w) * f.x, top=(1 - h) * f.y, w=w, h=h)


ASPECTS: dict[str, Size] = {
    "9:16": Size(1080, 1920),
    "1:1": Size(1080, 1080),
    "16:9": Size(1920, 1080),
    "4:3": Size(1440, 1080),
    "3:4": Size(1080, 1440),
    "2:1": Size(2160, 1080),
}

#: The footage's own shape — "Original aspect ratio" in the editor. Not in `ASPECTS` because its
#: size is a property of each video, not of the shape: see `size_for`.
ORIGINAL = "original"
#: Every shape a video can be exported in.
SHAPES: tuple[str, ...] = (*ASPECTS, ORIGINAL)
#: Every fixed shape is 1080 on its short side, and the original is sized to match.
_SHORT_EDGE = 1080
#: A panorama is not made 1080 tall at any cost: past this the long side is capped instead.
_LONG_EDGE = 3840


def size_for(aspect: str, source: Size | None = None) -> Size | None:
    """The pixel size of an export shape, or None for one that does not exist.

    `source` is the footage's size, needed only for `ORIGINAL`, which keeps its ratio at the
    same 1080 short edge the fixed shapes use. Without it — nothing uploaded, or the size not
    yet measured — the original is the widest common shape rather than a failed render.
    """
    if aspect != ORIGINAL:
        return ASPECTS.get(aspect)
    if source is None or source.w <= 0 or source.h <= 0:
        return ASPECTS["16:9"]
    scale = min(_SHORT_EDGE / min(source.w, source.h), _LONG_EDGE / max(source.w, source.h))
    #: Even on both sides: H.264 in yuv420p will not encode an odd width or height.
    return Size(max(2, round(source.w * scale / 2) * 2), max(2, round(source.h * scale / 2) * 2))


class FfmpegError(RuntimeError):
    def __init__(self, args: list[str], stderr: str) -> None:
        tail = stderr.strip().splitlines()[-6:]
        super().__init__("ffmpeg failed: " + " ".join(args[:6]) + "\n" + "\n".join(tail))


def available() -> bool:
    return shutil.which("ffmpeg") is not None


#: Told how far an encode has got, as a share of its output from 0 to 1.
Progress = Callable[[float], Awaitable[None]]


async def run(*args: str, total_ms: int | None = None, on_progress: Progress | None = None) -> None:
    """Run ffmpeg, quietly, and surface only the tail of stderr on failure.

    With `on_progress` and the output's length, ffmpeg reports how much it has written
    (`-progress pipe:1`), and each whole percent more is passed on — the export's progress is
    almost entirely this one encode, so this is what makes the number move.
    """
    report = on_progress is not None and bool(total_ms)
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        *(["-progress", "pipe:1", "-nostats"] if report else []),
        *args,
        # DEVNULL, not inherited: under a test runner or a daemonised worker, stdin may be a
        # closed or captured pipe, and ffmpeg will block on it forever rather than exiting.
        # `-nostdin` covers ffmpeg's own reads; this covers everything else.
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        err = await _finish(proc, total_ms if report else None, on_progress)
    except BaseException:
        #: Cancelled — a worker stopping for a deploy hands its job back — or failed reading
        #: progress. Left running, the encode carried on beside the one that replaced it: two
        #: full-HD encodes of the same long video, which is how a render box runs out of memory.
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(proc.wait(), timeout=5)
        raise
    if proc.returncode != 0:
        raise FfmpegError(list(args), err.decode("utf-8", "replace"))


async def _finish(
    proc: asyncio.subprocess.Process, total_ms: int | None, on_progress: Progress | None
) -> bytes:
    """Wait for ffmpeg, reporting progress when asked; its stderr."""
    if total_ms is None or on_progress is None:
        _, err = await proc.communicate()
    else:
        assert proc.stdout is not None and proc.stderr is not None

        async def follow(stdout: asyncio.StreamReader) -> None:
            told = -1
            async for raw in stdout:
                key, _, value = raw.decode("ascii", "replace").strip().partition("=")
                #: Microseconds, whatever the `_ms` in the older key's name says.
                if key != "out_time_us" or not value.isdigit():
                    continue
                share = min(1.0, int(value) / 1000 / total_ms)
                if int(share * 100) > told:
                    told = int(share * 100)
                    await on_progress(share)

        #: Both pipes at once: a stderr left unread can fill and stall ffmpeg mid-encode.
        _, err = await asyncio.gather(follow(proc.stdout), proc.stderr.read())
        await proc.wait()
    return err


async def still(path: Path, size: Size, c0: str, c1: str) -> Path:
    """Synthesize a placeholder frame.

    Stands in for a generated image while no paid provider is wired up, so the rest of the
    pipeline can be exercised — and watched — without spending anything.
    """
    await run(
        "-f",
        "lavfi",
        "-i",
        f"gradients=s={size}:c0={c0}:c1={c1}:x0=0:y0=0:x1={size.w}:y1={size.h}:d=1",
        "-frames:v",
        "1",
        str(path),
    )
    return path


async def thumbnail(source: Path, out: Path, *, at_ms: int = 0, longest: int = 384) -> Path:
    """One small JPEG of a picture or a frame of a clip — what a model is shown to say what
    the footage is of. Small on purpose: it is read, not watched, and every pixel is tokens."""
    seek = ["-ss", f"{max(0, at_ms) / 1000:.3f}"] if at_ms else []
    await run(
        *seek,
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        f"scale='if(gt(iw,ih),{longest},-2)':'if(gt(iw,ih),-2,{longest})'",
        "-q:v",
        "5",
        str(out),
    )
    return out


async def frames(
    source: Path, out_dir: Path, at_ms: list[int], *, longest: int = 384, parallel: int = 4
) -> list[Path | None]:
    """One `thumbnail` at each of `at_ms`, in order; None where a frame could not be taken.

    A seek per frame rather than one pass with a `select` filter: a single pass decodes the
    whole video to reach its last frame, which on a two-hour film is minutes of work for a
    few hundred stills, while a seek lands on the nearest keyframe and decodes a moment.
    """
    gate = asyncio.Semaphore(parallel)

    async def one(i: int, at: int) -> Path | None:
        async with gate:
            try:
                return await thumbnail(
                    source, out_dir / f"frame-{i:05d}.jpg", at_ms=at, longest=longest
                )
            except FfmpegError as exc:
                log.warning("ffmpeg.frame_skipped", at_ms=at, error=str(exc)[:200])
                return None

    return list(await asyncio.gather(*(one(i, at) for i, at in enumerate(at_ms))))


async def silence(path: Path, ms: int) -> Path:
    """A silent track of a known length. Real narration replaces this at the voice stage."""
    await run(
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t",
        f"{ms / 1000:.3f}",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(path),
    )
    return path


async def ken_burns(image: Path, out: Path, *, ms: int, size: Size, zoom_in: bool) -> Path:
    """One still becomes one moving clip.

    Two passes on purpose. `-loop 1` decodes the same still once per output frame, so any
    filter placed ahead of zoompan runs on every frame — a scale in that chain resampled the
    image 150 times per clip and took the render from seconds to minutes. Pre-scaling once
    and looping the result leaves only the pan as per-frame work.

    Alternating zoom direction between scenes is what stops a run of Ken Burns shots reading
    as a slideshow with one effect stuck on.
    """
    frames = max(2, round(ms / 1000 * FPS))
    big = Size(round(size.w * OVERSAMPLE), round(size.h * OVERSAMPLE))

    # Pass 1: resample once.
    scaled = out.with_name(out.stem + "-src.png")
    await run(
        "-i",
        str(image),
        "-vf",
        f"scale={big}:force_original_aspect_ratio=increase,crop={big.wh}",
        "-frames:v",
        "1",
        str(scaled),
    )

    # Pass 2: pan. The step is derived from the frame count, so the move always completes
    # exactly at the end of the clip whatever its duration — a fixed per-frame increment
    # either finishes early on a long scene or gets cut short on a brief one.
    span = 0.14
    z = (
        f"min(1.0+{span}*on/{frames},{1.0 + span:.4f})"
        if zoom_in
        else f"max({1.0 + span:.4f}-{span}*on/{frames},1.0)"
    )
    await run(
        "-loop",
        "1",
        "-i",
        str(scaled),
        "-filter_complex",
        (
            f"[0:v]zoompan=z='{z}':d={frames}:s={size}:fps={FPS}"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)',"
            f"format=yuv420p,setsar=1[v]"
        ),
        "-map",
        "[v]",
        "-frames:v",
        str(frames),
        *video_codec(),
        "-r",
        str(FPS),
        "-video_track_timescale",
        "90000",
        str(out),
    )
    scaled.unlink(missing_ok=True)
    return out


#: Spoken windows closer than this are one window: unmuting the original for a breath
#: between two lines reads as the background flickering, not as a pause.
DUB_JOIN_MS = 250

#: How long the original takes to fall away before a dubbed line, and to come back after it.
#: Short enough not to eat the sound between lines; long enough not to click.
DUB_FADE_MS = 100


def _spoken_gain(windows: list[tuple[int, int]], fade_ms: int) -> str:
    """An ffmpeg expression in `t`: 0 inside the spoken windows, 1 away from them, a straight
    ramp over `fade_ms` either side. The windows are merged further apart than two fades, so
    multiplying them is the same as taking the least."""
    fade = max(fade_ms, 1) / 1000
    return "*".join(
        f"clip(max(({a / 1000:.3f}-t)/{fade},(t-{b / 1000:.3f})/{fade}),0,1)" for a, b in windows
    )


#: How far music falls while the voice speaks, as a share of its own level: low enough that
#: the words are clear over it, high enough that the music is still plainly there.
MUSIC_UNDER_VOICE = 0.35

#: How long the music takes to fade away at the end of the video.
MUSIC_FADE_OUT_MS = 2000


@dataclass(frozen=True, slots=True)
class MusicBed:
    """Background music under a dub: its file, how loud, and how it behaves.

    `windows` are where the voice speaks, in the finished video's time; with `duck` the music
    dips to `MUSIC_UNDER_VOICE` of its level in them. `total_ms` is the finished video's
    length, which the music is looped or padded to and cut at, so it can never make the video
    longer or shorter than its picture.

    It comes in at `start_ms` of the video, playing the file from `in_ms`, and stops at
    `end_ms` (the video's end when None) — where the timeline's music bar was placed.
    """

    path: Path
    total_ms: int
    volume: float = 0.3
    duck: bool = True
    loop: bool = True
    fade_out: bool = True
    windows: tuple[tuple[int, int], ...] = ()
    start_ms: int = 0
    in_ms: int = 0
    end_ms: int | None = None

    @property
    def span(self) -> tuple[int, int]:
        """Where in the video it plays, held inside the video."""
        start = min(max(0, self.start_ms), self.total_ms)
        end = self.total_ms if self.end_ms is None else self.end_ms
        return start, min(max(start, end), self.total_ms)


def music_bed(source: str, out: str, bed: MusicBed) -> str:
    """The music as one filter chain: exactly as long as the video, at its level, dipping under
    the voice and fading out where it stops."""
    start, end = bed.span
    chain: list[str] = []
    #: Into the file first, then cut to the bar's length and moved to where the bar begins —
    #: a looped input carries on from the file's start after `in_ms`, as the preview does.
    if bed.in_ms > 0:
        chain += [f"atrim=start={bed.in_ms / 1000:.3f}", "asetpts=PTS-STARTPTS"]
    if start > 0 or end < bed.total_ms:
        chain.append(f"atrim=end={(end - start) / 1000:.3f}")
    #: Moved by its timestamps, the gap before it filled with silence. Not `adelay`: its
    #: frames' timestamps came out short, and the `atrim` below cut the video's sound early.
    if start > 0:
        chain += [f"asetpts=PTS-STARTPTS+{start / 1000:.3f}/TB", "aresample=async=1:first_pts=0"]
    chain += ["apad", f"atrim=end={bed.total_ms / 1000:.3f}", "asetpts=PTS-STARTPTS"]
    if bed.duck and bed.windows:
        gain = _spoken_gain(list(bed.windows), DUB_FADE_MS)
        rest = 1 - MUSIC_UNDER_VOICE
        chain += [
            "asetnsamples=n=240",
            f"volume='{bed.volume:.3f}*({MUSIC_UNDER_VOICE}+{rest:.2f}*({gain}))':eval=frame",
        ]
    else:
        chain.append(f"volume={bed.volume:.3f}")
    if bed.fade_out and end - start > 2 * MUSIC_FADE_OUT_MS:
        fade = (end - MUSIC_FADE_OUT_MS) / 1000
        chain.append(f"afade=t=out:st={fade:.3f}:d={MUSIC_FADE_OUT_MS / 1000:.3f}")
    return f"[{source}]{','.join(chain)}[{out}]"


async def stitch(
    clips: list[Path],
    audio: Path | None,
    out: Path,
    workdir: Path,
    *,
    captions: tuple[list[str], str] | None = None,
    keep_under: list[tuple[int, int]] | None = None,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
    music: MusicBed | None = None,
    has_sound: bool = True,
    level: float = 1.0,
    total_ms: int | None = None,
    on_progress: Progress | None = None,
) -> Path:
    """Concatenate the clips, burn in the captions, and mux the narration over them.

    `on_progress`, with the finished video's length, is told how far the encode has got.

    `level` is the clips' own sound's volume where no voice goes over it — a subtitled video
    or a clip turned down under its music. (Under a dub the same setting is `volume`, applied
    in `dub_under`.) Only for clips that have not had it applied as they were cut.

    With `keep_under`, the narration is a dub: the clips' own sound stays, silenced only in
    those windows (`dub_under`), instead of being replaced by it. With `music`, background
    music goes under whatever the video sounds like (`music_bed`); `has_sound` says whether
    the clips carry any sound of their own for it to go under.

    Captions are overlaid in the *same* pass as the concatenation rather than in a second one.
    Burning them afterwards would decode and re-encode the whole video a second time, which
    doubles the most expensive stage in the product for no gain in quality — and generational
    loss from a second lossy encode is real, even if it is subtle.

    The tradeoff is that a captioned render cannot stream-copy the video. That is unavoidable:
    an overlay is a change to the pixels, so the frames have to be re-encoded whatever order
    the passes run in.
    """
    listing = workdir / "concat.txt"
    listing.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))

    caption_inputs, graph = captions or ([], "")

    args = ["-f", "concat", "-safe", "0", "-i", str(listing)]
    args += caption_inputs
    if audio is not None:
        args += ["-i", str(audio)]
    #: After the narration, so the narration's index below is unchanged by it.
    music_index = caption_inputs.count("-i") + 1 + (1 if audio is not None else 0)
    if music is not None:
        args += [*(["-stream_loop", "-1"] if music.loop else []), "-i", str(music.path)]

    mixed = audio is not None and keep_under is not None
    #: Counted, as below: the narration follows the caption inputs.
    voice_index = caption_inputs.count("-i") + 1
    under = (
        dub_under(
            "0:a", f"{voice_index}:a", "aout", keep_under or [], fade_ms=fade_ms, volume=volume
        )
        if mixed
        else ""
    )

    #: The original alone, turned up or down: no voice, and a level that is not as it was.
    leveled = audio is None and has_sound and abs(level - 1.0) > 1e-3
    lift = f"[0:a]volume={level:.3f}[orig]" if leveled else ""

    #: With music, the sound is built here whatever it is under — the dub over the original,
    #: the dub alone, or the original alone — and the music mixed into that, as one output.
    scored = ""
    if music is not None:
        base = (
            "[aout]"
            if mixed
            else f"[{voice_index}:a]"
            if audio is not None
            else ("[orig]" if leveled else "[0:a]")
            if has_sound
            else ""
        )
        bed = music_bed(f"{music_index}:a", "bed", music)
        final = (
            f"{base}[bed]amix=inputs=2:duration=first:normalize=0[afinal]"
            if base
            else "[bed]anull[afinal]"
        )
        scored = ";".join(x for x in (under, lift, bed, final) if x)
    #: No music: the leveled original is the whole sound.
    alone = f"[0:a]volume={level:.3f}[aout]" if leveled and music is None else ""

    if graph:
        # Counted, not derived from the length of the argument list.
        #
        # This was `1 + len(caption_inputs) // 2`, which held only while every caption was its
        # own `-i file` pair. The caption track is now one concat input written as six
        # arguments, so the arithmetic put the narration on input 4 when it was on input 2 —
        # and ffmpeg would have mapped whatever it found there, or refused.
        audio_index = caption_inputs.count("-i") + 1
        sound = scored or under or alone
        args += ["-filter_complex", f"{graph};{sound}" if sound else graph, "-map", "[vout]"]
        args += [*video_codec(), "-pix_fmt", "yuv420p"]
        if scored:
            args += ["-map", "[afinal]"]
        elif mixed or alone:
            args += ["-map", "[aout]"]
        elif audio is not None:
            args += ["-map", f"{audio_index}:a:0"]
        else:
            # The source's own sound.
            #
            # Mapping `[vout]` alone maps *only* that: with captions burnt in and no separate
            # narration — which is every subtitling render — the finished video came out
            # silent. `?` because a source without an audio track is legal and must not fail
            # the render.
            args += ["-map", "0:a?"]
    else:
        args += ["-c:v", "copy"]
        if scored:
            args += ["-filter_complex", scored, "-map", "0:v:0", "-map", "[afinal]"]
        elif mixed:
            args += ["-filter_complex", under, "-map", "0:v:0", "-map", "[aout]"]
        elif alone:
            args += ["-filter_complex", alone, "-map", "0:v:0", "-map", "[aout]"]
        elif audio is not None:
            args += ["-map", "0:v:0", "-map", "1:a:0"]

    if music is not None:
        # Bounded by length, not by `-shortest`. The bed is already padded and trimmed to the
        # video's exact length in `music_bed`, so the picture is the only thing `-shortest`
        # could have protected — and it does not: with a filter graph the muxer stops when the
        # first stream *signals* the end, which the audio encoder does early out of its own
        # buffer, and a five-second edit came out at 4.45s. `-t` names the length the bed was
        # trimmed to and is exact.
        args += ["-c:a", "aac", "-b:a", "160k", "-t", f"{music.total_ms / 1000:.3f}"]
    elif audio is not None:
        # `-shortest` so a narration longer than the picture does not extend the video with
        # a frozen last frame, which is the usual way this goes wrong.
        args += ["-c:a", "aac", "-b:a", "160k", "-shortest"]
    elif alone:
        # Re-encoded, not copied: the level is a filter on the sound.
        args += ["-c:a", "aac", "-b:a", "160k"]
    elif graph:
        # Copied, not re-encoded: the clips this concatenates were written by `cut`, so the
        # track is already AAC and a second pass would cost time to lose quality.
        args += ["-c:a", "copy"]

    args += ["-movflags", "+faststart", str(out)]

    await run(*args, total_ms=total_ms, on_progress=on_progress)
    log.info(
        "compose.stitch",
        clips=len(clips),
        audio=audio is not None,
        music=music is not None,
        captions=len(caption_inputs) // 2,
        out=out.name,
    )
    return out


async def probe_duration_ms(path: Path) -> int:
    """Read a rendered file's real duration, rather than trusting what we asked for."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(path),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate()
    try:
        return round(float(out.decode().strip()) * 1000)
    except ValueError:
        return 0


@dataclass(frozen=True, slots=True)
class Probe:
    """What a source file actually is, as opposed to what the client claimed it was."""

    duration_ms: int
    width: int
    height: int
    has_audio: bool

    @property
    def aspect(self) -> str:
        """The closest delivery aspect. Used to pick a default, never to constrain output —
        one storyboard still produces all three."""
        if not self.height:
            return "9:16"
        ratio = self.width / self.height
        return min(ASPECTS, key=lambda a: abs(ratio - ASPECTS[a].w / ASPECTS[a].h))


async def probe(path: Path) -> Probe:
    """Dimensions, duration and whether there is anything to transcribe.

    Everything downstream sizes itself from these numbers, so they are measured rather than
    taken from the upload's metadata — a client can claim anything, and a mis-stated duration
    silently produces captions that drift further out of sync the longer the video runs.
    """
    proc = await asyncio.create_subprocess_exec(
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration:stream=codec_type,width,height",
        "-of",
        "json",
        str(path),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise FfmpegError(["ffprobe", str(path)], err.decode("utf-8", "replace"))

    data: dict[str, Any] = json.loads(out or b"{}")
    streams: list[dict[str, Any]] = data.get("streams") or []
    video: dict[str, Any] = next((s for s in streams if s.get("codec_type") == "video"), {})

    duration = _ms(data.get("format", {}).get("duration"))
    if not duration:
        # Some containers carry no duration in their header, and every file a browser records
        # is one of them: MediaRecorder writes WebM as a stream, so the field is only known
        # once the file ends and is never written back. Falling through to a decode is the
        # only way to learn the length, and reporting zero would silently mistime everything
        # downstream that sizes itself from it.
        duration = max((_ms(s.get("duration")) for s in streams), default=0)
    if not duration:
        duration = await _decoded_duration_ms(path)

    return Probe(
        duration_ms=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
    )


def _ms(value: object) -> int:
    """Seconds as a string, in milliseconds. Zero for anything unparseable — including the
    literal "N/A" ffprobe emits when a container does not state a duration."""
    try:
        return round(float(str(value)) * 1000)
    except (TypeError, ValueError):
        return 0


async def _decoded_duration_ms(path: Path) -> int:
    """How long a file really is, by decoding it and discarding the output.

    The expensive answer, so it is only asked when the container did not carry one. `-f null`
    writes nothing; the length comes back on stderr as the last `time=` ffmpeg printed.
    """
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-i",
        str(path),
        "-f",
        "null",
        "-",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()

    found = re.findall(r"time=(\d+):(\d\d):(\d\d(?:\.\d+)?)", err.decode("utf-8", "replace"))
    if not found:
        return 0
    hours, minutes, seconds = found[-1]
    return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)


async def extract_audio(source: Path, out: Path) -> Path:
    """Pull the speech out of a video, mono 16 kHz — what every ASR model wants.

    Downmixing and downsampling here rather than at the transcriber is deliberate: it is the
    same conversion for every model, it shrinks what crosses the network by an order of
    magnitude, and doing it once means a re-transcribe never re-decodes the video.
    """
    await run(
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out),
    )
    return out


async def watchable(source: Path, out: Path, *, short_side: int = 360, fps: int = 2) -> Path:
    """A small copy of a video for a model to watch: low resolution, few frames a second,
    mono speech.

    A model samples about one frame a second at a few hundred pixels whatever it is sent, so
    the full upload only costs time crossing the network — an hour of 1080p is gigabytes, and
    the Files API takes two at most. The sound stays, because tone of voice is half of what
    watching adds over stills.
    """
    await run(
        "-i",
        str(source),
        "-vf",
        f"scale='if(gt(iw,ih),-2,{short_side})':'if(gt(iw,ih),{short_side},-2)',fps={fps}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "32",
        "-c:a",
        "aac",
        "-ac",
        "1",
        "-b:a",
        "48k",
        str(out),
    )
    return out


def fill_zoom(width: int, height: int, size: Size) -> float:
    """The zoom, measured from fit, at which a `width`x`height` picture covers `size`."""
    if not (width and height and size.w and size.h):
        return 1.0
    picture, frame = width / height, size.w / size.h
    return max(picture / frame, frame / picture)


#: How long a scene takes to fade in from black and out to it, with the "Fade" transition.
FADE_MS = 300


async def fade_edges(clip: Path, out: Path, *, ms: int) -> Path:
    """A clip that rises from black and sinks to it at its ends — the "Fade" between scenes.

    Done on each clip rather than as a crossfade, so every scene keeps exactly its length and
    the narration laid over the joined video stays on its words.
    """
    d = min(FADE_MS, ms // 4) / 1000
    end = max(0.0, ms / 1000 - d)
    await run(
        "-i",
        str(clip),
        "-an",
        "-vf",
        f"fade=t=in:st=0:d={d:.3f},fade=t=out:st={end:.3f}:d={d:.3f}",
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        str(out),
    )
    return out


async def held(
    image: Path,
    out: Path,
    *,
    ms: int,
    size: Size,
    framing: Framing | None = None,
    pre: str = "",
) -> Path:
    """One picture held for `ms`, placed in the frame the way the creator framed it.

    The framed counterpart to `ken_burns`, for a narrated video whose pictures have been
    fitted, filled, zoomed, moved or blurred: the picture sits where it was put, because a
    drifting pan would undo the very placement that was chosen. Same encode as the other
    clips, so they join without converting.
    """
    await run(
        "-loop",
        "1",
        "-i",
        str(image),
        "-t",
        f"{ms / 1000:.3f}",
        "-an",
        "-vf",
        place(size, framing, pre),
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-video_track_timescale",
        "90000",
        str(out),
    )
    return out


async def bed(
    source: Path,
    out: Path,
    *,
    ms: int,
    size: Size,
    framing: Framing | None = None,
    pre: str = "",
) -> Path:
    """The creator's footage, made exactly `ms` long, reframed to `size`.

    For the lane where the words come first. The script decides how long the video is, so the
    footage has to become that length: looped if it is shorter than the narration, cut short
    if it is longer. Silent, because the narration is the audio — carrying the bed's own sound
    under a voice-over is a mix nobody asked for.

    `-stream_loop -1` before the input rather than a filter, so a bed far shorter than the
    script repeats without decoding it once per repetition.
    """
    await run(
        "-stream_loop",
        "-1",
        "-i",
        str(source),
        "-t",
        f"{ms / 1000:.3f}",
        "-an",
        "-vf",
        place(size, framing, pre),
        *video_codec(),
        str(out),
    )
    return out


#: How far a generated shot is slowed to fill its line before its last frame is held instead:
#: past this, slow motion stops reading as a choice.
MAX_STRETCH = 1.4


async def shot(source: Path, out: Path, *, ms: int, size: Size) -> Path:
    """A generated shot made exactly `ms` long for the line spoken over it.

    Never looped, as `bed` loops footage: a five-second shot under a six-second line used to
    restart for its last second, the jump a viewer notices first. A shot a little short is
    slowed to fit — up to `MAX_STRETCH`, which reads as a cinematic choice — and one shorter
    still holds its last frame for the rest. A shot that runs long is cut.
    """
    have = await probe_duration_ms(source)
    stretch, hold = "", ""
    if have and have < ms:
        k = min(MAX_STRETCH, ms / have)
        stretch = f"setpts={k:.4f}*PTS"
        rest = ms / 1000 - have * k / 1000
        if rest > 0.01:
            hold = f",tpad=stop_mode=clone:stop_duration={rest:.3f}"
    await run(
        "-i",
        str(source),
        "-t",
        f"{ms / 1000:.3f}",
        "-an",
        "-vf",
        (f"{stretch}," if stretch else "") + place(size) + hold,
        *video_codec(),
        str(out),
    )
    return out


def spoken_windows(
    spans: list[tuple[int, int]], *, join_ms: int = DUB_JOIN_MS
) -> list[tuple[int, int]]:
    """The stretches a dub speaks in, sorted and merged where they touch or nearly do."""
    out: list[tuple[int, int]] = []
    for start, end in sorted(s for s in spans if s[1] > s[0]):
        if out and start - out[-1][1] <= join_ms:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def dub_under(
    original: str,
    voice: str,
    out: str,
    windows: list[tuple[int, int]],
    *,
    offset_ms: int = 0,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
) -> str:
    """Lay a dub over the original sound, silencing the original only while the dub speaks.

    The original is not the enemy: it carries the music, the room, the laugh, the line nobody
    translated. Replacing it wholesale with the dub — what this did before — left a video that
    is dead air between lines. So it plays throughout, except under the voice that replaces
    it. `offset_ms` is where this audio starts in the windows' timeline, for a clip cut out of
    the middle of its upload; `normalize=0` so neither track is halved to make room.
    `fade_ms=0` switches the original off and on at each line instead of fading it; `volume`
    is how loud the original is wherever it is heard (1 as recorded, up to 2).
    """
    #: Before the ducking, so the fades ramp from the level the creator set, not from 1.
    level = f"volume={volume:.3f}," if volume != 1 else ""
    shifted = [(a - offset_ms, b - offset_ms) for a, b in windows if b + fade_ms > offset_ms]
    if shifted and fade_ms <= 0:
        when = "+".join(f"between(t,{max(0, a) / 1000:.3f},{b / 1000:.3f})" for a, b in shifted)
        quieted = f"[{original}]{level}volume=0:enable='{when}'[dubbed_under]"
    elif shifted:
        #: Faded rather than switched: the original falls away over the breath before a line
        #: and comes back over the one after, never inside it — so it does not sit under the
        #: voice, and music under the dub dips instead of cutting out. Each window's gain is 1
        #: outside its fades, 0 inside it, a straight ramp between; the windows are merged
        #: further apart than two fades, so multiplying them is the same as taking the least.
        gain = _spoken_gain(shifted, fade_ms)
        #: Small frames, so the ramp is evaluated every 5ms rather than every ~21ms default
        #: frame: a fade in five steps is audible as steps.
        quieted = f"[{original}]{level}asetnsamples=n=240,volume='{gain}':eval=frame[dubbed_under]"
    else:
        quieted = f"[{original}]{level.rstrip(',') or 'anull'}[dubbed_under]"
    return f"{quieted};[dubbed_under][{voice}]amix=inputs=2:duration=first:normalize=0[{out}]"


async def cut(
    source: Path,
    out: Path,
    *,
    start_ms: int,
    end_ms: int,
    size: Size,
    framing: Framing | None = None,
    pre: str = "",
    silent: bool = False,
    audio: Path | None = None,
    keep_under: list[tuple[int, int]] | None = None,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
) -> Path:
    """Take one moment out of a long video and reframe it for vertical.

    Re-encoded rather than stream-copied. A copy can only cut on a keyframe, which moves the
    real start by up to several seconds — fine for an archive, useless when the whole point is
    that the first line lands immediately.

    The reframe is the creator's framing for this shape (`place`): fitted with a background by
    default, zoomed to fill or past it when they chose that.

    Every clip comes out in the same pixel format, frame rate, timescale, sample rate and
    channel count, because a sequence joins clips from different uploads with the concat
    demuxer, which copies rather than converts: a 44.1 kHz clip after a 48 kHz one plays at
    the wrong speed, and a 10-bit one refuses to join. `silent` gives a source with no sound a
    silent track, for the same reason — a clip without audio cannot be joined to one with it.

    `audio` replaces the clip's sound with the same stretch of another track — a dub, which is
    laid out in this upload's time, so the same in and out points keep the voice in sync.
    With `keep_under` — the windows the dub speaks in, in the upload's time — the clip's own
    sound stays, silenced only under them (`dub_under`).
    """
    mixed = audio is not None and keep_under is not None and not silent
    if audio is not None:
        quiet = ["-ss", f"{start_ms / 1000:.3f}", "-i", str(audio)]
    elif silent:
        quiet = ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    else:
        quiet = []
    await run(
        "-ss",
        f"{start_ms / 1000:.3f}",
        "-i",
        str(source),
        *quiet,
        "-t",
        f"{max(1, end_ms - start_ms) / 1000:.3f}",
        "-vf",
        place(size, framing, pre),
        *(
            [
                "-filter_complex",
                dub_under(
                    "0:a",
                    "1:a",
                    "aout",
                    keep_under or [],
                    offset_ms=start_ms,
                    fade_ms=fade_ms,
                    volume=volume,
                ),
                "-map",
                "0:v:0",
                "-map",
                "[aout]",
            ]
            if mixed
            else ["-map", "0:v:0", "-map", "1:a:0"]
            if quiet
            else []
        ),
        #: No voice over it: the clip's own sound, at the level the creator set — the same
        #: setting a dub's original takes under its voice (`dub_under`).
        *(["-af", f"volume={volume:.3f}"] if not quiet and abs(volume - 1.0) > 1e-3 else []),
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-video_track_timescale",
        "90000",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out),
    )
    return out
