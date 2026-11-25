"""Training a creator's own Burmese voice (#65): their side, and our training machine's.

The creator agrees, then brings minutes of themselves — script pages read aloud here, and
recordings they already have — each checked as it comes in. With ten minutes they send it, and
our team approves or rejects it by hand, with buttons in the team's Telegram chat. Approved, it
waits for our training machine, which is not on all day.
Our training machine (`services/voice/trainer.py`, on our own GPU — no paid API) asks for what is
waiting, takes the recordings, finds their sentences and words, and hands back a version of the
voice after each hour of training. The creator hears each and chooses one; that version is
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

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from lumina.api.deps import AssetsDep, CurrentChannel, Session, my_asset
from lumina.config import get_settings
from lumina.db.models import Asset, Channel
from lumina.execution import training
from lumina.platform import team
from lumina.state.assets import blobs

router = APIRouter(tags=["training"])

#: "review": sent, waiting for our team to approve it; "queued": approved, waiting for our
#: training machine.
Status = Literal["new", "recording", "review", "queued", "training", "ready", "failed"]
#: Why our team did not approve a voice: the button the team presses, and what the creator reads.
REJECTS: dict[str, tuple[str, str]] = {
    "noise": (
        "Too noisy",
        "Some recordings have music or noise behind you. Record again in a quiet room, then send"
        " it again.",
    ),
    "voice": (
        "Not their own voice",
        "Every recording must be only your own voice. Remove any with other people, then send it"
        " again.",
    ),
    "script": (
        "Scripts don't match",
        "Some scripts don't match what was said. Check each upload's script, then send it again.",
    ),
    "other": (
        "Other",
        "Not approved this time. Write to support@lumina-video.app and we will help.",
    ),
}
Check = Literal["clean", "noise", "quiet", "loud", "short", "silent"]


class Mark(BaseModel):
    """Where in a recording made here the reader moved on to a paragraph, and its words: what
    lets the training machine line the words up with the voice."""

    at_ms: int = Field(ge=0)
    text: str = Field(max_length=4000)


class RecordingOut(BaseModel):
    id: str
    asset_id: str
    name: str
    #: Read aloud here, or a recording the creator already had.
    how: Literal["recorded", "uploaded"]
    #: The script page it was read from (`execution.training.SCRIPTS`, or `own`); "" for uploads.
    script: str = ""
    ms: int
    check: Check
    #: Its noise taken out before training. On by itself for a noisy recording.
    denoise: bool = False
    #: An upload's script — what was said in it — given (only its length is sent back).
    script_chars: int = 0
    #: Trained on: something in it, and its words known.
    counts: bool = True
    #: About how many clear sentences the training machine will find in it.
    sentences: int = 0
    created_at: str


class ScriptOut(BaseModel):
    key: str
    name: str
    paragraphs: list[str]


class TrainVersion(BaseModel):
    #: The voice as it is chosen and spoken: `house:own-…`.
    voice: str
    version: int
    hours: float
    made_at: str


class TrainingOut(BaseModel):
    status: Status
    consent_at: str = ""
    recordings: list[RecordingOut]
    #: Minutes of the creator that count, and the marks on the way: enough, good, best.
    ms: int
    need_ms: int = training.NEED_MS
    good_ms: int = training.GOOD_MS
    best_ms: int = training.BEST_MS
    #: About how many clear sentences all of them hold, and how many the training needs.
    sentences: int = 0
    need_sentences: int = training.LEAST_SENTENCES
    scripts: list[ScriptOut]
    #: How far training has got, 0 to 1, and a word on what it is doing.
    progress: float = 0
    note: str = ""
    started_at: str = ""
    versions: list[TrainVersion]
    #: Versions made by the training running now; earlier ones stay usable meanwhile.
    made: int = 0
    chosen: str = ""
    error: str = ""
    #: Why our team did not approve the last send, in words the creator can act on.
    rejected: str = ""
    #: What the creator has not seen yet: their voice is "ready", or training "failed". Told in
    #: the app — training is not instant here, so they are not waiting on the page for it.
    news: Literal["", "ready", "failed"] = ""
    checks: dict[str, str] = Field(default_factory=lambda: dict(training.CHECKS))
    consent: str = training.CONSENT


class ConsentIn(BaseModel):
    agree: bool


class RecordingIn(BaseModel):
    asset_id: uuid.UUID
    how: Literal["recorded", "uploaded"]
    name: str = Field(default="", max_length=200)
    script: str = Field(default="", max_length=20)
    marks: list[Mark] = Field(default_factory=list, max_length=4000)
    #: An upload's script, when it is given with it.
    text: str = Field(default="", max_length=training.LONGEST_TEXT)


class RecordingEdit(BaseModel):
    denoise: bool | None = None
    #: An upload's script: what was said in it, so it can be trained on.
    text: str | None = Field(default=None, max_length=training.LONGEST_TEXT)


class ChooseIn(BaseModel):
    voice: str


def _recording_out(r: dict[str, Any]) -> RecordingOut:
    shown = {k: v for k, v in r.items() if k not in ("marks", "text")}
    return RecordingOut.model_validate(
        {
            **shown,
            "script_chars": len(str(r.get("text") or "")),
            "counts": training.counts(r),
            "sentences": training.sentences(r),
        }
    )


def _out(st: dict[str, Any]) -> TrainingOut:
    return TrainingOut(
        status=st.get("status") or "new",
        consent_at=st.get("consent_at") or "",
        recordings=[_recording_out(r) for r in training.recordings(st)],
        ms=training.usable_ms(st),
        sentences=training.usable_sentences(st),
        need_sentences=training.LEAST_SENTENCES,
        scripts=[ScriptOut.model_validate(x) for x in training.scripts()],
        progress=float(st.get("progress") or 0),
        note=st.get("note") or "",
        started_at=st.get("started_at") or "",
        versions=[TrainVersion.model_validate(v) for v in st.get("versions") or []],
        made=int(st.get("made") or 0),
        chosen=st.get("chosen") or "",
        error=st.get("error") or "",
        rejected=st.get("rejected") or "",
        news=st.get("news") or "",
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
    their recordings, the minutes so far, the script pages and the versions made."""
    return _out(training.state(channel.identity))


