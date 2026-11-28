"""Where the picture sits in a frame: the export shapes and their sizes, framing, blurred
regions, and Lumina's mark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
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
BACKGROUNDS = ("black", "blur", "color", "image")

#: A colour as the editor's picker gives it.
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
#: An asset's id, as stored.
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
#: A path a filter graph's `movie=` can take as it is: nothing it would read as syntax.
_PLAIN_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")


def _asset_id(raw: object) -> str:
    """An asset id as stored, lower case; "" for anything else."""
    text = str(raw or "").lower()
    return text if _UUID.match(text) else ""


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
    #: How much darker the backdrop is than the picture, 0 (as bright) to 100 (black). The
    #: default is the fixed darkening there was before it could be chosen.
    dim: float = 12.0
    #: The picture as a card: a soft glow of its own colours spreading out from its edges,
    #: 0 (none) to 100, and a border round it, 0 (none) to 100, in `border_color`. Drawn over
    #: the background and under the picture, on any background (`place`).
    glow: float = 0.0
    border: float = 0.0
    border_color: str = "#ffffff"
    #: Mirrored left to right — the footage and its backdrop, after its blur regions, which
    #: stay on what they cover. Nothing laid over the frame (captions, text, stickers, the
    #: mark) is mirrored.
    flip: bool = False
    #: Three panels: the frame cut into a band at the top, the picture's own in the middle and
    #: a band at the bottom. The middle is framed as a whole frame is, by everything above; each
    #: side band shows the same moment of the footage covering it, zoomed (from cover) and moved
    #: on its own. `panel_size` is each side band's share of the frame's height, in percent.
    panels: bool = False
    panel_size: float = 25.0
    top_x: float = 0.5
    top_y: float = 0.5
    top_zoom: float = 1.0
    bottom_x: float = 0.5
    bottom_y: float = 0.5
    bottom_zoom: float = 1.0
    #: A picture the creator uploaded for a side panel, in place of the footage: its asset's
    #: id, "" for the footage. Covering the band, zoomed and moved as the footage would be;
    #: never mirrored, blurred or darkened — it is the creator's own artwork.
    top_image: str = ""
    bottom_image: str = ""
    #: A side panel with nothing in it: the background's colour — the one chosen, or black —
    #: room for text over it rather than more of the footage.
    top_none: bool = False
    bottom_none: bool = False
    #: The background picture when `background` is "image": an upload's id, behind the
    #: footage, never mirrored or darkened.
    background_image: str = ""
    #: Stretched to the space it fills, rather than cropped to cover it, centred.
    image_stretch: bool = False
    #: Where those pictures were fetched to for this render (`with_files`); never stored.
    top_file: str = ""
    bottom_file: str = ""
    background_file: str = ""

    #: How far in a creator can go, measured from fit. A 16:9 source needs about 3.2 to fill a
    #: 9:16 frame, so this leaves room to crop in tighter than that.
    MAX_ZOOM = 10.0
    #: `blur` 40 is `gblur` sigma 6 on the eighth-size backdrop, and it scales from there.
    BACKDROP_SIGMA_AT_40 = 6.0
    #: Below this `blur`, the backdrop is made at the frame's own size rather than an eighth:
    #: an eighth scaled back up is soft however little it is blurred, and a backdrop meant to
    #: be the footage itself, zoomed in, has to be sharp. From here up, made as it always was.
    SHARP_BELOW = 15.0
    #: How much smaller the backdrop is made, at or above `SHARP_BELOW`.
    BACKDROP_SHRINK = 8
    #: The glow's blur at 100, and the border's thickness at 100, as shares of the frame's
    #: short side: a halo about a sixth of the frame deep, a frame-edge line about 22 pixels on
    #: a 1080-wide export. The editor and the browser's export use the same shares.
    GLOW_AT_100 = 0.05
    BORDER_AT_100 = 0.02
    #: How tall a side panel can be, in percent of the frame: below 10 it is a sliver, past 40
    #: the middle is smaller than either side.
    PANEL_MIN = 10.0
    PANEL_MAX = 40.0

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
            dim=num("dim", 12.0, 0.0, 100.0),
            glow=num("glow", 0.0, 0.0, 100.0),
            border=num("border", 0.0, 0.0, 100.0),
            border_color=(
                str(raw.get("border_color"))
                if _HEX.match(str(raw.get("border_color", "")))
                else "#ffffff"
            ),
            flip=raw.get("flip") is True,
            panels=raw.get("panels") is True,
            panel_size=num("panel_size", 25.0, cls.PANEL_MIN, cls.PANEL_MAX),
            top_x=num("top_x", 0.5, 0.0, 1.0),
            top_y=num("top_y", 0.5, 0.0, 1.0),
            top_zoom=num("top_zoom", 1.0, 1.0, cls.MAX_ZOOM),
            bottom_x=num("bottom_x", 0.5, 0.0, 1.0),
            bottom_y=num("bottom_y", 0.5, 0.0, 1.0),
            bottom_zoom=num("bottom_zoom", 1.0, 1.0, cls.MAX_ZOOM),
            top_image=_asset_id(raw.get("top_image")),
            bottom_image=_asset_id(raw.get("bottom_image")),
            top_none=raw.get("top_none") is True,
            bottom_none=raw.get("bottom_none") is True,
            background_image=_asset_id(raw.get("background_image")),
            image_stretch=raw.get("image_stretch") is True,
        )

    def with_files(
        self,
        top: Path | None = None,
        bottom: Path | None = None,
        background: Path | None = None,
    ) -> Framing:
        """This framing with its pictures — the side panels', the background's — where they
        were fetched to. A path a filter graph cannot name plainly is refused rather than
        quoted: one wrong escape and ffmpeg reads the rest of the graph as a file name."""
        for path in (top, bottom, background):
            if path is not None and not _PLAIN_PATH.match(str(path)):
                raise ValueError(f"a picture's path is not plain: {path}")
        return replace(
            self,
            top_file=str(top) if top else "",
            bottom_file=str(bottom) if bottom else "",
            background_file=str(background) if background else "",
        )

    def pictures(self) -> dict[str, str]:
        """The uploads this framing draws, by where they go: the side panels showing one, and
        the background when it is a picture."""
        wanted = {
            "top": self.top_image if self.panels and not self.top_none else "",
            "bottom": self.bottom_image if self.panels and not self.bottom_none else "",
            "background": self.background_image if self.background == "image" else "",
        }
        return {at: asset for at, asset in wanted.items() if asset}

    def bands(self, size: Size) -> tuple[int, int]:
        """Each side panel's height and the middle's, in pixels of a frame this `size`: no
        sides and the whole frame without panels. Even, as every side x264 encodes must be;
        halves rounded up rather than to even, as the browser's `Math.round` does."""
        if not self.panels:
            return 0, size.h
        side = max(2, int(size.h * self.panel_size / 200 + 0.5) * 2)
        return side, size.h - 2 * side

    def glow_px(self, size: Size) -> int:
        """The glow's blur, in pixels of a frame this `size` — 0 for none."""
        return round(self.glow / 100 * self.GLOW_AT_100 * min(size.w, size.h))

    def border_px(self, size: Size) -> int:
        """The border's thickness, in pixels of a frame this `size` — 0 for none."""
        return round(self.border / 100 * self.BORDER_AT_100 * min(size.w, size.h))

    @property
    def backdrop_sharp(self) -> bool:
        """Whether the backdrop is made at full size (`SHARP_BELOW`)."""
        return self.blur < self.SHARP_BELOW

    @property
    def backdrop_shrink(self) -> int:
        """How many times smaller than the frame the backdrop is made."""
        return 1 if self.backdrop_sharp else self.BACKDROP_SHRINK

    @property
    def backdrop_sigma(self) -> float:
        """The `gblur` sigma for the backdrop at the size it is made — the same look at either
        size; 0 for none at all. Never between 0 and 0.3, which `gblur` refuses."""
        if self.blur <= 0:
            return 0.0
        at_eighth = max(0.3, self.BACKDROP_SIGMA_AT_40 * self.blur / 40)
        return at_eighth * self.BACKDROP_SHRINK / self.backdrop_shrink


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


