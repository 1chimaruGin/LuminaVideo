"""Asset store.

Assets are content-addressed and immutable (invariant 3): the sha256 of the bytes *is* the
identity. Writing the same bytes twice is one row and one object, which is what makes
regeneration a cache hit rather than a second charge.

Two backends behind one interface. Local disk is the development default so that a job can
be run end to end with no infrastructure at all; R2 is the same S3 API in production.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.config import get_settings
from lumina.db.models import Asset
from lumina.domain.assets import AssetKind, content_hash, hash_file, storage_key


class Blobs(Protocol):
    """Where bytes live. Deliberately tiny — anything richer leaks storage semantics upward.

    Backends are synchronous on purpose: disk and S3 are both blocking, and pretending
    otherwise just hides where the blocking happens. `AssetStore` is the async boundary and
    hands this work to a thread, so the `light` pool's event loop is never stalled by a
    write — that loop's whole value is holding thousands of in-flight provider calls.
    """

    def put(self, key: str, data: bytes) -> str: ...
    def put_file(self, key: str, path: Path) -> str: ...
    def get(self, key: str) -> bytes: ...
    def url(self, key: str) -> str: ...
    #: The bytes, written to `dest` — streamed, never held in memory. A 2 GB upload read with
    #: `get` is 2 GB of RAM in whichever worker was unlucky.
    def fetch(self, key: str, dest: Path) -> Path: ...
    #: A short-lived URL the browser can fetch the bytes from directly, or None when only the
    #: API can serve them.
    def link(
        self, key: str, *, download: str | None = None, mime: str | None = None
    ) -> str | None: ...


class LocalBlobs:
    """Filesystem backend. The dev default: no MinIO, no credentials, no network."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(get_settings().local_media_root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def present(self, key: str) -> bool:
        return (self.root / key).is_file()

    def put(self, key: str, data: bytes) -> str:
        self._path(key).write_bytes(data)
        return key

    def put_file(self, key: str, path: Path) -> str:
        shutil.copyfile(path, self._path(key))
        return key

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def url(self, key: str) -> str:
        return f"/media/{key}"

    def fetch(self, key: str, dest: Path) -> Path:
        """A link to the stored file rather than a copy of it, as `S3Blobs.fetch` hands out
        its cache: assets are immutable, so a reader cannot tell the difference.

        A hard link where the store and `dest` share a disk; a symbolic one where they do not
        (`/tmp` is usually tmpfs). Copying was the old behaviour, and it put a whole 3 GB
        upload into `/tmp` just to read its keyframes — until the quota ran out and the split
        failed. A copy only if neither link can be made.
        """
        source = (self.root / key).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            dest.unlink()
        try:
            os.link(source, dest)
        except OSError:
            try:
                dest.symlink_to(source)
            except OSError:
                shutil.copyfile(source, dest)
        return dest

    def link(self, key: str, *, download: str | None = None, mime: str | None = None) -> str | None:
        return None


#: How long a link handed to a browser stays good. Long enough to watch and scrub a video in
#: one sitting; the app asks again when it is older than that.
LINK_SECONDS = 4 * 3600
#: The local copy of what was fetched from R2, by storage key. Objects are content-addressed
#: and never change, so a cached copy is always right — and the server in Helsinki fetches a
#: 2 GB original from R2 once, not once per stage that reads it.
CACHE_DIR = ".cache"
#: The cache's ceiling. Past it, the least recently used files go first.
CACHE_BYTES = 40 * 1024**3


