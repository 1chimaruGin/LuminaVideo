"""The built-in stickers, served to the editor: the catalogue, and each file.

The editor plays the same file the renderer lays over the export, cropped to the same box, so
a sticker previews as it will be burnt in.

Public, like the fonts: a sticker is not an account's data, and a `<video>` fetches its source
with no credentials.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import FileResponse

from lumina.api.schemas import StickerOut
from lumina.execution.compose import stickers

router = APIRouter(prefix="/stickers", tags=["stickers"])

#: What each format is served as.
_MEDIA = {".webm": "video/webm", ".png": "image/png"}


@router.get("", response_model=list[StickerOut])
async def list_stickers() -> list[StickerOut]:
    """Every sticker, grouped by kind as the folder is: the editor shows a row per kind."""
    return [
        StickerOut(
            key=s.key,
            kind=s.kind,
            style=s.style,
            url=f"/stickers/{s.kind}/{s.path.name}",
            animated=s.animated,
            duration_ms=s.duration_ms,
            width=s.width,
            height=s.height,
            box=s.box,
        )
        for s in sorted(stickers.catalogue().values(), key=lambda s: s.key)
    ]


@router.get("/{kind}/{name}")
async def sticker_file(kind: str, name: str) -> FileResponse:
    """One sticker's file. Only files the catalogue lists — never a path from the request."""
    found = next(
        (s for s in stickers.catalogue().values() if s.kind == kind and s.path.name == name),
        None,
    )
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such sticker")
    #: Immutable: a sticker file never changes under its name (`compose.stickers`).
    return FileResponse(
        found.path,
        media_type=_MEDIA[found.path.suffix],
        headers={"Cache-Control": "max-age=31536000"},
    )
