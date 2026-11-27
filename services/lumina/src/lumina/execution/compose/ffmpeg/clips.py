"""Single clips: a still or a photo moved, a shot fitted to its length, a cut from the source,
faded edges, a bed under narration, frames and audio taken out.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import structlog

from lumina.execution.compose.ffmpeg.audio import DUB_FADE_MS, dub_under
from lumina.execution.compose.ffmpeg.frame import OVERSAMPLE, Framing, Size, place
from lumina.execution.compose.ffmpeg.probing import probe_duration_ms
from lumina.execution.compose.ffmpeg.process import FPS, FfmpegError, run, threads, video_codec

log = structlog.get_logger(__name__)


async def still(path: Path, size: Size, c0: str, c1: str) -> Path:
    """Synthesize a placeholder frame.

    Stands in for a generated image while no paid provider is wired up, so the rest of the
    pipeline can be exercised — and watched — without spending anything.
    """
    await run(
        "-f",
        "lavfi",
        "-i",
        f"gradients=s={size}:c0={c0}:c1={c1}:x0=0:y0=0:x1={size.w}:y1={size.h}:d=1",
        "-frames:v",
        "1",
        str(path),
    )
    return path


async def thumbnail(source: Path, out: Path, *, at_ms: int = 0, longest: int = 384) -> Path:
    """One small JPEG of a picture or a frame of a clip — what a model is shown to say what
    the footage is of. Small on purpose: it is read, not watched, and every pixel is tokens."""
    seek = ["-ss", f"{max(0, at_ms) / 1000:.3f}"] if at_ms else []
    await run(
        *seek,
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        f"scale='if(gt(iw,ih),{longest},-2)':'if(gt(iw,ih),-2,{longest})'",
        "-q:v",
        "5",
        str(out),
    )
    return out


async def frames(
    source: Path, out_dir: Path, at_ms: list[int], *, longest: int = 384, parallel: int = 4
) -> list[Path | None]:
    """One `thumbnail` at each of `at_ms`, in order; None where a frame could not be taken.

    A seek per frame rather than one pass with a `select` filter: a single pass decodes the
    whole video to reach its last frame, which on a two-hour film is minutes of work for a
    few hundred stills, while a seek lands on the nearest keyframe and decodes a moment.
    """
    gate = asyncio.Semaphore(parallel)

    async def one(i: int, at: int) -> Path | None:
        async with gate:
            try:
                return await thumbnail(
                    source, out_dir / f"frame-{i:05d}.jpg", at_ms=at, longest=longest
                )
            except FfmpegError as exc:
                log.warning("ffmpeg.frame_skipped", at_ms=at, error=str(exc)[:200])
                return None

    return list(await asyncio.gather(*(one(i, at) for i, at in enumerate(at_ms))))


async def silence(path: Path, ms: int) -> Path:
    """A silent track of a known length. Real narration replaces this at the voice stage."""
    await run(
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t",
        f"{ms / 1000:.3f}",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(path),
    )
    return path


async def ken_burns(image: Path, out: Path, *, ms: int, size: Size, zoom_in: bool) -> Path:
    """One still becomes one moving clip.

    Two passes on purpose. `-loop 1` decodes the same still once per output frame, so any
    filter placed ahead of zoompan runs on every frame — a scale in that chain resampled the
    image 150 times per clip and took the render from seconds to minutes. Pre-scaling once
    and looping the result leaves only the pan as per-frame work.

    Alternating zoom direction between scenes is what stops a run of Ken Burns shots reading
    as a slideshow with one effect stuck on.
    """
    frames = max(2, round(ms / 1000 * FPS))
    big = Size(round(size.w * OVERSAMPLE), round(size.h * OVERSAMPLE))

    # Pass 1: resample once.
    scaled = out.with_name(out.stem + "-src.png")
    await run(
        "-i",
        str(image),
        "-vf",
        f"scale={big}:force_original_aspect_ratio=increase,crop={big.wh}",
        "-frames:v",
        "1",
        str(scaled),
    )

    # Pass 2: pan. The step is derived from the frame count, so the move always completes
    # exactly at the end of the clip whatever its duration — a fixed per-frame increment
    # either finishes early on a long scene or gets cut short on a brief one.
    span = 0.14
    z = (
        f"min(1.0+{span}*on/{frames},{1.0 + span:.4f})"
        if zoom_in
        else f"max({1.0 + span:.4f}-{span}*on/{frames},1.0)"
    )
    await run(
        "-loop",
        "1",
        "-i",
        str(scaled),
        "-filter_complex",
        (
            f"[0:v]zoompan=z='{z}':d={frames}:s={size}:fps={FPS}"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)',"
            f"format=yuv420p,setsar=1[v]"
        ),
        "-map",
        "[v]",
        "-frames:v",
        str(frames),
        *video_codec(),
        "-r",
        str(FPS),
        "-video_track_timescale",
        "90000",
        str(out),
    )
    scaled.unlink(missing_ok=True)
    return out


async def extract_audio(source: Path, out: Path) -> Path:
    """Pull the speech out of a video, mono 16 kHz — what every ASR model wants.

    Downmixing and downsampling here rather than at the transcriber is deliberate: it is the
    same conversion for every model, it shrinks what crosses the network by an order of
    magnitude, and doing it once means a re-transcribe never re-decodes the video.
    """
    await run(
        "-i",
        str(source),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out),
    )
    return out


#: How far past `start_ms` a copy seeks. Keyframes are kept in whole milliseconds, rounded
#: (`probing.keyframes`), so one at 267.133333 s is stored as 267 133 — and a copy asked to
#: start at 267.133 begins on the keyframe *before*, seconds early, which then costs a
#: re-encode (`exact_span`). That was half of all cuts on 15 November. One millisecond is past
#: any rounding, and far short of the next frame.
SEEK_PAST_MS = 1


async def copy_span(source: Path, out: Path, *, start_ms: int, end_ms: int) -> Path:
    """One stretch of a video as a file of its own, by stream copy: no re-encode, so it is as
    good as the source and takes seconds however long the source is.

    `start_ms` should be a keyframe (`probing.keyframes`) — a copy can only begin on one, and
    from anywhere else the episode would open on frames that cannot be drawn. `-ss` before
    `-i` seeks the input there (just past it: `SEEK_PAST_MS`), and a copy starts on the last
    keyframe at or before the seek; `-t` is the length; the picture and its sound are kept, and
    the timestamps start again from zero so players do not show a blank lead-in. Written as MP4,
    so a codec MP4 cannot carry (Vorbis in a WebM) fails here, loudly, rather than later.
    """
    await run(
        "-ss",
        f"{(start_ms + SEEK_PAST_MS) / 1000:.3f}",
        "-i",
        str(source),
        "-t",
        #: Counted from the seek, which is past the start: the end stays where it was asked.
        f"{(end_ms - start_ms - SEEK_PAST_MS) / 1000:.3f}",
        "-map",
        "0:v",
        "-map",
        "0:a?",
        "-c",
        "copy",
        "-avoid_negative_ts",
        "make_zero",
        "-movflags",
        "+faststart",
        str(out),
    )
    #: A copy whose start lands past the end, or a source with no picture, exits cleanly with
    #: nothing written; an episode that is an empty file must not reach the store.
    if await asyncio.to_thread(lambda: not out.exists() or out.stat().st_size == 0):
        raise FfmpegError(["ffmpeg", "copy", str(source)], "no output written")
    return out


async def exact_span(source: Path, out: Path, *, start_ms: int, end_ms: int) -> Path:
    """One stretch of a video, re-encoded so it starts exactly at `start_ms`.

    The way back when a stream copy (`copy_span`) came out starting early: some files flag
    frames as keyframes that a copy cannot really begin on, and ffmpeg then starts from the
    keyframe before, repeating seconds of the stretch before. Slower — minutes for a long
    episode — so only for the episodes that need it. Near-lossless (CRF 18) at the source's
    own size and frame rate.
    """
    await run(
        "-ss",
        f"{start_ms / 1000:.3f}",
        "-i",
        str(source),
        "-t",
        f"{(end_ms - start_ms) / 1000:.3f}",
        "-map",
        "0:v",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        *threads(),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out),
    )
    if await asyncio.to_thread(lambda: not out.exists() or out.stat().st_size == 0):
        raise FfmpegError(["ffmpeg", "exact", str(source)], "no output written")
    return out


async def watchable(source: Path, out: Path, *, short_side: int = 360, fps: int = 2) -> Path:
    """A small copy of a video for a model to watch: low resolution, few frames a second,
    mono speech.

    A model samples about one frame a second at a few hundred pixels whatever it is sent, so
    the full upload only costs time crossing the network — an hour of 1080p is gigabytes, and
    the Files API takes two at most. The sound stays, because tone of voice is half of what
    watching adds over stills.
    """
    await run(
        "-i",
        str(source),
        "-vf",
        f"scale='if(gt(iw,ih),-2,{short_side})':'if(gt(iw,ih),{short_side},-2)',fps={fps}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "32",
        *threads(),
        "-c:a",
        "aac",
        "-ac",
        "1",
        "-b:a",
        "48k",
        str(out),
    )
    return out


#: How long a scene takes to fade in from black and out to it, with the "Fade" transition.
FADE_MS = 300


async def fade_edges(clip: Path, out: Path, *, ms: int) -> Path:
    """A clip that rises from black and sinks to it at its ends — the "Fade" between scenes.

    Done on each clip rather than as a crossfade, so every scene keeps exactly its length and
    the narration laid over the joined video stays on its words.
    """
    d = min(FADE_MS, ms // 4) / 1000
    end = max(0.0, ms / 1000 - d)
    await run(
        "-i",
        str(clip),
        "-an",
        "-vf",
        f"fade=t=in:st=0:d={d:.3f},fade=t=out:st={end:.3f}:d={d:.3f}",
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        str(out),
    )
    return out


async def held(
    image: Path,
    out: Path,
    *,
    ms: int,
    size: Size,
    framing: Framing | None = None,
    pre: str = "",
) -> Path:
    """One picture held for `ms`, placed in the frame the way the creator framed it.

    The framed counterpart to `ken_burns`, for a narrated video whose pictures have been
    fitted, filled, zoomed, moved or blurred: the picture sits where it was put, because a
    drifting pan would undo the very placement that was chosen. Same encode as the other
    clips, so they join without converting.
    """
    await run(
        "-loop",
        "1",
        "-i",
        str(image),
        "-t",
        f"{ms / 1000:.3f}",
        "-an",
        "-vf",
        place(size, framing, pre),
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-video_track_timescale",
        "90000",
        str(out),
    )
    return out


async def bed(
    source: Path,
    out: Path,
    *,
    ms: int,
    size: Size,
    framing: Framing | None = None,
    pre: str = "",
) -> Path:
    """The creator's footage, made exactly `ms` long, reframed to `size`.

    For the lane where the words come first. The script decides how long the video is, so the
    footage has to become that length: looped if it is shorter than the narration, cut short
    if it is longer. Silent, because the narration is the audio — carrying the bed's own sound
    under a voice-over is a mix nobody asked for.

    `-stream_loop -1` before the input rather than a filter, so a bed far shorter than the
    script repeats without decoding it once per repetition.
    """
    await run(
        "-stream_loop",
        "-1",
        "-i",
        str(source),
        "-t",
        f"{ms / 1000:.3f}",
        "-an",
        "-vf",
        place(size, framing, pre),
        *video_codec(),
        str(out),
    )
    return out


#: How far a generated shot is slowed to fill its line before its last frame is held instead:
#: past this, slow motion stops reading as a choice.
MAX_STRETCH = 1.4


async def shot(source: Path, out: Path, *, ms: int, size: Size) -> Path:
    """A generated shot made exactly `ms` long for the line spoken over it.

    Never looped, as `bed` loops footage: a five-second shot under a six-second line used to
    restart for its last second, the jump a viewer notices first. A shot a little short is
    slowed to fit — up to `MAX_STRETCH`, which reads as a cinematic choice — and one shorter
    still holds its last frame for the rest. A shot that runs long is cut.
    """
    have = await probe_duration_ms(source)
    stretch, hold = "", ""
    if have and have < ms:
        k = min(MAX_STRETCH, ms / have)
        stretch = f"setpts={k:.4f}*PTS"
        rest = ms / 1000 - have * k / 1000
        if rest > 0.01:
            hold = f",tpad=stop_mode=clone:stop_duration={rest:.3f}"
    await run(
        "-i",
        str(source),
        "-t",
        f"{ms / 1000:.3f}",
        "-an",
        "-vf",
        (f"{stretch}," if stretch else "") + place(size) + hold,
        *video_codec(),
        str(out),
    )
    return out


async def cut(
    source: Path,
    out: Path,
    *,
    start_ms: int,
    end_ms: int,
    size: Size,
    framing: Framing | None = None,
    pre: str = "",
    silent: bool = False,
    audio: Path | None = None,
    keep_under: list[tuple[int, int]] | None = None,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
    background: Path | None = None,
) -> Path:
    """Take one moment out of a long video and reframe it for vertical.

    Re-encoded rather than stream-copied. A copy can only cut on a keyframe, which moves the
    real start by up to several seconds — fine for an archive, useless when the whole point is
    that the first line lands immediately.

    The reframe is the creator's framing for this shape (`place`): fitted with a background by
    default, zoomed to fill or past it when they chose that.

    Every clip comes out in the same pixel format, frame rate, timescale, sample rate and
    channel count, because a sequence joins clips from different uploads with the concat
    demuxer, which copies rather than converts: a 44.1 kHz clip after a 48 kHz one plays at
    the wrong speed, and a 10-bit one refuses to join. `silent` gives a source with no sound a
    silent track, for the same reason — a clip without audio cannot be joined to one with it.

    `audio` replaces the clip's sound with the same stretch of another track — a dub, which is
    laid out in this upload's time, so the same in and out points keep the voice in sync.
    With `keep_under` — the windows the dub speaks in, in the upload's time — the clip's own
    sound stays, silenced only under them (`dub_under`). With `background`, that track is the
    sound kept, whole, under the dub (`_sound_of`).
    """
    extra, sound = _sound_of(
        start_ms=start_ms,
        silent=silent,
        audio=audio,
        keep_under=keep_under,
        fade_ms=fade_ms,
        volume=volume,
        picture=True,
        background=background,
    )
    await run(
        "-ss",
        f"{start_ms / 1000:.3f}",
        "-i",
        str(source),
        *extra,
        "-t",
        f"{max(1, end_ms - start_ms) / 1000:.3f}",
        "-vf",
        place(size, framing, pre),
        *sound,
        *video_codec(),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-video_track_timescale",
        "90000",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out),
    )
    return out


def _sound_of(
    *,
    start_ms: int,
    silent: bool,
    audio: Path | None,
    keep_under: list[tuple[int, int]] | None,
    fade_ms: int,
    volume: float,
    picture: bool,
    background: Path | None = None,
) -> tuple[list[str], list[str]]:
    """One cut's sound: the input it needs besides its upload, and how it is mapped — the
    dub's stretch over it, silence where the upload has none, or the upload's own sound at
    the creator's level. Shared by `cut` and `cut_sound`, so a piece sounds the same whether
    its picture is encoded with it or in the final pass.

    With `background` — the upload's sound with its voices taken out, in the upload's own
    time — that is the sound kept instead of the upload's, and nothing is silenced under the
    dub: there is no voice left in it to clash with."""
    if background is not None:
        extra = ["-ss", f"{start_ms / 1000:.3f}", "-i", str(background)]
        video = ["-map", "0:v:0"] if picture else []
        if audio is None:
            level = ["-af", f"volume={volume:.3f}"] if abs(volume - 1.0) > 1e-3 else []
            return extra, [*video, "-map", "1:a:0", *level]
        extra += ["-ss", f"{start_ms / 1000:.3f}", "-i", str(audio)]
        under = dub_under("1:a", "2:a", "aout", [], fade_ms=fade_ms, volume=volume)
        return extra, ["-filter_complex", under, *video, "-map", "[aout]"]
    mixed = audio is not None and keep_under is not None and not silent
    if audio is not None:
        extra = ["-ss", f"{start_ms / 1000:.3f}", "-i", str(audio)]
    elif silent:
        extra = ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    else:
        extra = []
    video = ["-map", "0:v:0"] if picture else []
    if mixed:
        under = dub_under(
            "0:a",
            "1:a",
            "aout",
            keep_under or [],
            offset_ms=start_ms,
            fade_ms=fade_ms,
            volume=volume,
        )
        return extra, ["-filter_complex", under, *video, "-map", "[aout]"]
    if extra:
        return extra, [*video, "-map", "1:a:0"]
    #: No voice over it: the clip's own sound, at the level the creator set — the same
    #: setting a dub's original takes under its voice (`dub_under`).
    level = ["-af", f"volume={volume:.3f}"] if abs(volume - 1.0) > 1e-3 else []
    return extra, [*([] if picture else ["-map", "0:a:0"]), *level]


async def cut_sound(
    source: Path,
    out: Path,
    *,
    start_ms: int,
    end_ms: int,
    silent: bool = False,
    audio: Path | None = None,
    keep_under: list[tuple[int, int]] | None = None,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
    background: Path | None = None,
) -> Path:
    """One cut's sound alone, as `cut` makes it, for a piece whose picture is cut in the final
    pass (`Piece`, `stitch`) — so the video is encoded once rather than once per piece and
    again joined.

    PCM rather than AAC: these are joined back to back, and every AAC encode starts with a
    frame of priming silence that a join would keep, a click at every cut. Nothing is
    decoded but sound: the picture is not mapped.
    """
    extra, sound = _sound_of(
        start_ms=start_ms,
        silent=silent,
        audio=audio,
        keep_under=keep_under,
        fade_ms=fade_ms,
        volume=volume,
        picture=False,
        background=background,
    )
    await run(
        "-ss",
        f"{start_ms / 1000:.3f}",
        "-i",
        str(source),
        *extra,
        "-t",
        f"{max(1, end_ms - start_ms) / 1000:.3f}",
        *sound,
        "-vn",
        "-c:a",
        "pcm_s16le",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(out),
    )
    return out
