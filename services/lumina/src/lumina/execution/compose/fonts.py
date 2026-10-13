"""Faces for the caption rasterizer.

Chromium draws the captions, so Chromium has to have the font. On a plain Linux box it has
DejaVu and nothing else — no Myanmar, no Thai, no CJK — and a missing face does not fail, it
draws tofu: a caption of identical empty rectangles, burnt into the video, looking like a
rendering glitch rather than a missing dependency. That is the worst possible failure here,
because it survives review by anyone who does not read the script.

So: faces live in a directory this module owns, the browser is pointed at it, and a pack whose
script has no face refuses to render rather than producing boxes.

Pointing the browser at them is done through `XDG_DATA_HOME` rather than by installing into
the user's home. fontconfig scans `$XDG_DATA_HOME/fonts`, Playwright passes `env` through to
the browser process, and nothing outside the repository is touched.

**What to fetch is derived, not listed.** A pack declares `typography.bundled` when its script
has no acceptable fallback, and names the family it needs as the head of its font stack. This
module maps family to a download, and `make fonts` fetches exactly the set the registered packs
require — so adding a language cannot leave a font requirement behind in a list nobody updated.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import structlog

from lumina.intelligence.languages import LanguagePack, get_pack, packs

log = structlog.get_logger(__name__)

#: `<repo>/services/lumina/var/fontroot`, holding `fonts/` for fontconfig to find.
ROOT = Path(__file__).resolve().parents[4] / "var" / "fontroot"
DIR = ROOT / "fonts"

_NOTO = "https://raw.githubusercontent.com/notofonts/notofonts.github.io/main/fonts"
_CJK = "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/SubsetOTF"
_CJK_SERIF = "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Serif/SubsetOTF"


@dataclass(frozen=True, slots=True)
class Face:
    """One downloadable family, in the weights the caption styles use.

    Regular and Bold both, rather than letting the browser synthesize: faux bold on a dense
    script smears the strokes together, and every caption style here is 650 or heavier.
    """

    #: The CSS family name a pack asks for. The key into `CATALOGUE`.
    family: str
    #: Filename stem on disk and upstream.
    stem: str
    #: Where the weights live. `{stem}` and `{weight}` are filled in.
    url: str
    ext: str = "ttf"
    weights: tuple[str, ...] = ("Regular", "Bold")

    def files(self) -> list[tuple[str, str]]:
        """(filename, url) for each weight."""
        return [
            (
                f"{self.stem}-{w}.{self.ext}",
                self.url.format(stem=self.stem, weight=w, ext=self.ext),
            )
            for w in self.weights
        ]


#: Where each bundled family comes from. CJK lives in its own repository and ships as OTF
#: subsets per language — the full TTC is tens of megabytes and carries five languages we
#: would then download five times.
CATALOGUE: dict[str, Face] = {
    "Noto Sans Myanmar": Face(
        family="Noto Sans Myanmar",
        stem="NotoSansMyanmar",
        url=f"{_NOTO}/NotoSansMyanmar/hinted/ttf/{{stem}}-{{weight}}.{{ext}}",
    ),
    "Noto Sans Thai": Face(
        family="Noto Sans Thai",
        stem="NotoSansThai",
        url=f"{_NOTO}/NotoSansThai/hinted/ttf/{{stem}}-{{weight}}.{{ext}}",
    ),
    "Noto Sans JP": Face(
        family="Noto Sans JP",
        stem="NotoSansJP",
        url=f"{_CJK}/JP/{{stem}}-{{weight}}.{{ext}}",
        ext="otf",
    ),
    "Noto Sans SC": Face(
        family="Noto Sans SC",
        stem="NotoSansSC",
        url=f"{_CJK}/SC/{{stem}}-{{weight}}.{{ext}}",
        ext="otf",
    ),
    "Noto Sans KR": Face(
        family="Noto Sans KR",
        stem="NotoSansKR",
        url=f"{_CJK}/KR/{{stem}}-{{weight}}.{{ext}}",
        ext="otf",
    ),
    #: Latin. Not required by any pack (Latin always has a fallback), but fetched so captions
    #: and the editor's preview draw it in the same face.
    "Noto Sans": Face(
        family="Noto Sans",
        stem="NotoSans",
        url=f"{_NOTO}/NotoSans/hinted/ttf/{{stem}}-{{weight}}.{{ext}}",
    ),
    # Serif. Every pack names one (`typography.serif_stack`) and all of them are fetched:
    # unlike sans, there is no system serif on a render box worth falling back to.
    "Noto Serif": Face(
        family="Noto Serif",
        stem="NotoSerif",
        url=f"{_NOTO}/NotoSerif/hinted/ttf/{{stem}}-{{weight}}.{{ext}}",
    ),
    "Noto Serif Myanmar": Face(
        family="Noto Serif Myanmar",
        stem="NotoSerifMyanmar",
        url=f"{_NOTO}/NotoSerifMyanmar/hinted/ttf/{{stem}}-{{weight}}.{{ext}}",
    ),
    "Noto Serif Thai": Face(
        family="Noto Serif Thai",
        stem="NotoSerifThai",
        url=f"{_NOTO}/NotoSerifThai/hinted/ttf/{{stem}}-{{weight}}.{{ext}}",
    ),
    "Noto Serif JP": Face(
        family="Noto Serif JP",
        stem="NotoSerifJP",
        url=f"{_CJK_SERIF}/JP/{{stem}}-{{weight}}.{{ext}}",
        ext="otf",
    ),
    "Noto Serif SC": Face(
        family="Noto Serif SC",
        stem="NotoSerifSC",
        url=f"{_CJK_SERIF}/SC/{{stem}}-{{weight}}.{{ext}}",
        ext="otf",
    ),
    "Noto Serif KR": Face(
        family="Noto Serif KR",
        stem="NotoSerifKR",
        url=f"{_CJK_SERIF}/KR/{{stem}}-{{weight}}.{{ext}}",
        ext="otf",
    ),
}

#: The typefaces a text layer can be set in. Each language pack says which family each one
#: means for its script, so "Serif" on a Burmese line and on an English one are both serif.
TYPEFACES: dict[str, str] = {"sans": "Sans", "serif": "Serif"}
_GENERIC = {"sans": "sans-serif", "serif": "serif"}


def _own(pack: LanguagePack, typeface: str) -> tuple[str, ...]:
    t = pack.typography
    return t.serif_stack if typeface == "serif" else t.font_stack


def stack(language: str, typeface: str = "sans") -> list[str]:
    """The font families for a line in this language and typeface, most specific first.

    The language's own stack, then the head of every other pack's for the same typeface, then
    the generic. The tail is what draws a mixed line properly — a Burmese title with
    "PART - 7" in it gets the Latin from a real serif instead of whatever the system has —
    because a browser falls through the list per character.
    """
    typeface = typeface if typeface in TYPEFACES else "sans"
    generic = _GENERIC[typeface]
    out: list[str] = []
    for family in [*_own(get_pack(language), typeface), *(_own(p, typeface)[0] for p in packs())]:
        if family != generic and family not in out:
            out.append(family)
    return [*out, generic]


def wanted() -> dict[str, Face]:
    """Every face `make fonts` fetches, keyed by a label saying what needs it.

    The bundled sans faces the packs declare, plus every pack's serif.
    """
    out = {code: face for code, face in required().items()}
    for pack in packs():
        #: Each pack's own sans too, when there is a face to fetch for it.
        head = CATALOGUE.get(pack.typography.font_stack[0])
        if head is not None and pack.code not in out:
            out[pack.code] = head
        family = pack.typography.serif_stack[0]
        face = CATALOGUE.get(family)
        if face is None:
            raise UncataloguedFaceError(
                f"the {pack.code} pack's serif is {family!r} and nothing in fonts.CATALOGUE "
                "says where to get it. Add an entry."
            )
        out[f"{pack.code} serif"] = face
    return out


def has(face: Face) -> bool:
    """Whether every weight of a face is on disk."""
    return all((DIR / name).is_file() for name, _ in face.files())


class MissingFontError(RuntimeError):
    """No face for this script.

    Raised instead of rendering, because the alternative is a finished video full of empty
    rectangles that looks like a bug in the app rather than a missing file on the server.
    """


class UncataloguedFaceError(RuntimeError):
    """A pack requires a face nothing knows how to fetch.

    Raised at startup by `required()` rather than at render time: a pack that declares
    `bundled=True` for a family with no entry here can never render, and finding that out on
    a creator's first project is finding out far too late.
    """


def required() -> dict[str, Face]:
    """The faces the registered packs actually need, keyed by language code."""
    return _required_for(packs())


def _required_for(available: list[LanguagePack]) -> dict[str, Face]:
    """Split out so the failure path can be tested with a pack that is not registered — the
    whole point being to catch it before one is."""
    out: dict[str, Face] = {}
    for pack in available:
        if not pack.typography.bundled:
            continue
        family = pack.typography.font_stack[0]
        face = CATALOGUE.get(family)
        if face is None:
            raise UncataloguedFaceError(
                f"the {pack.code} pack needs {family!r} and nothing in fonts.CATALOGUE says "
                "where to get it, so it could never render. Add an entry."
            )
        out[pack.code] = face
    return out


def env() -> dict[str, str | float | bool]:
    """Environment for the browser process, so fontconfig finds our faces.

    Typed the way Playwright declares it — `dict` is invariant, so a `dict[str, str]` is not
    accepted where `dict[str, str | float | bool]` is asked for.
    """
    out: dict[str, str | float | bool] = dict(os.environ)
    out["XDG_DATA_HOME"] = str(ROOT)
    return out


def installed(language: str) -> bool:
    """Whether this language's face is present."""
    face = required().get(language)
    if face is None:
        return True
    return all((DIR / name).is_file() for name, _ in face.files())


def require(language: str, typeface: str = "sans") -> None:
    """Refuse to rasterize a script we have no face for."""
    if typeface == "serif":
        family = get_pack(language).typography.serif_stack[0]
        face = CATALOGUE.get(family)
        if face is None or has(face):
            return
        raise MissingFontError(
            f"no {family} on this server, so serif {language} text would not be serif. "
            f"Run `make fonts` to fetch it into {DIR}."
        )
    if installed(language):
        return
    family = get_pack(language).typography.font_stack[0]
    raise MissingFontError(
        f"no {family} on this server, so {language} captions would render as empty boxes. "
        f"Run `make fonts` to fetch it into {DIR}."
    )
