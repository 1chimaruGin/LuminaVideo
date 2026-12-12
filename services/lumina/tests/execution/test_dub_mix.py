"""A dub silences the original sound only while it speaks.

The creator's audio carries more than the words being replaced: music, the room, a laugh, a
line nobody translated. Replacing it wholesale with the dub left dead air between every line.
So the original plays throughout and is muted only in the windows the voice speaks in — in
the export exactly as in the editor's preview.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import Size

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")

#: Loud: a 440 Hz tone measures around -3 dB to -20 dB. Silent: digital silence is about -91.
LOUD = -40.0
SILENT = -70.0


def test_spoken_windows_merge_where_a_breath_would_flicker() -> None:
    windows = ffmpeg.spoken_windows([(2000, 3000), (0, 1000), (1100, 1500), (5000, 4000)])
    #: 1000→1100 is closer than a breath, so those two are one window; a reversed span is
    #: nothing and is dropped.
    assert windows == [(0, 1500), (2000, 3000)]


def test_the_windows_follow_a_clip_cut_from_the_middle_of_its_upload() -> None:
    graph = ffmpeg.dub_under("0:a", "1:a", "aout", [(1000, 2000), (4000, 5000)], offset_ms=1500)
    #: Measured from the clip's own start: the first window is half over, the second ahead.
    assert "(t-0.500)/0.1" in graph, "the first window ends half a second in"
    assert "(2.500-t)/0.1" in graph, "the second begins two and a half seconds in"
    assert "normalize=0" in graph, "neither track is halved to make room for the other"


async def _source(tmp: Path) -> Path:
    """Three seconds of picture with a steady tone as its sound — the creator's original."""
    out = tmp / "source.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x240:rate=30:duration=3",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000:duration=3",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(out),
    )
    return out


async def _silent_dub(tmp: Path, seconds: int = 3) -> Path:
    """A dub track that says nothing, so whatever is heard in the result is the original."""
    out = tmp / f"dub-{seconds}.wav"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t",
        str(seconds),
        str(out),
    )
    return out


async def _loudness(path: Path, start_s: float, length_s: float) -> float:
    """Mean volume in dB of one stretch of a file's sound."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-v",
        "info",
        "-ss",
        f"{start_s:.3f}",
        "-t",
        f"{length_s:.3f}",
        "-i",
        str(path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    for line in err.decode("utf-8", "replace").splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0])
    raise AssertionError("ffmpeg reported no mean_volume")


@needs_ffmpeg
async def test_a_cut_clip_keeps_its_sound_except_under_the_voice(tmp_path: Path) -> None:
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)
    out = await ffmpeg.cut(
        source,
        tmp_path / "clip.mp4",
        start_ms=0,
        end_ms=3000,
        size=Size(320, 240),
        audio=dub,
        keep_under=[(1000, 2000)],
    )
    assert await _loudness(out, 0.2, 0.6) > LOUD, "the original was lost before the line"
    assert await _loudness(out, 1.2, 0.6) < SILENT, "the original talks over the dub"
    assert await _loudness(out, 2.2, 0.6) > LOUD, "the original was lost after the line"


@needs_ffmpeg
async def test_a_clip_from_mid_upload_mutes_at_the_upload_s_own_times(tmp_path: Path) -> None:
    """The windows are in the upload's time; a clip starting 1.5s in has to shift them."""
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)
    out = await ffmpeg.cut(
        source,
        tmp_path / "clip.mp4",
        start_ms=1500,
        end_ms=3000,
        size=Size(320, 240),
        audio=dub,
        keep_under=[(1000, 2000)],
    )
    assert await _loudness(out, 0.05, 0.35) < SILENT, "still inside the line at 1.5s to 2s"
    assert await _loudness(out, 0.75, 0.6) > LOUD, "the line ended at 2s; the original is back"


@needs_ffmpeg
async def test_an_untouched_video_keeps_its_sound_except_under_the_voice(tmp_path: Path) -> None:
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)
    out = await ffmpeg.stitch(
        [source], dub, tmp_path / "out.mp4", tmp_path, keep_under=[(1000, 2000)]
    )
    assert await _loudness(out, 0.2, 0.6) > LOUD
    assert await _loudness(out, 1.2, 0.6) < SILENT
    assert await _loudness(out, 2.2, 0.6) > LOUD


@needs_ffmpeg
async def test_the_original_fades_rather_than_cutting_out(tmp_path: Path) -> None:
    """Over the tenth of a second before a line it falls away — not full, not yet silent."""
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)
    out = await ffmpeg.cut(
        source,
        tmp_path / "clip.mp4",
        start_ms=0,
        end_ms=3000,
        size=Size(320, 240),
        audio=dub,
        keep_under=[(1000, 2000)],
    )
    full = await _loudness(out, 0.2, 0.6)
    falling = await _loudness(out, 0.92, 0.06)
    assert SILENT < falling < full - 3, (full, falling)


