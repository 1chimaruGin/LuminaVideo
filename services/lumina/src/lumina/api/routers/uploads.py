"""Bringing in media the user already has.

The entry point for the two recipes that start from a file rather than an idea — Subtitles
only and Clip my long video — and for the reference images and voice samples the identity kit
holds. Without this the Start screen can detect a dropped video and do nothing with it.

Two things this deliberately does not do:

  - It never reads the upload into memory. A creator clipping a forty-minute video is sending
    gigabytes; `await file.read()` on that is an OOM, and the failure lands on whichever
    request happens to be unlucky rather than on the one at fault.
  - It never trusts the client. Size is counted as bytes arrive rather than read from
    Content-Length, and the type is probed with ffprobe rather than taken from the filename —
    both are attacker-controlled, and the duration in particular is load-bearing for every
    caption timing downstream.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, File, HTTPException, Request, UploadFile, status

from lumina.api.deps import CurrentUser, Session
from lumina.api.schemas import UploadCompleteIn, UploadOut, UploadSessionIn, UploadSessionOut
from lumina.config import get_settings
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.execution.compose import ffmpeg
from lumina.execution.stages.ingest import wants_proxy
from lumina.queue import Queue
from lumina.state import owners
from lumina.state.assets import AssetStore, S3Blobs, blobs

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/uploads", tags=["uploads"])

#: What each accepted top-level type becomes in the asset store. Anything not listed is
#: refused rather than stored as an opaque blob: an asset whose kind we cannot name is an
#: asset no stage knows how to consume.
_KINDS: dict[str, AssetKind] = {
    "video": AssetKind.VIDEO,
    "audio": AssetKind.AUDIO,
    "image": AssetKind.IMAGE,
    "text": AssetKind.TEXT,
}

#: Subtitle files browsers have no `text/*` type for. `.srt` in particular arrives as
#: `application/x-subrip`, `application/octet-stream`, or an empty string depending on the
#: platform, so the extension is the only signal left — which is exactly why what is *inside*
#: is sniffed later rather than trusted from here.
_TEXT_TYPES = frozenset({"application/x-subrip", "application/octet-stream", ""})
_TEXT_SUFFIXES = (".srt", ".vtt", ".txt", ".sbv", ".sub", ".text")

#: Read size. Large enough that a multi-gigabyte upload is not millions of syscalls, small
#: enough that the copy stays off the event loop in reasonable slices.
_CHUNK = 1 << 20


@router.post("", response_model=UploadOut, status_code=status.HTTP_201_CREATED)
async def upload(
    file: Annotated[UploadFile, File()],
    session: Session,
    user: CurrentUser,
) -> UploadOut:
    """Store a file and tell the caller what it turned out to be.

    Returns the probed truth — real duration, real dimensions, whether there is any speech to
    transcribe — because the Start screen's next question ("can I subtitle this?") is answered
    by those numbers and not by the file extension.
    """
    kind, declared = _kind_of(file.filename, file.content_type)
    limit = get_settings().max_upload_bytes
    # A named temporary directory rather than SpooledTemporaryFile: ffprobe needs a real path,
    # and content-addressing needs to read the bytes back to hash them.
    with tempfile.TemporaryDirectory(prefix="lumina-upload-") as tmp:
        target = Path(tmp) / "upload"
        size = await spill(file, target, limit)
        return await _store(session, user, target, kind, declared, size, file.filename)


def _kind_of(filename: str | None, content_type: str | None) -> tuple[AssetKind, str]:
    """What a file will be stored as, from its declared type — refused if it is nothing usable."""
    declared = (content_type or "application/octet-stream").split(";")[0].strip()
    kind = _KINDS.get(declared.split("/")[0])
    if kind is None and _looks_like_text(filename, declared):
        kind = AssetKind.TEXT
        declared = "text/plain"
    if kind is None:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"cannot use {declared}; upload a video, an audio file, an image, "
            "or a subtitle file (.srt, .vtt, .txt)",
        )
    return kind, declared


async def _store(
    session: Any,
    user: Any,
    target: Path,
    kind: AssetKind,
    declared: str,
    size: int,
    filename: str | None,
) -> UploadOut:
    """Measure a file now on disk, keep it as an asset, and say what it turned out to be."""
    media = await _describe(target, kind)
    asset = await AssetStore(session).put_path(
        target,
        kind=kind,
        mime=declared,
        duration_ms=media.duration_ms or None,
        width=media.width or None,
        height=media.height or None,
    )
    await _want_proxy(session, asset, kind, media)
    await owners.claim(session, user.id, [asset.id])
    await session.commit()

    log.info(
        "upload",
        user=str(user.id),
        kind=kind.value,
        bytes=size,
        ms=media.duration_ms,
        asset=str(asset.id),
    )
    return UploadOut(
        asset_id=asset.id,
        kind=kind.value,
        mime=declared,
        bytes=size,
        filename=filename or "upload",
        duration_ms=media.duration_ms,
        width=media.width,
        height=media.height,
        has_audio=media.has_audio,
        aspect=media.aspect,
    )


async def _want_proxy(session: Any, asset: Any, kind: AssetKind, media: ffmpeg.Probe) -> None:
    """Ask for the editor's light copy of a video upload — see `stages.proxy`. Queued with the
    upload's own commit, so a file is never stored without its copy being asked for."""
    if kind is not AssetKind.VIDEO or (asset.provenance or {}).get("proxy"):
        return
    if not wants_proxy(media.width, media.height):
        return
    await Queue(session).enqueue(Stage.PROXY, {"asset_id": str(asset.id)})


