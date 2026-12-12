"""The creator's own voice-overs: pieces of their voice laid over a video at moments they pick.

Recorded in the editor, uploaded, or typed and spoken in a voice. A typed piece is spoken as a
job (`say`), as the Voice studio's readings are: a trained voice that is asleep takes minutes
to wake, and the creator should not wait on a request for it. The piece is on the mix from the
moment it is asked for, marked with its job, and the job fills its sound in — so a save of the
mix made meanwhile, which carries the piece as the editor last saw it, cannot drop it
(`api.routers.projects.voice.set_dub_audio`).
"""

from __future__ import annotations

import uuid
from typing import Any

from lumina.db.models import Project
from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.execution import reading, speak
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import Ctx, log
from lumina.intelligence.pricing import voice_price
from lumina.state import owners

#: How long before a frozen voice-over's moment its words come up. The picture holds on the
#: frame just before that moment (`ffmpeg.with_holds`), so the words have to be on it — and
#: on the frame the editor steps back to when it pauses there.
FROZEN_WORDS_LEAD_MS = 120
#: Where a voice-over's words go until the creator moves them: near the top, clear of the
#: subtitles at the bottom.
WORDS_Y = 0.18
#: What the editor says when a piece could not be spoken.
FAILED = "This could not be said just now. Try again."


def pieces_of(dub_audio: dict[str, Any] | None) -> list[dict[str, Any]]:
    return list((dub_audio or {}).get("voiceovers") or [])


def layers(texts: dict[str, Any] | None, dub_audio: dict[str, Any] | None) -> dict[str, Any]:
    """The project's text layers, with each voice-over that shows its words having a layer of
    its own and no other.

    The words and the timing are the piece's: rewritten here on every change, so a layer
    always says what its piece says while it is heard. A piece that freezes the picture is
    heard in its hold, which takes no time of the video's own; its words are timed to end at
    its moment, so they are on the frame that is held. The look and the place are the
    creator's: kept from the layer as it was. Called after anything that changes either list —
    the mix, the layers, a piece spoken — so the editor and the export draw them as text
    layers and need know nothing of voice-overs.

    A new layer has every field a saved text layer has (`api.schemas.TextLayerIn`).
    """
    pieces = {
        str(p.get("id")): p
        for p in pieces_of(dub_audio)
        if p.get("show_text")
        and p.get("asset_id")
        and str(p.get("text") or "").strip()
        and int(p.get("duration_ms") or 0) > 0
    }

    def timed(piece: dict[str, Any]) -> dict[str, Any]:
        at = max(0, int(piece.get("at_ms") or 0))
        if piece.get("freeze"):
            #: Where the export puts the hold (`ffmpeg.holds_placed`), never at 0.
            at = max(at, ffmpeg.HOLD_EDGE_MS)
            start, end = max(0, at - FROZEN_WORDS_LEAD_MS), at
        else:
            start, end = at, at + int(piece["duration_ms"])
        return {"text": str(piece["text"]).strip(), "start_ms": start, "end_ms": end}

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for layer in (texts or {}).get("layers") or []:
        of = layer.get("voiceover")
        if of is None:
            out.append(layer)
        elif str(of) in pieces and str(of) not in seen:
            seen.add(str(of))
            out.append({**layer, **timed(pieces[str(of)])})
    for of, piece in pieces.items():
        if of not in seen:
            out.append({**fresh_layer(of), **timed(piece)})
    return {**(texts or {}), "layers": out}


def fresh_layer(of: str) -> dict[str, Any]:
    """A voice-over's words as a text layer, before the creator styles or moves it."""
    return {
        "id": f"vo-{of}"[:40],
        "text": "",
        "style": "line",
        "size": 0.85,
        "color": None,
        "bold": False,
        "italic": False,
        "stroke": None,
        "stroke_width": None,
        "background": None,
        "background_opacity": None,
        "shadow": None,
        "shadow_blur": None,
        "ring": None,
        "ring_width": None,
        "typeface": "sans",
        "start_ms": 0,
        "end_ms": None,
        "at": {shape: {"x": 0.5, "y": WORDS_Y} for shape in ffmpeg.SHAPES},
        "voiceover": of,
    }