@needs_ffmpeg
async def test_with_the_fade_off_the_original_switches_at_the_line(tmp_path: Path) -> None:
    """The creator's choice: no ramp — full right up to the line, silent from its first frame."""
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)
    out = await ffmpeg.cut(
        source,
        tmp_path / "clip.mp4",
        start_ms=0,
        end_ms=3000,
        size=Size(320, 240),
        audio=dub,
        keep_under=[(1000, 2000)],
        fade_ms=0,
    )
    full = await _loudness(out, 0.2, 0.6)
    assert await _loudness(out, 0.92, 0.06) > full - 1, "faded although the fade is off"
    assert await _loudness(out, 1.2, 0.6) < SILENT


@needs_ffmpeg
async def test_the_original_can_be_turned_down_and_up(tmp_path: Path) -> None:
    """Half is about 6 dB quieter, double about 6 dB louder — between lines, where it is heard."""
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)

    async def at(volume: float) -> float:
        out = await ffmpeg.cut(
            source,
            tmp_path / f"clip-{volume}.mp4",
            start_ms=0,
            end_ms=3000,
            size=Size(320, 240),
            audio=dub,
            keep_under=[(1000, 2000)],
            volume=volume,
        )
        assert await _loudness(out, 1.2, 0.6) < SILENT, "still muted under the voice"
        return await _loudness(out, 0.2, 0.6)

    as_recorded, half, double = await at(1.0), await at(0.5), await at(2.0)
    assert 4 < as_recorded - half < 8, (as_recorded, half)
    assert 4 < double - as_recorded < 8, (as_recorded, double)


@needs_ffmpeg
async def test_the_voice_speaks_at_the_pace_chosen(tmp_path: Path) -> None:
    """Twice as fast takes half the time — applied to speech already made, so it costs none."""
    import math

    from lumina.execution import speak

    tone = b"".join(
        int(8000 * math.sin(2 * math.pi * 440 * i / speak.RATE)).to_bytes(2, "little", signed=True)
        for i in range(speak.RATE)
    )

    def heard_ms(wav: bytes) -> int:
        pcm = wav[44:]
        loud = sum(
            1
            for i in range(0, len(pcm), 2 * 240)
            if abs(int.from_bytes(pcm[i : i + 2], "little", signed=True)) > 200
            or abs(int.from_bytes(pcm[i + 2 : i + 4], "little", signed=True)) > 200
        )
        return loud * 10

    cue = [speak.Cue("line", 0, 3000)]
    natural = heard_ms((await speak.place(cue, [tone], total_ms=3000))[0])
    doubled = heard_ms((await speak.place(cue, [tone], total_ms=3000, speed=2.0))[0])
    assert 900 <= natural <= 1100, natural
    assert 400 <= doubled <= 600, doubled


@needs_ffmpeg
async def test_paces_far_from_natural_still_come_out_the_length_asked() -> None:
    """Below half, one `atempo` refuses; far above 4x it returned nothing at all for a short
    line, and the line then played at its old pace. Both are chained now."""
    import math

    from lumina.execution import speak

    three_seconds = b"".join(
        int(8000 * math.sin(2 * math.pi * 440 * i / speak.RATE)).to_bytes(2, "little", signed=True)
        for i in range(speak.RATE * 3)
    )

    def ms(pcm: bytes) -> int:
        return len(pcm) // speak.WIDTH * 1000 // speak.RATE

    assert 11_000 <= ms(await speak._atempo(three_seconds, 0.25)) <= 13_000
    assert 250 <= ms(await speak._atempo(three_seconds, 10.0)) <= 380, "10x is 300ms"


@needs_ffmpeg
async def test_a_short_line_is_slowed_into_its_window_only_when_asked() -> None:
    """A recap talks over the whole video with the original off, so a line that ends early is
    dead air: with `fill` it is slowed toward its window, never past `MIN_TEMPO`. A dub's short
    line is a pause the speaker took, and is left as it was."""
    import math

    from lumina.execution import speak

    def tone(seconds: float) -> bytes:
        return b"".join(
            int(8000 * math.sin(2 * math.pi * 440 * i / speak.RATE)).to_bytes(
                2, "little", signed=True
            )
            for i in range(int(speak.RATE * seconds))
        )

    def ms(pcm: bytes) -> int:
        return len(pcm) // speak.WIDTH * 1000 // speak.RATE

    assert ms(await speak._fit(tone(3), 3300)) == 3000, "no fill: left alone"
    assert 3250 <= ms(await speak._fit(tone(3), 3300, fill=True)) <= 3350, "filled to its window"
    #: Three seconds in a six-second window would want half speed; it stops at MIN_TEMPO.
    capped = ms(await speak._fit(tone(3), 6000, fill=True))
    assert 3000 / speak.MIN_TEMPO - 50 <= capped <= 3000 / speak.MIN_TEMPO + 50, capped
    assert ms(await speak._fit(tone(3), 3050, fill=True)) == 3000, "within slack: left alone"


