"""The Voice studio's own tools: speech from typed words, and music, for no video in
particular.

Each makes a file the creator keeps — played, downloaded, used later — so each is stored as an
asset and listed on the channel, newest first, a few dozen deep. Speech is made while the
request waits (a few seconds a sentence) and charged on its real length afterwards, as a dub
is; music is a job, like a video's music, and holds its flat price until it is made.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel, Field, model_validator

from lumina.api import holds
from lumina.api.deps import AssetsDep, CurrentChannel, CurrentUser, Session, my_asset
from lumina.db.models import Channel
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.ledger import InsufficientCreditError
from lumina.domain.money import Cents
from lumina.execution import reading, speak
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import MUSIC, voice_price
from lumina.queue import Queue
from lumina.state import owners
from lumina.state.channels import (
    change_studio_made,
    keep_studio_made,
    own_voices,
    studio_made,
)
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/studio", tags=["studio"])

#: The longest script spoken at once: a few minutes of speech.
MAX_CHARS = 5_000
#: Readings in progress a channel may have at once.
READING_AT_ONCE = 3


class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    language: str
    voice: str
    pause: Literal["short", "normal", "long"] = "normal"


class TakeOut(BaseModel):
    asset_id: str
    ms: int


class LineOut(BaseModel):
    text: str
    takes: list[TakeOut] = Field(default_factory=list)
    #: Which take is heard in the whole reading.
    take: int = 0
    #: Where it was said in the recording a voice was changed from; none in a reading.
    start_ms: int | None = None
    end_ms: int | None = None


class SpeechOut(BaseModel):
    """One script read aloud. While `status` is "reading", `done` of `lines` are said; once
    "ready", the whole reading is `/assets/{asset_id}` (a WAV) and `mp3_asset_id` (an MP3,
    when this server can make one)."""

    id: str = ""
    #: "read" from a script; "change" from a recording, said again in another voice.
    kind: Literal["read", "change"] = "read"
    status: Literal["reading", "ready", "failed"] = "ready"
    asset_id: str = ""
    mp3_asset_id: str = ""
    text: str
    voice: str
    language: str
    pause: str = "normal"
    lines: list[LineOut] = Field(default_factory=list)
    done: int = 0
    duration_ms: int = 0
    #: What it has cost so far: the reading, and any line read again.
    credits: int = 0
    #: What is held while it is being read.
    held: int = 0
    error: str = ""
    #: A changed voice's recording, and its length.
    source_asset_id: str = ""
    source_name: str = ""
    source_ms: int = 0
    created_at: str

    @model_validator(mode="before")
    @classmethod
    def _older(cls, data: Any) -> Any:
        #: Speech kept before readings had ids or sentences: its file is its id.
        if isinstance(data, dict) and not data.get("id"):
            data = {**data, "id": data.get("asset_id", "")}
        return data


class ChangeIn(BaseModel):
    """A recording to say again in another voice: an uploaded asset, the language it is in,
    and one of the voices the creator may use for this (Lumina's and their own)."""

    asset_id: uuid.UUID
    language: str
    voice: str
    #: Its file name, to show beside it.
    name: str = Field(default="", max_length=120)


class LineAgainIn(BaseModel):
    #: The sentence as it should now read; the same words when empty.
    text: str = Field(default="", max_length=MAX_CHARS)


class TakeIn(BaseModel):
    take: int = Field(ge=0)


class WordIn(BaseModel):
    written: str = Field(min_length=1, max_length=60)
    say: str = Field(min_length=1, max_length=60)
    language: str


class WordsOut(BaseModel):
    """The words the voice says another way: the creator's own, and the ones Lumina's trained
    voices always do, by language."""

    mine: list[WordIn]
    lumina: dict[str, list[WordIn]]


class MusicAsk(BaseModel):
    prompt: str = Field(min_length=1, max_length=400)
    #: Words added to the prompt: a mood, "no singing".
    mood: list[str] = Field(default_factory=list, max_length=6)


class MusicMade(BaseModel):
    """A track made in the studio: its audio is `/assets/{asset_id}`."""

    asset_id: str
    prompt: str
    duration_ms: int
    created_at: str
    job_id: str = ""


class MusicStarted(BaseModel):
    job_id: str
    price: int


def _out(x: dict[str, Any]) -> SpeechOut:
    return SpeechOut.model_validate(x)


@router.get("/speech", response_model=list[SpeechOut])
async def spoken(channel: CurrentChannel) -> list[SpeechOut]:
    """The scripts this channel has had read, newest first — those still being read too."""
    return [_out(x) for x in studio_made(channel, "speech")]


@router.post("/speech", response_model=SpeechOut, status_code=status.HTTP_202_ACCEPTED)
async def speak_script(
    body: SpeechIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> SpeechOut:
    """A script read aloud in one voice, sentence by sentence, as a job: the reading is first
    in `GET /studio/speech`, and says how far it has got until it is ready.

    Any voice a dub could be spoken in: the library's, the creator's own, and Lumina's trained
    voices. Held now at its estimated length, per started minute at the voice's quality, and
    charged on the real length once it is said — a Burmese line and an English one of the same
    length do not take as long.
    """
    try:
        pack = get_pack(body.language)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no language {body.language!r}") from exc
    own = await own_voices(session, channel, body.language)
    if not speak.is_voice(body.language, body.voice, own=own):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {body.voice!r}")
    lines = reading.sentences(body.text)
    if not lines:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing in it to say")
    busy = [x for x in studio_made(channel, "speech") if x.get("status") == "reading"]
    if len(busy) >= READING_AT_ONCE:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Wait for a reading to finish, then try again."
        )
    estimate_ms = int(len(body.text) / max(1.0, pack.typography.cps) * 1000)
    price = voice_price(estimate_ms, body.voice) if reading.per_minute(body.voice) else Cents(0)
    made = {
        "id": uuid.uuid4().hex,
        "status": "reading",
        "text": body.text,
        "voice": body.voice,
        "language": body.language,
        "pause": body.pause,
        "lines": [{"text": t, "takes": [], "take": 0} for t in lines],
        "done": 0,
        "held": int(price),
        "credits": 0,
        "created_at": datetime.now(UTC).isoformat(),
    }
    job = await Queue(session).enqueue(
        Stage.READ,
        {"channel_id": str(channel.id), "user_id": str(user.id), "reading_id": made["id"]},
    )
    if int(price):
        try:
            await Ledger(session).reserve(user.id, price, job_id=job, reason="speech")
        except InsufficientCreditError as exc:
            raise holds.short_of_credits(
                "not enough credits to speak this", price, exc.available
            ) from exc
    await keep_studio_made(session, channel, "speech", made)
    await session.commit()
    return _out(made)


@router.delete("/speech/{reading_id}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_reading(reading_id: str, session: Session, channel: CurrentChannel) -> Response:
    """A reading taken off the list. One still being read stops after the sentence it is on,
    and what it held is handed back: nothing is charged for it."""
    await change_studio_made(session, channel, SPEECH, reading_id, lambda _: None)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


#: Where each kind is kept on the channel.
SPEECH, CHANGED = "speech", "changed"


async def _ready(
    channel: Channel, key: str, reading_id: str, n: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    entry = next((x for x in studio_made(channel, key) if x.get("id") == reading_id), None)
    if entry is None or entry.get("status") != "ready":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such reading")
    lines = entry.get("lines") or []
    if not 0 <= n < len(lines):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such sentence")
    return entry, lines[n]


async def _rejoined(
    session: Session,
    channel: Channel,
    assets: AssetsDep,
    key: str,
    reading_id: str,
    lines: list[Any],
    extra: dict[str, Any],
) -> SpeechOut:
    """The reading put together again from each sentence's chosen take, and saved."""
    entry = next(x for x in studio_made(channel, key) if x.get("id") == reading_id)
    wav, ms = await reading.build(entry, lines, assets)
    whole = await assets.put_bytes(wav, kind=AssetKind.AUDIO, mime="audio/wav")
    mp3 = await reading.mp3_of(wav)
    mp3_asset = (
        await assets.put_bytes(mp3, kind=AssetKind.AUDIO, mime="audio/mpeg") if mp3 else None
    )

    def changed(x: dict[str, Any]) -> dict[str, Any]:
        return {
            **x,
            **extra,
            "lines": lines,
            "text": " ".join(str(line["text"]) for line in lines),
            "asset_id": str(whole.id),
            "mp3_asset_id": str(mp3_asset.id) if mp3_asset else "",
            "duration_ms": ms,
        }

    new = await change_studio_made(session, channel, key, reading_id, changed)
    if new is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such reading")
    await session.commit()
    return _out(new)


async def _line_again(
    key: str,
    reading_id: str,
    n: int,
    body: LineAgainIn,
    session: Session,
    user: Any,
    channel: Channel,
    assets: AssetsDep,
) -> SpeechOut:
    entry, line = await _ready(channel, key, reading_id, n)
    language, voice = str(entry["language"]), str(entry["voice"])
    text = body.text.strip() or str(line["text"])
    available, _, _ = await Ledger(session).balance(user.id)
    if reading.per_minute(voice) and available < 1:
        raise holds.short_of_credits("not enough credits to read this again", Cents(1), available)
    try:
        pcm = await reading.say_line(
            text, language=language, voice=voice, words=reading.words_of(channel.identity, language)
        )
    except speak.NoVoiceError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except (speak.SpeechBusyError, speak.SpeechFalteredError) as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The voice is not answering just now. Try again."
        ) from exc
    ms = reading.ms_of(pcm)
    if not ms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing in it to say")
    price = reading.line_price(ms, voice)
    try:
        await Ledger(session).charge(user.id, price, reason="speech")
    except InsufficientCreditError as exc:
        raise holds.short_of_credits(
            "not enough credits to read this again", price, exc.available
        ) from exc
    asset = await assets.put_bytes(speak.wav(pcm), kind=AssetKind.AUDIO, mime="audio/wav")
    await owners.claim(session, user.id, [asset.id])
    takes = [*(line.get("takes") or []), {"asset_id": str(asset.id), "ms": ms}][
        -reading.TAKES_KEPT :
    ]
    lines = list(entry["lines"])
    lines[n] = {**line, "text": text, "takes": takes, "take": len(takes) - 1}
    return await _rejoined(
        session,
        channel,
        assets,
        key,
        reading_id,
        lines,
        {"credits": int(entry.get("credits") or 0) + int(price)},
    )


async def _take(
    key: str,
    reading_id: str,
    n: int,
    body: TakeIn,
    session: Session,
    channel: Channel,
    assets: AssetsDep,
) -> SpeechOut:
    entry, line = await _ready(channel, key, reading_id, n)
    if body.take >= len(line.get("takes") or []):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such take")
    lines = list(entry["lines"])
    lines[n] = {**line, "take": body.take}
    return await _rejoined(session, channel, assets, key, reading_id, lines, {})


@router.post("/speech/{reading_id}/lines/{n}", response_model=SpeechOut)
async def read_line_again(
    reading_id: str,
    n: int,
    body: LineAgainIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
    assets: AssetsDep,
) -> SpeechOut:
    """One sentence read again — as it was, or as `text` now has it — and the reading put
    together with the new take. Charged for that sentence only, by the second
    (`reading.line_price`)."""
    return await _line_again(SPEECH, reading_id, n, body, session, user, channel, assets)


@router.put("/speech/{reading_id}/lines/{n}/take", response_model=SpeechOut)
async def choose_take(
    reading_id: str,
    n: int,
    body: TakeIn,
    session: Session,
    channel: CurrentChannel,
    assets: AssetsDep,
) -> SpeechOut:
    """Which of a sentence's takes the reading uses. Free: nothing is spoken."""
    return await _take(SPEECH, reading_id, n, body, session, channel, assets)


# ------------------------------------------------------------------ voice changer


@router.get("/changed", response_model=list[SpeechOut])
async def changed_list(channel: CurrentChannel) -> list[SpeechOut]:
    """Recordings said again in another voice, newest first — those still being made too."""
    return [_out(x) for x in studio_made(channel, CHANGED)]


@router.post("/change", response_model=SpeechOut, status_code=status.HTTP_202_ACCEPTED)
async def change_voice(
    body: ChangeIn, session: Session, user: CurrentUser, channel: CurrentChannel, assets: AssetsDep
) -> SpeechOut:
    """A recording said again in one of Lumina's voices or the creator's own: heard, then each
    part spoken in that voice and put back where it was said, so it still fits the video.

    A job, like a reading: first in `GET /studio/changed`. Held now at the recording's length —
    hearing it and the voice per started minute — and booked at that once it is made."""
    try:
        get_pack(body.language)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no language {body.language!r}") from exc
    if body.voice not in await own_voices(session, channel, body.language):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {body.voice!r} for this")
    from lumina.execution import transcribe

    if not transcribe.can_hear(body.language):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Recordings in this language can't be heard here yet.",
        )
    #: Only the caller's own file: another's id is "no such recording", as a missing one (#27).
    asset = await my_asset(session, body.asset_id, user)
    if asset is None or not str(asset.mime or "").startswith(("audio/", "video/")):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such recording")
    source_ms = int(asset.duration_ms or 0) or await reading.length_of(assets, asset.id)
    if not source_ms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing in it to hear")
    if source_ms > reading.CHANGE_LONGEST_MS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Up to 10 minutes at a time. Cut it shorter."
        )
    busy = [x for x in studio_made(channel, CHANGED) if x.get("status") == "reading"]
    if len(busy) >= READING_AT_ONCE:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Wait for one to finish, then try again."
        )
    price = reading.change_price(source_ms, body.voice)
    made = {
        "id": uuid.uuid4().hex,
        "kind": "change",
        "status": "reading",
        "text": "",
        "voice": body.voice,
        "language": body.language,
        "lines": [],
        "done": 0,
        "held": int(price),
        "credits": 0,
        "source_asset_id": str(asset.id),
        "source_name": body.name.strip() or "Recording",
        "source_ms": source_ms,
        "created_at": datetime.now(UTC).isoformat(),
    }
    job = await Queue(session).enqueue(
        Stage.READ,
        {
            "channel_id": str(channel.id),
            "user_id": str(user.id),
            "reading_id": made["id"],
            "key": CHANGED,
        },
    )
    if int(price):
        try:
            await Ledger(session).reserve(user.id, price, job_id=job, reason="voice change")
        except InsufficientCreditError as exc:
            raise holds.short_of_credits(
                "not enough credits to change this", price, exc.available
            ) from exc
    await keep_studio_made(session, channel, CHANGED, made)
    await session.commit()
    return _out(made)