@router.post("/voice/training/consent", response_model=TrainingOut)
async def agree(body: ConsentIn, session: Session, channel: CurrentChannel) -> TrainingOut:
    """The agreement, before anything is kept."""
    if not body.agree:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "nothing is kept without it")
    st = training.state(channel.identity)
    st.update({"consent_at": _now(), "consent": training.CONSENT})
    if (st.get("status") or "new") == "new":
        st["status"] = "recording"
    await _save(session, channel, st)
    return _out(st)


def _recording(channel: Channel) -> dict[str, Any]:
    st = training.state(channel.identity)
    if not st.get("consent_at"):
        raise HTTPException(status.HTTP_409_CONFLICT, "agree first")
    if st.get("status") == "review":
        raise HTTPException(status.HTTP_409_CONFLICT, "our team is checking it")
    if st.get("status") in ("queued", "training"):
        raise HTTPException(status.HTTP_409_CONFLICT, "it is being trained")
    return st


@router.post(
    "/voice/training/recordings", response_model=RecordingOut, status_code=status.HTTP_201_CREATED
)
async def add_recording(
    body: RecordingIn, session: Session, channel: CurrentChannel, assets: AssetsDep
) -> RecordingOut:
    """A recording of the creator — read here, or one they had (with its script, now or later) —
    listened to as it comes in."""
    _recording(channel)
    if body.script and body.script not in training.SCRIPT_KEYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no such script page")
    #: Only the caller's own upload: another's id is "no such recording", as a missing one (#27).
    asset = await my_asset(session, body.asset_id, channel)
    if asset is None or not str(asset.mime or "").startswith(("audio/", "video/")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such recording")
    with tempfile.TemporaryDirectory(prefix="lumina-rec-") as tmp:
        path = await assets.save_to(asset.id, Path(tmp) / "in")
        ms, check = await training.check_recording(path)
    if ms > training.LONGEST_MS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Longer than 3 hours. Split it, then add each."
        )
    made = {
        "id": uuid.uuid4().hex[:12],
        "asset_id": str(asset.id),
        "name": body.name.strip() or ("Recorded here" if body.how == "recorded" else "Recording"),
        "how": body.how,
        "script": body.script if body.how == "recorded" else "",
        "marks": [m.model_dump() for m in body.marks if m.at_ms <= ms]
        if body.how == "recorded"
        else [],
        "text": body.text.strip() if body.how == "uploaded" else "",
        "ms": ms,
        "check": check,
        "denoise": check == "noise",
        "created_at": _now(),
    }
    st = training.state(channel.identity)
    st["recordings"] = [made, *training.recordings(st)]
    await _save(session, channel, st)
    return _recording_out(made)


def _find(st: dict[str, Any], rec_id: str) -> dict[str, Any]:
    found = next((r for r in training.recordings(st) if r.get("id") == rec_id), None)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such recording")
    return found


@router.patch("/voice/training/recordings/{rec_id}", response_model=RecordingOut)
async def edit_recording(
    rec_id: str, body: RecordingEdit, session: Session, channel: CurrentChannel
) -> RecordingOut:
    """Its noise taken out before training, or kept as it is; an upload's script given."""
    st = _recording(channel)
    found = dict(_find(st, rec_id))
    if body.denoise is not None:
        found["denoise"] = body.denoise
    if body.text is not None:
        if found.get("how") != "uploaded":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "only an upload has a script"
            )
        found["text"] = body.text.strip()
    st["recordings"] = [found if r.get("id") == rec_id else r for r in training.recordings(st)]
    await _save(session, channel, st)
    return _recording_out(found)


