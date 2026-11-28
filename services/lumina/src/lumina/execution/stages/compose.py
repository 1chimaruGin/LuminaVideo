"""The compose stage: the export put together with ffmpeg, and its overlays."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select

from lumina.db.models import Asset, Channel, LedgerEntry, Project, Render, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain import sequence as edit
from lumina.domain.assets import BACKGROUND, AssetKind
from lumina.domain.ledger import EntryKind
from lumina.domain.recipes import spec
from lumina.execution import dubtrack, speak
from lumina.execution.compose import captions as captions_mod
from lumina.execution.compose import export_plan, ffmpeg
from lumina.execution.compose import stickers as stickers_mod
from lumina.execution.stages._shared import (
    ENCODE_PROGRESS,
    PREPARE_PROGRESS,
    Ctx,
    _plan_project,
    _progress,
    export_size,
    log,
)
from lumina.intelligence.languages import detect


async def compose(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Assemble the scenes into one deliverable.

    This is where most videos are actually made: stills plus programmatic motion, at roughly
    one percent of the cost of premium video generation. Every scene becomes a Ken Burns
    clip, the clips are concatenated, and the narration is muxed over the result.

    Zoom direction alternates between scenes. A sequence of identical pushes reads as a
    slideshow with an effect stuck on, which is the tell of an auto-generated video.
    """
    aspect = payload.get("aspect", "9:16")
    #: The picture made in the creator's browser: everything below runs as it would, but the
    #: sound alone is mixed here, and the rest is described (`export_plan`).
    browser = payload.get("target") == "browser"
    #: Where the creator put the picture in this shape, as it was when they asked for the
    #: render — a snapshot taken by the API, so dragging the preview while this job waits in
    #: the queue cannot change a render already requested. Applies to the creator's footage
    #: only; a generated still has its own motion and no crop to choose.
    framing = ffmpeg.Framing.of(payload.get("framing"))

    scenes = (
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == uuid.UUID(payload["plan_id"]))
            .order_by(Scene.index)
        )
    ).all()
    if not scenes:
        raise ValueError("nothing to compose")
    #: The captions are drawn; this is the rest. Said at once so the number does not sit at
    #: the captions' end while the footage is fetched and cut.
    if (
        prepare := _progress(payload.get("render_id"), PREPARE_PROGRESS, PREPARE_PROGRESS)
    ) is not None:
        await prepare(0)
    #: Kept whole: `scenes` is emptied below once the footage is laid out, and the dub tracks
    #: still have to be found on it.
    all_scenes = list(scenes)

    # The lanes that keep the creator's footage cut from it; the lanes that generate frames
    # animate stills. Which one applies is a property of the project, not a branch on the
    # recipe name — a scene either points into a source video or it does not.
    project = await ctx.session.get(Project, (await _plan_project(ctx, scenes[0].plan_id)))
    source_id = project.source_asset_id if project is not None else None
    #: The size the captions were drawn at (`stages.captions` asks the same question).
    size = (
        await export_size(ctx.session, project, aspect, payload.get("resolution"))
        or ffmpeg.ASPECTS["9:16"]
    )
    #: What the finished video is encoded at: the creator's choice, as a bitrate for its size.
    bitrate = ffmpeg.bitrate_for(
        size, ffmpeg.Quality(payload.get("quality") or ffmpeg.Quality.RECOMMENDED)
    )

    with tempfile.TemporaryDirectory(prefix="lumina-compose-") as tmp:
        work = Path(tmp)
        #: The pictures the creator put in the side panels and behind the footage, fetched once
        #: for every piece that is framed. Named with no extension: ffmpeg tells a PNG from a
        #: JPEG by its bytes.
        if wanted := framing.pictures():
            picture_files: dict[str, Path] = {}
            for at, picture_id in wanted.items():
                picture_files[at] = work / f"picture-{at}"
                await ctx.assets.save_to(uuid.UUID(picture_id), picture_files[at])
            framing = framing.with_files(
                top=picture_files.get("top"),
                bottom=picture_files.get("bottom"),
                background=picture_files.get("background"),
            )
        clips: list[Path] = []
        #: An edited video's picture, cut in the final pass; its sound is then `clips`.
        pieces: list[ffmpeg.Piece] = []
        #: The same footage, described for a browser to cut (`export_plan`).
        described: list[export_plan.PlanPiece] = []

        #: Fetched when some scene points into it — or when the whole lane is *about* the
        #: footage. Narrate's scenes carry no source timestamps at all (its clock comes from
        #: the narration), so the "does anything point into it" test alone left the bed
        #: unfetched and the lane with nothing to draw.
        narrated = project is not None and spec(project.recipe).timed_by_narration
        #: A video Generate made: its pictures drawn, its words spoken over them end to end.
        generated = project is not None and spec(project.recipe).draws
        #: How its scenes move and meet — Preview's Timing: `camera` push or still,
        #: `transition` cut or fade. Read off the plan, set there by the creator.
        plan_row = await ctx.session.get(PlanRow, uuid.UUID(str(payload["plan_id"])))
        motion = dict(((plan_row.content if plan_row else None) or {}).get("motion") or {})
        source: Path | None = None
        if source_id is not None and (
            narrated or any(s.source_start_ms is not None for s in scenes)
        ):
            source = work / "source.mp4"
            await ctx.assets.save_to(source_id, source)
        #: Regions of the footage to blur, measured against the footage itself: they are
        #: placed on the source picture, so the chain needs its real size in pixels.
        blurs = [
            b
            for b in (ffmpeg.Blur.of(r) for r in (payload.get("blurs") or {}).get("regions", []))
            if b is not None
        ]
        probes: dict[Path, ffmpeg.Probe] = {}

        async def probed(path: Path) -> ffmpeg.Probe:
            if path not in probes:
                probes[path] = await ffmpeg.probe(path)
            return probes[path]

        def blurs_on(asset: uuid.UUID) -> tuple[ffmpeg.Blur, ...]:
            """The regions placed on one upload, in its own time — for the description."""
            return tuple(b for b in blurs if (b.asset_id or str(source_id)) == str(asset))

        async def unblur(path: Path, asset: uuid.UUID | None, offset_ms: int = 0) -> str:
            """The blur chain for a stretch of one upload starting at `offset_ms` — only the
            regions placed on that upload, measured against its own picture."""
            mine = [b for b in blurs if (b.asset_id or str(source_id)) == str(asset)]
            if not mine:
                return ""
            p = await probed(path)
            if not (p.width and p.height):
                return ""
            return ffmpeg.blur_chain(mine, p.width, p.height, offset_ms=offset_ms)

        # The footage, through the project's edit: the whole video for Subtitle and Dub until
        # someone cuts it, the chosen moments for Clip. Never the captioned scenes' own spans —
        # on Subtitle that made a sixty-second video with two cues come out five seconds long,
        # holding only the two moments that happened to have captions.
        whole = project is not None and spec(project.recipe).plays_edit and source is not None
        #: Reframing folded into the caption pass for the lane that keeps the whole video.
        #:
        #: This used to call `cut` first — a full re-encode of the entire video to scale and
        #: crop it — and then re-encode all of it again to burn the captions on. Two passes
        #: over a three-minute file, the second undoing none of the first, and a generation of
        #: lossy quality given away in between. The scale and crop are a filter; they belong
        #: in the graph that is already running.
        reframe = ""
        #: Narration is read off the scenes, and the whole-source path empties them below, so
        #: the answer is taken before they go. Keeping every *frame* and keeping the original
        #: *sound* are two different things and only Subtitle wants both: a dub keeps the
        #: picture precisely so it can replace what is heard over it. Reading this after the
        #: blanking silently discarded the dubbed track — the video came back in its original
        #: voice, which is the one outcome that lane exists to prevent.
        #:
        #: Only on a lane that speaks. A Subtitle project can carry a voice — it was a dub
        #: until the creator removed it (`switch_lane`) — and its lines keep that voice so
        #: adding it back costs nothing; its export must still be the original sound.
        speaks = project is None or spec(project.recipe).speaks
        narration = next((s.vo_asset_id for s in scenes if s.vo_asset_id), None) if speaks else None
        #: Where a dub speaks, per upload, in that upload's own time. The creator's sound
        #: stays everywhere else — music, the room, a line left untranslated — and is
        #: silenced only under the voice that replaces it, exactly as the editor plays it.
        #: The creator's choice (`api.schemas.DubAudio`), snapshotted into the render: the
        #: original kept under the voice or muted throughout, and faded or switched.
        mix = payload.get("dub_audio") or {}
        fade_ms = ffmpeg.DUB_FADE_MS if mix.get("fade", True) is not False else 0
        original_volume = min(2.0, max(0.0, float(mix.get("volume", 1.0))))
        is_dub = project is not None and spec(project.recipe).voiced_on_request
        spoken: dict[uuid.UUID | None, list[tuple[int, int]]] = {}
        if is_dub:
            spans: dict[uuid.UUID | None, list[tuple[int, int]]] = {}
            for sc in all_scenes:
                if sc.vo_asset_id is not None and sc.source_start_ms is not None:
                    spans.setdefault(sc.source_asset_id or source_id, []).append(
                        (sc.source_start_ms, sc.source_start_ms + sc.duration_ms)
                    )
            spoken = {k: ffmpeg.spoken_windows(v) for k, v in spans.items()}
        #: Muted throughout (None), muted under each line (the windows), or left alone — no
        #: windows, so nothing is silenced and the voice is laid over the original as it is.
        original = mix.get("original", "kept")
        dub_windows: dict[uuid.UUID | None, list[tuple[int, int]]] | None = None
        if is_dub and original != "off":
            dub_windows = {} if original == "kept" else spoken
        #: The uploads whose voices were taken out (`speaking.keep_background`), and that
        #: track, when the creator keeps the original that way: each clip's sound is then cut
        #: from it, nothing silenced under the voice. An upload with none — joined after the
        #: voice was made, or on a server without the model — is muted under each line as
        #: before (`dub_windows`): the one fallback, so a dub never plays its original voices.
        backgrounds: dict[uuid.UUID, uuid.UUID] = {}
        if is_dub and original == "background":
            for upload in {sc.source_asset_id or source_id for sc in all_scenes}:
                row = await ctx.session.get(Asset, upload) if upload is not None else None
                kept = (row.provenance or {}).get(BACKGROUND) if row is not None else None
                if kept and upload is not None:
                    backgrounds[upload] = uuid.UUID(str(kept))
        #: Where the voice speaks in the *finished* video, and how long that is — what music
        #: dips under and is cut to. Set once the edit is known, below.
        edit_windows: list[tuple[int, int]] = []
        edit_ms = 0
        if narrated or generated:
            #: A narration is laid end to end and *is* the video's length: each line spoken in
            #: its own span, the breath after it the only quiet.
            for sc in sorted(all_scenes, key=lambda x: x.index):
                spoken_ms = max(0, sc.duration_ms - dubtrack.NARRATION_GAP_MS)
                edit_windows.append((edit_ms, edit_ms + spoken_ms))
                edit_ms += sc.duration_ms
            edit_windows = ffmpeg.spoken_windows(edit_windows)

        #: The lane where the script decides the length. The footage is a bed rather than the
        #: subject: looped if the script outruns it, cut short if it does not. The scenes are
        #: emptied for the same reason the whole-source lane empties them — there is one clip,
        #: not one per line — but the reason differs, so the two paths stay separate.
        #: A bed is the *fallback*, not the design.
        #:
        #: Real faceless video changes visual every three to six seconds, so a narrated video
        #: is normally a sequence: one picture per beat, each held for as long as its line
        #: takes to say. Looping a single clip under the whole thing is right for exactly one
        #: genre — narration over gameplay — and reads as low effort everywhere else. So the
        #: bed runs only when the creator gave nothing to cut to.
        if narrated and not any(s.preview_asset_id or s.final_asset_id for s in scenes):
            if source is None:
                raise ValueError("nothing to narrate over")
            spoken_ms = sum(s.duration_ms for s in scenes)
            clips.append(
                await ffmpeg.bed(
                    source,
                    work / "bed.mp4",
                    ms=spoken_ms,
                    size=size,
                    framing=framing,
                    pre=await unblur(source, source_id),
                )
            )
            scenes = []
        elif whole and source is not None:
            #: The edit, as it was when the render was asked for.
            stored = payload.get("sequence")
            if stored is None and project is not None:
                stored = project.sequence
            length = (await probed(source)).duration_ms
            cut = edit.Sequence.of(stored, source_id, length)
            #: The spoken windows carried through the edit: each clip's share of its upload's
            #: windows, moved to where that clip plays.
            for piece in cut.clips:
                for a, b in spoken.get(piece.asset_id, []):
                    lo, hi = max(a, piece.in_ms), min(b, piece.out_ms)
                    if hi > lo:
                        edit_windows.append(
                            (edit_ms + lo - piece.in_ms, edit_ms + hi - piece.in_ms)
                        )
                edit_ms += piece.out_ms - piece.in_ms
            edit_windows = ffmpeg.spoken_windows(edit_windows)
            #: Untouched, but its sound is another track: taken as one piece, so it is cut
            #: from that track as any piece of an edit is (`ffmpeg.cut_sound`).
            if cut.is_whole(source_id, length) and source_id not in backgrounds:
                # Untouched: one pass, the reframe folded into the caption graph.
                clips.append(source)
                reframe = ffmpeg.place(size, framing, await unblur(source, source_id))
                if source_id is not None:
                    described.append(
                        export_plan.PlanPiece(source_id, 0, length, blurs_on(source_id))
                    )
            else:
                #: Each clip cut from its own upload — trimmed, framed and blurred — and the
                #: pieces joined. Uploads are fetched once however many clips use them.
                files: dict[uuid.UUID, Path] = {source_id: source} if source_id else {}
                #: Which uploads have a dub, and its track: one per upload, in that upload's
                #: own time (see `voice`), so each clip takes the matching slice of it.
                #: None on a lane that does not speak, whatever voice its lines still carry.
                dub_of: dict[uuid.UUID, uuid.UUID] = {}
                for sc in all_scenes if speaks else []:
                    upload = sc.source_asset_id or source_id
                    if sc.vo_asset_id is not None and upload is not None:
                        dub_of.setdefault(upload, sc.vo_asset_id)
                dubbed: dict[uuid.UUID, Path | None] = dict.fromkeys(dub_of)
                #: Each upload's voiceless sound, fetched once however many clips use it.
                kept_sound: dict[uuid.UUID, Path] = {}
                #: Each piece's picture is cut in the final pass, not encoded here and again
                #: there (`ffmpeg.Piece`); only its sound is cut now, which is quick. Not for
                #: an edit of many pieces, which would hold them all open at once
                #: (`ffmpeg.JOIN_MAX_PIECES`): those are encoded one by one, then joined.
                #: A browser's export never encodes a piece here: only its sound is cut.
                one_pass = browser or len(cut.clips) <= ffmpeg.JOIN_MAX_PIECES
                for i, piece in enumerate(cut.clips):
                    path = files.get(piece.asset_id)
                    if path is None:
                        path = work / f"upload-{len(files)}.mp4"
                        await ctx.assets.save_to(piece.asset_id, path)
                        files[piece.asset_id] = path
                    #: A dub's voice for this upload, cut at the same points as the picture.
                    voice_track = dubbed.get(piece.asset_id)
                    if piece.asset_id in dubbed and voice_track is None:
                        voice_track = work / f"dub-{len(files)}-{i}.wav"
                        await ctx.assets.save_to(dub_of[piece.asset_id], voice_track)
                        dubbed[piece.asset_id] = voice_track
                    pre = await unblur(path, piece.asset_id, piece.in_ms)
                    silent = not (await probed(path)).has_audio
                    under = dub_windows.get(piece.asset_id, []) if dub_windows is not None else None
                    background = kept_sound.get(piece.asset_id)
                    if background is None and piece.asset_id in backgrounds:
                        background = work / f"background-{len(kept_sound)}.m4a"
                        await ctx.assets.save_to(backgrounds[piece.asset_id], background)
                        kept_sound[piece.asset_id] = background
                    if not one_pass:
                        clips.append(
                            await ffmpeg.cut(
                                path,
                                work / f"seq-{i:03d}.mp4",
                                start_ms=piece.in_ms,
                                end_ms=piece.out_ms,
                                size=size,
                                framing=framing,
                                pre=pre,
                                silent=silent,
                                audio=voice_track,
                                keep_under=under,
                                fade_ms=fade_ms,
                                volume=original_volume,
                                background=background,
                            )
                        )
                        continue
                    pieces.append(
                        ffmpeg.Piece(
                            path=path,
                            start_ms=piece.in_ms,
                            end_ms=piece.out_ms,
                            chain=ffmpeg.place(size, framing, pre),
                        )
                    )
                    described.append(
                        export_plan.PlanPiece(
                            piece.asset_id,
                            piece.in_ms,
                            piece.out_ms,
                            blurs_on(piece.asset_id),
                        )
                    )
                    clips.append(
                        await ffmpeg.cut_sound(
                            path,
                            work / f"seq-{i:03d}.wav",
                            start_ms=piece.in_ms,
                            end_ms=piece.out_ms,
                            silent=silent,
                            audio=voice_track,
                            keep_under=under,
                            fade_ms=fade_ms,
                            volume=original_volume,
                            background=background,
                        )
                    )
                #: The clips carry their own sound now — the dub cut with each one, or the
                #: upload's own — so nothing is laid over the joined video afterwards.
                narration = None
            scenes = []

        #: A narrated video's pictures are framed and blurred once the creator does either —
        #: the shape's framing set, or a region placed. Until then they keep the look they
        #: always had: covering the frame, with a slow Ken Burns move. Regions are on the
        #: picture showing, timed on the narration's clock, so each line's picture takes the
        #: ones live while it is on screen.
        picture_blurs = [b for b in blurs if b.asset_id in (None, str(source_id))]
        framed_pictures = narrated and (payload.get("framing") is not None or bool(picture_blurs))
        line_at = 0
        for i, scene in enumerate(scenes):
            starts_at, line_at = line_at, line_at + scene.duration_ms
            if source is not None and scene.source_start_ms is not None:
                # Cut and reframe. Re-encoded rather than stream-copied because a copy can
                # only cut on a keyframe, which moves the real start by seconds — fatal when
                # the whole point is that the first line lands immediately.
                clips.append(
                    await ffmpeg.cut(
                        source,
                        work / f"clip-{i:03d}.mp4",
                        start_ms=scene.source_start_ms,
                        end_ms=scene.source_start_ms + scene.duration_ms,
                        size=size,
                        framing=framing,
                        pre=await unblur(source, source_id, scene.source_start_ms),
                    )
                )
                continue

            asset_id = scene.final_asset_id or scene.preview_asset_id
            if asset_id is None:
                raise ValueError(f"scene {scene.index} has no picture to compose")

            #: A beat's picture may be a clip the creator uploaded rather than a still.
            #:
            #: Ken Burns takes a frame, so a video handed to it would be decoded as a single
            #: image — the first frame, held silently for the whole beat. Cut to length and
            #: looped if the beat outlasts it, which is what `bed` already does. A clip a
            #: provider made at a video tier moves for the same reason and is cut the same way.
            picture = await ctx.session.get(Asset, asset_id)
            moving = picture is not None and picture.kind in (
                AssetKind.VIDEO.value,
                AssetKind.CLIP.value,
            )
            if framed_pictures:
                shown = work / (f"shot-{i:03d}.mp4" if moving else f"frame-{i:03d}.png")
                await ctx.assets.save_to(asset_id, shown)
                p = await probed(shown)
                placed_as = (
                    framing
                    if payload.get("framing") is not None
                    else ffmpeg.Framing(zoom=ffmpeg.fill_zoom(p.width, p.height, size))
                )
                pre = (
                    ffmpeg.blur_chain(picture_blurs, p.width, p.height, offset_ms=starts_at)
                    if picture_blurs and p.width and p.height
                    else ""
                )
                make = ffmpeg.bed if moving else ffmpeg.held
                clips.append(
                    await make(
                        shown,
                        work / f"clip-{i:03d}.mp4",
                        ms=scene.duration_ms,
                        size=size,
                        framing=placed_as,
                        pre=pre,
                    )
                )
                continue
            if moving:
                shot = work / f"shot-{i:03d}.mp4"
                await ctx.assets.save_to(asset_id, shot)
                clips.append(
                    await ffmpeg.shot(
                        shot, work / f"clip-{i:03d}.mp4", ms=scene.duration_ms, size=size
                    )
                )
                continue

            frame = work / f"frame-{i:03d}.png"
            await ctx.assets.save_to(asset_id, frame)
            if motion.get("camera") == "still":
                p = await probed(frame)
                clips.append(
                    await ffmpeg.held(
                        frame,
                        work / f"clip-{i:03d}.mp4",
                        ms=scene.duration_ms,
                        size=size,
                        framing=ffmpeg.Framing(zoom=ffmpeg.fill_zoom(p.width, p.height, size)),
                    )
                )
                continue
            clips.append(
                await ffmpeg.ken_burns(
                    frame,
                    work / f"clip-{i:03d}.mp4",
                    ms=scene.duration_ms,
                    size=size,
                    zoom_in=i % 2 == 0,
                )
            )

        if motion.get("transition") == "fade" and len(clips) > 1:
            clips = [
                await ffmpeg.fade_edges(
                    c, work / f"fade-{i:03d}.mp4", ms=await ffmpeg.probe_duration_ms(c)
                )
                for i, c in enumerate(clips)
            ]

        audio: Path | None = None
        if narration is not None:
            audio = work / "narration.m4a"
            await ctx.assets.save_to(narration, audio)
        mark = await _watermark(ctx, project, work)
        #: How long the finished video runs, measured off the clips rather than added up from
        #: the plan: the timed tracks are padded to it so nothing lingers past its window.
        span_ms = sum([await ffmpeg.probe_duration_ms(c) for c in clips])
        placed = _stickers(payload, aspect, span_ms)
        #: Drawn here either way: a browser's export is handed the same stills to lay over its
        #: picture as the overlay below would burn in.
        layers = await _text_track(payload, project, work, size, aspect, span_ms)
        overlay = (
            None
            if browser
            else await _caption_overlay(
                ctx,
                payload,
                work,
                size,
                reframe,
                mark,
                layers,
                span_ms,
                placed,
                video=ffmpeg.JOINED if pieces else "0:v",
            )
        )
        #: Only over the whole, untouched upload — an edited video's clips already carry
        #: their sound, mixed as each was cut — and only when there is a sound to keep.
        keep_under = (
            dub_windows.get(source_id, [])
            if dub_windows is not None
            and audio is not None
            and len(clips) == 1
            and clips[0] == source
            and (await probed(source)).has_audio
            else None
        )
        #: The creator's own voice-overs, on a video that plays its footage — subtitled, or a
        #: dub, whose voice is already in each piece's sound: one track in the finished video's
        #: time, laid over that sound — turned down to `under_voiceover` of its level under
        #: each piece, the dub's voice with it, rather than silenced — and the music dipping
        #: under them as under any voice. Not a narration (`audio` is its voice throughout).
        floor = 0.0
        voiceovers = mix.get("voiceovers") or []
        holds: list[ffmpeg.Hold] = []
        if audio is None and voiceovers and project is not None and spec(project.recipe).plays_edit:
            #: A piece that freezes the picture is heard in its hold, made last (`with_holds`);
            #: the rest are heard over the video as it plays.
            holds = await _holds(ctx, [p for p in voiceovers if p.get("freeze")], work)
            flowing = [p for p in voiceovers if not p.get("freeze")]
            made = await _voiceover_track(ctx, flowing, work, span_ms) if flowing else None
            if made is not None:
                audio, said = made
                own_sound = (
                    not (clips == [source] and source is not None)
                    or (await probed(source)).has_audio
                )
                keep_under = said if own_sound else None
                floor = min(1.0, max(0.0, float(mix.get("under_voiceover", 0.2))))
                edit_windows = ffmpeg.spoken_windows([*edit_windows, *said])
        #: Music, when the creator added some — on any lane: under a dub or a narration, or
        #: under a subtitled video's or a clip's own sound. Snapshotted with the render like
        #: everything else in `dub_audio`, wherever the finished video's length is known; it
        #: dips only where a voice speaks, so with none it plays at its level throughout.
        bed: ffmpeg.MusicBed | None = None
        music = mix.get("music") or None
        if music and edit_ms > 0:
            track = work / "music"
            await ctx.assets.save_to(uuid.UUID(str(music["asset_id"])), track)
            bed = ffmpeg.MusicBed(
                path=track,
                total_ms=edit_ms,
                volume=min(1.0, max(0.0, float(music.get("volume", 0.3)))),
                duck=music.get("duck", True) is not False,
                loop=music.get("loop", True) is not False,
                fade_out=music.get("fade_out", True) is not False,
                windows=tuple(edit_windows),
                start_ms=max(0, int(music.get("start_ms") or 0)),
                in_ms=max(0, int(music.get("in_ms") or 0)),
                end_ms=None if music.get("end_ms") is None else int(music["end_ms"]),
            )
            #: Trimmed to nothing, or moved past the end: no music, rather than an empty input.
            if bed.span[1] - bed.span[0] <= 0:
                bed = None
        #: Cut clips always carry a track, silent if their upload had none.
        has_sound = (
            not (clips == [source] and source is not None) or (await probed(source)).has_audio
        )
        #: The untouched upload's own sound at the creator's level, where no voice goes over
        #: it. Cut clips were leveled as each was cut (`ffmpeg.cut`), so not twice.
        level = original_volume if clips == [source] and source is not None else 1.0
        if browser:
            sound = (
                await ffmpeg.stitch(
                    clips,
                    audio,
                    work / "sound.m4a",
                    work,
                    keep_under=keep_under,
                    fade_ms=fade_ms,
                    volume=level,
                    floor=floor,
                    music=bed,
                    has_sound=has_sound,
                    level=level,
                    total_ms=span_ms,
                    sound_only=True,
                )
                if has_sound or audio is not None or bed is not None
                else None
            )
            if holds:
                #: The holds' voices are the sound there, so there is one even if not before.
                sound = await ffmpeg.with_holds(
                    sound or await ffmpeg.silence(work / "quiet.wav", span_ms),
                    work / "sound-held.m4a",
                    holds,
                    total_ms=span_ms,
                    sound_only=True,
                )
            return await _describe(
                ctx,
                payload,
                work,
                project=project,
                size=size,
                bitrate=bitrate,
                framing=framing,
                pieces=described,
                span_ms=span_ms,
                mark=mark,
                layers=layers or [],
                placed=placed,
                sound=sound,
                holds=ffmpeg.holds_placed(holds, span_ms),
            )
        out = await ffmpeg.stitch(
            clips,
            audio,
            work / "out.mp4",
            work,
            captions=overlay,
            keep_under=keep_under,
            fade_ms=fade_ms,
            #: The original's level under a voice laid over it: the creator's, on the untouched
            #: upload; already applied to each cut clip as it was cut, so not again.
            volume=level,
            floor=floor,
            music=bed,
            has_sound=has_sound,
            level=level,
            #: The final encode is most of the render's time, so most of its progress bar.
            total_ms=span_ms,
            on_progress=_progress(payload.get("render_id"), *ENCODE_PROGRESS),
            pieces=pieces or None,
            bitrate=bitrate,
        )
        #: Last, over the finished picture: each freeze stops it, captions and all.
        out = await ffmpeg.with_holds(
            out, work / "held.mp4", holds, total_ms=span_ms, bitrate=bitrate
        )
        duration = await ffmpeg.probe_duration_ms(out)
        asset = await ctx.assets.put_path(
            out,
            kind=AssetKind.VIDEO,
            mime="video/mp4",
            duration_ms=duration,
            width=size.w,
            height=size.h,
        )

    # Close out the delivery this render was started for. Done here rather than by the worker
    # so the row and the asset it points at commit together — a render marked ready whose
    # asset id is still null is a download button that 404s.
    render_id = payload.get("render_id")
    if render_id:
        render = await ctx.session.get(Render, uuid.UUID(str(render_id)))
        if render is not None:
            render.asset_id = asset.id
            render.status = "ready"
            render.progress = 100

    #: Every scene the plan had — `scenes` is emptied once the footage is laid out through the
    #: edit, and a render of thirty captioned lines reported "0 scenes".
    log.info("stage.compose", scenes=len(all_scenes), ms=duration, asset=asset.storage_key)
    return {
        "asset_id": str(asset.id),
        "storage_key": asset.storage_key,
        "scenes": len(all_scenes),
        "duration_ms": duration,
        "aspect": aspect,
    }


