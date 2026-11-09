"""The creator's own voice: made from a recording, tried out, renamed, deleted.

One per channel, kept in the channel's identity document as `voice_clone` — the ElevenLabs id,
its name, when it was made, and the two things the creator agreed to before it was made. It is
spoken as `eleven:<id>`, so it is a Premium voice in every way that matters: the engine, the
price per minute, the per-line speech cache.
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Response, status

from lumina.api.deps import AssetsDep, CurrentChannel, Session
from lumina.api.schemas import VoiceCloneEdit, VoiceCloneIn, VoiceCloneOut
from lumina.db.models import Asset
from lumina.domain import voice as voice_names
from lumina.domain.voice import Quality
from lumina.execution import clone, speak
from lumina.intelligence.languages import get_pack
from lumina.state.channels import clone_name, clone_of, own_voices

router = APIRouter(prefix="/channel/voice", tags=["channel"])

#: Tries of the voice per channel per day — each is real speech on the paid engine.
TRIES_PER_DAY = 20
_TRIES: dict[uuid.UUID, tuple[date, int]] = {}


def _out(made: dict[str, Any]) -> VoiceCloneOut:
    return VoiceCloneOut(
        voice=voice_names.named(str(made["id"]), Quality.PREMIUM),
        name=str(made.get("name") or "My voice"),
        created_at=str(made.get("created_at") or ""),
        seconds=float(made.get("seconds") or 0),
        per_minute=int(speak_price()),
    )


def speak_price() -> int:
    from lumina.intelligence.pricing import VOICE_PER_MINUTE

    return int(VOICE_PER_MINUTE[Quality.PREMIUM])


@router.get("", response_model=VoiceCloneOut | None)
async def get_voice(channel: CurrentChannel) -> VoiceCloneOut | None:
    """The channel's voice, or null — not having made one yet is the ordinary case."""
    made = clone_of(channel)
    return _out(made) if made is not None else None


@router.post("", response_model=VoiceCloneOut, status_code=status.HTTP_201_CREATED)
async def make_voice(
    body: VoiceCloneIn, session: Session, channel: CurrentChannel, assets: AssetsDep
) -> VoiceCloneOut:
    """Make the channel's voice from a recording it uploaded.

    Both promises are required, and recorded with the time they were made: that the voice is
    the creator's own, and that it will not be used to pass as someone else. A new recording
    replaces the old voice, which is deleted from the account first.
    """
    if not (body.own and body.honest):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Tick both boxes first — a voice is only made from your own, used honestly.",
        )
    asset = await session.get(Asset, body.asset_id)
    if asset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such recording")

    with clone.tempdir() as tmp:
        work = Path(tmp)
        source = await assets.save_to(asset.id, work / "source")
        try:
            prepared, seconds = await clone.prepare(source, work)
            old = clone_of(channel)
            if old is not None:
                await clone.remove(str(old["id"]))
            made_id = await clone.make(
                prepared, name=body.name or f"{channel.name} · Lumina", description="Made in Lumina"
            )
        except clone.CloneError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    now = datetime.now(UTC).isoformat()
    made = {
        "id": made_id,
        "name": (body.name or "My voice")[:60],
        "created_at": now,
        "seconds": round(seconds, 1),
        "consent": {"own": True, "honest": True, "at": now},
    }
    channel.identity = {**(channel.identity or {}), "voice_clone": made}
    channel.voice_profile_asset_id = asset.id
    await session.commit()
    return _out(made)


@router.patch("", response_model=VoiceCloneOut)
async def rename_voice(
    body: VoiceCloneEdit, session: Session, channel: CurrentChannel
) -> VoiceCloneOut:
    made = clone_of(channel)
    if made is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no voice made yet")
    made = {**made, "name": body.name.strip()[:60] or made.get("name")}
    channel.identity = {**(channel.identity or {}), "voice_clone": made}
    await session.commit()
    return _out(made)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_voice(session: Session, channel: CurrentChannel) -> Response:
    """Delete the voice — from the engine's account, not only from here."""
    made = clone_of(channel)
    if made is not None:
        try:
            await clone.remove(str(made["id"]))
        except clone.CloneError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    identity = dict(channel.identity or {})
    identity.pop("voice_clone", None)
    channel.identity = identity
    channel.voice_profile_asset_id = None
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/try")
async def try_voice(
    language: str, session: Session, channel: CurrentChannel, text: str = "", voice: str = ""
) -> Response:
    """The voice reading a few words, in any language Lumina speaks — free, a few times a day.

    Words of the creator's own, or the language's sample sentence. Capped in length and count
    because every try is real speech on the paid engine.

    `voice` names one of the trained voices this account is allowed (`house:m1`) instead of
    the one they made. Heard here rather than at the public sample address, because each is a
    real person's voice and only the accounts allowed it may hear it; not counted against the
    day's tries, because it is spoken on our own machine; and its sample sentence is kept, so
    auditioning the same voice twice asks the GPU once.
    """
    try:
        get_pack(language)
    except KeyError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no language {language!r}") from exc
    if voice and voice != clone_name(channel):
        if voice not in await own_voices(session, channel, language):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no voice {voice!r}")
        return await _try_trained(voice, language, text)
    name = clone_name(channel)
    if name is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no voice made yet")
    today = date.today()
    day, used = _TRIES.get(channel.id, (today, 0))
    if day != today:
        used = 0
    if used >= TRIES_PER_DAY:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"That's {TRIES_PER_DAY} tries today — your voice is ready to use in a video.",
        )
    words = (text.strip() or speak.sample_text(language))[:200]
    started = time.monotonic()
    try:
        pcm = await speak.say(words, language=language, voice=name)
    except speak.NoVoiceError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except speak.SpeechBusyError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The voice service is busy — try again."
        ) from exc
    _TRIES[channel.id] = (today, used + 1)
    return Response(
        speak.wav(pcm),
        media_type="audio/wav",
        headers={
            "Cache-Control": "no-store",
            "X-Lumina-Tries-Left": str(TRIES_PER_DAY - used - 1),
            "Server-Timing": f"speak;dur={round((time.monotonic() - started) * 1000)}",
        },
    )


#: Trained voices reading their language's sample sentence, by (voice, language).
_TRAINED_SAMPLES: dict[tuple[str, str], bytes] = {}


async def _try_trained(voice: str, language: str, text: str) -> Response:
    words = text.strip()[:200]
    key = (voice, language)
    started = time.monotonic()
    wav = None if words else _TRAINED_SAMPLES.get(key)
    if wav is None:
        try:
            pcm = await speak.say(
                words or speak.sample_text(language), language=language, voice=voice
            )
        except speak.NoVoiceError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
        except (speak.SpeechBusyError, speak.SpeechFalteredError) as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The trained voices are not answering just now — try again in a minute.",
            ) from exc
        wav = speak.wav(pcm)
        if not words:
            _TRAINED_SAMPLES[key] = wav
    return Response(
        wav,
        media_type="audio/wav",
        headers={
            "Cache-Control": "no-store",
            "Server-Timing": f"speak;dur={round((time.monotonic() - started) * 1000)}",
        },
    )
