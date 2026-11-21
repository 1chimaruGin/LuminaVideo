"""The Voice studio's reading: a script spoken sentence by sentence, each kept as it is said.

Run as a job so the creator can leave the page, and so a trained voice that is asleep (its
server scales to nothing when unused, and waking it takes up to three minutes) does not hold a
request open. After each sentence the reading is saved, so the studio shows how far it has got.

The hold the request placed is booked at the reading's real length once it is done. A reading
the creator stopped is gone from their list: what it held is handed back and nothing is
charged.
"""

from __future__ import annotations

import uuid
from typing import Any

from lumina.db.models import Channel
from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.execution import reading, speak
from lumina.execution.stages._shared import Ctx, log
from lumina.intelligence.pricing import voice_price
from lumina.state.channels import change_studio_made, studio_made


def _entry(channel: Channel, reading_id: str, key: str = "speech") -> dict[str, Any] | None:
    return next((x for x in studio_made(channel, key) if x.get("id") == reading_id), None)


async def read_script(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    channel = await ctx.session.get(Channel, uuid.UUID(str(payload["channel_id"])))
    reading_id = str(payload["reading_id"])
    #: "speech" for a script read aloud; "changed" for a recording said in another voice.
    key = str(payload.get("key") or "speech")
    job_id = uuid.UUID(str(payload["job_id"])) if payload.get("job_id") else None

    async def hand_back(why: str) -> dict[str, Any]:
        for held in await ctx.ledger.held_for(job_id) if job_id else []:
            await ctx.ledger.refund(held, why)
        return {"stopped": why}

    if channel is None:
        return await hand_back("gone")
    entry = _entry(channel, reading_id, key)
    if entry is None:
        return await hand_back("stopped")
    language, voice = str(entry["language"]), str(entry["voice"])
    words = reading.words_of(channel.identity, language)

    try:
        if entry.get("kind") == "change" and not entry.get("lines"):
            #: A recording: what was said in it, and where, before anything is spoken.
            heard = await reading.heard_lines(ctx.assets, str(entry["source_asset_id"]), language)
            if not heard:
                raise reading.NothingHeardError("no speech was heard in this recording")

            def found(x: dict[str, Any]) -> dict[str, Any]:
                return {**x, "lines": heard, "text": " ".join(h["text"] for h in heard)}

            entry = await change_studio_made(ctx.session, channel, key, reading_id, found)
            await ctx.session.commit()
            if entry is None:
                return await hand_back("stopped")
        for i, line in enumerate(entry.get("lines") or []):
            if line.get("takes"):
                continue  #: said before a retry of this job
            pcm = await reading.say_line(
                str(line["text"]), language=language, voice=voice, words=words
            )
            asset = await ctx.assets.put_bytes(
                speak.wav(pcm), kind=AssetKind.AUDIO, mime="audio/wav"
            )
            take = {"asset_id": str(asset.id), "ms": reading.ms_of(pcm)}

            def said(x: dict[str, Any], i: int = i, take: dict[str, Any] = take) -> dict[str, Any]:
                lines = list(x.get("lines") or [])
                lines[i] = {**lines[i], "takes": [take], "take": 0}
                return {**x, "lines": lines, "done": i + 1, "status": "reading"}

            if await change_studio_made(ctx.session, channel, key, reading_id, said) is None:
                await ctx.session.commit()
                return await hand_back("stopped")
            await ctx.session.commit()

        entry = _entry(channel, reading_id, key)
        if entry is None:
            return await hand_back("stopped")
        lines = list(entry.get("lines") or [])
        wav, ms = await reading.build(entry, lines, ctx.assets)
        whole = await ctx.assets.put_bytes(wav, kind=AssetKind.AUDIO, mime="audio/wav")
        mp3 = await reading.mp3_of(wav)
        mp3_asset = (
            await ctx.assets.put_bytes(mp3, kind=AssetKind.AUDIO, mime="audio/mpeg")
            if mp3
            else None
        )
        price = voice_price(ms, voice) if reading.per_minute(voice) else Cents(0)
        held = await ctx.ledger.held_for(job_id) if job_id else []
        for n, entry_held in enumerate(held):
            await ctx.ledger.commit(entry_held, Cents(int(price) if n == 0 else 0))

        def ready(x: dict[str, Any]) -> dict[str, Any]:
            return {
                **x,
                "status": "ready",
                "asset_id": str(whole.id),
                "mp3_asset_id": str(mp3_asset.id) if mp3_asset else "",
                "duration_ms": ms,
                "credits": int(price),
            }

        await change_studio_made(ctx.session, channel, key, reading_id, ready)
        log.info("stage.read_script", channel=str(channel.id), ms=ms, lines=len(lines))
        return {"asset_id": str(whole.id), "ms": ms}
    except Exception as exc:
        #: The worker hands the hold back; the reading says it could not be finished, saved in
        #: its own transaction because this one is about to be rolled back.
        await ctx.session.rollback()

        why = (
            "No speech was heard in this recording."
            if isinstance(exc, reading.NothingHeardError)
            else "This could not be read just now. Try again."
        )

        def failed(x: dict[str, Any]) -> dict[str, Any]:
            return {**x, "status": "failed", "error": why}

        await change_studio_made(ctx.session, channel, key, reading_id, failed)
        await ctx.session.commit()
        log.warning("stage.read_script_failed", reading=reading_id, error=str(exc)[:300])
        raise