async def _describe(
    ctx: Ctx,
    payload: dict[str, Any],
    work: Path,
    *,
    project: Project | None,
    size: ffmpeg.Size,
    bitrate: int,
    framing: ffmpeg.Framing,
    pieces: list[export_plan.PlanPiece],
    span_ms: int,
    mark: Path | None,
    layers: list[captions_mod.CaptionState],
    placed: list[stickers_mod.Placed],
    sound: Path | None,
    holds: list[ffmpeg.Hold] | None = None,
) -> dict[str, Any]:
    """A browser's export, written instead of made: its sound and its mark stored, and the
    rest described on the render (`export_plan.ExportPlan`) for the browser to draw.

    Only footage is described: the API sends nothing else here (a narration's or a generated
    video's pictures are made on the server), so a render that arrives with no pieces is a bug.
    """
    if not pieces:
        raise ValueError("only an export of footage is made in a browser")
    sound_id: uuid.UUID | None = None
    if sound is not None:
        stored = await ctx.assets.put_path(
            sound,
            kind=AssetKind.AUDIO,
            mime="audio/mp4",
            duration_ms=await ffmpeg.probe_duration_ms(sound),
        )
        sound_id = stored.id
    corner: export_plan.Mark | None = None
    if mark is not None:
        image = await ctx.assets.put_path(mark, kind=AssetKind.IMAGE, mime="image/png")
        corner = export_plan.mark_box(size, image.id, ours=mark.name == ffmpeg.MARK_FILE)
    ids = payload.get("caption_asset_ids") or []
    windows = payload.get("caption_windows") or []
    stops = tuple(export_plan.PlanHold(h.at_ms, h.ms) for h in holds or [])
    plan = export_plan.ExportPlan(
        width=size.w,
        height=size.h,
        fps=ffmpeg.FPS,
        bitrate=bitrate,
        duration_ms=span_ms + sum(h.ms for h in stops),
        holds=stops,
        framing=framing,
        pieces=tuple(pieces),
        captions=tuple(
            export_plan.TimedImage(uuid.UUID(str(a)), int(start), int(end))
            for a, (start, end) in zip(ids, windows, strict=True)
        ),
        sound_asset_id=sound_id,
        mark=corner,
        layers=tuple(
            [
                export_plan.TimedImage(
                    (
                        await ctx.assets.put_path(state.png, kind=AssetKind.IMAGE, mime="image/png")
                    ).id,
                    state.start_ms,
                    state.end_ms,
                )
                for state in layers
            ]
        ),
        stickers=tuple([await _described_sticker(ctx, p, size) for p in placed]),
        #: Only over captions, as the overlay lays it (`captions.overlay_filter`).
        cover=ffmpeg.Blur.of(payload.get("cover")) if ids else None,
    )
    render_id = payload.get("render_id")
    if render_id:
        render = await ctx.session.get(Render, uuid.UUID(str(render_id)))
        if render is not None:
            render.plan = plan.to_json()
            render.status = "described"
            render.progress = None
    log.info(
        "stage.compose.described",
        project=str(project.id) if project is not None else None,
        pieces=len(pieces),
        captions=len(plan.captions),
        unsupported=list(plan.unsupported),
    )
    return {
        "described": True,
        "pieces": len(pieces),
        "duration_ms": plan.duration_ms,
        "aspect": payload.get("aspect", "9:16"),
    }