def _panels(size: Size, f: Framing) -> str:
    """Three panels (`Framing.panels`): the footage, mirrored first if it is, split three
    ways — the middle framed by `place` into its band, each side covering its own — and
    stacked. The middle's card is sized by the whole frame, as without panels, so a card
    keeps its look when the panels are turned on."""
    side, mid = f.bands(size)
    middle = place(Size(size.w, mid), replace(f, panels=False, flip=False), card=size)

    def cover(x: float, y: float, zoom: float) -> str:
        by = f"max({size.w}/iw,{side}/ih)*{zoom:.4f}"
        return (
            f"scale=w='ceil(iw*{by}/2)*2':h='ceil(ih*{by}/2)*2',"
            f"crop={size.w}:{side}:x='(iw-{size.w})*{x:.4f}':y='(ih-{side})*{y:.4f}',"
            "setsar=1,format=yuv420p"
        )

    #: An empty band's fill: the background's colour, as the frame's own would be.
    fill = f"0x{f.color[1:]}" if f.background == "color" else "black"

    def band(at: str, none: bool, file: str, x: float, y: float, zoom: float) -> str:
        """One side band, from its branch of the footage `[fp_{at}]`: the footage covering it,
        the creator's picture, or nothing but the background's colour. The picture is laid
        on a black band made from the footage's branch, so the footage keeps the time — one
        frame of a still, repeated, for every one of the video's, and a picture's clear parts
        are black."""
        if none:
            return (
                f"[fp_{at}]scale={size.w}:{side},setsar=1,drawbox=c={fill}:t=fill,"
                f"format=yuv420p[fp_{at}o];"
            )
        if not file:
            return f"[fp_{at}]{cover(x, y, zoom)}[fp_{at}o];"
        return (
            f"movie={file},{cover(x, y, zoom)}[fp_{at}i];"
            f"[fp_{at}]scale={size.w}:{side},setsar=1,drawbox=c=black:t=fill,format=yuv420p"
            f"[fp_{at}k];"
            f"[fp_{at}k][fp_{at}i]overlay=0:0:eof_action=repeat,format=yuv420p[fp_{at}o];"
        )

    mirror = "hflip," if f.flip else ""
    return (
        f"{mirror}split=3[fp_t][fp_m][fp_b];"
        + band("t", f.top_none, f.top_file, f.top_x, f.top_y, f.top_zoom)
        + band("b", f.bottom_none, f.bottom_file, f.bottom_x, f.bottom_y, f.bottom_zoom)
        + f"[fp_m]{middle},format=yuv420p[fp_mo];"
        "[fp_to][fp_mo][fp_bo]vstack=inputs=3"
    )