@needs_ffmpeg
async def test_the_voice_is_as_loud_as_set_and_never_wraps() -> None:
    """Half and double the level, the track the same length — and turned up past full scale it
    saturates, where wrapping round would turn the loudest syllables into noise."""
    import math

    from lumina.execution import speak

    def tone(amplitude: int) -> bytes:
        return b"".join(
            int(amplitude * math.sin(2 * math.pi * 440 * i / speak.RATE)).to_bytes(
                2, "little", signed=True
            )
            for i in range(speak.RATE)
        )

    def peak(wav: bytes) -> int:
        pcm = wav[44:]
        return max(
            abs(int.from_bytes(pcm[i : i + 2], "little", signed=True))
            for i in range(0, len(pcm), 2)
        )

    cue = [speak.Cue("line", 0, 1000)]
    natural, _ = await speak.place(cue, [tone(8000)], total_ms=1000)
    half, _ = await speak.place(cue, [tone(8000)], total_ms=1000, volume=0.5)
    double, _ = await speak.place(cue, [tone(8000)], total_ms=1000, volume=2.0)
    assert len(half) == len(natural) == len(double)
    assert abs(peak(half) - peak(natural) / 2) < 100
    assert abs(peak(double) - peak(natural) * 2) < 200

    loud, _ = await speak.place(cue, [tone(30000)], total_ms=1000, volume=2.0)
    assert peak(loud) >= 32000, "turned up, a loud line reaches full scale"


async def _music(tmp: Path, seconds: float, hz: int = 660) -> Path:
    """A steady tone as the music, at a pitch apart from the original's."""
    out = tmp / f"music-{seconds}.m4a"
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"sine=frequency={hz}:sample_rate=48000:duration={seconds}", str(out)
    )
    return out


async def _silent_video(tmp: Path) -> Path:
    """Three seconds of picture with no sound at all — the original muted, or never there."""
    out = tmp / "silent.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x240:rate=30:duration=3",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(out),
    )
    return out


@needs_ffmpeg
async def test_music_plays_under_the_voice_and_dips_while_it_speaks(tmp_path: Path) -> None:
    video, dub = await _silent_video(tmp_path), await _silent_dub(tmp_path)
    bed = ffmpeg.MusicBed(
        path=await _music(tmp_path, 3),
        total_ms=3000,
        volume=0.5,
        fade_out=False,
        windows=((1000, 2000),),
    )
    out = await ffmpeg.stitch(
        [video], dub, tmp_path / "out.mp4", tmp_path, music=bed, has_sound=False
    )
    between = await _loudness(out, 0.2, 0.6)
    under = await _loudness(out, 1.2, 0.6)
    assert between > LOUD, "no music between the lines"
    #: 35% of its level is about 9 dB down: still there, plainly lower.
    assert 6 < between - under < 12, (between, under)


@needs_ffmpeg
async def test_short_music_loops_and_the_video_keeps_its_length(tmp_path: Path) -> None:
    video, dub = await _silent_video(tmp_path), await _silent_dub(tmp_path)
    looped = await ffmpeg.stitch(
        [video],
        dub,
        tmp_path / "looped.mp4",
        tmp_path,
        has_sound=False,
        music=ffmpeg.MusicBed(path=await _music(tmp_path, 1), total_ms=3000, fade_out=False),
    )
    assert await _loudness(looped, 2.2, 0.6) > LOUD, "a one-second track did not loop to 3s"

    once = await ffmpeg.stitch(
        [video],
        dub,
        tmp_path / "once.mp4",
        tmp_path,
        has_sound=False,
        music=ffmpeg.MusicBed(
            path=await _music(tmp_path, 1), total_ms=3000, loop=False, fade_out=False
        ),
    )
    assert await _loudness(once, 2.2, 0.6) < SILENT, "played once, it should end"
    assert 2800 <= await ffmpeg.probe_duration_ms(once) <= 3200, "the video was cut to the music"


@needs_ffmpeg
async def test_music_fades_out_at_the_end(tmp_path: Path) -> None:
    video, dub = await ffmpeg_video_seconds(tmp_path, 6), await _silent_dub(tmp_path, 6)
    out = await ffmpeg.stitch(
        [video],
        dub,
        tmp_path / "out.mp4",
        tmp_path,
        has_sound=False,
        music=ffmpeg.MusicBed(path=await _music(tmp_path, 6), total_ms=6000),
    )
    assert await _loudness(out, 5.75, 0.2) < await _loudness(out, 2.0, 0.5) - 10