@router.delete("/changed/{reading_id}", status_code=status.HTTP_204_NO_CONTENT)
async def drop_changed(reading_id: str, session: Session, channel: CurrentChannel) -> Response:
    """Taken off the list; one still being made stops, and nothing is charged for it."""
    await change_studio_made(session, channel, CHANGED, reading_id, lambda _: None)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/changed/{reading_id}/lines/{n}", response_model=SpeechOut)
async def change_line_again(
    reading_id: str,
    n: int,
    body: LineAgainIn,
    session: Session,
    user: CurrentUser,
    channel: CurrentChannel,
    assets: AssetsDep,
) -> SpeechOut:
    """One part said again — its words fixed, or as it was — in its place. By the second."""
    return await _line_again(CHANGED, reading_id, n, body, session, user, channel, assets)


@router.put("/changed/{reading_id}/lines/{n}/take", response_model=SpeechOut)
async def change_take(
    reading_id: str,
    n: int,
    body: TakeIn,
    session: Session,
    channel: CurrentChannel,
    assets: AssetsDep,
) -> SpeechOut:
    """Which of a part's takes is used. Free."""
    return await _take(CHANGED, reading_id, n, body, session, channel, assets)


def _words_out(channel: Channel) -> WordsOut:
    raw = (channel.identity or {}).get("words")
    mine = (
        [WordIn.model_validate(w) for w in raw if isinstance(w, dict)]
        if isinstance(raw, list)
        else []
    )
    lumina = {
        lang: [WordIn(written=w, say=s, language=lang) for w, s in words]
        for lang, words in reading.LUMINA_WORDS.items()
    }
    return WordsOut(mine=mine, lumina=lumina)