class S3Blobs:
    """R2 (or any S3) backend. Same interface, so nothing above this notices the swap."""

    def __init__(self) -> None:
        import boto3
        from botocore.config import Config

        s = get_settings()
        self._bucket = s.s3_bucket
        self._public = s.s3_public_base_url
        self._client = boto3.client(
            "s3",
            endpoint_url=s.s3_endpoint_url,
            aws_access_key_id=s.s3_access_key_id,
            aws_secret_access_key=s.s3_secret_access_key,
            region_name=s.s3_region or "auto",
            config=Config(signature_version="s3v4", retries={"max_attempts": 5}),
        )
        self._cache = Path(s.local_media_root) / CACHE_DIR

    @property
    def client(self) -> Any:
        return self._client

    @property
    def bucket(self) -> str:
        return self._bucket

    def put(self, key: str, data: bytes) -> str:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data)
        #: Kept here too: what one stage writes the next usually reads — the caption images
        #: the captions stage makes are what compose lays over the video, seconds later.
        target = self._cache / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return key

    def put_file(self, key: str, path: Path) -> str:
        self._client.upload_file(str(path), self._bucket, key)
        self.keep(key, path)
        return key

    def local(self, key: str) -> Path:
        """This server's copy of an object, fetched once — for answering a request here."""
        return self._cached(key)

    def present(self, key: str) -> bool:
        """Whether the bucket has `key` — from the cache when it can, which costs nothing."""
        return (self._cache / key).is_file() or self.has(key)

    def get(self, key: str) -> bytes:
        return self._cached(key).read_bytes()

    def url(self, key: str) -> str:
        return self.link(key) or f"{self._public}/{key}"

    def fetch(self, key: str, dest: Path) -> Path:
        cached = self._cached(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        #: A hard link where the cache and the destination share a disk — instant, and no
        #: second copy of a large file; a copy where they do not.
        with contextlib.suppress(FileNotFoundError):
            dest.unlink()
        try:
            os.link(cached, dest)
        except OSError:
            shutil.copyfile(cached, dest)
        return dest

    def link(self, key: str, *, download: str | None = None, mime: str | None = None) -> str | None:
        params: dict[str, str] = {"Bucket": self._bucket, "Key": key}
        if download:
            params["ResponseContentDisposition"] = download
        if mime:
            params["ResponseContentType"] = mime
        return str(
            self._client.generate_presigned_url("get_object", Params=params, ExpiresIn=LINK_SECONDS)
        )

    def keep(self, key: str, path: Path) -> None:
        """Put a file this process already has into the cache under its key, so the next read
        does not fetch from R2 what was just downloaded or made here."""
        target = self._cache / key
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, target)
        except FileExistsError:
            return
        except OSError:
            shutil.copyfile(path, target)

    def _cached(self, key: str) -> Path:
        target = self._cache / key
        if target.is_file():
            with contextlib.suppress(OSError):
                os.utime(target)  # last used, for eviction
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        spool = target.with_name(f"{target.name}.{uuid.uuid4().hex}.part")
        try:
            self._client.download_file(self._bucket, key, str(spool))
            spool.replace(target)
        finally:
            spool.unlink(missing_ok=True)
        self._evict()
        return target

    def _evict(self) -> None:
        """Drop the least recently used cached files while the cache is over its ceiling."""
        files = [p for p in self._cache.rglob("*") if p.is_file() and not p.name.endswith(".part")]
        total = sum(p.stat().st_size for p in files)
        if total <= CACHE_BYTES:
            return
        for p in sorted(files, key=lambda p: p.stat().st_mtime):
            if total <= CACHE_BYTES * 0.8:
                break
            size = p.stat().st_size
            with contextlib.suppress(OSError):
                p.unlink()
                total -= size

    # ---- multipart upload, straight from the browser -----------------------------------

    def begin_upload(self, key: str, mime: str) -> str:
        made = self._client.create_multipart_upload(Bucket=self._bucket, Key=key, ContentType=mime)
        return str(made["UploadId"])

    def part_links(self, key: str, upload_id: str, parts: int) -> list[str]:
        return [
            str(
                self._client.generate_presigned_url(
                    "upload_part",
                    Params={
                        "Bucket": self._bucket,
                        "Key": key,
                        "UploadId": upload_id,
                        "PartNumber": n,
                    },
                    ExpiresIn=LINK_SECONDS * 3,
                )
            )
            for n in range(1, parts + 1)
        ]

    def finish_upload(self, key: str, upload_id: str, etags: list[str]) -> None:
        self._client.complete_multipart_upload(
            Bucket=self._bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={
                "Parts": [{"ETag": e, "PartNumber": i + 1} for i, e in enumerate(etags)]
            },
        )

    def abandon_upload(self, key: str, upload_id: str) -> None:
        with contextlib.suppress(Exception):
            self._client.abort_multipart_upload(Bucket=self._bucket, Key=key, UploadId=upload_id)

    def download(self, key: str, dest: Path) -> Path:
        """An object that is not content-addressed yet — an upload still to be measured."""
        self._client.download_file(self._bucket, key, str(dest))
        return dest

    def move(self, src: str, key: str) -> None:
        """Inside the bucket: no bytes travel through this server."""
        self._client.copy_object(
            Bucket=self._bucket, Key=key, CopySource={"Bucket": self._bucket, "Key": src}
        )
        self.drop(src)

    def has(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
        except Exception:
            return False
        return True

    def drop(self, key: str) -> None:
        with contextlib.suppress(Exception):
            self._client.delete_object(Bucket=self._bucket, Key=key)


def blobs() -> Blobs:
    return LocalBlobs() if get_settings().storage == "local" else S3Blobs()


class AssetStore:
    """Content-addressed writes over a `Blobs` backend and the `assets` table."""

    def __init__(self, session: AsyncSession, store: Blobs | None = None) -> None:
        self._session = session
        self._blobs = store or blobs()

    async def put_bytes(
        self, data: bytes, *, kind: AssetKind, mime: str, **meta: int | None
    ) -> Asset:
        sha = await asyncio.to_thread(content_hash, data)
        return await self._record(sha, len(data), kind, mime, meta, data=data)

    async def put_path(
        self, path: Path, *, kind: AssetKind, mime: str, **meta: int | None
    ) -> Asset:
        # Hashing a large upload reads the whole file; never do that on the event loop.
        sha, size = await asyncio.to_thread(lambda: (hash_file(path), path.stat().st_size))
        return await self._record(sha, size, kind, mime, meta, path=path)

    async def _record(
        self,
        sha: str,
        size: int,
        kind: AssetKind,
        mime: str,
        meta: dict[str, int | None],
        *,
        data: bytes | None = None,
        path: Path | None = None,
    ) -> Asset:
        # Same bytes, same kind: reuse the row and skip the upload. This is the dedup that
        # DEVELOPMENT.md calls "a meaningful fraction of COGS", since users regenerate a lot.
        existing = await self._session.scalar(
            select(Asset).where(Asset.sha256 == sha, Asset.kind == kind.value)
        )
        if existing is not None:
            #: Reused only if its bytes are where the store will look. A row from before the
            #: move to object storage can have them only on the old disk: then these bytes,
            #: which are the same bytes, are what fills the gap.
            #: The same holds for a disk that is not the one the row was written to.
            store = self._blobs
            if isinstance(store, S3Blobs | LocalBlobs) and not await asyncio.to_thread(
                store.present, existing.storage_key
            ):
                if data is not None:
                    await asyncio.to_thread(store.put, existing.storage_key, data)
                elif path is not None:
                    await asyncio.to_thread(store.put_file, existing.storage_key, path)
            #: Measurements a first copy came without — an upload whose size was never read —
            #: are taken from this one, so the same bytes never lose their dimensions.
            for field in ("width", "height", "duration_ms"):
                if getattr(existing, field) is None and meta.get(field) is not None:
                    setattr(existing, field, meta[field])
            return existing

        key = storage_key(sha, kind)
        if data is not None:
            await asyncio.to_thread(self._blobs.put, key, data)
        elif path is not None:
            await asyncio.to_thread(self._blobs.put_file, key, path)

        asset = Asset(
            sha256=sha,
            kind=kind.value,
            storage_key=key,
            bytes=size,
            mime=mime,
            duration_ms=meta.get("duration_ms"),
            width=meta.get("width"),
            height=meta.get("height"),
            provenance={},
        )
        self._session.add(asset)
        await self._session.flush()
        return asset

    async def read(self, asset_id: uuid.UUID) -> bytes:
        """The bytes behind an asset, in memory. For small things — a subtitle file, a line of
        speech, a logo. Anything that can be a video goes through `save_to`."""
        asset = await self._session.get(Asset, asset_id)
        if asset is None:
            raise KeyError(asset_id)
        return await asyncio.to_thread(self._blobs.get, asset.storage_key)

    async def save_to(self, asset_id: uuid.UUID, dest: Path) -> Path:
        """The bytes behind an asset, written to `dest` without passing through memory."""
        asset = await self._session.get(Asset, asset_id)
        if asset is None:
            raise KeyError(asset_id)
        return await asyncio.to_thread(self._blobs.fetch, asset.storage_key, dest)

    async def adopt(
        self, path: Path, src_key: str, *, kind: AssetKind, mime: str, **meta: int | None
    ) -> Asset:
        """Keep an upload that is already in the bucket, at `src_key`, as an asset.

        `path` is this server's copy of the same bytes, fetched to measure and hash them. The
        object is moved to its content-addressed key inside the bucket — nothing is uploaded
        again — and the local copy goes into the cache, because the next thing anyone does
        with a new upload is transcribe it, here.
        """
        store = self._blobs
        assert isinstance(store, S3Blobs)
        sha, size = await asyncio.to_thread(lambda: (hash_file(path), path.stat().st_size))
        existing = await self._session.scalar(
            select(Asset).where(Asset.sha256 == sha, Asset.kind == kind.value)
        )
        key = storage_key(sha, kind)
        #: The same bytes are already an asset — but only reuse them if the bucket actually has
        #: them. A row made before the move to object storage may have its bytes only on the old
        #: disk; then this upload is what the bucket keeps under that key.
        if existing is not None and await asyncio.to_thread(store.has, existing.storage_key):
            await asyncio.to_thread(store.drop, src_key)
            return existing
        if existing is not None:
            await asyncio.to_thread(store.move, src_key, existing.storage_key)
            await asyncio.to_thread(store.keep, existing.storage_key, path)
            return existing
        await asyncio.to_thread(store.move, src_key, key)
        await asyncio.to_thread(store.keep, key, path)
        asset = Asset(
            sha256=sha,
            kind=kind.value,
            storage_key=key,
            bytes=size,
            mime=mime,
            duration_ms=meta.get("duration_ms"),
            width=meta.get("width"),
            height=meta.get("height"),
            provenance={},
        )
        self._session.add(asset)
        await self._session.flush()
        return asset

    def url(self, asset: Asset) -> str:
        return self._blobs.url(asset.storage_key)

    def link(self, asset: Asset) -> str | None:
        """A short-lived link anyone can fetch — for a provider that needs a file it cannot be
        sent inline, a video above all. None where storage cannot sign one (local disk)."""
        return self._blobs.link(asset.storage_key, mime=asset.mime)