@router.delete("/voice/training/recordings/{rec_id}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_recording(rec_id: str, session: Session, channel: CurrentChannel) -> Response:
    st = _recording(channel)
    _find(st, rec_id)
    st["recordings"] = [r for r in training.recordings(st) if r.get("id") != rec_id]
    await _save(session, channel, st)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _minutes(ms: int) -> str:
    m = ms // 60_000
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


#: Said to the creator while their voice waits for our training machine.
WAITING = "Approved · waiting for our training machine"


@router.post("/voice/training/send", response_model=TrainingOut)
async def send(session: Session, channel: CurrentChannel) -> TrainingOut:
    """The recordings sent to be trained. Our team approves each by hand in the team's Telegram
    chat (`pressed`); only then does it wait for our training machine, which takes the oldest
    first. Free: it runs on our own machine. Versions trained before stay usable until the new
    ones replace them."""
    st = _recording(channel)
    if training.usable_ms(st) < training.NEED_MS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Bring at least {training.NEED_MS // 60_000} minutes of you first.",
        )
    found = training.usable_sentences(st)
    if found < training.LEAST_SENTENCES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"About {found} clear sentences so far; {training.LEAST_SENTENCES} are needed. "
            "Add more recordings with their scripts.",
        )
    settings = get_settings()
    asked = bool(settings.telegram_bot_token and settings.telegram_chat_id)
    if not asked and settings.env == "production":
        #: Nobody could approve it: it would wait for ever.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Our team cannot be reached. Try again later."
        )
    message = 0
    if asked:
        try:
            message = await team.ask(
                settings.telegram_chat_id, _asking(channel.name, st), _buttons(channel.id)
            )
        except team.TeamError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    st.update(
        {
            #: Without the team's chat (a developer's machine), approved at once.
            "status": "review" if asked else "queued",
            "sent_at": _now(),
            "made": 0,
            "progress": 0,
            "note": "Waiting for our team to check it" if asked else WAITING,
            "error": "",
            "rejected": "",
            "news": "",
            "review_message": message,
        }
    )
    await _save(session, channel, st)
    return _out(st)


# ------------------------------------------------------------------ the team's buttons


def _asking(name: str, st: dict[str, Any]) -> str:
    n = sum(1 for r in training.recordings(st) if training.counts(r))
    return (
        f"🎙 A voice to train: {name} — {_minutes(training.usable_ms(st))} in {n} recordings.\n"
        "Approve to put it in the training queue."
    )


def _buttons(channel_id: uuid.UUID) -> team.Buttons:
    return [
        [
            {"text": "Approve", "callback_data": f"tok:{channel_id}"},
            {"text": "Reject", "callback_data": f"tno:{channel_id}"},
        ]
    ]


def _reasons(channel_id: uuid.UUID) -> team.Buttons:
    return [
        [{"text": label, "callback_data": f"twhy:{code}:{channel_id}"}]
        for code, (label, _) in REJECTS.items()
    ] + [[{"text": "Back", "callback_data": f"tback:{channel_id}"}]]


#: The buttons' kinds, told apart from the payments group's by their "t".
KINDS = ("tok", "tno", "twhy", "tback")


async def pressed(session: Session, press: dict[str, Any], who: str) -> None:
    """A button pressed under a voice waiting in the team's chat: approved, it waits for our
    training machine; rejected, with a reason the creator reads, they can fix it and send it
    again. Decided once, under the channel's lock, however many press at the same moment."""
    data = str(press.get("data") or "")
    kind, _, rest = data.partition(":")
    code = ""
    if kind == "twhy":
        code, _, rest = rest.partition(":")
    try:
        channel_id = uuid.UUID(rest)
    except ValueError:
        await team.answer(press["id"])
        return
    channel = await session.get(Channel, channel_id)
    chat = get_settings().telegram_chat_id
    mid = int((press.get("message") or {}).get("message_id") or 0)
    if channel is None:
        await team.answer(press["id"], "That channel is gone.")
        await team.edit(chat, mid, "This voice was deleted.", [])
        return
    await session.refresh(channel, attribute_names=["identity"], with_for_update=True)
    st = training.state(channel.identity)
    asking = _asking(channel.name, st)
    if st.get("status") != "review" or st.get("review_message") != mid:
        await session.rollback()
        await team.answer(press["id"], "Already decided, or sent again since.")
        await team.edit(chat, mid, f"{asking}\n\n{st.get('decided') or 'No longer waiting.'}", [])
        return
    if kind == "tno":
        await session.rollback()
        await team.answer(press["id"], "Why is it rejected?")
        await team.edit(chat, mid, asking, _reasons(channel_id))
        return
    if kind == "tback":
        await session.rollback()
        await team.answer(press["id"])
        await team.edit(chat, mid, asking, _buttons(channel_id))
        return
    if kind == "tok":
        decided = f"Approved by {who}. It trains when our training machine is free."
        st.update({"status": "queued", "note": WAITING, "decided": decided})
    elif kind == "twhy" and code in REJECTS:
        label, said = REJECTS[code]
        decided = f"Rejected by {who}: {label}."
        st.update(
            {
                #: Versions trained before stay usable; either way they can send it again.
                "status": "ready" if st.get("versions") else "recording",
                "note": "",
                "rejected": said,
                "news": "failed",
                "decided": decided,
            }
        )
    else:
        await session.rollback()
        await team.answer(press["id"])
        return
    identity = dict(channel.identity or {})
    identity["training"] = st
    channel.identity = identity
    await session.commit()
    await team.answer(press["id"], decided.split(" by ")[0] + ".")
    await team.edit(chat, mid, f"{asking}\n\n{decided}", [])


