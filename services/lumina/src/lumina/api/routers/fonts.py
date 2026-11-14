"""The faces the renderer draws text with, served to the editor.

So the preview is drawn with the same fonts as the export rather than whatever the creator's
machine has: a Burmese title in the system's fallback face wraps differently, sits at a
different height, and is not the title that will be burnt in.

Public, like any web font: a face is not an account's data, and the browser fetches it with
no credentials.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from lumina.execution.compose import fonts
from lumina.intelligence.languages import packs

router = APIRouter(prefix="/fonts", tags=["fonts"])


class FaceOut(BaseModel):
    family: str
    weight: int
    url: str


class FontLanguageOut(BaseModel):
    """What the editor needs to pick a family for a line: the script's codepoint ranges, to
    tell which language a line is in, and the stack for each typeface."""

    code: str
    ranges: list[tuple[int, int]]
    stacks: dict[str, list[str]]
    #: How far (em) the words move down to sit in the middle of a plate, per typeface —
    #: `fonts.ink_shift`, so a layer previews centred as it renders in any face.
    ink_shifts: dict[str, float]


class TypefaceOut(BaseModel):
    id: str
    name: str
    #: The language a face is drawn for ("my" for a Burmese face, "en" for a Latin one); none
    #: for the roles every language fills (Sans, Serif). Pickers offer a line's own first.
    language: str | None = None


class FontsOut(BaseModel):
    typefaces: list[TypefaceOut]
    languages: list[FontLanguageOut]
    faces: list[FaceOut]


_WEIGHTS = {"Regular": 400, "Bold": 700}


@router.get("", response_model=FontsOut)
async def list_fonts() -> FontsOut:
    """Every installed face, and how each language and typeface maps onto them."""
    faces: list[FaceOut] = []
    seen: set[str] = set()
    for face in fonts.CATALOGUE.values():
        for weight in face.weights:
            name = f"{face.stem}-{weight}.{face.ext}"
            if name in seen or not (fonts.DIR / name).is_file():
                continue
            seen.add(name)
            faces.append(
                FaceOut(family=face.family, weight=_WEIGHTS.get(weight, 400), url=f"/fonts/{name}")
            )
    return FontsOut(
        typefaces=[
            TypefaceOut(
                id=k,
                name=v,
                language=script.language if (script := fonts.SCRIPT_FACES.get(k)) else None,
            )
            for k, v in fonts.TYPEFACES.items()
        ],
        languages=[
            FontLanguageOut(
                code=p.code,
                ranges=list(p.typography.script),
                stacks={t: fonts.stack(p.code, t) for t in fonts.TYPEFACES},
                ink_shifts={t: fonts.ink_shift(p.code, t) for t in fonts.TYPEFACES},
            )
            for p in packs()
        ],
        faces=faces,
    )


@router.get("/{name}")
async def font_file(name: str) -> FileResponse:
    """One face file. Only names the catalogue produces — never a path from the request."""
    allowed = {
        f"{face.stem}-{w}.{face.ext}" for face in fonts.CATALOGUE.values() for w in face.weights
    }
    path = fonts.DIR / name
    if name not in allowed or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such face")
    media = "font/otf" if name.endswith(".otf") else "font/ttf"
    #: Immutable: a face file never changes under its name, so the browser keeps it.
    return FileResponse(path, media_type=media, headers={"Cache-Control": "max-age=31536000"})
