"""Comic pages uploaded as a PDF or an archive, turned into one picture per page."""

from __future__ import annotations

import asyncio
import re
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Annotated

from fastapi import File, HTTPException, UploadFile, status

from lumina.api.deps import (
    CurrentUser,
    Session,
)
from lumina.api.routers import uploads
from lumina.api.routers.generate._shared import (
    log,
    router,
)
from lumina.api.schemas import (
    PagesOut,
)
from lumina.config import get_settings
from lumina.domain.assets import AssetKind
from lumina.state import owners
from lumina.state.assets import AssetStore

#: The most pages a book or archive is split into. A comic video uses up to ten; the rest
#: are there to choose from.
PAGES_MAX = 60
_PAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


@router.post("/comic/pages", response_model=PagesOut, status_code=status.HTTP_201_CREATED)
async def comic_pages(
    file: Annotated[UploadFile, File()], session: Session, user: CurrentUser
) -> PagesOut:
    """A PDF, or a CBZ / ZIP of page images, split into one picture per page.

    The comic tool takes pictures; a chapter usually arrives as one file. Each page is kept
    as its own picture, in reading order, for the creator to pick from — nothing is drawn and
    nothing is charged.
    """
    name = (file.filename or "").lower()
    with tempfile.TemporaryDirectory(prefix="lumina-pages-") as tmp:
        src = Path(tmp) / "book"
        await uploads.spill(file, src, get_settings().max_upload_bytes)
        head = await asyncio.to_thread(_head, src)
        if head == b"%PDF" or name.endswith(".pdf"):
            pages, total = await _pdf_pages(src, Path(tmp))
        elif head[:2] == b"PK" or name.endswith((".cbz", ".zip")):
            pages, total = await asyncio.to_thread(_archive_pages, src, Path(tmp))
        else:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "upload a PDF, a CBZ or a ZIP of pages"
            )
        if not pages:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "there are no pages in that file")
        store = AssetStore(session)
        ids: list[uuid.UUID] = []
        for page in pages:
            mime = (
                "image/png"
                if page.suffix == ".png"
                else ("image/webp" if page.suffix == ".webp" else "image/jpeg")
            )
            asset = await store.put_path(page, kind=AssetKind.IMAGE, mime=mime)
            ids.append(asset.id)
        await owners.claim(session, user.id, ids)
    await session.commit()
    log.info("generate.comic.pages", user=str(user.id), pages=len(ids), total=total)
    return PagesOut(page_asset_ids=ids, left_out=max(0, total - len(ids)))


def _head(path: Path) -> bytes:
    with path.open("rb") as f:
        return f.read(4)


async def _pdf_pages(src: Path, tmp: Path) -> tuple[list[Path], int]:
    """Each page of a PDF as a JPEG about 1600 px on its long side, and how many there were."""
    info = await asyncio.create_subprocess_exec(
        "pdfinfo", str(src), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    out, _ = await info.communicate()
    total = next(
        (
            int(line.split()[-1])
            for line in out.decode(errors="ignore").splitlines()
            if line.startswith("Pages:")
        ),
        0,
    )
    if info.returncode != 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that PDF could not be opened")
    run = await asyncio.create_subprocess_exec(
        "pdftoppm",
        "-jpeg",
        "-jpegopt",
        "quality=88",
        "-scale-to",
        "1600",
        "-l",
        str(PAGES_MAX),
        str(src),
        str(tmp / "page"),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await run.communicate()
    if run.returncode != 0:
        log.warning("generate.comic.pdf_failed", error=err.decode(errors="ignore")[:300])
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that PDF could not be read")
    pages = sorted(
        await asyncio.to_thread(lambda: list(tmp.glob("page-*.jpg"))),
        key=lambda p: int(p.stem.rsplit("-", 1)[1]),
    )
    return pages, total or len(pages)


def _archive_pages(src: Path, tmp: Path) -> tuple[list[Path], int]:
    """The pictures in a CBZ or ZIP, in the order their names sort — the way readers read them."""
    try:
        book = zipfile.ZipFile(src)
    except zipfile.BadZipFile:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "that archive could not be opened"
        ) from None
    with book:
        names = sorted(
            (
                n
                for n in book.namelist()
                if n.lower().endswith(_PAGE_SUFFIXES) and not n.startswith("__MACOSX")
            ),
            key=_natural,
        )
        pages: list[Path] = []
        for i, n in enumerate(names[:PAGES_MAX]):
            target = tmp / f"page-{i:03d}{Path(n).suffix.lower()}"
            target.write_bytes(book.read(n))
            pages.append(target)
    return pages, len(names)


def _natural(name: str) -> list[object]:
    """`page2` before `page10`."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]
