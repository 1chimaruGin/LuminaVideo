"""Serving stored bytes back.

In production this endpoint should not carry the bytes at all — assets live in R2, and video
egress through the API is the line item that destroys margin. The right shape there is a
signed URL and a redirect, which is why `AssetStore.url()` already exists. Locally there is no
CDN to sign for, so this streams from disk.

Range support is not an optimisation here. A `<video>` element issues `Range: bytes=0-` and
then seeks by asking for byte windows; an endpoint that only ever returns 200 with the whole
body gives you a player that cannot scrub and, on Safari, one that will not start at all.
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import anyio
import structlog
from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse

from lumina.api.deps import CurrentUser, Session
from lumina.api.schemas import MediaLinkOut
from lumina.config import get_settings
from lumina.db.models import Asset, User
from lumina.execution import strip
from lumina.execution.compose import ffmpeg
from lumina.state import owners
from lumina.state.assets import CACHE_DIR, LINK_SECONDS, LocalBlobs, S3Blobs, blobs
from lumina.state.retention import ORIGINAL_GONE, purged

log = structlog.get_logger(__name__)

#: (user, file) pairs already found not to be theirs, and when: a player asks for a video in
#: many slices, and each must not walk the account again. Forgotten after ten minutes.
_FOREIGN: dict[tuple[uuid.UUID, uuid.UUID], float] = {}
_FOREIGN_FOR_S = 600.0


async def _watch(session: Session, user: User, asset_id: uuid.UUID) -> None:
    """Log a read of a file that is not this user's (#27). Logged, not refused, for now: files
    reach the app by more paths than requests name, and a wrong refusal is a blank video.
    `asset.foreign_read` in the logs says which paths are still missing before refusing."""
    key = (user.id, asset_id)
    now = time.monotonic()
    if now - _FOREIGN.get(key, -_FOREIGN_FOR_S) < _FOREIGN_FOR_S:
        return
    if not await owners.owns(session, user.id, asset_id):
        _FOREIGN[key] = now
        log.warning("asset.foreign_read", user=str(user.id), asset=str(asset_id))


router = APIRouter(prefix="/assets", tags=["assets"])

#: The row is here and the bytes are not — storage and the database disagree. An operational
#: fault, logged as one; for the creator, a file that has to be uploaded again.
GONE = "This file is no longer stored. Upload it again."


def _missing(exc: BaseException) -> bool:
    """Whether object storage said the key is not there."""
    from botocore.exceptions import ClientError

    code = (getattr(exc, "response", None) or {}).get("Error", {}).get("Code", "")
    return isinstance(exc, ClientError) and str(code) in {"404", "NoSuchKey", "NotFound"}


#: Streaming window. Matches the order of magnitude a browser asks for when scrubbing.
_CHUNK = 1 << 18

_RANGE = re.compile(r"bytes=(\d*)-(\d*)")
#: The most an open-ended range (`bytes=N-`) is answered with when something is being played.
#:
#: A player asks for "from here to the end" and reads only what it needs to buffer. Answered
#: with the rest of a 100 MB file, the response never finishes: the browser stops reading and
#: holds the connection open, idle, for as long as the page is open — and a browser allows six
#: connections to one server across all its tabs, so a few open videos left the next one
#: queued behind them, a black preview with no error. A slice finishes, the connection is free
#: again, and the player asks for the next one: what every media server does.
_PLAY_SLICE = 2 << 20


@router.get("/{asset_id}/link", response_model=MediaLinkOut)
async def asset_link(
    asset_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    download: str | None = None,
) -> MediaLinkOut:
    """Where the browser can fetch this asset itself, and whether that needs the session.

    For the players that read the frames — the editor's, whose sound and blur go through the
    page — and for the parallel download. A redirect from `/assets` cannot serve them: after a
    cross-origin redirect a credentialed request carries `Origin: null`, which object storage
    will not accept. So they ask for the link first and fetch it directly, anonymously.
    On local storage the answer is this API's own address, fetched with the session cookie.
    """
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such asset")
    if purged(asset):
        raise HTTPException(status.HTTP_410_GONE, ORIGINAL_GONE)
    await _watch(session, user, asset.id)
    store = blobs()
    signed = store.link(asset.storage_key, download=_disposition(asset, download), mime=asset.mime)
    if signed is None:
        #: A path, not an address: the app joins it to the API address it already talks to —
        #: the host its session cookie belongs to. Built from PUBLIC_BASE_URL it said
        #: `localhost` to an app on `127.0.0.1`, the cookie stayed behind, and every video 401'd.
        query = f"?download={quote(download)}" if download else ""
        return MediaLinkOut(url=f"/assets/{asset_id}{query}", direct=False)
    return MediaLinkOut(url=signed, direct=True, expires_in=LINK_SECONDS)


@router.get("/{asset_id}")
async def read_asset(
    asset_id: uuid.UUID,
    session: Session,
    #: Any signed-in user still, but a read of a file that is not theirs is logged (`_watch`)
    #: until the logs show nothing real is caught, then refused (#27).
    user: CurrentUser,
    range: Annotated[str | None, Header()] = None,
    origin: Annotated[str | None, Header()] = None,
    download: str | None = None,
) -> Response:
    """Stream one asset.

    Assets are immutable and content-addressed, so the URL for a given asset can never return
    different bytes. That makes an unconditional immutable cache header correct rather than
    optimistic — the id changes whenever the content does.

    `download=<name>` asks for it as a file rather than as something to display.

    That parameter exists because the obvious approach does not work: an `<a download="...">`
    is ignored unless the link is same-origin, and the app and the API are not. So pressing
    Download navigated the tab to the asset instead of saving it — the creator left the
    product, landed on a bare video URL, and the browser named the file after the twelve
    characters of hash this used to send as its filename, with no extension. The name has to
    come from the server, and so does the disposition.
    """
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such asset")
    if purged(asset):
        raise HTTPException(status.HTTP_410_GONE, ORIGINAL_GONE)
    await _watch(session, user, asset.id)

    store = blobs()
    if isinstance(store, S3Blobs) and origin:
        #: A cross-origin request in CORS mode — a player with `crossOrigin`, a script's fetch.
        #: Redirected, it would reach object storage carrying `Origin: null` and the session,
        #: which storage refuses, and the editor shows "the video did not load". Players that
        #: know better ask `/link` first; an open tab from before the switch does not. So
        #: these are answered here, from this server's cached copy of the object.
        try:
            path = await asyncio.to_thread(store.local, asset.storage_key)
        except Exception as exc:
            if not _missing(exc):
                raise
            log.warning("asset.bytes_missing", asset=str(asset_id))
            raise HTTPException(status.HTTP_410_GONE, GONE) from None
    elif not isinstance(store, LocalBlobs):
        # Object storage serves the bytes itself, from near the viewer, through a short-lived
        # signed link. Proxying them through this server would send every byte the long way
        # round twice. The name and disposition travel in the link, so a download is still
        # saved under the video's title.
        signed = store.link(
            asset.storage_key, download=_disposition(asset, download), mime=asset.mime
        )
        return RedirectResponse(
            signed or store.url(asset.storage_key), status_code=status.HTTP_302_FOUND
        )

    else:
        path = Path(get_settings().local_media_root) / asset.storage_key
    if not path.is_file():
        # The row exists but the object does not. Worth distinguishing from a 404 on the id:
        # it means the blob store and the database have diverged, which is an operational
        # problem, not a bad request.
        log.warning("asset.bytes_missing", asset=str(asset_id))
        raise HTTPException(status.HTTP_410_GONE, GONE)

    size = path.stat().st_size
    headers = {
        "accept-ranges": "bytes",
        "cache-control": "public, max-age=31536000, immutable",
        "content-disposition": _disposition(asset, download),
    }

    span = _parse_range(range, size)
    if span is not None and download is None and _open_ended(range):
        span = (span[0], min(span[1], span[0] + _PLAY_SLICE - 1))
    if span is None:
        return StreamingResponse(
            _stream(path, 0, size - 1),
            media_type=asset.mime,
            headers={**headers, "content-length": str(size)},
        )

    start, end = span
    return StreamingResponse(
        _stream(path, start, end),
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=asset.mime,
        headers={
            **headers,
            "content-range": f"bytes {start}-{end}/{size}",
            "content-length": str(end - start + 1),
        },
    )


#: One maker per strip at a time: two timelines opening the same video share the first one's
#: work rather than both decoding it.
_STRIP_LOCKS: dict[str, asyncio.Lock] = {}


@router.get("/{asset_id}/strip")
async def read_strip(
    asset_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    frames: int = Query(default=60, ge=strip.FRAMES_MIN, le=strip.FRAMES_MAX),
) -> Response:
    """A video's filmstrip — `frames` evenly spaced frames in one row — for the timeline.

    Made from the light copy when there is one (a 540p decode, not the original's 4K), and
    made once: the bytes never change, so the strip is cached beside the media and served
    with the same immutable header as the asset.
    """
    asset = await session.get(Asset, asset_id)
    if asset is None or not asset.mime.startswith("video/"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such video")
    if purged(asset):
        raise HTTPException(status.HTTP_410_GONE, ORIGINAL_GONE)
    await _watch(session, user, asset.id)

    out = Path(get_settings().local_media_root) / CACHE_DIR / "strips" / f"{asset_id}-{frames}.jpg"
    if not out.is_file():
        lock = _STRIP_LOCKS.setdefault(out.name, asyncio.Lock())
        async with lock:
            if not out.is_file():
                proxy = (asset.provenance or {}).get("proxy")
                light = await session.get(Asset, uuid.UUID(str(proxy))) if proxy else None
                source = await _local_bytes(light if light is not None else asset)
                try:
                    await strip.make(source, out, frames=frames, duration_ms=asset.duration_ms or 0)
                except ffmpeg.FfmpegError as exc:
                    log.warning("asset.strip_failed", asset=str(asset_id), error=str(exc))
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT, "no frames could be read"
                    ) from None
        _STRIP_LOCKS.pop(out.name, None)
    return FileResponse(
        out,
        media_type="image/jpeg",
        headers={"cache-control": "public, max-age=31536000, immutable"},
    )


#: One maker per poster at a time, as for strips.
_POSTER_LOCKS: dict[str, asyncio.Lock] = {}


@router.get("/{asset_id}/poster")
async def read_poster(
    asset_id: uuid.UUID,
    session: Session,
    user: CurrentUser,
    at: float = Query(default=0.5, ge=0, le=600),
    w: int = Query(default=480, ge=1, le=4096),
) -> Response:
    """A small picture of a video (its frame `at` seconds in) or of a picture, for a card.

    Cards used to download the whole video in the browser and read one frame from it — 30 MB
    for a thumbnail, cards blank until it came, and slow pages around them (8 Nov 2026, "I
    feel some delay and flicker"). Made once here, from the light copy when there is one, at
    one of a few widths, cached beside the media and served immutable like the asset.
    """
    asset = await session.get(Asset, asset_id)
    if asset is None or not asset.mime.startswith(("video/", "image/")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such picture or video")
    if purged(asset):
        raise HTTPException(status.HTTP_410_GONE, ORIGINAL_GONE)
    await _watch(session, user, asset.id)
    video = asset.mime.startswith("video/")
    width = strip.poster_width(w)
    #: Never past the middle: a short clip asked for its frame two seconds in still has one.
    seconds = min(at, (asset.duration_ms or 0) / 2000) if video and asset.duration_ms else at
    key = f"{asset_id}-{seconds:.2f}-{width}.jpg" if video else f"{asset_id}-{width}.jpg"
    out = Path(get_settings().local_media_root) / CACHE_DIR / "posters" / key
    if not out.is_file():
        lock = _POSTER_LOCKS.setdefault(out.name, asyncio.Lock())
        async with lock:
            if not out.is_file():
                proxy = (asset.provenance or {}).get("proxy") if video else None
                light = await session.get(Asset, uuid.UUID(str(proxy))) if proxy else None
                source = await _local_bytes(light if light is not None else asset)
                try:
                    await strip.poster(source, out, at_s=seconds, width=width, video=video)
                except ffmpeg.FfmpegError as exc:
                    log.warning("asset.poster_failed", asset=str(asset_id), error=str(exc))
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT, "no picture could be made"
                    ) from None
        _POSTER_LOCKS.pop(out.name, None)
    return FileResponse(
        out,
        media_type="image/jpeg",
        headers={"cache-control": "public, max-age=31536000, immutable"},
    )


async def _local_bytes(asset: Asset) -> Path:
    """Where an asset's bytes are on this machine — fetched once into the cache from object
    storage when that is where they live."""
    store = blobs()
    if not isinstance(store, S3Blobs):
        path = Path(get_settings().local_media_root) / asset.storage_key
    else:
        try:
            path = await asyncio.to_thread(store.local, asset.storage_key)
        except Exception as exc:
            if not _missing(exc):
                raise
            raise HTTPException(status.HTTP_410_GONE, GONE) from None
    if not path.is_file():
        raise HTTPException(status.HTTP_410_GONE, GONE)
    return path


#: Extension per mime type, for naming a file the creator did not name themselves.
_SUFFIX = {
    "video/mp4": ".mp4",
    "audio/mp4": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "text/plain": ".txt",
    "application/x-subrip": ".srt",
}


def _disposition(asset: Asset, download: str | None) -> str:
    """The `content-disposition` header: display it, or save it under a given name.

    The name is rebuilt from scratch rather than sanitised, because a header value is not the
    place to be clever: a quote or a newline in it splits the response, and a slash makes the
    browser write outside the folder it was told to use. Only the characters a filename needs
    survive, and the extension comes from the mime type we recorded — not from the string a
    caller passed in.
    """
    suffix = _SUFFIX.get(asset.mime, "")
    fallback = f"lumina-{asset.sha256[:12]}"
    if not download:
        #: Even inline, a name with an extension beats twelve characters of hash: it is what
        #: the browser puts in the title bar and what "Save as" offers.
        return f'inline; filename="{fallback}{suffix}"'
    return attachment(download, suffix, fallback)


def attachment(download: str, suffix: str, fallback: str) -> str:
    """`content-disposition` for saving under `download`, rebuilt to be safe in a header.

    Shared by every download — a video, a subtitle file — so a title in any script is saved
    under its own name and nothing in it can split the response or escape the folder.
    """
    stem = "".join(c for c in download if _keeps(c)).strip()[:80]
    name = stem or fallback
    if name.isascii():
        return f'attachment; filename="{name}{suffix}"'
    #: A title in Burmese, Thai or Japanese. A header is Latin-1, so the name itself goes in
    #: `filename*` (RFC 6266), percent-encoded UTF-8, which every current browser reads; the
    #: plain `filename` beside it is what is left in ASCII, for anything that does not.
    plain = "".join(c for c in name if c.isascii()).strip() or fallback
    encoded = quote(name + suffix, safe="")
    return f"attachment; filename=\"{plain}{suffix}\"; filename*=UTF-8''{encoded}"


def _keeps(c: str) -> bool:
    """Whether a character can stay in a download's name.

    Letters, digits and marks in any script — the marks are what Burmese and Thai vowels are,
    and dropping them, as `isalnum` does, turns a word into a different one — plus the space,
    `-`, `_` and the brackets of "1016-0056(1)". Nothing that can end a header or a path.
    """
    return c in "-_ ()" or unicodedata.category(c)[0] in "LMN"


def _parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """The one range form that matters, or None for "send the whole thing".

    Multipart ranges are legal and no browser sends them for media. A malformed or
    unsatisfiable range degrades to a full response rather than a 416: a player that gets
    the bytes it asked about is better off than one handed an error it will not retry.
    """
    if not header or size == 0:
        return None
    match = _RANGE.fullmatch(header.strip())
    if match is None:
        return None

    raw_start, raw_end = match.groups()
    if raw_start:
        start = int(raw_start)
        end = int(raw_end) if raw_end else size - 1
    elif raw_end:
        # A suffix range: the last N bytes. Players use this to read an MP4's moov atom when
        # it was not written at the front.
        start, end = max(0, size - int(raw_end)), size - 1
    else:
        return None

    end = min(end, size - 1)
    if start > end or start >= size:
        return None
    return start, end


def _open_ended(header: str | None) -> bool:
    """Whether a range asks for "from here to the end" — `bytes=N-`."""
    match = _RANGE.fullmatch((header or "").strip())
    return bool(match and match.group(1) and not match.group(2))


async def _stream(path: Path, start: int, end: int) -> AsyncIterator[bytes]:
    """Read the window in slices.

    Sliced rather than one `read()` of the range: the whole point is that a two-gigabyte asset
    never lands in memory, and a single read would defeat that on the opening `bytes=0-` a
    player sends before it knows how big the file is.
    """
    remaining = end - start + 1
    with path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            #: Off the event loop: a cold read of a large file can take a while on a busy disk,
            #: and every other request on this process would wait for it.
            block = await anyio.to_thread.run_sync(fh.read, min(_CHUNK, remaining))
            if not block:
                return
            remaining -= len(block)
            yield block
