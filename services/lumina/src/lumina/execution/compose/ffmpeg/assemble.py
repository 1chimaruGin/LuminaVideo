"""The finished video: every clip, the voice, the music and the captions stitched into one file."""

from __future__ import annotations

from pathlib import Path

import structlog

from lumina.execution.compose.ffmpeg.audio import DUB_FADE_MS, MusicBed, dub_under, music_bed
from lumina.execution.compose.ffmpeg.process import Progress, run, video_codec

log = structlog.get_logger(__name__)


async def stitch(
    clips: list[Path],
    audio: Path | None,
    out: Path,
    workdir: Path,
    *,
    captions: tuple[list[str], str] | None = None,
    keep_under: list[tuple[int, int]] | None = None,
    fade_ms: int = DUB_FADE_MS,
    volume: float = 1.0,
    floor: float = 0.0,
    music: MusicBed | None = None,
    has_sound: bool = True,
    level: float = 1.0,
    total_ms: int | None = None,
    on_progress: Progress | None = None,
) -> Path:
    """Concatenate the clips, burn in the captions, and mux the narration over them.

    `on_progress`, with the finished video's length, is told how far the encode has got.

    `level` is the clips' own sound's volume where no voice goes over it — a subtitled video
    or a clip turned down under its music. (Under a dub the same setting is `volume`, applied
    in `dub_under`.) Only for clips that have not had it applied as they were cut.

    With `keep_under`, the narration is a dub: the clips' own sound stays, silenced only in
    those windows (`dub_under`), instead of being replaced by it — or turned down to `floor`
    of its level there, under the creator's own voice-overs. With `music`, background
    music goes under whatever the video sounds like (`music_bed`); `has_sound` says whether
    the clips carry any sound of their own for it to go under.

    Captions are overlaid in the *same* pass as the concatenation rather than in a second one.
    Burning them afterwards would decode and re-encode the whole video a second time, which
    doubles the most expensive stage in the product for no gain in quality — and generational
    loss from a second lossy encode is real, even if it is subtle.

    The tradeoff is that a captioned render cannot stream-copy the video. That is unavoidable:
    an overlay is a change to the pixels, so the frames have to be re-encoded whatever order
    the passes run in.
    """
    listing = workdir / "concat.txt"
    listing.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))

    caption_inputs, graph = captions or ([], "")

    args = ["-f", "concat", "-safe", "0", "-i", str(listing)]
    args += caption_inputs
    if audio is not None:
        args += ["-i", str(audio)]
    #: After the narration, so the narration's index below is unchanged by it.
    music_index = caption_inputs.count("-i") + 1 + (1 if audio is not None else 0)
    if music is not None:
        args += [*(["-stream_loop", "-1"] if music.loop else []), "-i", str(music.path)]

    mixed = audio is not None and keep_under is not None
    #: Counted, as below: the narration follows the caption inputs.
    voice_index = caption_inputs.count("-i") + 1
    under = (
        dub_under(
            "0:a",
            f"{voice_index}:a",
            "aout",
            keep_under or [],
            fade_ms=fade_ms,
            volume=volume,
            floor=floor,
        )
        if mixed
        else ""
    )

    #: The original alone, turned up or down: no voice, and a level that is not as it was.
    leveled = audio is None and has_sound and abs(level - 1.0) > 1e-3
    lift = f"[0:a]volume={level:.3f}[orig]" if leveled else ""

    #: With music, the sound is built here whatever it is under — the dub over the original,
    #: the dub alone, or the original alone — and the music mixed into that, as one output.
    scored = ""
    if music is not None:
        base = (
            "[aout]"
            if mixed
            else f"[{voice_index}:a]"
            if audio is not None
            else ("[orig]" if leveled else "[0:a]")
            if has_sound
            else ""
        )
        bed = music_bed(f"{music_index}:a", "bed", music)
        final = (
            f"{base}[bed]amix=inputs=2:duration=first:normalize=0[afinal]"
            if base
            else "[bed]anull[afinal]"
        )
        scored = ";".join(x for x in (under, lift, bed, final) if x)
    #: No music: the leveled original is the whole sound.
    alone = f"[0:a]volume={level:.3f}[aout]" if leveled and music is None else ""

    if graph:
        # Counted, not derived from the length of the argument list.
        #
        # This was `1 + len(caption_inputs) // 2`, which held only while every caption was its
        # own `-i file` pair. The caption track is now one concat input written as six
        # arguments, so the arithmetic put the narration on input 4 when it was on input 2 —
        # and ffmpeg would have mapped whatever it found there, or refused.
        audio_index = caption_inputs.count("-i") + 1
        sound = scored or under or alone
        args += ["-filter_complex", f"{graph};{sound}" if sound else graph, "-map", "[vout]"]
        args += [*video_codec(), "-pix_fmt", "yuv420p"]
        if scored:
            args += ["-map", "[afinal]"]
        elif mixed or alone:
            args += ["-map", "[aout]"]
        elif audio is not None:
            args += ["-map", f"{audio_index}:a:0"]
        else:
            # The source's own sound.
            #
            # Mapping `[vout]` alone maps *only* that: with captions burnt in and no separate
            # narration — which is every subtitling render — the finished video came out
            # silent. `?` because a source without an audio track is legal and must not fail
            # the render.
            args += ["-map", "0:a?"]
    else:
        args += ["-c:v", "copy"]
        if scored:
            args += ["-filter_complex", scored, "-map", "0:v:0", "-map", "[afinal]"]
        elif mixed:
            args += ["-filter_complex", under, "-map", "0:v:0", "-map", "[aout]"]
        elif alone:
            args += ["-filter_complex", alone, "-map", "0:v:0", "-map", "[aout]"]
        elif audio is not None:
            args += ["-map", "0:v:0", "-map", "1:a:0"]

    if music is not None:
        # Bounded by length, not by `-shortest`. The bed is already padded and trimmed to the
        # video's exact length in `music_bed`, so the picture is the only thing `-shortest`
        # could have protected — and it does not: with a filter graph the muxer stops when the
        # first stream *signals* the end, which the audio encoder does early out of its own
        # buffer, and a five-second edit came out at 4.45s. `-t` names the length the bed was
        # trimmed to and is exact.
        args += ["-c:a", "aac", "-b:a", "160k", "-t", f"{music.total_ms / 1000:.3f}"]
    elif audio is not None:
        # `-shortest` so a narration longer than the picture does not extend the video with
        # a frozen last frame, which is the usual way this goes wrong.
        args += ["-c:a", "aac", "-b:a", "160k", "-shortest"]
    elif alone:
        # Re-encoded, not copied: the level is a filter on the sound.
        args += ["-c:a", "aac", "-b:a", "160k"]
    elif graph:
        # Copied, not re-encoded: the clips this concatenates were written by `cut`, so the
        # track is already AAC and a second pass would cost time to lose quality.
        args += ["-c:a", "copy"]

    args += ["-movflags", "+faststart", str(out)]

    await run(*args, total_ms=total_ms, on_progress=on_progress)
    log.info(
        "compose.stitch",
        clips=len(clips),
        audio=audio is not None,
        music=music is not None,
        captions=len(caption_inputs) // 2,
        out=out.name,
    )
    return out