async def _described_sticker(
    ctx: Ctx, placed: stickers_mod.Placed, size: ffmpeg.Size
) -> export_plan.PlanSticker:
    """A sticker for a browser to lay over its picture: its file stored, and its place worked
    out as `stickers.Placed.chain` works it out for ffmpeg."""
    sticker = placed.sticker
    stored = await ctx.assets.put_path(
        sticker.path,
        kind=AssetKind.VIDEO if sticker.animated else AssetKind.IMAGE,
        mime="video/webm" if sticker.path.suffix == ".webm" else "image/png",
    )
    w, h = placed.drawn(size)
    return export_plan.PlanSticker(
        asset_id=stored.id,
        crop=sticker.box,
        x=round(placed.x * size.w - w / 2),
        y=round(placed.y * size.h - h / 2),
        w=w,
        h=h,
        start_ms=placed.start_ms,
        end_ms=placed.end_ms,
        loop=placed.loop,
        animated=sticker.animated,
    )


async def _has_purchased(ctx: Ctx, user_id: uuid.UUID) -> bool:
    """Whether this account has ever bought credits — a grant with reason `purchase`."""
    found = await ctx.session.scalar(
        select(LedgerEntry.id).where(
            LedgerEntry.user_id == user_id,
            LedgerEntry.kind == EntryKind.GRANT.value,
            LedgerEntry.reason == "purchase",
        )
    )
    return found is not None


