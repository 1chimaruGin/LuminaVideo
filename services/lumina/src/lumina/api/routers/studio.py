"""The Voice studio's own tools: speech from typed words, and music, for no video in
particular.

Each makes a file the creator keeps — played, downloaded, used later — so each is stored as an
asset and listed on the channel, newest first, a few dozen deep. Speech is made while the
request waits (a few seconds a sentence) and charged on its real length afterwards, as a dub
is; music is a job, like a video's music, and holds its flat price until it is made.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from lumina.api import holds
from lumina.api.deps import AssetsDep, CurrentChannel, CurrentUser, Session
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.ledger import InsufficientCreditError
from lumina.domain.money import Cents
from lumina.execution import speak
from lumina.intelligence.languages import get_pack
from lumina.intelligence.pricing import MUSIC, VOICE_PER_MINUTE, voice_price
from lumina.platform import ai
from lumina.queue import Queue
from lumina.state.channels import own_voices
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/studio", tags=["studio"])

#: How many of each the channel keeps listed.
KEPT = 30
#: The longest script spoken at once: a few minutes of speech.
MAX_CHARS = 5_000
#: Silence between two sentences of a script.
GAP_MS = 250
#: Where a script is split into the lines that are spoken one by one.
_SENTENCE = re.compile(r"(?<=[.!?။\n])\s*")


class SpeechIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    language: str
    voice: str


class SpeechOut(BaseModel):
    """One script, spoken: its audio is `/assets/{asset_id}`."""

    asset_id: str
    text: str
    voice: str
    language: str
    duration_ms: int
    credits: int
    created_at: str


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


def _kept(channel: Any, key: str) -> list[dict[str, Any]]:
    return [x for x in (channel.identity or {}).get(key, []) if isinstance(x, dict)]


def sentences(text: str) -> list[str]:
    """A script as the lines it is spoken in: at each sentence's end and each new line."""
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


@router.get("/speech", response_model=list[SpeechOut])
async def spoken(channel: CurrentChannel) -> list[SpeechOut]:
    """The scripts this channel has had spoken, newest first."""
    return [SpeechOut.model_validate(x) for x in _kept(channel, "speech")]


@router.post("/speech", response_model=SpeechOut, status_code=status.HTTP_201_CREATED)
async def speak_script(
    body: SpeechIn, session: Session, user: CurrentUser, channel: CurrentChannel, assets: AssetsDep
) -> SpeechOut:
    """A script read aloud in one voice, kept as a file.

    Any voice a dub could be spoken in: the library's, and the creator's own. Charged per
    started minute of what was said, at the voice's quality — measured, not guessed from the
    words, because a Burmese line and an English one of the same length do not take as long.
    A balance that cannot cover the first minute is told so before anything is spoken.
    """
    try:
        get_pack(body.language)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no language {body.language!r}") from exc
    own = await own_voices(session, channel, body.language)
    if not speak.is_voice(body.language, body.voice, own=own):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {body.voice!r}")
    ledger = Ledger(session)
    least = VOICE_PER_MINUTE[ai.voice_quality(body.voice)]
    available, _, _ = await ledger.balance(user.id)
    if int(least) > available:
        raise holds.short_of_credits("not enough credits to speak this", least, available)

    lines = sentences(body.text)
    try:
        said = await speak.lines(lines, language=body.language, voice=body.voice)
    except speak.NoVoiceError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    gap = b"\0\0" * (speak.RATE * GAP_MS // 1000)
    pcm = gap.join(p for p in said if p)
    ms = len(pcm) // speak.WIDTH * 1000 // speak.RATE
    if not ms:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "nothing in it to say")

    price = voice_price(ms, body.voice) if int(least) else Cents(0)
    try:
        await ledger.charge(user.id, price, reason="speech")
    except InsufficientCreditError as exc:
        raise holds.short_of_credits(
            "not enough credits to speak this", price, exc.available
        ) from exc
    asset = await assets.put_bytes(speak.wav(pcm), kind=AssetKind.AUDIO, mime="audio/wav")
    made = SpeechOut(
        asset_id=str(asset.id),
        text=body.text,
        voice=body.voice,
        language=body.language,
        duration_ms=ms,
        credits=int(price),
        created_at=datetime.now(UTC).isoformat(),
    )
    channel.identity = {
        **(channel.identity or {}),
        "speech": [made.model_dump(), *_kept(channel, "speech")][:KEPT],
    }
    await session.commit()
    return made


@router.get("/music", response_model=list[MusicMade])
async def tracks(channel: CurrentChannel) -> list[MusicMade]:
    """The music this channel has had made in the studio, newest first."""
    return [MusicMade.model_validate(x) for x in _kept(channel, "music")]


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
