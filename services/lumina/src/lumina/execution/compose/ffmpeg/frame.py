"""Where the picture sits in a frame: the export shapes and their sizes, framing, blurred
regions, and Lumina's mark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lumina.config import get_settings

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
    #: Mirrored left to right — the footage and its backdrop, after its blur regions, which
    #: stay on what they cover. Nothing laid over the frame (captions, text, stickers, the
    #: mark) is mirrored.
    flip: bool = False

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
            flip=raw.get("flip") is True,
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
    #: First, so the backdrop is the mirrored footage too; after `pre`, the blur regions,
    #: which are placed on the footage as it was uploaded.
    mirror = "hflip," if f.flip else ""

    if f.background == "blur":
        bw, bh = max(2, round(w / 8 / 2) * 2), max(2, round(h / 8 / 2) * 2)
        cover = f"max({bw}/iw,{bh}/ih)"
        return _after(
            pre,
            f"{mirror}split=2[fr_b][fr_f];"
            f"[fr_b]scale=w='ceil(iw*{cover}/2)*2':h='ceil(ih*{cover}/2)*2',crop={bw}:{bh},"
            f"gblur=sigma={f.backdrop_sigma:.2f},eq=brightness=-0.12,scale={w}:{h}[fr_bg];"
            f"[fr_f]{picture}[fr_fg];"
            f"[fr_bg][fr_fg]overlay=x='(W-w)*{f.x:.4f}':y='(H-h)*{f.y:.4f}',setsar=1",
        )

    #: Black, or the colour the creator picked — ffmpeg takes it as 0xRRGGBB.
    fill = f"0x{f.color[1:]}" if f.background == "color" else "black"
    return _after(
        pre,
        f"{mirror}{picture},"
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
#: The smallest short side an export comes out at, however small its footage: below 720 the
#: platforms a video is posted to treat it as low quality.
MIN_SHORT_EDGE = 720
#: A panorama is not made 1080 tall at any cost: past this the long side is capped instead.
_LONG_EDGE = 3840


def _side(n: float) -> int:
    """A frame's side, to the nearest even number: H.264 in yuv420p will not encode an odd
    width or height. Rounded where `_even` floors — a blur region must stay inside the
    picture; a frame's side should be the nearest it can be."""
    return max(2, round(n / 2) * 2)


def size_for(
    aspect: str,
    source: Size | None = None,
    *,
    short: int | None = None,
    shown: Size | None = None,
) -> Size | None:
    """The pixel size of an export shape, or None for one that does not exist.

    `source` is the footage's size, needed only for `ORIGINAL`, which keeps its ratio at the
    same 1080 short edge the fixed shapes use. Without it — nothing uploaded, or the size not
    yet measured — the original is the widest common shape rather than a failed render.

    `shown` is the footage when it is the picture, and the export is no bigger than shows it
    at its own size, fitted: a 720x1280 upload exported 9:16 at 1080x1920 was enlarged half
    again, every pixel encoded for no detail it had — 12.2 s a minute against 7.0 s at
    720x1280 (21 November). The frame is what is measured against, not the footage's
    pixels: a 1280x720 upload in a vertical 1080x1920 export is shown 1080 wide, smaller than
    it is, and keeps its size. Never below `MIN_SHORT_EDGE`. `short` is the creator's choice
    of a smaller short edge, never a larger one.
    """
    if aspect != ORIGINAL:
        base = ASPECTS.get(aspect)
    elif source is None or source.w <= 0 or source.h <= 0:
        base = ASPECTS["16:9"]
    else:
        scale = min(_SHORT_EDGE / min(source.w, source.h), _LONG_EDGE / max(source.w, source.h))
        base = Size(_side(source.w * scale), _side(source.h * scale))
    if base is None:
        return None
    edge = min(base.w, base.h)
    want = float(min(short or edge, edge))
    if shown is not None and shown.w > 0 and shown.h > 0:
        #: How much the footage is enlarged, fitted into the full-size frame.
        enlarged = min(base.w / shown.w, base.h / shown.h)
        if enlarged > 1:
            want = min(want, edge / enlarged)
    want = max(float(MIN_SHORT_EDGE), want)
    if want >= edge:
        return base
    k = want / edge
    return Size(_side(base.w * k), _side(base.h * k))


def fill_zoom(width: int, height: int, size: Size) -> float:
    """The zoom, measured from fit, at which a `width`x`height` picture covers `size`."""
    if not (width and height and size.w and size.h):
        return 1.0
    picture, frame = width / height, size.w / size.h
    return max(picture / frame, frame / picture)