@router.post("/voice/training/seen", response_model=TrainingOut)
async def seen(session: Session, channel: CurrentChannel) -> TrainingOut:
    """The news about their voice seen: the notice and the dot go."""
    st = training.state(channel.identity)
    if st.get("news"):
        st["news"] = ""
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
    #: Every recording to train on: how it was made, its length, its noise to take out, and its
    #: words — for one read here where each paragraph began, for an upload its script.
    recordings: list[dict[str, Any]]
    #: Versions this training already handed back, so a restarted one goes on from there.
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
        out.append(
            QueuedOut(
                channel_id=str(ch.id),
                sent_at=st.get("sent_at") or "",
                status=st["status"],
                #: Only what is trained on: something in it, and its words known.
                recordings=[
                    {k: r.get(k) for k in ("id", "how", "script", "ms", "denoise", "marks", "text")}
                    for r in training.recordings(st)
                    if training.counts(r)
                ],
                versions=int(st.get("made") or 0),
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


class FileOut(BaseModel):
    #: Where to fetch it, signed, without the key: storage refuses a request carrying both.
    url: str


@router.get("/trainer/{channel_id}/recordings/{rec_id}", response_model=FileOut)
async def recording_file(
    channel_id: uuid.UUID, rec_id: str, session: Session, authorization: Auth = None
) -> Response | FileOut:
    """One recording as it was uploaded: a signed link to it, or on local storage its bytes."""
    _trainer(authorization)
    channel = await _channel(session, channel_id)
    found = _find(training.state(channel.identity), rec_id)
    asset = await session.get(Asset, uuid.UUID(found["asset_id"]))
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "the recording is gone")
    store = blobs()
    url = store.link(asset.storage_key, mime=asset.mime)
    if url:
        return FileOut(url=url)
    return Response(store.get(asset.storage_key), media_type=asset.mime or "audio/wav")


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
        session,
        channel_id,
        status="training",
        started_at=_now(),
        note="Finding your sentences",
    )


@router.post("/trainer/{channel_id}/progress", response_model=TrainingOut)
async def progressed(
    channel_id: uuid.UUID, body: ProgressIn, session: Session, authorization: Auth = None
) -> TrainingOut:
    _trainer(authorization)
    return await _update(session, channel_id, progress=body.progress, note=body.note)


@router.post("/trainer/{channel_id}/versions", response_model=TrainingOut)
async def version_made(
    channel_id: uuid.UUID,
    body: VersionIn,
    session: Session,
    later: BackgroundTasks,
    authorization: Auth = None,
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
    st["made"] = max(int(st.get("made") or 0), body.version)
    if body.version >= training.VERSIONS:
        st.update({"status": "ready", "progress": 1, "note": "", "news": "ready"})
        later.add_task(
            team.tell, f"✅ {channel.name}'s voice is ready: {training.VERSIONS} versions."
        )
    await _save(session, channel, st)
    return _out(st)


@router.post("/trainer/{channel_id}/failed", response_model=TrainingOut)
async def failed(
    channel_id: uuid.UUID,
    body: FailedIn,
    session: Session,
    later: BackgroundTasks,
    authorization: Auth = None,
) -> TrainingOut:
    _trainer(authorization)
    channel = await _channel(session, channel_id)
    st = training.state(channel.identity)
    later.add_task(team.tell, f"⚠️ Training stopped for {channel.name}: {body.why}")
    #: Versions already made stay usable; with none, the creator can send it again.
    return await _update(
        session,
        channel_id,
        status="ready" if st.get("versions") else "failed",
        error=body.why,
        note="",
        news="failed",
    )
