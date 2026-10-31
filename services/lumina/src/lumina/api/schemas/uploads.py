"""Uploads: the session a file is sent in, and the links its bytes are read through."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class MediaLinkOut(BaseModel):
    """Where to fetch an asset from. `direct` is object storage — fetched anonymously, near the
    viewer; otherwise it is this API, fetched with the session cookie."""

    url: str
    direct: bool
    expires_in: int = 0


class UploadSessionIn(BaseModel):
    """A resumable upload about to begin: what the file is called, its type, and its size."""

    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)
    mime: str = Field(default="", max_length=120)


class UploadSessionOut(BaseModel):
    """Where to send a resumable upload's pieces, how big each is, and which have arrived."""

    upload_id: uuid.UUID
    chunk_bytes: int
    chunks: int
    received: list[int] = Field(default_factory=list)
    #: One signed link per piece, in order, when the pieces go straight to object storage.
    #: Empty when they come to this API instead.
    part_urls: list[str] = Field(default_factory=list)


class UploadCompleteIn(BaseModel):
    """For pieces sent straight to object storage: the receipt (ETag) each one came back with."""

    etags: list[str] = Field(default_factory=list, max_length=10_000)


class UploadOut(BaseModel):
    """What a file turned out to be, measured rather than claimed.

    The Start screen decides which lanes to offer from these numbers: a file with no audio
    cannot be subtitled, and one under a minute is not worth clipping.
    """

    asset_id: uuid.UUID
    kind: str
    mime: str
    bytes: int
    filename: str
    duration_ms: int
    width: int
    height: int
    has_audio: bool
    aspect: str