def _fitted(f: Framing, size: Size) -> str:
    """The background picture made `size`: stretched to it, or cropped to cover it, centred
    (`Framing.image_stretch`)."""
    if f.image_stretch:
        return f"scale={size.w}:{size.h},setsar=1"
    cover = f"max({size.w}/iw,{size.h}/ih)"
    return (
        f"scale=w='ceil(iw*{cover}/2)*2':h='ceil(ih*{cover}/2)*2',crop={size.w}:{size.h},setsar=1"
    )


def place(
    size: Size, framing: Framing | None = None, pre: str = "", *, card: Size | None = None
) -> str:
    """The filter that puts footage into an export shape: fit, zoom, position, background.

    Written against `iw`/`ih` rather than probed dimensions, so the same string serves any
    source and nothing has to be measured first. `ceil(…/2)*2` keeps sides even, which x264
    needs.

    Black is pad-then-crop, so it is a plain chain. Blur splits the footage: one copy is
    covered, shrunk, blurred, darkened and scaled back up as the backdrop — blurring at an
    eighth of the size is the same picture at a sixty-fourth of the cost — and the other is
    the picture, overlaid at its offset. Overlay clips whatever hangs past the frame, so the
    same graph covers fit and crop alike.

    With three panels the frame is three bands (`_panels`), this framing the middle one's.
    `card` is the frame the card's glow and border are sized by, when that is not `size`.
    """
    f = framing or Framing()
    if f.panels:
        return _after(pre, _panels(size, f))
    w, h = size.w, size.h
    scale = f"min({w}/iw,{h}/ih)*{f.zoom:.4f}"
    picture = f"scale=w='ceil(iw*{scale}/2)*2':h='ceil(ih*{scale}/2)*2'"
    #: First, so the backdrop is the mirrored footage too; after `pre`, the blur regions,
    #: which are placed on the footage as it was uploaded.
    mirror = "hflip," if f.flip else ""

    #: Black, or the colour the creator picked — ffmpeg takes it as 0xRRGGBB.
    fill = f"0x{f.color[1:]}" if f.background == "color" else "black"
    glow, border = f.glow_px(card or size), f.border_px(card or size)

    if f.background == "blur":
        shrink = f.backdrop_shrink
        bw, bh = max(2, round(w / shrink / 2) * 2), max(2, round(h / shrink / 2) * 2)
        cover = f"max({bw}/iw,{bh}/ih)"
        blurred = f"gblur=sigma={f.backdrop_sigma:.2f}," if f.backdrop_sigma > 0 else ""
        #: Darkened by shifting the brightness, as it always was; nothing at 0.
        dimmed = f"eq=brightness={-f.dim / 100:.3f}," if f.dim > 0 else ""
        backdrop = (
            f"[fr_b]scale=w='ceil(iw*{cover}/2)*2':h='ceil(ih*{cover}/2)*2',crop={bw}:{bh},"
            f"{blurred}{dimmed}scale={w}:{h}[fr_bg];"
        )
    elif f.background == "image" and f.background_file:
        #: The creator's picture behind the footage, cropped to cover the frame or stretched
        #: to it, laid on a frame made from the footage so the footage keeps the time: one
        #: frame of a still, repeated for every one of the video's. Its clear parts are black.
        backdrop = (
            f"movie={f.background_file},{_fitted(f, size)},format=yuv420p[fr_bi];"
            f"[fr_b]scale={w}:{h},setsar=1,drawbox=c=black:t=fill,format=yuv420p[fr_bk];"
            "[fr_bk][fr_bi]overlay=0:0:eof_action=repeat[fr_bg];"
        )
    elif glow or border:
        #: The fill as a frame of its own, in the footage's time, for the card to lie on.
        backdrop = f"[fr_b]scale={w}:{h},setsar=1,drawbox=c={fill}:t=fill[fr_bg];"
    else:
        return _after(
            pre,
            f"{mirror}{picture},"
            f"pad=w='max(iw,{w})':h='max(ih,{h})':x='(ow-iw)*{f.x:.4f}':y='(oh-ih)*{f.y:.4f}'"
            f":color={fill},"
            f"crop={size.wh}:x='(iw-{w})*{f.x:.4f}':y='(ih-{h})*{f.y:.4f}',"
            "setsar=1",
        )

    def at(margin: int) -> str:
        """Where something `margin` pixels larger than the picture on every side goes, so the
        picture inside it lands where it would alone (`picture_rect`)."""
        if not margin:
            return f"x='(W-w)*{f.x:.4f}':y='(H-h)*{f.y:.4f}'"
        return (
            f"x='(W-w+{2 * margin})*{f.x:.4f}-{margin}':y='(H-h+{2 * margin})*{f.y:.4f}-{margin}'"
        )

    layers = [f"{mirror}split=2[fr_b][fr_f];", backdrop]
    under = "[fr_bg]"
    if glow:
        #: The picture's own colours spread out past its edges and fading, under it. Colour
        #: and coverage are blurred apart, as a browser's blur does on premultiplied colour:
        #: blurred together with a clear margin, the margin's black bled into the colours and
        #: the glow came out a dark shadow. The colours are the picture's edges smeared out;
        #: the coverage a white card on black, blurred, then the glow's alpha.
        reach = 3 * glow
        grow = f"pad=w=iw+{2 * reach}:h=ih+{2 * reach}:x={reach}:y={reach}:color=black"
        layers += [
            f"[fr_f]{picture},split=3[fr_fp][fr_gc][fr_ga];",
            f"[fr_gc]{grow},fillborders=left={reach}:right={reach}:top={reach}:bottom={reach}"
            f":mode=smear,gblur=sigma={glow}[fr_gcb];",
            f"[fr_ga]drawbox=c=white:t=fill,format=gray,{grow},gblur=sigma={glow}[fr_gab];",
            "[fr_gcb][fr_gab]alphamerge[fr_gl];",
            f"{under}[fr_gl]overlay={at(reach)}[fr_gu];",
        ]
        under = "[fr_gu]"
    else:
        layers.append(f"[fr_f]{picture}[fr_fp];")
    if border:
        layers += [
            f"[fr_fp]pad=w=iw+{2 * border}:h=ih+{2 * border}:x={border}:y={border}"
            f":color=0x{f.border_color[1:]}[fr_fg];",
            f"{under}[fr_fg]overlay={at(border)},setsar=1",
        ]
    else:
        layers.append(f"{under}[fr_fp]overlay={at(0)},setsar=1")
    return _after(pre, "".join(layers))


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
    #: With three panels, the picture's place in the middle band, as shares of the frame.
    side, mid = f.bands(size)
    scale = min(size.w / source.w, mid / source.h) * f.zoom
    w, h = source.w * scale / size.w, source.h * scale / mid
    top = (side + (1 - h) * f.y * mid) / size.h
    return Rect(left=(1 - w) * f.x, top=top, w=w, h=h * mid / size.h)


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
