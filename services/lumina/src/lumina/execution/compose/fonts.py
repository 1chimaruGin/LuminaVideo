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
_GOOGLE = "https://raw.githubusercontent.com/google/fonts/main/ofl"
_KHMERTYPE = "https://raw.githubusercontent.com/khmertype"

#: Danh Hong's Burmese display faces, as their repositories name them. Ponenyet is left out:
#: its Latin letters are drawn on top of one another, and a Burmese title carries Latin
#: ("PART 92") often enough that a face must draw both.
_DANH_HONG = (
    "Angoun",
    "Gantgaw",
    "Khyay",
    "Nayone",
    "Pauklay",
    "Phetsot",
    "Sabae",
    "Tagu",
    "Waso",
)

#: Faces with no upstream to fetch from, kept in the repository and copied by `make fonts`
#: like any download (a `file://` URL). WOFF2 as published, kept as TrueType: fontconfig
#: reads WOFF2 only where FreeType was built with brotli, and a face it cannot read is a face
#: Chromium falls back from — the boxes this module exists to prevent.
_KEPT = (Path(__file__).parent / "faces").as_uri()

#: KoZ's Burmese faces: 032 and 033 under the OFL, in Regular and Bold; 001, 008 and 052
#: PYRS Fontlab's, bundled with their permission (`faces/KoZ-PYRS-NOTICE.txt`), one weight.
_KOZ = {"001": False, "008": False, "032": True, "033": True, "052": False}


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
    #: Where the weights live. `{stem}` and `{weight}` are filled in — or neither, for a family
    #: published as a single file under its own name.
    url: str
    ext: str = "ttf"
    #: A display face drawn in one weight is fetched as that one. Nothing synthesizes a bold
    #: for it: the caption and layer pages turn weight synthesis off (`font-synthesis-weight`).
    weights: tuple[str, ...] = ("Regular", "Bold")
    #: The licence text to keep beside the face, fetched by `make fonts`, where the family's
    #: licence asks for its notice to travel with it.
    licence: str | None = None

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
    #: Burmese faces beyond the pack's own sans and serif — `SCRIPT_FACES`. SIL's Padauk
    #: (OFL), and Danh Hong's display faces: OFL 1.1 in their repositories, Apache 2.0 in the
    #: fonts' own name tables — either allows bundling. One weight each, but for Padauk.
    "Padauk": Face(
        family="Padauk",
        stem="Padauk",
        url=f"{_GOOGLE}/padauk/{{stem}}-{{weight}}.{{ext}}",
        licence=f"{_GOOGLE}/padauk/OFL.txt",
    ),
    **{
        f"Myanmar {name}": Face(
            family=f"Myanmar {name}",
            stem=f"Myanmar{name}",
            url=f"{_KHMERTYPE}/{name}/master/Release/Myanmar{name}.ttf",
            weights=("Regular",),
            licence=f"{_KHMERTYPE}/{name}/master/OFL.txt",
        )
        for name in _DANH_HONG
    },
    **{
        f"KoZ {num} Uni": Face(
            family=f"KoZ {num} Uni",
            stem=f"KoZ{num}Uni",
            url=f"{_KEPT}/{{stem}}-{{weight}}.{{ext}}",
            weights=("Regular", "Bold") if open_licence else ("Regular",),
            licence=f"{_KEPT}/KoZ{num}Uni-LICENSE.txt" if open_licence else None,
        )
        for num, open_licence in _KOZ.items()
    },
    #: A display face with no Latin at all: "PART 92" in a title falls through to the pack's
    #: sans (`stack`). Its file states no licence (`faces/MyanmarPunk-NOTICE.txt`). The family
    #: is spelled as its name table spells it, lower-case p.
    "Myanmar punk": Face(
        family="Myanmar punk",
        stem="MyanmarPunk",
        url=f"{_KEPT}/{{stem}}-{{weight}}.{{ext}}",
        weights=("Regular",),
    ),
}


@dataclass(frozen=True, slots=True)
class ScriptFace:
    """A typeface that is one family for one script, rather than a role every pack fills.

    "Sans" and "Serif" mean something in every language. "Khyay" is a Burmese face: a Burmese
    line is set in it, and anything it has no letters for falls through to the language's own
    sans, character by character — so picking it for an English video draws its Latin where
    it has them and never draws boxes.
    """

    id: str
    #: As the font picker shows it.
    name: str
    #: A `CATALOGUE` family.
    family: str
    #: The language it is drawn for.
    language: str
    #: How far (em) its words move down to sit in the middle of their line — the pack's
    #: `ink_shift`, measured for this face the same way, at the pack's line height.
    ink_shift: float = 0.0