async def say(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Speak one typed voice-over and put its sound on the piece that asked for it.

    The piece is found by its id and this job's: one removed, or asked to be said again since,
    is no longer this job's, and what was held is handed back with nothing charged. Charged on
    the real length at the voice's rate once said, like a Voice studio reading; nothing in a
    free voice. The words, voice and pace go on the sound file too, so the piece's words on
    screen are always what its sound says.
    """
    project_id = uuid.UUID(str(payload["project_id"]))
    piece_id = str(payload["piece_id"])
    job_id = str(payload.get("job_id") or "")
    text, voice = str(payload["text"]), str(payload["voice"])
    speed = float(payload.get("speed") or 1.0)

    async def hand_back(why: str) -> dict[str, Any]:
        for held in await ctx.ledger.held_for(uuid.UUID(job_id)) if job_id else []:
            await ctx.ledger.refund(held, why)
        return {"stopped": why}

    def mine(project: Project | None) -> dict[str, Any] | None:
        if project is None:
            return None
        return next(
            (
                p
                for p in pieces_of(project.dub_audio)
                if p.get("id") == piece_id and p.get("job") == job_id
            ),
            None,
        )

    project = await ctx.session.get(Project, project_id)
    if mine(project) is None or project is None:
        return await hand_back("stopped")
    language = project.language
    #: Nothing held open while the engine speaks: a voice asleep takes minutes to wake.
    await ctx.session.commit()

    try:
        pcm = await speak.script(
            reading.sentences(text), language=language, voice=voice, speed=speed
        )
        ms = reading.ms_of(pcm)
        if not ms:
            raise reading.NothingHeardError("nothing in it to say")
    except Exception as exc:
        await ctx.session.rollback()
        await _failed(ctx, project_id, piece_id, job_id)
        log.warning("voiceover.say_failed", project=str(project_id), error=str(exc)[:300])
        raise

    asset = await ctx.assets.put_bytes(speak.wav(pcm), kind=AssetKind.AUDIO, mime="audio/wav")
    asset.duration_ms = ms
    asset.provenance = {**(asset.provenance or {}), "said": text, "voice": voice, "speed": speed}

    #: The mix as it is now, not as it was before speaking: the creator may have moved a piece
    #: or the music meanwhile. Locked, so a save of the mix waits for this one.
    project = await ctx.session.get(
        Project, project_id, with_for_update=True, populate_existing=True
    )
    if mine(project) is None or project is None:
        await ctx.session.rollback()
        return await hand_back("stopped")
    said = {
        "asset_id": str(asset.id),
        "duration_ms": ms,
        "text": text,
        "voice": voice,
        "speed": speed,
        "job": "",
        "error": "",
    }
    mix = dict(project.dub_audio or {})
    mix["voiceovers"] = [
        {**p, **said} if p.get("id") == piece_id else p for p in pieces_of(project.dub_audio)
    ]
    project.dub_audio = mix
    project.texts = layers(project.texts, mix)
    channel_user = payload.get("user_id")
    if channel_user:
        await owners.claim(ctx.session, uuid.UUID(str(channel_user)), [asset.id])

    price = voice_price(ms, voice) if reading.per_minute(voice) else Cents(0)
    held = await ctx.ledger.held_for(uuid.UUID(job_id)) if job_id else []
    for n, entry in enumerate(held):
        await ctx.ledger.commit(entry, Cents(int(price) if n == 0 else 0))
    log.info("voiceover.said", project=str(project_id), voice=voice, ms=ms, credits=int(price))
    return {"asset_id": str(asset.id), "ms": ms}


async def _failed(ctx: Ctx, project_id: uuid.UUID, piece_id: str, job_id: str) -> None:
    """Mark the piece as not said, in a transaction of its own: the job's is about to be
    rolled back, and the worker hands back what it held. A piece said again keeps its old
    sound; a new one has none, and the editor offers to try again or remove it."""
    project = await ctx.session.get(
        Project, project_id, with_for_update=True, populate_existing=True
    )
    if project is None:
        return
    mix = dict(project.dub_audio or {})
    mix["voiceovers"] = [
        {**p, "job": "", "error": FAILED}
        if p.get("id") == piece_id and p.get("job") == job_id
        else p
        for p in pieces_of(project.dub_audio)
    ]
    project.dub_audio = mix
    await ctx.session.commit()
