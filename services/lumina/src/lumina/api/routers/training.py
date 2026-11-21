"""Training a creator's own Burmese voice (#65): their side, and our training machine's.

The creator agrees, records the line set a take at a time (each checked as it comes in), looks
over the takes, and sends them. Our training machine (`services/voice/trainer.py`, on our own
GPU — no paid API) asks for what is waiting, takes the recordings, and hands back a version of
the voice after each hour of training. The creator hears each and chooses one; that version is
spoken as `house:own-…` wherever a voice is chosen, and is theirs only.

Kept on the channel as `identity["training"]`; see `execution.training`.
"""

from __future__ import annotations

import hmac
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from lumina.api.deps import AssetsDep, CurrentChannel, Session, my_asset
from lumina.config import get_settings
from lumina.db.models import Asset, Channel
from lumina.execution import training

router = APIRouter(tags=["training"])

Status = Literal["new", "recording", "queued", "training", "ready", "failed"]


class TrainLine(BaseModel):
    id: str
    part: str
    text: str
    en: str


class TrainTake(BaseModel):
    asset_id: str
    ms: int
    #: What is wrong with it, by key (`training.FLAGS`); empty when it sounds fine.
    flags: list[str] = Field(default_factory=list)
    #: Kept by the creator although flagged: it sounds fine to them.
    kept: bool = False


class TrainVersion(BaseModel):
    #: The voice as it is chosen and spoken: `house:own-…`.
    voice: str
    version: int
    hours: float
    made_at: str


class TrainingOut(BaseModel):
    status: Status
    consent_at: str = ""
    lines: list[TrainLine]
    takes: dict[str, TrainTake]
    #: Takes to look at again: flagged, and not kept as they are.
    to_look_at: int
    least: int = training.MIN_TAKES
    #: How far training has got, 0 to 1, and a word on what it is doing.
    progress: float = 0
    note: str = ""
    started_at: str = ""
    versions: list[TrainVersion]
    chosen: str = ""
    error: str = ""
    flags: dict[str, str] = Field(default_factory=lambda: dict(training.FLAGS))
    consent: str = training.CONSENT


class ConsentIn(BaseModel):
    agree: bool


class TakeIn(BaseModel):
    asset_id: uuid.UUID


class KeepIn(BaseModel):
    kept: bool = True


class ChooseIn(BaseModel):
    voice: str


def _out(st: dict[str, Any]) -> TrainingOut:
    takes = {k: TrainTake.model_validate(v) for k, v in (st.get("takes") or {}).items()}
    return TrainingOut(
        status=st.get("status") or "new",
        consent_at=st.get("consent_at") or "",
        lines=[TrainLine.model_validate(x) for x in training.lines()],
        takes=takes,
        to_look_at=sum(1 for t in takes.values() if t.flags and not t.kept),
        progress=float(st.get("progress") or 0),
        note=st.get("note") or "",
        started_at=st.get("started_at") or "",
        versions=[TrainVersion.model_validate(v) for v in st.get("versions") or []],
        chosen=st.get("chosen") or "",
        error=st.get("error") or "",
    )


async def _save(session: Session, channel: Channel, st: dict[str, Any] | None) -> None:
    """The training written back, the channel read again and locked first: the training
    machine writes to it too."""
    await session.refresh(channel, attribute_names=["identity"], with_for_update=True)
    identity = dict(channel.identity or {})
    if st is None:
        identity.pop("training", None)
    else:
        identity["training"] = st
    channel.identity = identity
    await session.commit()


def _now() -> str:
    return datetime.now(UTC).isoformat()


# ------------------------------------------------------------------ the creator's side


@router.get("/voice/training", response_model=TrainingOut)
async def get_training(channel: CurrentChannel) -> TrainingOut:
    """Where the creator's own voice is: not begun, being recorded, training, or ready — with
    the line set, their takes and the versions made so far."""
    return _out(training.state(channel.identity))


@router.post("/voice/training/consent", response_model=TrainingOut)
async def agree(body: ConsentIn, session: Session, channel: CurrentChannel) -> TrainingOut:
    """The agreement, before anything is kept."""
    if not body.agree:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing is kept without it")
    st = training.state(channel.identity)
    st.update(
        {
            "status": st.get("status") or "recording",
            "consent_at": _now(),
            "consent": training.CONSENT,
        }
    )
    if st["status"] == "new":
        st["status"] = "recording"
    await _save(session, channel, st)
    return _out(st)


def _recording(channel: Channel) -> dict[str, Any]:
    st = training.state(channel.identity)
    if not st.get("consent_at"):
        raise HTTPException(status.HTTP_409_CONFLICT, "agree first")
    if st.get("status") in ("queued", "training"):
        raise HTTPException(status.HTTP_409_CONFLICT, "it is being trained")
    return st


