"""Combined videos: several joined into one — see `db.models.Combine` and `domain.combine`."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from lumina.domain.combine import MAX_PARTS

CombineStateOut = Literal["working", "done", "failed"]


class CombineIn(BaseModel):
    """The videos to join, in the order they play, and what to call the result."""

    asset_ids: list[uuid.UUID] = Field(max_length=MAX_PARTS)
    #: What each part is called where it is listed again — "Ep 3", a phone clip's file name.
    #: By position; a missing one is called by its place.
    titles: list[str] = Field(default_factory=list, max_length=MAX_PARTS)
    #: What each part keeps of its video, `[start_ms, end_ms]`, by position: trimmed on the
    #: page's lane as a clip is in the editor. Missing, or null, is the whole video.
    spans: list[list[int] | None] = Field(default_factory=list, max_length=MAX_PARTS)
    title: str = Field(default="", max_length=200)


class CombinePartOut(BaseModel):
    asset_id: uuid.UUID
    title: str
    #: How long the whole video is — not the part: the lane trims inside this.
    duration_ms: int
    #: What the part keeps of it: the whole, `0` to `duration_ms`, unless it was trimmed.
    start_ms: int
    end_ms: int
    #: Its light copy for playing, once made (and never for small videos).
    proxy_asset_id: uuid.UUID | None = None


class CombineOut(BaseModel):
    """A combined video: what it is made of, and — once written — the video itself."""

    id: uuid.UUID
    title: str
    state: CombineStateOut
    parts: list[CombinePartOut]
    #: The new video, once written; null while it is being joined and after a failure.
    asset_id: uuid.UUID | None = None
    #: Its light copy for playing, once made (and never for small videos).
    proxy_asset_id: uuid.UUID | None = None
    #: How long the parts run together, as trimmed — the new video's length.
    duration_ms: int
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class CombineSourceOut(BaseModel):
    """A video this creator can put in a combined video: an upload a project was made from,
    an episode of a split, or a video combined before."""

    asset_id: uuid.UUID
    title: str
    duration_ms: int
    #: Where it came from, to group the picker by.
    kind: Literal["upload", "episode", "combined"]
    proxy_asset_id: uuid.UUID | None = None
    #: When it was made, newest first in the picker.
    at: datetime
