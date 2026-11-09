"""Splits: a long upload cut into episodes — see `db.models.Split` and `domain.split`."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SplitStateOut = Literal["scanning", "ready", "cutting", "done", "failed"]


class SplitIn(BaseModel):
    """A video upload to cut, and what to call the episodes' series."""

    asset_id: uuid.UUID
    title: str = Field(default="", max_length=200)


class SplitEpisodeOut(BaseModel):
    """One episode: where it is in the upload, and — once cut — its own video."""

    name: str
    start_ms: int
    end_ms: int
    #: The episode's own file, once it has been cut. Null until then, and again after its cut
    #: is moved.
    asset_id: uuid.UUID | None = None
    #: Its light copy for playing, once made (and never for small videos).
    proxy_asset_id: uuid.UUID | None = None


class SplitOut(BaseModel):
    """A split, with what it was measured to have and the episodes placed on it."""

    id: uuid.UUID
    title: str
    state: SplitStateOut
    source_asset_id: uuid.UUID
    #: The light copy of the upload to play while placing cuts, once made.
    source_proxy_asset_id: uuid.UUID | None = None
    duration_ms: int
    #: Quiet stretches between speech, `[start_ms, end_ms]` — where a cut lands well.
    pauses: list[list[int]]
    #: Where a cut can land: a stream copy starts only on a keyframe.
    keyframes: list[int]
    #: The sound's loudness along the video, 0 to 100, evenly spaced: where people talk. Empty
    #: for a video with no sound, and for a split measured before this was kept.
    loudness: list[int] = Field(default_factory=list)
    episodes: list[SplitEpisodeOut]
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class SplitSummaryOut(BaseModel):
    """A split as a card in a list: no pauses or keyframes, which run to thousands."""

    id: uuid.UUID
    title: str
    state: SplitStateOut
    source_asset_id: uuid.UUID
    duration_ms: int
    episodes: int
    updated_at: datetime


class EpisodesIn(BaseModel):
    """Where the creator has put the cuts, and what each episode is called (by position)."""

    cuts: list[int] = Field(default_factory=list, max_length=500)
    names: list[str] = Field(default_factory=list, max_length=501)