#: Measured in Chromium with `measureText` on a line of Burmese at line-height 1.75 (ink centre
#: minus box centre), the method that gives Noto Sans Myanmar its .005. Danh Hong's and Padauk
#: sit within a hundredth of an em of the middle; KoZ's sit high, 032 and 033 most of all.
SCRIPT_FACES: dict[str, ScriptFace] = {
    face.id: face
    for face in (
        ScriptFace("padauk", "Padauk", "Padauk", "my", -0.005),
        ScriptFace("angoun", "Angoun", "Myanmar Angoun", "my", 0.005),
        ScriptFace("gantgaw", "Gantgaw", "Myanmar Gantgaw", "my", 0.0),
        ScriptFace("khyay", "Khyay", "Myanmar Khyay", "my", 0.005),
        ScriptFace("nayone", "Nayone", "Myanmar Nayone", "my", -0.005),
        ScriptFace("pauklay", "Pauklay", "Myanmar Pauklay", "my", 0.0),
        ScriptFace("phetsot", "Phetsot", "Myanmar Phetsot", "my", 0.005),
        ScriptFace("sabae", "Sabae", "Myanmar Sabae", "my", 0.0),
        ScriptFace("tagu", "Tagu", "Myanmar Tagu", "my", 0.01),
        ScriptFace("waso", "Waso", "Myanmar Waso", "my", 0.005),
        ScriptFace("koz001", "KoZ 001", "KoZ 001 Uni", "my", 0.045),
        ScriptFace("koz008", "KoZ 008", "KoZ 008 Uni", "my", 0.06),
        ScriptFace("koz032", "KoZ 032", "KoZ 032 Uni", "my", 0.125),
        ScriptFace("koz033", "KoZ 033", "KoZ 033 Uni", "my", 0.14),
        ScriptFace("koz052", "KoZ 052", "KoZ 052 Uni", "my", 0.025),
        ScriptFace("punk", "Punk", "Myanmar punk", "my", 0.0),
    )
}

#: The typefaces text can be set in: the two roles every language pack fills — "Serif" on a
#: Burmese line and on an English one are both serif — then the faces drawn for one script.
TYPEFACES: dict[str, str] = {
    "sans": "Sans",
    "serif": "Serif",
    **{face.id: face.name for face in SCRIPT_FACES.values()},
}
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
    if (face := SCRIPT_FACES.get(typeface)) is not None:
        #: The face first, then the language's sans for whatever the face has no letters for.
        return [face.family, *(f for f in stack(language, "sans") if f != face.family)]
    generic = _GENERIC[typeface]
    out: list[str] = []
    for family in [*_own(get_pack(language), typeface), *(_own(p, typeface)[0] for p in packs())]:
        if family != generic and family not in out:
            out.append(family)
    return [*out, generic]


def ink_shift(language: str, typeface: str = "sans") -> float:
    """How far (em) a line moves down so its ink sits in the middle of its line — and of its
    plate. A script face's own measurement on its own script; otherwise the pack's, for serif
    or for sans."""
    face = SCRIPT_FACES.get(typeface)
    if face is not None and face.language == language:
        return face.ink_shift
    t = get_pack(language).typography
    return t.serif_ink_shift if typeface == "serif" else t.ink_shift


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
    for script_face in SCRIPT_FACES.values():
        found = CATALOGUE.get(script_face.family)
        if found is None:
            raise UncataloguedFaceError(
                f"the {script_face.id!r} typeface is {script_face.family!r} and nothing in "
                "fonts.CATALOGUE says where to get it. Add an entry."
            )
        out[f"{script_face.language} {script_face.id}"] = found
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
    if (script_face := SCRIPT_FACES.get(typeface)) is not None:
        drawn = CATALOGUE[script_face.family]
        if not has(drawn):
            raise MissingFontError(
                f"no {drawn.family} on this server, so text set in {script_face.name} would "
                f"fall back to another face. Run `make fonts` to fetch it into {DIR}."
            )
        #: And the language's own sans, which draws whatever the face has no letters for.
        typeface = "sans"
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
