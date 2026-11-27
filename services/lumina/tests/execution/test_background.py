"""A dub keeps its upload's music and effects under the voice, with the voices taken out.

Muting the original under each line took the score out with the voice. With the voices taken
out of the upload's sound once (`execution.separate`, Spleeter), that is what plays under the
dub, straight through. No model here: the stand-in hands back what it is given, so what is
tested is how the upload is streamed through it and how the export uses what comes out.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from lumina.domain.jobs import STAGE_POOL, Pool, Stage
from lumina.domain.recipes import RECIPES, Phase
from lumina.execution import separate
from lumina.execution.compose import ffmpeg
from lumina.execution.compose.ffmpeg import Size
from tests.execution.test_dub_mix import LOUD, SILENT, _loudness, _silent_dub, _source

needs_ffmpeg = pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed")


def _as_is(samples: np.ndarray) -> np.ndarray:
    return samples


# ── Streamed through the model a few seconds at a time ────────────────────────────────────


def test_overlapping_stretches_join_into_one_with_nothing_lost_or_doubled() -> None:
    """Each stretch's first `over` samples are the last of the one before; faded across, a
    steady sound stays steady and the length is the length that went in."""
    sound = np.ones((2, 2_500), dtype=np.float32)
    chunk, over = 1_000, 100
    joined = separate.Overlapped(over)
    out, at, before = [], 0, np.zeros((2, 0), dtype=np.float32)
    while at < sound.shape[1]:
        new = sound[:, at : at + chunk - before.shape[1]]
        at += new.shape[1]
        stretch = np.concatenate([before, new], axis=1)
        out.append(joined.join(stretch, last=at >= sound.shape[1]))
        before = stretch[:, -over:]
    whole = np.concatenate(out, axis=1)
    assert whole.shape == sound.shape
    np.testing.assert_allclose(whole, sound, atol=1e-6)


def test_an_upload_ending_on_a_join_keeps_what_was_held_back() -> None:
    joined = separate.Overlapped(100)
    first = joined.join(np.ones((2, 1_000), dtype=np.float32), last=False)
    assert first.shape[1] + joined.rest().shape[1] == 1_000


@needs_ffmpeg
async def test_an_upload_comes_back_as_long_as_it_went_in(tmp_path: Path) -> None:
    """Three seconds in two-second stretches, each reaching a second back: every stretch
    joined, the end not cut short, and no dip where two meet."""
    source = await _source(tmp_path)
    out = await separate.background_of(
        source, tmp_path / "background.m4a", _as_is, rate=44_100, seconds=2
    )
    assert abs(await ffmpeg.probe_duration_ms(out) - 3_000) < 60
    assert await _loudness(out, 0.9, 1.2) > LOUD, "a dip where the stretches meet"
    assert await _loudness(out, 2.5, 0.4) > LOUD, "the end was cut short"


async def test_stretches_that_bring_nothing_new_are_refused(tmp_path: Path) -> None:
    """A stretch no longer than its overlap asks the decoder for nothing, and the decoder,
    never read again, waits for ever: refused before anything starts."""
    with pytest.raises(ValueError):
        await separate.background_of(
            tmp_path / "x.mp4", tmp_path / "y.m4a", _as_is, rate=44_100, seconds=1
        )


# ── Under the dub ─────────────────────────────────────────────────────────────────────────


async def _tone(tmp: Path, name: str = "background.m4a") -> Path:
    """Three seconds of a steady tone: the upload's music, with its voices taken out."""
    out = tmp / name
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "sine=frequency=880:sample_rate=44100:duration=3"),
        *("-ac", "2", "-c:a", "aac", str(out)),
    )
    return out


@needs_ffmpeg
async def test_under_the_dub_the_background_plays_straight_through(tmp_path: Path) -> None:
    source, dub, background = (
        await _source(tmp_path),
        await _silent_dub(tmp_path),
        await _tone(tmp_path),
    )
    out = await ffmpeg.cut_sound(
        source,
        tmp_path / "clip.wav",
        start_ms=0,
        end_ms=3000,
        audio=dub,
        keep_under=[(1000, 2000)],
        background=background,
    )
    assert await _loudness(out, 1.2, 0.6) > LOUD, "the music stopped under the line"
    assert await _loudness(out, 0.2, 0.6) > LOUD


@needs_ffmpeg
async def test_the_upload_s_own_sound_is_not_what_is_kept(tmp_path: Path) -> None:
    """The background in place of the upload's sound, not beside it: with a silent one, the
    upload's voices must not be heard anywhere."""
    source, dub = await _source(tmp_path), await _silent_dub(tmp_path)
    quiet = await _silent_dub(tmp_path, 4)
    out = await ffmpeg.cut(
        source,
        tmp_path / "clip.mp4",
        start_ms=0,
        end_ms=3000,
        size=Size(320, 240),
        audio=dub,
        keep_under=[(1000, 2000)],
        background=quiet,
    )
    assert await _loudness(out, 0.2, 0.6) < SILENT


@needs_ffmpeg
async def test_a_clip_from_mid_upload_takes_the_same_stretch_of_the_background(
    tmp_path: Path,
) -> None:
    """Cut from 1.5 s, the background is read from 1.5 s too — it is in the upload's time."""
    source, dub, background = (
        await _source(tmp_path),
        await _silent_dub(tmp_path),
        await _tone(tmp_path),
    )
    out = await ffmpeg.cut_sound(
        source,
        tmp_path / "clip.wav",
        start_ms=1500,
        end_ms=3000,
        audio=dub,
        background=background,
    )
    assert abs(await ffmpeg.probe_duration_ms(out) - 1500) < 60
    assert await _loudness(out, 0.2, 1.0) > LOUD


# ── Where it runs ─────────────────────────────────────────────────────────────────────────


def test_a_dub_takes_the_voices_out_first_in_the_asr_pool() -> None:
    """Before the voice is spoken, so the editor has it to play once the voice is ready; in
    the pool with the other models that listen to an upload, never in an export's way."""
    dubbing = [r for r, d in RECIPES.items() if d.voiced_on_request and d.needs_source]
    assert dubbing
    for recipe in dubbing:
        steps = RECIPES[recipe].phases[Phase.VOICE]
        if not RECIPES[recipe].timed_by_narration:
            assert steps[0] is Stage.SEPARATE, recipe
    assert STAGE_POOL[Stage.SEPARATE] is Pool.ASR


def test_a_narration_has_no_upload_sound_to_keep() -> None:
    for recipe, defined in RECIPES.items():
        if defined.timed_by_narration:
            assert Stage.SEPARATE not in defined.steps, recipe
