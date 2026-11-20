"""What `make fonts` fetches, and what happens when it has not been run.

The failure this guards against is specific and nasty: a missing face does not raise, it draws
identical empty rectangles which are then burnt into the finished video. It looks like a bug in
the app, and it survives review by everyone who does not read the script.
"""

from __future__ import annotations

import pytest

from lumina.execution.compose import fonts
from lumina.intelligence.languages import packs


def test_every_pack_that_needs_a_face_says_where_to_get_it() -> None:
    """The check that makes adding a language safe.

    A pack declaring `bundled=True` for a family the catalogue does not know could never
    render — and would only say so on some creator's first project. `required()` raises at
    import-adjacent time instead, and this runs it for every registered pack.
    """
    needed = fonts.required()
    for pack in packs():
        if pack.typography.bundled:
            assert pack.code in needed, f"{pack.code} declares bundled but resolves to nothing"
            assert needed[pack.code].family == pack.typography.font_stack[0]
        else:
            assert pack.code not in needed


def test_a_pack_asking_for_an_unknown_face_fails_loudly() -> None:
    class Nowhere:
        code = "xx"
        endonym = "XX"
        english_name = "Nowhere"
        typography = type("T", (), {"bundled": True, "font_stack": ("Totally Made Up Sans",)})()

    with pytest.raises(fonts.UncataloguedFaceError, match="CATALOGUE"):
        fonts._required_for([Nowhere()])  # type: ignore[list-item]


def test_the_fetch_list_covers_regular_and_bold() -> None:
    """Faux bold on a dense script smears the strokes together, and every caption style here
    is 650 or heavier — so both weights are fetched rather than synthesized."""
    for face in fonts.required().values():
        names = [name for name, _ in face.files()]
        assert any("Regular" in n for n in names), face.family
        assert any("Bold" in n for n in names), face.family
        assert all(url.startswith("https://") for _, url in face.files())


def test_installed_is_false_until_every_weight_is_present(tmp_path, monkeypatch) -> None:
    """Half a download is a directory that exists and a caption that renders wrong."""
    monkeypatch.setattr(fonts, "DIR", tmp_path)
    assert fonts.installed("my") is False

    face = fonts.required()["my"]
    names = [name for name, _ in face.files()]
    (tmp_path / names[0]).write_bytes(b"x")
    assert fonts.installed("my") is False, "one weight of two is not installed"

    for name in names[1:]:
        (tmp_path / name).write_bytes(b"x")
    assert fonts.installed("my") is True


def test_a_language_with_a_usable_fallback_needs_nothing_fetched() -> None:
    """English renders acceptably in whatever the box has. Requiring a face for it would make
    `make fonts` a hard dependency of the default path for no benefit."""
    assert fonts.installed("en") is True
    assert "en" not in fonts.required()


def test_the_browser_is_pointed_at_our_directory_without_touching_the_home_dir() -> None:
    """fontconfig scans `$XDG_DATA_HOME/fonts`. Installing into the user's home to achieve the
    same thing would mutate a machine outside the repository."""
    env = fonts.env()
    assert env["XDG_DATA_HOME"] == str(fonts.ROOT)
    assert fonts.DIR == fonts.ROOT / "fonts"
    assert "PATH" in env, "the rest of the environment is preserved"


def test_every_pack_names_a_serif_the_catalogue_can_fetch() -> None:
    """A text layer set in Serif must have a face to draw with, for every script."""
    from lumina.intelligence.languages import packs

    wanted = fonts.wanted()
    for pack in packs():
        assert f"{pack.code} serif" in wanted
        assert wanted[f"{pack.code} serif"].family == pack.typography.serif_stack[0]


def test_a_stack_starts_with_its_own_script_and_falls_through_the_rest() -> None:
    """A Burmese serif line uses the Burmese serif first, and a real serif — not the system's
    sans — for the Latin in it."""
    serif = fonts.stack("my", "serif")
    assert serif[0] == "Noto Serif Myanmar"
    assert "Noto Serif" in serif and serif[-1] == "serif"
    assert not any("Sans" in f for f in serif)
    assert fonts.stack("my", "sans")[0] == "Noto Sans Myanmar"


def test_an_unknown_typeface_is_sans_rather_than_an_error() -> None:
    assert fonts.stack("en", "comic") == fonts.stack("en", "sans")


@pytest.mark.parametrize("face", sorted(fonts.SCRIPT_FACES))
def test_every_burmese_face_is_offered_fetched_and_falls_back(face: str) -> None:
    """A face in the picker that `make fonts` does not fetch could never render, and one with
    no fallback draws boxes for every letter it lacks."""
    script = fonts.SCRIPT_FACES[face]
    assert fonts.TYPEFACES[face] == script.name
    assert script.family in fonts.CATALOGUE
    assert f"{script.language} {face}" in fonts.wanted()
    #: Its own script first; whatever it has no letters for, from the language's own sans.
    assert fonts.stack("my", face)[0] == script.family
    assert fonts.stack("my", face)[1:] == [
        f for f in fonts.stack("my", "sans") if f != script.family
    ]
    assert "Noto Sans" in fonts.stack("en", face)
    #: Centred by its own measurement on Burmese, and by the pack's elsewhere.
    assert fonts.ink_shift("my", face) == script.ink_shift
    assert fonts.ink_shift("en", face) == fonts.ink_shift("en", "sans")


#: The faces kept in the repository rather than fetched (`fonts._KEPT`).
_KEPT = [f for f in fonts.CATALOGUE.values() if f.url.startswith("file://")]


@pytest.mark.parametrize("face", _KEPT, ids=lambda f: f.stem)
def test_a_kept_face_is_in_the_package_as_truetype(face: fonts.Face) -> None:
    """`make fonts` copies these from the package; one missing there fails every build, and a
    WOFF2 renamed .ttf is a file fontconfig may not read — boxes again."""
    from pathlib import Path
    from urllib.parse import urlparse

    for _, url in face.files():
        path = Path(urlparse(url).path)
        assert path.is_file(), path
        assert path.read_bytes()[:4] == b"\x00\x01\x00\x00", f"{path.name} is not TrueType"
    if face.licence is not None:
        assert Path(urlparse(face.licence).path).is_file()


def test_the_kept_faces_carry_their_terms() -> None:
    """Each kept face is either OFL, its licence beside it, or bundled on terms a notice
    beside it records — the notice travels with them."""
    from pathlib import Path

    assert {f.family for f in _KEPT} == {
        *(f"KoZ {n} Uni" for n in ("001", "008", "032", "033", "052")),
        "Myanmar punk",
    }
    faces = Path(fonts.__file__).parent / "faces"
    assert (faces / "KoZ-PYRS-NOTICE.txt").is_file()
    assert (faces / "MyanmarPunk-NOTICE.txt").is_file()


def test_the_pack_s_own_faces_keep_their_centring() -> None:
    from lumina.intelligence.languages import get_pack

    my = get_pack("my").typography
    assert fonts.ink_shift("my", "sans") == my.ink_shift
    assert fonts.ink_shift("my", "serif") == my.serif_ink_shift