async def _voiceover_track(
    ctx: Ctx, pieces: list[Any], work: Path, total_ms: int
) -> tuple[Path, list[tuple[int, int]]] | None:
    """The creator's voice-overs as one track as long as the video, each at its moment and
    level — and where they are heard, merged as a dub's lines are. None when none is heard.

    Decoded by ffmpeg whatever they came as: a recording in the editor is WebM in one browser
    and MP4 in another. A piece that runs past the end of the video is cut there; one that
    overlaps the piece before it is heard over its end, as dragging it there asked.
    """
    samples = total_ms * speak.RATE // 1000
    track = bytearray(samples * speak.WIDTH)
    said: list[tuple[int, int]] = []
    for i, piece in enumerate(sorted(pieces, key=lambda p: int(p.get("at_ms", 0)))):
        try:
            asset_id = uuid.UUID(str(piece["asset_id"]))
            at_ms = max(0, int(piece["at_ms"]))
            volume = min(2.0, max(0.0, float(piece.get("volume", 1.0))))
        except (KeyError, TypeError, ValueError):
            continue
        if at_ms >= total_ms:
            continue
        source = work / f"voiceover-{i}"
        await ctx.assets.save_to(asset_id, source)
        pcm = work / f"voiceover-{i}.pcm"
        await ffmpeg.run(
            *("-i", str(source), "-af", f"volume={volume:.3f}"),
            *("-f", "s16le", "-ar", str(speak.RATE), "-ac", "1", str(pcm)),
        )
        start = at_ms * speak.RATE // 1000 * speak.WIDTH
        sound = pcm.read_bytes()[: len(track) - start]
        if not sound:
            continue
        track[start : start + len(sound)] = sound
        said.append((at_ms, at_ms + len(sound) // speak.WIDTH * 1000 // speak.RATE))
    if not said:
        return None
    out = work / "voiceovers.wav"
    out.write_bytes(speak.wav(bytes(track)))
    return out, ffmpeg.spoken_windows(said)


async def _holds(ctx: Ctx, pieces: list[Any], work: Path) -> list[ffmpeg.Hold]:
    """The voice-overs that freeze the picture, as holds: each at its moment, as long as the
    recording measures — not as the setting says, so the picture waits exactly as long as
    the voice."""
    holds: list[ffmpeg.Hold] = []
    for i, piece in enumerate(pieces):
        try:
            asset_id = uuid.UUID(str(piece["asset_id"]))
            at_ms = max(0, int(piece["at_ms"]))
            volume = min(2.0, max(0.0, float(piece.get("volume", 1.0))))
        except (KeyError, TypeError, ValueError):
            continue
        voice = work / f"held-voice-{i}"
        await ctx.assets.save_to(asset_id, voice)
        ms = await ffmpeg.probe_duration_ms(voice)
        if ms > 0:
            holds.append(ffmpeg.Hold(at_ms, ms, voice, volume))
    return holds


async def _watermark(ctx: Ctx, project: Project | None, work: Path) -> Path | None:
    """The mark to burn into this render, if any.

    Three answers, and the default is ours: a channel that has said nothing gets the Lumina
    mark. `own` uses the logo on the identity kit — falling back to ours rather than to
    nothing if that logo has gone missing, because a render is not the place to discover that
    an asset was deleted. `none` is none.

    Who is *allowed* to choose is deliberately not decided here. That is a billing question
    and there is no plan on an account yet — only a credit ledger — so this honours whatever
    the channel says and the paywall goes in front of the control that sets it.
    """
    if project is None:
        return ffmpeg.own_logo()
    channel = await ctx.session.get(Channel, project.channel_id)
    if channel is None:
        return ffmpeg.own_logo()

    choice = str(channel.identity.get("watermark", "lumina"))
    #: Taking the mark off is what a paid account buys. Until the ledger holds a purchase the
    #: choice is kept — the control stays honest about what was picked — and the mark stays.
    if choice != "lumina" and not await _has_purchased(ctx, channel.user_id):
        return ffmpeg.own_logo()
    if choice == "none":
        return None
    if choice == "own" and channel.logo_asset_id is not None:
        logo = work / "logo.png"
        try:
            await ctx.assets.save_to(channel.logo_asset_id, logo)
        except Exception:
            log.warning("compose.logo_missing", channel=str(channel.id))
            return ffmpeg.own_logo()
        return logo
    return ffmpeg.own_logo()


async def _text_track(
    payload: dict[str, Any],
    project: Project | None,
    work: Path,
    size: ffmpeg.Size,
    aspect: str,
    span_ms: int,
) -> list[captions_mod.CaptionState] | None:
    """The project's text layers for this render, drawn once per stretch of time — or None.

    Each layer sits where the creator put it in *this* shape, falling back to wherever it was
    put in another one: a layer placed only on the TikTok preview still belongs on the YouTube
    export, just not necessarily at the same spot.
    """
    raw = (payload.get("texts") or {}).get("layers") or []
    fallback = project.language if project is not None else "en"
    timed: list[tuple[captions_mod.Layer, int, int]] = []
    for item in raw:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        at = item.get("at") or {}
        spot = at.get(aspect) or next(iter(at.values()), None) or {"x": 0.5, "y": 0.15}
        layer = captions_mod.Layer(
            text=text,
            x=float(spot.get("x", 0.5)),
            y=float(spot.get("y", 0.15)),
            size=float(item.get("size") or 1.0),
            style=str(item.get("style") or "title"),
            color=item.get("color") or None,
            bold=bool(item.get("bold")),
            italic=bool(item.get("italic")),
            background=item.get("background") or None,
            background_opacity=item.get("background_opacity"),
            shadow=item.get("shadow") or None,
            shadow_blur=item.get("shadow_blur"),
            stroke=item.get("stroke") or None,
            stroke_width=item.get("stroke_width") or None,
            ring=item.get("ring") or None,
            ring_width=item.get("ring_width") or None,
            typeface=str(item.get("typeface") or "sans"),
            #: In the language it is written in, which is not always the project's: an English
            #: video with a Burmese title is ordinary, and needs the Myanmar face.
            language=detect(text) or fallback,
        )
        start = max(0, int(item.get("start_ms") or 0))
        end = item.get("end_ms")
        timed.append((layer, start, span_ms if end is None else min(int(end), span_ms)))

    windows = captions_mod.layer_windows([t for t in timed if t[2] > t[1]], span_ms)
    if not windows:
        return None
    return await captions_mod.rasterize_layers(windows, work, width=size.w, height=size.h)


def _stickers(payload: dict[str, Any], aspect: str, span_ms: int) -> list[stickers_mod.Placed]:
    """The project's stickers for this render, each placed in *this* shape — falling back to
    where it was put in another, as a text layer does (`_text_track`).

    A sticker no longer in the catalogue is left out and logged rather than failing the
    export: the files are never removed (`compose.stickers`), so this is a broken deploy, and
    the creator's video is still worth delivering without it.
    """
    known = stickers_mod.catalogue()
    placed: list[stickers_mod.Placed] = []
    for item in (payload.get("stickers") or {}).get("layers") or []:
        sticker = known.get(str(item.get("sticker") or ""))
        if sticker is None:
            log.warning("compose.sticker_missing", sticker=item.get("sticker"))
            continue
        at = item.get("at") or {}
        spot = at.get(aspect) or next(iter(at.values()), None) or {"x": 0.5, "y": 0.8}
        start = max(0, int(item.get("start_ms") or 0))
        end = item.get("end_ms")
        end = span_ms if end is None else min(int(end), span_ms)
        if end <= start:
            continue
        placed.append(
            stickers_mod.Placed(
                sticker=sticker,
                x=float(spot.get("x", 0.5)),
                y=float(spot.get("y", 0.8)),
                size=float(item.get("size") or 1.0),
                start_ms=start,
                end_ms=end,
                loop=item.get("loop", True) is not False,
            )
        )
    return placed


async def _caption_overlay(
    ctx: Ctx,
    payload: dict[str, Any],
    work: Path,
    size: ffmpeg.Size,
    base: str = "",
    watermark: Path | None = None,
    layers: list[captions_mod.CaptionState] | None = None,
    span_ms: int | None = None,
    placed: list[stickers_mod.Placed] | None = None,
    video: str = "0:v",
) -> tuple[list[str], str] | None:
    """Materialise the caption states this render was handed, ready for the filter graph.

    Returns None when there are none, so an uncaptioned render still stream-copies its video
    instead of paying for a re-encode that changes nothing. `video` is the picture they go on
    (`overlay_filter`).
    """
    ids = payload.get("caption_asset_ids") or []
    windows = payload.get("caption_windows") or []
    if not ids or len(ids) != len(windows):
        #: Still a graph when the frames need reframing — see `overlay_filter`.
        inputs, graph = captions_mod.overlay_filter(
            [],
            work,
            (size.w, size.h),
            fps=ffmpeg.FPS,
            base=base,
            watermark=watermark,
            layers=layers,
            span_ms=span_ms,
            stickers=placed,
            video=video,
        )
        return (inputs, graph) if graph else None

    states: list[captions_mod.CaptionState] = []
    for i, (asset_id, (start_ms, end_ms)) in enumerate(zip(ids, windows, strict=True)):
        png = work / f"cap-{i:04d}.png"
        await ctx.assets.save_to(uuid.UUID(str(asset_id)), png)
        states.append(
            captions_mod.CaptionState(png=png, start_ms=int(start_ms), end_ms=int(end_ms))
        )

    inputs, graph = captions_mod.overlay_filter(
        states,
        work,
        (size.w, size.h),
        fps=ffmpeg.FPS,
        base=base,
        watermark=watermark,
        layers=layers,
        span_ms=span_ms,
        cover=payload.get("cover"),
        stickers=placed,
        video=video,
    )
    return (inputs, graph) if graph else None