async def spill(file: UploadFile, target: Path, limit: int) -> int:
    """Stream the upload to disk, counting as it goes.

    The count is the enforcement. Content-Length is a claim by the sender, and a chunked
    request need not send one at all — checking it would reject honest large files and admit
    dishonest ones.
    """
    size = 0
    with target.open("wb") as out:
        while chunk := await file.read(_CHUNK):
            size += len(chunk)
            if size > limit:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    f"file is over the {limit // 1024**3} GB limit",
                )
            out.write(chunk)
    if size == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "empty file")
    return size


def _looks_like_text(filename: str | None, declared: str) -> bool:
    """Whether an unrecognised type is a subtitle file by another name."""
    if declared not in _TEXT_TYPES:
        return False
    return (filename or "").lower().endswith(_TEXT_SUFFIXES)


async def _describe(path: Path, kind: AssetKind) -> ffmpeg.Probe:
    """Measure the file. An image has no duration and no audio, so it is not probed."""
    if kind in (AssetKind.IMAGE, AssetKind.TEXT):
        return ffmpeg.Probe(duration_ms=0, width=0, height=0, has_audio=False)
    try:
        return await ffmpeg.probe(path)
    except ffmpeg.FfmpegError as exc:
        # A file that ffprobe cannot open is not media, whatever it claimed to be. Say so
        # here rather than storing it and failing four stages later inside a worker.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "could not read that file as media"
        ) from exc


# ---- resumable uploads ----------------------------------------------------------------------
#
# A video from a phone is often gigabytes, and one request carrying all of it fails whole on a
# single dropped connection — the creator watches 80% and starts again. So a large file comes
# in pieces: each one small, retried on its own, and the file is assembled only once every
# piece is here. The pieces live on the media volume rather than in the container's /tmp, so
# a 2 GB upload does not fill the root disk, and under `.uploads`, which nothing serves.

#: The size of every piece but the last. Under Cloudflare's 100 MB request ceiling with room
#: to spare, so uploads keep working whether or not the API is behind its proxy.
CHUNK_BYTES = 16 * 1024 * 1024
#: How long an unfinished upload is kept before its pieces are cleared away.
STALE_S = 24 * 3600