@needs_ffmpeg
async def test_music_plays_only_where_its_bar_was_placed(tmp_path: Path) -> None:
    video, dub = await ffmpeg_video_seconds(tmp_path, 6), await _silent_dub(tmp_path, 6)
    out = await ffmpeg.stitch(
        [video],
        dub,
        tmp_path / "out.mp4",
        tmp_path,
        has_sound=False,
        music=ffmpeg.MusicBed(
            path=await _music(tmp_path, 10),
            total_ms=6000,
            fade_out=False,
            start_ms=2000,
            in_ms=3000,
            end_ms=4500,
        ),
    )
    assert await _loudness(out, 0.5, 1.0) < SILENT, "the music came in before its bar"
    assert await _loudness(out, 2.5, 1.5) > LOUD, "no music under its bar"
    assert await _loudness(out, 5.0, 0.8) < SILENT, "the music ran past where it was trimmed"
    assert 5800 <= await ffmpeg.probe_duration_ms(out) <= 6200, "the video lost its length"


async def ffmpeg_video_seconds(tmp: Path, seconds: int) -> Path:
    out = tmp / f"silent-{seconds}.mp4"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size=320x240:rate=30:duration={seconds}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(out),
    )
    return out


# ------------------------------------------------------------------ no voice: subtitle and clip
# Music and the original's level are every lane's, not only a voiced one's: a subtitled video or
# a clip can have music under its own sound, and that sound turned down or up.


@needs_ffmpeg
async def test_a_cut_clip_with_no_voice_takes_the_original_s_level(tmp_path: Path) -> None:
    source = await _source(tmp_path)

    async def at(volume: float) -> float:
        out = await ffmpeg.cut(
            source,
            tmp_path / f"plain-{volume}.mp4",
            start_ms=0,
            end_ms=3000,
            size=Size(320, 240),
            volume=volume,
        )
        return await _loudness(out, 0.5, 1.5)

    as_recorded, half, double = await at(1.0), await at(0.5), await at(2.0)
    assert 4 < as_recorded - half < 8, (as_recorded, half)
    assert 4 < double - as_recorded < 8, (as_recorded, double)


@needs_ffmpeg
async def test_an_untouched_video_with_no_voice_takes_the_original_s_level(tmp_path: Path) -> None:
    source = await _source(tmp_path)
    plain = await ffmpeg.stitch([source], None, tmp_path / "plain.mp4", tmp_path)
    half = await ffmpeg.stitch([source], None, tmp_path / "half.mp4", tmp_path, level=0.5)
    assert 4 < await _loudness(plain, 0.5, 1.5) - await _loudness(half, 0.5, 1.5) < 8


@needs_ffmpeg
async def test_music_goes_under_a_video_s_own_sound_with_no_voice(tmp_path: Path) -> None:
    """A subtitled video with music: its own sound stays, and the music is mixed under it at a
    steady level — no voice, so nothing for it to dip under."""
    source = await _source(tmp_path)
    bed = ffmpeg.MusicBed(path=await _music(tmp_path, 3), total_ms=3000, volume=0.5, fade_out=False)
    alone = await ffmpeg.stitch([source], None, tmp_path / "alone.mp4", tmp_path)
    scored = await ffmpeg.stitch([source], None, tmp_path / "scored.mp4", tmp_path, music=bed)
    #: A tone at half level under one at full adds about 1 dB to the mix.
    assert await _loudness(scored, 0.5, 0.5) > await _loudness(alone, 0.5, 0.5) + 0.5, "music added"
    early, late = await _loudness(scored, 0.4, 0.4), await _loudness(scored, 1.6, 0.4)
    assert abs(early - late) < 1.5, "no dip"
    probe = await ffmpeg.probe(scored)
    assert abs(probe.duration_ms - 3000) < 150


@needs_ffmpeg
async def test_music_and_a_turned_down_original_together(tmp_path: Path) -> None:
    """The original muted right down under music: what is left is the music."""
    source = await _source(tmp_path)
    bed = ffmpeg.MusicBed(path=await _music(tmp_path, 3), total_ms=3000, volume=0.5, fade_out=False)
    full = await ffmpeg.stitch([source], None, tmp_path / "full.mp4", tmp_path, music=bed)
    quiet = await ffmpeg.stitch(
        [source], None, tmp_path / "quiet.mp4", tmp_path, music=bed, level=0.0
    )
    assert await _loudness(quiet, 0.5, 1.5) < await _loudness(full, 0.5, 1.5) - 1
    assert await _loudness(quiet, 0.5, 1.5) > LOUD, "the music is still there"