@router.get("/words", response_model=WordsOut)
async def words(channel: CurrentChannel) -> WordsOut:
    """The words the voice says another way."""
    return _words_out(channel)


@router.put("/words", response_model=WordsOut)
async def set_words(body: list[WordIn], session: Session, channel: CurrentChannel) -> WordsOut:
    """The creator's own words, all of them: what the voice is given in place of each, in each
    language. Only the voice's copy changes — the script, captions and downloads keep theirs."""
    if len(body) > reading.WORDS_KEPT:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "too many words")
    seen: set[tuple[str, str]] = set()
    kept: list[dict[str, str]] = []
    for w in body:
        key = (w.language, w.written.strip().lower())
        if key in seen:
            continue
        seen.add(key)
        kept.append({"written": w.written.strip(), "say": w.say.strip(), "language": w.language})
    await session.refresh(channel, attribute_names=["identity"], with_for_update=True)
    channel.identity = {**(channel.identity or {}), "words": kept}
    await session.commit()
    return _words_out(channel)


@router.get("/music", response_model=list[MusicMade])
async def tracks(channel: CurrentChannel) -> list[MusicMade]:
    """The music this channel has had made in the studio, newest first."""
    return [MusicMade.model_validate(x) for x in studio_made(channel, "music")]


@router.post("/music", response_model=MusicStarted, status_code=status.HTTP_202_ACCEPTED)
async def make_music(
    body: MusicAsk, session: Session, user: CurrentUser, channel: CurrentChannel
) -> MusicStarted:
    """Half a minute of music from a description. A job: follow it at `/jobs/{job_id}`; once it
    is done the track is first in `GET /studio/music`. Each press is new music."""
    from lumina.config import get_settings

    if not get_settings().gemini_api_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "music is not set up here")
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user.id)
    if int(MUSIC) > available:
        raise holds.short_of_credits("not enough credits for music", MUSIC, available)
    words = ", ".join([body.prompt.strip(), *[m.strip() for m in body.mood if m.strip()]])
    job = await Queue(session).enqueue(
        Stage.MUSIC,
        {
            "channel_id": str(channel.id),
            "user_id": str(user.id),
            "prompt": f"{words}. Instrumental music for a short video.",
            "asked": body.prompt.strip(),
            "token": uuid.uuid4().hex,
        },
    )
    await ledger.reserve(user.id, MUSIC, job_id=job)
    await session.commit()
    return MusicStarted(job_id=str(job), price=int(MUSIC))