@router.put("/voice/training/takes/{line_id}", response_model=TrainTake)
async def put_take(
    line_id: str, body: TakeIn, session: Session, channel: CurrentChannel, assets: AssetsDep
) -> TrainTake:
    """One line's take — an uploaded recording — checked as it comes in. Replaces the take
    before, if there was one."""
    st = _recording(channel)
    if training.line(line_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such line")
    #: Only the caller's own upload: another's id is "no such recording", as a missing one (#27).
    asset = await my_asset(session, body.asset_id, channel)
    if asset is None or not str(asset.mime or "").startswith(("audio/", "video/")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such recording")
    with tempfile.TemporaryDirectory(prefix="lumina-take-") as tmp:
        path = await assets.save_to(asset.id, Path(tmp) / "take")
        ms, flags = await training.check(path)
    take = TrainTake(asset_id=str(asset.id), ms=ms, flags=flags)
    st = training.state(channel.identity)
    st["takes"] = {**(st.get("takes") or {}), line_id: take.model_dump()}
    if st.get("status") in (None, "new", "ready", "failed"):
        st["status"] = "recording" if st.get("status") != "ready" else "ready"
    await _save(session, channel, st)
    return take


@router.put("/voice/training/takes/{line_id}/keep", response_model=TrainTake)
async def keep_take(
    line_id: str, body: KeepIn, session: Session, channel: CurrentChannel
) -> TrainTake:
    """A flagged take kept as it is: it sounds fine to the creator."""
    st = _recording(channel)
    take = (st.get("takes") or {}).get(line_id)
    if not take:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no take for that line")
    take = {**take, "kept": body.kept}
    st["takes"] = {**st["takes"], line_id: take}
    await _save(session, channel, st)
    return TrainTake.model_validate(take)


@router.delete("/voice/training/takes/{line_id}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_take(line_id: str, session: Session, channel: CurrentChannel) -> Response:
    st = _recording(channel)
    st["takes"] = {k: v for k, v in (st.get("takes") or {}).items() if k != line_id}
    await _save(session, channel, st)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/voice/training/send", response_model=TrainingOut)
async def send(session: Session, channel: CurrentChannel) -> TrainingOut:
    """The takes sent to be trained: waiting for our training machine, which takes the oldest
    first. Free: it runs on our own machine."""
    st = _recording(channel)
    if training.ready_takes(st) < training.MIN_TAKES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Record at least {training.MIN_TAKES} lines first.",
        )
    st.update(
        {
            "status": "queued",
            "sent_at": _now(),
            "progress": 0,
            "note": "Waiting for our training machine",
            "error": "",
        }
    )
    await _save(session, channel, st)
    return _out(st)


@router.put("/voice/training/choose", response_model=TrainingOut)
async def choose(body: ChooseIn, session: Session, channel: CurrentChannel) -> TrainingOut:
    """Which version is the creator's voice, wherever a voice is chosen."""
    st = training.state(channel.identity)
    if body.voice not in {v["voice"] for v in st.get("versions") or []}:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such version")
    st["chosen"] = body.voice
    await _save(session, channel, st)
    return _out(st)


@router.delete("/voice/training", status_code=status.HTTP_204_NO_CONTENT)
async def forget(session: Session, channel: CurrentChannel) -> Response:
    """The recordings and the voice made from them, gone. Our training machine removes the
    versions it published (`/trainer/forgotten`)."""
    st = training.state(channel.identity)
    gone = [v["voice"] for v in st.get("versions") or []]
    await _save(session, channel, None)
    if gone:
        await session.refresh(channel, attribute_names=["identity"], with_for_update=True)
        identity = dict(channel.identity or {})
        identity["training_forgotten"] = [*identity.get("training_forgotten", []), *gone]
        channel.identity = identity
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ our training machine's side


def _trainer(authorization: str | None) -> None:
    key = get_settings().trainer_key
    if not key or not authorization or not hmac.compare_digest(authorization, f"Bearer {key}"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong or missing key")


Auth = Annotated[str | None, Header()]


class QueuedOut(BaseModel):
    channel_id: str
    sent_at: str
    status: Status
    #: Every line with a take to train on: its id, its words and the take's length.
    lines: list[dict[str, Any]]
    #: Versions already handed back, so a restarted training goes on from there.
    versions: int


class ProgressIn(BaseModel):
    progress: float = Field(ge=0, le=1)
    note: str = Field(default="", max_length=200)


class VersionIn(BaseModel):
    version: int = Field(ge=1, le=training.VERSIONS)
    hours: float = Field(ge=0)


class FailedIn(BaseModel):
    why: str = Field(max_length=300)


async def _channel(session: Session, channel_id: uuid.UUID) -> Channel:
    channel = await session.get(Channel, channel_id)
    if channel is None or not training.state(channel.identity):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such training")
    return channel


@router.get("/trainer/queue", response_model=list[QueuedOut])
async def queue(session: Session, authorization: Auth = None) -> list[QueuedOut]:
    """What is waiting to be trained or being trained, oldest first."""
    _trainer(authorization)
    rows = await session.scalars(select(Channel).where(Channel.identity["training"].is_not(None)))
    out = []
    for ch in rows:
        st = training.state(ch.identity)
        if st.get("status") not in ("queued", "training"):
            continue
        takes = st.get("takes") or {}
        out.append(
            QueuedOut(
                channel_id=str(ch.id),
                sent_at=st.get("sent_at") or "",
                status=st["status"],
                #: Flagged takes the creator did not keep are left out of training.
                lines=[
                    {"id": x["id"], "text": x["text"], "ms": takes[x["id"]]["ms"]}
                    for x in training.lines()
                    if x["id"] in takes
                    and (not takes[x["id"]].get("flags") or takes[x["id"]].get("kept"))
                ],
                versions=len(st.get("versions") or []),
            )
        )
    return sorted(out, key=lambda q: q.sent_at)


@router.get("/trainer/forgotten", response_model=list[str])
async def forgotten(session: Session, authorization: Auth = None) -> list[str]:
    """Versions whose creator deleted their voice: for the training machine to remove."""
    _trainer(authorization)
    rows = await session.scalars(
        select(Channel).where(Channel.identity["training_forgotten"].is_not(None))
    )
    return [v for ch in rows for v in (ch.identity or {}).get("training_forgotten", [])]


@router.delete("/trainer/forgotten/{voice}", status_code=status.HTTP_204_NO_CONTENT)
async def removed(voice: str, session: Session, authorization: Auth = None) -> Response:
    _trainer(authorization)
    rows = await session.scalars(
        select(Channel).where(Channel.identity["training_forgotten"].is_not(None))
    )
    for ch in rows:
        left = [v for v in (ch.identity or {}).get("training_forgotten", []) if v != voice]
        identity = dict(ch.identity or {})
        if left:
            identity["training_forgotten"] = left
        else:
            identity.pop("training_forgotten", None)
        ch.identity = identity
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/trainer/{channel_id}/takes/{line_id}")
async def take_file(
    channel_id: uuid.UUID,
    line_id: str,
    session: Session,
    assets: AssetsDep,
    authorization: Auth = None,
) -> Response:
    """One take's recording, as it was uploaded."""
    _trainer(authorization)
    channel = await _channel(session, channel_id)
    take = (training.state(channel.identity).get("takes") or {}).get(line_id)
    if not take:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no take for that line")
    asset = await session.get(Asset, uuid.UUID(take["asset_id"]))
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "the take is gone")
    return Response(await assets.read(asset.id), media_type=asset.mime or "audio/wav")


async def _update(session: Session, channel_id: uuid.UUID, **changes: Any) -> TrainingOut:
    channel = await _channel(session, channel_id)
    st = training.state(channel.identity)
    st.update(changes)
    await _save(session, channel, st)
    return _out(st)


@router.post("/trainer/{channel_id}/start", response_model=TrainingOut)
async def started(
    channel_id: uuid.UUID, session: Session, authorization: Auth = None
) -> TrainingOut:
    _trainer(authorization)
    return await _update(
        session, channel_id, status="training", started_at=_now(), note="Cleaning your takes"
    )


@router.post("/trainer/{channel_id}/progress", response_model=TrainingOut)
async def progressed(
    channel_id: uuid.UUID, body: ProgressIn, session: Session, authorization: Auth = None
) -> TrainingOut:
    _trainer(authorization)
    return await _update(session, channel_id, progress=body.progress, note=body.note)


@router.post("/trainer/{channel_id}/versions", response_model=TrainingOut)
async def version_made(
    channel_id: uuid.UUID, body: VersionIn, session: Session, authorization: Auth = None
) -> TrainingOut:
    """A version published to the voice server: the creator can hear and choose it now. The
    last one finishes the training."""
    _trainer(authorization)
    channel = await _channel(session, channel_id)
    st = training.state(channel.identity)
    name = f"house:{training.voice_id(channel.id, body.version)}"
    versions = [v for v in st.get("versions") or [] if v["voice"] != name]
    versions.append(
        {"voice": name, "version": body.version, "hours": body.hours, "made_at": _now()}
    )
    versions.sort(key=lambda v: v["version"])
    st["versions"] = versions
    if body.version >= training.VERSIONS:
        st.update({"status": "ready", "progress": 1, "note": ""})
    await _save(session, channel, st)
    return _out(st)


@router.post("/trainer/{channel_id}/failed", response_model=TrainingOut)
async def failed(
    channel_id: uuid.UUID, body: FailedIn, session: Session, authorization: Auth = None
) -> TrainingOut:
    _trainer(authorization)
    channel = await _channel(session, channel_id)
    st = training.state(channel.identity)
    #: Versions already made stay usable; with none, the creator can send it again.
    return await _update(
        session,
        channel_id,
        status="ready" if st.get("versions") else "failed",
        error=body.why,
        note="",
    )
