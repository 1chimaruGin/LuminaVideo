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
import re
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
    "Chatu",
    "ChatuLight",
    "Gantgaw",
    "Khyay",
    "Kuttar",
    "Nayone",
    "Njaun",
    "Pauklay",
    "Phetsot",
    "Phiksel",
    "PhikselSmooth",
    "Sabae",
    "Sagar",
    "Sanpya",
    "Tagu",
    "Thuriya",
    "Waso",
    "Yinmar",
)


def _spaced(name: str) -> str:
    """A repository's name as the font names its family: "ChatuLight" is "Chatu Light"."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)


#: Two more of his, published under the family's full name as the repository's.
_DANH_HONG_FULL = {
    "MyanmarSansPro": "Myanmar Sans Pro",
    "MyanmarSquareLight": "Myanmar Square Light",
}
#: Every Burmese face here passes `research/fonts/vet_burmese.py` (14 Nov 2026): OFL, drawn with
#: the `mym2` shaping HarfBuzz and Chromium use (a `mymr`-only face puts ေ and stacked letters in
#: the wrong place — YoeYar and Pyidaungsu 1.x do), and every letter of a Burmese script drawn.
_PYIDAUNGSU = "https://raw.githubusercontent.com/mcfnlp/Pyidaungsu/master/Pyidaungsu2.5.3/Release"
#: Latin display and text faces for titles, ads and captions in Latin script (Google Fonts, OFL),
#: as variable fonts: one file holds every weight.
_LATIN = {
    "Cormorant Garamond": ("CormorantGaramond", "cormorantgaramond", "CormorantGaramond%5Bwght%5D"),
    "Bodoni Moda": ("BodoniModa", "bodonimoda", "BodoniModa%5Bopsz,wght%5D"),
    "Fraunces": ("Fraunces", "fraunces", "Fraunces%5BSOFT,WONK,opsz,wght%5D"),
    "Playfair Display": ("PlayfairDisplay", "playfairdisplay", "PlayfairDisplay%5Bwght%5D"),
    "Instrument Serif": ("InstrumentSerif", "instrumentserif", "InstrumentSerif-Regular"),
    "Montserrat": ("Montserrat", "montserrat", "Montserrat%5Bwght%5D"),
    "Jost": ("Jost", "jost", "Jost%5Bwght%5D"),
    "Manrope": ("Manrope", "manrope", "Manrope%5Bwght%5D"),
    "Instrument Sans": ("InstrumentSans", "instrumentsans", "InstrumentSans%5Bwdth,wght%5D"),
}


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
        f"Myanmar {_spaced(name)}": Face(
            family=f"Myanmar {_spaced(name)}",
            stem=f"Myanmar{name}",
            url=f"{_KHMERTYPE}/{name}/master/Release/Myanmar{name}.ttf",
            weights=("Regular",),
            licence=f"{_KHMERTYPE}/{name}/master/OFL.txt",
        )
        for name in _DANH_HONG
    },
    **{
        family: Face(
            family=family,
            stem=name,
            url=f"{_KHMERTYPE}/{name}/master/Release/{name}.ttf",
            weights=("Regular",),
            licence=f"{_KHMERTYPE}/{name}/master/OFL.txt",
        )
        for name, family in _DANH_HONG_FULL.items()
    },
    #: The Unicode font of Myanmar's migration from Zawgyi (MCF), OFL 1.1 by its own name table.
    "Pyidaungsu": Face(
        family="Pyidaungsu",
        stem="Pyidaungsu",
        url=f"{_PYIDAUNGSU}/Pyidaungsu-2.5.3_{{weight}}.ttf",
    ),
    **{
        family: Face(
            family=family,
            stem=stem,
            url=f"{_GOOGLE}/{folder}/{file}.ttf",
            weights=("Regular",),
            licence=f"{_GOOGLE}/{folder}/OFL.txt",
        )
        for family, (stem, folder, file) in _LATIN.items()
    },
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
#: minus box centre), the method that gives Noto Sans Myanmar its .005. All of them sit within
#: a hundredth of an em of the middle.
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
        #: Added 14 Nov 2026 with the rest of the vetted free Burmese faces, measured the same
        #: way (`research/fonts`), on "အရည်အသွေး ကောင်းပြီး စျေးနှုန်း သင့်တင့်ပါတယ်။".
        ScriptFace("chatu", "Chatu", "Myanmar Chatu", "my", 0.0),
        ScriptFace("chatu_light", "Chatu Light", "Myanmar Chatu Light", "my", 0.0),
        ScriptFace("kuttar", "Kuttar", "Myanmar Kuttar", "my", 0.0),
        ScriptFace("njaun", "Njaun", "Myanmar Njaun", "my", 0.0),
        ScriptFace("phiksel", "Phiksel", "Myanmar Phiksel", "my", 0.005),
        ScriptFace("phiksel_smooth", "Phiksel Smooth", "Myanmar Phiksel Smooth", "my", 0.005),
        ScriptFace("sagar", "Sagar", "Myanmar Sagar", "my", 0.0),
        ScriptFace("sanpya", "Sanpya", "Myanmar Sanpya", "my", -0.03),
        ScriptFace("sans_pro", "Sans Pro", "Myanmar Sans Pro", "my", -0.03),
        ScriptFace("square_light", "Square Light", "Myanmar Square Light", "my", 0.0),
        ScriptFace("thuriya", "Thuriya", "Myanmar Thuriya", "my", 0.0),
        ScriptFace("yinmar", "Yinmar", "Myanmar Yinmar", "my", 0.0),
        ScriptFace("pyidaungsu", "Pyidaungsu", "Pyidaungsu", "my", 0.04),
        #: Latin faces for titles, ads and captions in English: measured on an English line at
        #: its pack's line height (1.4), where Noto Sans measures its pack's -0.125.
        ScriptFace("cormorant", "Cormorant", "Cormorant Garamond", "en", -0.095),
        ScriptFace("bodoni", "Bodoni", "Bodoni Moda", "en", -0.115),
        ScriptFace("fraunces", "Fraunces", "Fraunces", "en", -0.115),
        ScriptFace("playfair", "Playfair", "Playfair Display", "en", -0.115),
        ScriptFace("instrument_serif", "Instrument Serif", "Instrument Serif", "en", -0.075),
        ScriptFace("montserrat", "Montserrat", "Montserrat", "en", -0.085),
        ScriptFace("jost", "Jost", "Jost", "en", -0.065),
        ScriptFace("manrope", "Manrope", "Manrope", "en", -0.145),
        ScriptFace("instrument_sans", "Instrument Sans", "Instrument Sans", "en", -0.1),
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