def _uploads_root() -> Path:
    root = Path(get_settings().local_media_root) / ".uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _session_dir(upload_id: uuid.UUID, user: Any) -> tuple[Path, dict[str, Any]]:
    """The upload's directory and what was declared for it — only to the user who began it."""
    where = _uploads_root() / str(upload_id)
    try:
        meta = json.loads((where / "meta.json").read_text())
    except (OSError, ValueError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such upload") from None
    if meta.get("user") != str(user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such upload")
    return where, meta


def _chunks(size: int) -> int:
    return max(1, -(-size // CHUNK_BYTES))


def _expected(index: int, size: int) -> int:
    """How long piece `index` must be: full, or what is left for the last one."""
    return min(CHUNK_BYTES, size - index * CHUNK_BYTES)


def _received(where: Path, size: int) -> list[int]:
    return [
        i
        for i in range(_chunks(size))
        if (where / f"{i:06d}.part").is_file()
        and (where / f"{i:06d}.part").stat().st_size == _expected(i, size)
    ]


def _sweep() -> None:
    """Clear away uploads abandoned for a day. Cheap, and done when a new one starts."""
    cutoff = time.time() - STALE_S
    for old in _uploads_root().iterdir():
        try:
            if old.is_dir() and old.stat().st_mtime < cutoff:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            continue


@router.post("/sessions", response_model=UploadSessionOut, status_code=status.HTTP_201_CREATED)
async def start_upload(body: UploadSessionIn, user: CurrentUser) -> UploadSessionOut:
    """Begin a resumable upload: say what is coming and how big, and get where to send it."""
    kind, declared = _kind_of(body.filename, body.mime)
    limit = get_settings().max_upload_bytes
    if body.size > limit:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"file is over the {limit // 1024**3} GB limit"
        )
    await asyncio.to_thread(_sweep)
    upload_id = uuid.uuid4()
    where = _uploads_root() / str(upload_id)
    where.mkdir()
    meta: dict[str, Any] = {
        "user": str(user.id),
        "filename": body.filename,
        "size": body.size,
        "kind": kind.value,
        "mime": declared,
    }
    links: list[str] = []
    store = blobs()
    if isinstance(store, S3Blobs):
        #: Straight to object storage: the browser sends each piece to the nearest edge, and
        #: none of it crosses to this server until it is complete.
        key = f"incoming/{upload_id}"
        meta["key"] = key
        meta["multipart"] = await asyncio.to_thread(store.begin_upload, key, declared)
        links = await asyncio.to_thread(
            store.part_links, key, meta["multipart"], _chunks(body.size)
        )
    (where / "meta.json").write_text(json.dumps(meta))
    return UploadSessionOut(
        upload_id=upload_id,
        chunk_bytes=CHUNK_BYTES,
        chunks=_chunks(body.size),
        received=[],
        part_urls=links,
    )


@router.get("/sessions/{upload_id}", response_model=UploadSessionOut)
async def upload_status(upload_id: uuid.UUID, user: CurrentUser) -> UploadSessionOut:
    """Which pieces have arrived — what a client resuming after a dropped connection asks."""
    where, meta = _session_dir(upload_id, user)
    size = int(meta["size"])
    return UploadSessionOut(
        upload_id=upload_id,
        chunk_bytes=CHUNK_BYTES,
        chunks=_chunks(size),
        received=await asyncio.to_thread(_received, where, size),
    )


@router.put("/sessions/{upload_id}/chunks/{index}", status_code=status.HTTP_204_NO_CONTENT)
async def put_chunk(upload_id: uuid.UUID, index: int, request: Request, user: CurrentUser) -> None:
    """One piece. Sent again, it replaces itself — so a retry after a timeout is always safe.

    Written beside its final name and renamed into place, so a piece cut off half way is never
    mistaken for a whole one.
    """
    where, meta = _session_dir(upload_id, user)
    size = int(meta["size"])
    if not 0 <= index < _chunks(size):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such piece")
    want = _expected(index, size)
    part = where / f"{index:06d}.part"
    spool = where / f"{index:06d}.{uuid.uuid4().hex}.tmp"
    got = 0
    try:
        with spool.open("wb") as out:
            async for block in request.stream():
                got += len(block)
                if got > want:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "piece is too long")
                out.write(block)
        if got != want:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"piece {index} is {got} bytes, expected {want}"
            )
        spool.replace(part)
    finally:
        spool.unlink(missing_ok=True)


@router.post("/sessions/{upload_id}/complete", response_model=UploadOut)
async def complete_upload(
    upload_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    body: UploadCompleteIn | None = None,
) -> UploadOut:
    """Join the pieces, then measure and keep the file exactly as a single upload is kept."""
    where, meta = _session_dir(upload_id, user)
    size = int(meta["size"])
    if meta.get("multipart"):
        return await _complete_direct(session, user, where, meta, body)
    missing = sorted(set(range(_chunks(size))) - set(_received(where, size)))
    if missing:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{len(missing)} pieces have not arrived yet: {missing[:10]}"
        )
    target = where / "upload"

    def join() -> None:
        with target.open("wb") as out:
            for i in range(_chunks(size)):
                part = where / f"{i:06d}.part"
                with part.open("rb") as src:
                    shutil.copyfileobj(src, out, length=1 << 22)
                part.unlink()

    await asyncio.to_thread(join)
    try:
        return await _store(
            session,
            user,
            target,
            AssetKind(meta["kind"]),
            str(meta["mime"]),
            size,
            str(meta["filename"]),
        )
    finally:
        await asyncio.to_thread(shutil.rmtree, where, True)


