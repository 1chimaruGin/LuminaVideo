"""The finished video: every clip, the voice, the music and the captions stitched into one file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import structlog

from lumina.execution.compose.ffmpeg.audio import DUB_FADE_MS, MusicBed, dub_under, music_bed
from lumina.execution.compose.ffmpeg.process import FPS, Progress, run, video_codec

log = structlog.get_logger(__name__)

#: The label the pieces' joined picture goes by in the final graph: what the caption graph
#: reads in place of the first input's video (`captions.overlay_filter`'s `video`).
JOINED = "joined"

#: Each piece's decoder, held to two threads. Every piece is an input open for the whole pass,
#: and a decoder takes a thread — and its frames — per core by default: on five pieces of a
#: 720p upload framed 9:16 on blur, 1346 MB at the peak against 1109 MB held, no slower.
PIECE_DECODE = ["-threads", "2"]

#: The most pieces joined in the final pass. Each holds its decoder and framing filters open
#: for the whole pass — about 75 MB a piece, 2.3 GB at twenty — where cutting them one at a
#: time first stays near 900 MB however many there are. Five pieces of five minutes rendered
#: in 55 s against 90 s cut first; an edit of more pieces than this is cut first, as before.
JOIN_MAX_PIECES = 8

#: A filter graph's own labels — `[fbo]`, `[fr_b]` — and not an input's stream, `[0:v]`.
_LABEL = re.compile(r"\[([A-Za-z_][A-Za-z0-9_]*)\]")


@dataclass(frozen=True, slots=True)
class Piece:
    """One stretch of an upload, as the edit plays it, cut in the final pass.

    The picture of an edited video. It was cut and encoded on its own (`cut`) and then
    decoded and encoded again to be joined: on a five-minute dub of five pieces, 82 of the
    render's 168 seconds went to an encode the final pass threw away (20 November). Cut here
    instead, as an input of the final pass, the video is encoded once. Its sound is cut as
    before, alone and cheaply (`cut_sound`).
    """

    #: The upload.
    path: Path
    start_ms: int
    end_ms: int
    #: What puts it into the export shape: framing and the blurs placed on it (`place`).
    chain: str


def _own_labels(chain: str, n: int) -> str:
    """`chain` with every label it names made its own: two pieces' framing graphs both name
    `[fbo]` and `[fr_b]`, and in one graph the second would take the first's."""
    return _LABEL.sub(lambda m: f"[{m.group(1)}_p{n}]", chain)


def _joined(pieces: list[Piece], first: int, out: str) -> str:
    """The graph that frames each piece — input `first` onwards — and joins them as `out`.

    Each comes out at the same rate, format and pixel shape, which `concat` requires: the
    same normalising `cut` did when the pieces were files.
    """
    framed = [
        f"[{first + n}:v]{_own_labels(p.chain, n)},fps={FPS},format=yuv420p,setsar=1[pc{n}]"
        for n, p in enumerate(pieces)
    ]
    pads = "".join(f"[pc{n}]" for n in range(len(pieces)))
    return ";".join([*framed, f"{pads}concat=n={len(pieces)}:v=1:a=0[{out}]"])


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
    pieces: list[Piece] | None = None,
    bitrate: int | None = None,
    sound_only: bool = False,
) -> Path:
    """Concatenate the clips, burn in the captions, and mux the narration over them.

    `bitrate` is the finished video's (`bitrate_for`), when its picture is encoded here; a
    video copied through unchanged keeps its own.

    `sound_only` writes the sound alone — mixed exactly as it would be under the picture — for
    a browser to put its picture to (`compose.export_plan`). No captions or pieces then: the
    picture is not made here.

    With `pieces`, the clips are sound alone (`cut_sound`), and the picture is those pieces,
    cut, framed and joined here as `JOINED` — which the caption graph must then read in
    place of the first input's video.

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
    if pieces:
        #: Last, so every index above is the same with pieces as without. Seeked as inputs:
        #: exact, since the frames are decoded, and only each piece's own stretch is read.
        first = music_index + (1 if music is not None else 0)
        for p in pieces:
            args += [
                *PIECE_DECODE,
                "-ss",
                f"{p.start_ms / 1000:.3f}",
                "-t",
                f"{max(1, p.end_ms - p.start_ms) / 1000:.3f}",
                "-i",
                str(p.path),
            ]
        #: With no captions, layer or mark, the joined picture is the output itself.
        picture = _joined(pieces, first, JOINED if graph else "vout")
        graph = f"{picture};{graph}" if graph else picture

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

    if sound_only:
        if captions or pieces:
            raise ValueError("a sound-only stitch draws no picture: no captions, no pieces")
        sound = scored or under or alone
        if sound:
            args += ["-filter_complex", sound, "-map", "[afinal]" if scored else "[aout]"]
        elif audio is not None:
            args += ["-map", f"{voice_index}:a:0"]
        else:
            args += ["-map", "0:a:0"]
        args += ["-vn", "-c:a", "aac", "-b:a", "160k"]
        #: Bounded as the picture's sound would be (below).
        if music is not None:
            args += ["-t", f"{music.total_ms / 1000:.3f}"]
        args += ["-movflags", "+faststart", str(out)]
        await run(*args, total_ms=total_ms, on_progress=on_progress)
        log.info("compose.sound", clips=len(clips), audio=audio is not None, out=out.name)
        return out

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
        args += [*video_codec(bitrate), "-pix_fmt", "yuv420p"]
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
    elif pieces:
        # The pieces' sound is PCM (`cut_sound`), which an MP4 player cannot be relied on to
        # play: encoded, once.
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
        pieces=len(pieces or []),
        audio=audio is not None,
        music=music is not None,
        captions=len(caption_inputs) // 2,
        out=out.name,
    )
    return out
