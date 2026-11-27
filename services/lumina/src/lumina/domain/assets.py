"""Assets are content-addressed and immutable (invariant 3)."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from pathlib import Path


class AssetKind(StrEnum):
    IMAGE = "image"
    CLIP = "clip"
    AUDIO = "audio"
    VIDEO = "video"
    TEXT = "text"
    #: What one step of a recipe handed the next — lines heard, moments found, a recap
    #: written — as JSON. Never shown to anyone; kept so a retried step starts from it.
    DATA = "data"


#: The provenance key on an upload naming its sound with the voices taken out — an audio
#: asset, made once for a dub to keep under its voice (`stages.speaking.keep_background`).
BACKGROUND = "background"


#: Extension per kind, used to build the storage key.
_EXT: dict[AssetKind, str] = {
    AssetKind.IMAGE: "png",
    AssetKind.CLIP: "mp4",
    AssetKind.AUDIO: "wav",
    AssetKind.VIDEO: "mp4",
    AssetKind.TEXT: "txt",
    AssetKind.DATA: "json",
}


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: Path, *, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def storage_key(sha256: str, kind: AssetKind) -> str:
    """Fan out over the first two bytes so no single prefix accumulates every object."""
    if len(sha256) != 64:
        raise ValueError(f"expected a sha256 hex digest, got {sha256!r}")
    return f"{kind.value}/{sha256[:2]}/{sha256[2:4]}/{sha256}.{_EXT[kind]}"