async def _complete_direct(
    session: Any,
    user: Any,
    where: Path,
    meta: dict[str, Any],
    body: UploadCompleteIn | None,
) -> UploadOut:
    """An upload whose pieces went straight to object storage.

    The pieces are joined there, by the storage itself. This server then fetches the file
    once — it has to measure it and, next, transcribe it — and the object is moved to its
    content-addressed name inside the bucket.
    """
    store = blobs()
    assert isinstance(store, S3Blobs)
    key, multipart, size = str(meta["key"]), str(meta["multipart"]), int(meta["size"])
    etags = body.etags if body else []
    if len(etags) != _chunks(size) or not all(etags):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{_chunks(size) - len([e for e in etags if e])} pieces have not arrived yet",
        )
    try:
        await asyncio.to_thread(store.finish_upload, key, multipart, etags)
    except Exception as exc:
        from botocore.exceptions import ClientError

        if not isinstance(exc, ClientError):
            #: Storage did not answer. The pieces are still there and so is this session, so
            #: pressing complete again can finish it — nothing is uploaded twice.
            raise
        #: Storage answered and refused: a piece is missing or not what was sent. The same
        #: pieces will be refused again, so the upload is let go and started over.
        log.warning("upload.refused_by_storage", user=str(user.id), error=str(exc)[:300])
        await asyncio.to_thread(store.abandon_upload, key, multipart)
        await asyncio.to_thread(shutil.rmtree, where, True)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Part of the file did not arrive intact. Upload it again.",
        ) from None
    try:
        target = where / "upload"
        await asyncio.to_thread(store.download, key, target)
        if target.stat().st_size != size:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "the upload arrived the wrong size")
        kind = AssetKind(meta["kind"])
        media = await _describe(target, kind)
        asset = await AssetStore(session, store).adopt(
            target,
            key,
            kind=kind,
            mime=str(meta["mime"]),
            duration_ms=media.duration_ms or None,
            width=media.width or None,
            height=media.height or None,
        )
        await _want_proxy(session, asset, kind, media)
        await owners.claim(session, user.id, [asset.id])
        await session.commit()
    except Exception:
        #: Joined but not adopted — refused, or storage failed while it was fetched. Either
        #: way nothing will claim the object under its upload name, so it is not left there.
        await asyncio.to_thread(store.drop, key)
        raise
    finally:
        await asyncio.to_thread(shutil.rmtree, where, True)
    log.info("upload.direct", user=str(user.id), bytes=size, asset=str(asset.id))
    return UploadOut(
        asset_id=asset.id,
        kind=kind.value,
        mime=str(meta["mime"]),
        bytes=size,
        filename=str(meta["filename"]) or "upload",
        duration_ms=media.duration_ms,
        width=media.width,
        height=media.height,
        has_audio=media.has_audio,
        aspect=media.aspect,
    )
