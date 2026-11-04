"""The voice and music stages."""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from lumina.db.models import Asset, Channel, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain import errors
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.recipes import spec
from lumina.execution import dubtrack, speak
from lumina.execution import music as music_mod
from lumina.execution.compose import ffmpeg
from lumina.execution.stages._shared import (
    Ctx,
    _plan_project,
    _voice_of,
    log,
)
from lumina.execution.stages.scenes import (
    _held,
)
from lumina.execution.stages.sequence import (
    line_for,
)
from lumina.queue import Queue

#: How loud made music sits under the voice. Lyria masters loud (about -12 LUFS against a
#: narrator's -17), so lower than an upload's 30%.
MADE_MUSIC_VOLUME = 0.2


async def music(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Music made for a video, set under it.

    Written from the kind of video and its look (`music.prompt_for`), stored as an audio
    asset and put in the project's mix as its music, looped and ducking under the voice. A
    creator's own music is kept unless this was asked for in its place (`replace`): music
    made with a story never covers a track someone chose.
    """
    if "channel_id" in payload:
        return await _studio_music(ctx, payload)
    project = await ctx.session.get(Project, uuid.UUID(str(payload["project_id"])))
    if project is None:
        return {"skipped": "gone"}
    current = (project.dub_audio or {}).get("music")
    if current and not payload.get("replace"):
        return {"skipped": "has music"}
    prompt = str(payload.get("prompt") or "")
    data = await music_mod.compose(prompt)
    asset = await ctx.assets.put_bytes(data, kind=AssetKind.AUDIO, mime="audio/mpeg")
    with tempfile.TemporaryDirectory(prefix="lumina-music-") as tmp:
        path = Path(tmp) / "music.mp3"
        path.write_bytes(data)
        duration = await ffmpeg.probe_duration_ms(path)
    asset.provenance = {**(asset.provenance or {}), "music": "lyria", "prompt": prompt}
    project.dub_audio = {
        **(project.dub_audio or {}),
        "music": {
            "asset_id": str(asset.id),
            "name": "Made for this video",
            "duration_ms": duration,
            "volume": MADE_MUSIC_VOLUME,
            "duck": True,
            "loop": True,
            "fade_out": True,
        },
    }
    log.info("stage.music", project=str(project.id), asset=str(asset.id), ms=duration)
    return {"asset_id": str(asset.id)}


#: Tracks a channel keeps from the Voice studio's Music, newest first.
STUDIO_KEPT = 30


async def _studio_music(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Music made in the Voice studio, for no video in particular: stored, and added to the
    channel's list of tracks (`identity["music"]`) for the studio to play and download."""
    channel = await ctx.session.get(Channel, uuid.UUID(str(payload["channel_id"])))
    if channel is None:
        return {"skipped": "gone"}
    prompt = str(payload.get("prompt") or "")
    data = await music_mod.compose(prompt)
    asset = await ctx.assets.put_bytes(data, kind=AssetKind.AUDIO, mime="audio/mpeg")
    with tempfile.TemporaryDirectory(prefix="lumina-music-") as tmp:
        path = Path(tmp) / "music.mp3"
        path.write_bytes(data)
        duration = await ffmpeg.probe_duration_ms(path)
    asset.provenance = {**(asset.provenance or {}), "music": "lyria", "prompt": prompt}
    made = {
        "asset_id": str(asset.id),
        "prompt": str(payload.get("asked") or prompt),
        "duration_ms": duration,
        "created_at": datetime.now(UTC).isoformat(),
        "job_id": str(payload.get("job_id") or ""),
    }
    kept = [m for m in (channel.identity or {}).get("music", []) if isinstance(m, dict)]
    channel.identity = {**(channel.identity or {}), "music": [made, *kept][:STUDIO_KEPT]}
    log.info("stage.studio_music", channel=str(channel.id), asset=str(asset.id), ms=duration)
    return {"asset_id": str(asset.id)}


async def speak_lines(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """A drawn video's narration, its light half: every line said and stored, then `voice`
    queued with the same ask to put them together in the render pool.

    The draft's hold stays on this job and is booked when it succeeds: the speech is what is
    paid for, and it is made here. The track is put together from it for nothing, and a retry
    of that half speaks nothing.
    """
    out = await _narrate(ctx, payload, dubtrack.Part.SPEAK)
    project_id = await ctx.session.scalar(
        select(PlanRow.project_id).where(PlanRow.id == uuid.UUID(str(payload["plan_id"])))
    )
    asked = {k: v for k, v in payload.items() if k != "job_id"}
    job = await Queue(ctx.session).enqueue(Stage.VOICE, asked, project=project_id)
    return {**out, "voice_job": str(job)}


async def voice(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """A drawn video's narration, its render half: put together from the lines `speak_lines`
    stored. Speaks nothing."""
    return await _narrate(ctx, payload, dubtrack.Part.BUILD)


async def _narrate(ctx: Ctx, payload: dict[str, Any], part: dubtrack.Part) -> dict[str, Any]:
    """Narrate the whole plan in one pass, then split per scene — the half `part` names.

    Two lanes arrive here from opposite directions, and the difference decides what happens
    when there is no real speech to write. Explainer and Recap generate every frame, so the
    video has no audio of its own and a silent track of the right length is the honest
    placeholder — compose muxes against its duration. Dub does have audio: the creator's. Its
    words are also a translation, not a script anyone authored, so what gets spoken is the
    line in the project's language rather than `script_line`.

    Spoken in the project's language, never the first caption track: that is what is burnt
    on ("Subtitled in"), and English subtitles on a Burmese dub must not make it English —
    `dubtrack` builds the editor's voice the same way.
    """
    scenes = (
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == uuid.UUID(payload["plan_id"]))
            .order_by(Scene.index)
        )
    ).all()
    if not scenes:
        raise ValueError("nothing to narrate")
    #: A speech allowance run out says so itself — `speak.SpeechBusyError`, worded for the creator.
    return await _voice(ctx, payload, scenes, part)


#: Said the same way wherever speech runs out. Defined in `domain.errors`.
VOICE_ALLOWANCE = errors.VOICE_ALLOWANCE


async def _voice(
    ctx: Ctx, payload: dict[str, Any], scenes: Any, part: dubtrack.Part
) -> dict[str, Any]:
    speaking_part = part is dubtrack.Part.SPEAK
    project = await ctx.session.get(Project, await _plan_project(ctx, scenes[0].plan_id))
    speaking = project.language if project is not None else payload.get("language", "en")
    heard = (project.source_language if project is not None else None) or speaking
    total_ms = sum(s.duration_ms for s in scenes)

    #: Spoken through `speak`'s engines, never the generation router: a dub is not one
    #: utterance — every line has to land at its own cue — and the router's job shape, one
    #: prompt and one clip, cannot express that.
    asset: Any | None = None
    #: An explainer is timed by its voice too: each shot lasts as long as its line is said.
    plan_row = await ctx.session.get(PlanRow, scenes[0].plan_id)
    explainer = ((plan_row.content if plan_row else None) or {}).get("tool") == "explainer"
    narrating = project is not None and (spec(project.recipe).timed_by_narration or explainer)

    if (
        narrating
        and project is not None
        and speak.can_speak(speaking)
        and (voice := _voice_of(project))
    ):
        #: The clock is made here. Every other lane arrives with timings already decided by
        #: the source; this one has none until the words have been said, so the durations come
        #: back with the audio and are written onto the scenes before anything downstream —
        #: captions, compose — asks how long the video is.
        #: From the per-line cache, at the creator's pace and level — see `dubtrack.narration`.
        if speaking_part:
            spoken = await dubtrack.say_narration(ctx.session, ctx.assets, project, scenes)
            return {"spoken": spoken}
        asset, spans = await dubtrack.narration(ctx.session, ctx.assets, project, scenes)
        at = 0
        for scene, span in zip(sorted(scenes, key=lambda s: s.index), spans, strict=True):
            scene.duration_ms = span
            scene.source_start_ms = None
            at += span
        for s in scenes:
            s.vo_asset_id = asset.id
        await ctx.session.flush()
        log.info("stage.voice.narrated", scenes=len(scenes), voice=voice, ms=at)
        return {"asset_id": str(asset.id), "duration_ms": at}

    keeps_footage = project is not None and spec(project.recipe).keeps_whole_source
    if (
        keeps_footage
        and project is not None
        and speak.can_speak(speaking)
        and (voice := _voice_of(project))
    ):
        #: One track per upload, in that upload's own time — never laid out against the
        #: edit. Compose cuts each clip's slice of its upload's track with the same in and
        #: out points as its picture, so trimming, cutting or reordering never needs the
        #: dub made again; only a newly joined video needs its lines spoken.
        by_upload: dict[uuid.UUID | None, list[Scene]] = {}
        for sc in scenes:
            by_upload.setdefault(sc.source_asset_id or project.source_asset_id, []).append(sc)
        made_any = False
        spoken = 0
        for upload, group in by_upload.items():
            cues = [
                speak.Cue(
                    text=line_for(sc, speaking, heard),
                    start_ms=sc.source_start_ms or 0,
                    duration_ms=sc.duration_ms,
                )
                for sc in group
            ]
            length = max((c.start_ms + c.duration_ms for c in cues), default=0)
            if upload is not None:
                footage = await ctx.session.get(Asset, upload)
                if footage is not None and footage.duration_ms:
                    length = max(length, footage.duration_ms)
            if speaking_part:
                spoken += await dubtrack.say(
                    ctx.session,
                    ctx.assets,
                    cues,
                    voice=voice,
                    language=speaking,
                    fill=dubtrack.fills(project),
                )
                continue
            dub_asset, made = await dubtrack.build(
                ctx.session,
                ctx.assets,
                cues,
                voice=voice,
                language=speaking,
                total_ms=length,
                fill=dubtrack.fills(project),
            )
            made_any = made_any or made
            for sc in group:
                sc.vo_asset_id = dub_asset.id
        log.info(
            "stage.voice.spoken",
            scenes=len(scenes),
            uploads=len(by_upload),
            voice=voice,
            language=speaking,
            synthesized=made_any,
            part=part.value,
        )
        return {"spoken": spoken} if speaking_part else {"tracks": len(by_upload)}

    if speak.can_speak(speaking) and (voice := _voice_of(project)):
        cues = [
            speak.Cue(
                text=line_for(s, speaking, heard),
                start_ms=s.source_start_ms if s.source_start_ms is not None else at,
                duration_ms=s.duration_ms,
            )
            for s, at in zip(scenes, _laid_end_to_end(scenes), strict=True)
        ]
        if speaking_part:
            spoken = await dubtrack.say(
                ctx.session,
                ctx.assets,
                cues,
                voice=voice,
                language=speaking,
                fill=project is not None and dubtrack.fills(project),
            )
            return {"spoken": spoken}
        #: The same track the creator auditioned, if they auditioned this voice on these
        #: lines. Speech is quota'd per request and a dub is one request per line, so
        #: re-synthesizing here spent a second full allowance to produce audio we already had
        #: — the difference between dubbing two videos a day and dubbing one.
        asset, made = await dubtrack.build(
            ctx.session,
            ctx.assets,
            cues,
            voice=voice,
            language=speaking,
            total_ms=await _track_length(ctx, project, cues),
            fill=project is not None and dubtrack.fills(project),
        )
        log.info(
            "stage.voice.spoken",
            scenes=len(scenes),
            voice=voice,
            language=speaking,
            synthesized=made,
        )
    elif speaking_part:
        #: No engine here speaks this language, or the project has no voice. Nothing is
        #: spoken, so nothing is paid for: the narration held at approval goes back. Settled
        #: as a success, it charged for a voice-over nobody heard.
        if (hold := await _held(ctx, payload)) is not None:
            await ctx.ledger.refund(hold, "nothing_voiced")
        return {"spoken": 0}
    else:
        #: The half that speaks found nothing it could say, so there is nothing to put
        #: together.
        asset = None

    if asset is None:
        # No adapter can say these words yet. A lane that kept the creator's footage still has
        # the creator's audio on it, and laying silence over that would take away a working
        # video to stand in for one we cannot make: leave `vo_asset_id` unset and compose
        # copies the original track through.
        if project is not None and spec(project.recipe).keeps_whole_source:
            log.info("stage.voice.kept_source", scenes=len(scenes), language=speaking)
            return {"asset_id": None, "kept_source_audio": True}
        with tempfile.TemporaryDirectory(prefix="lumina-voice-") as tmp:
            track = await ffmpeg.silence(Path(tmp) / "vo.m4a", total_ms)
            asset = await ctx.assets.put_path(
                track, kind=AssetKind.AUDIO, mime="audio/mp4", duration_ms=total_ms
            )

    for s in scenes:
        s.vo_asset_id = asset.id
    log.info("stage.voice", scenes=len(scenes), asset=asset.storage_key)
    return {"asset_id": str(asset.id)}


def _laid_end_to_end(scenes: Sequence[Scene]) -> list[int]:
    """Where each scene starts when they are simply concatenated.

    The fallback for a scene with no timestamp of its own. A lane that keeps the whole source
    has `source_start_ms` on every scene and never reaches this; one that does not has no
    original clock to sync to, so the only meaningful position is "after the one before".
    """
    at, out = 0, []
    for scene in scenes:
        out.append(at)
        at += scene.duration_ms
    return out


async def _track_length(ctx: Ctx, project: Project | None, cues: Sequence[speak.Cue]) -> int:
    """How long the narration track has to be.

    As long as the video, on a lane that keeps the video. Not the sum of the line durations,
    and not the last line's end either — `stitch` passes `-shortest`, so a narration track
    that stops when the talking stops *truncates the picture there*. An eight-second video
    whose last line ended at 5.8s came back 5.8 seconds long, missing its final shot, with
    nothing in the logs to say why.

    Falling back to the last cue's end covers a lane with no source to measure, where the
    lines are the only clock there is.
    """
    longest = max((c.start_ms + c.duration_ms for c in cues), default=0)
    if project is not None and project.source_asset_id is not None:
        source = await ctx.session.get(Asset, project.source_asset_id)
        if source is not None and source.duration_ms:
            return max(longest, source.duration_ms)
    return longest
