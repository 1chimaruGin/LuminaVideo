"""Where the speech is in a waveform.

Some engines return an alignment; some return only a sentence. SeamlessM4T is the second kind
— sequence-to-sequence, no word times, no way to ask for them — so a caption's timing has to
come from somewhere else, and the only honest source is where someone is actually speaking.

The audio is split on silence and each stretch of speech keeps the times it occupies. The
alternative would be handing back one caption for the whole file, or inventing offsets by
counting characters, and both are worse than measuring.

On numpy rather than torch on purpose: this is the load-bearing part of that engine, and
keeping it out of the model's environment means it is tested by the ordinary suite instead of
skipped everywhere torch is not installed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16_000
#: Silence longer than this ends a stretch. Shorter gaps are pauses inside a sentence —
#: breaking on those gives captions that flicker a word at a time.
SILENCE_MS = 420
#: A ceiling regardless, because a speaker who never pauses would otherwise be handed to the
#: model as one enormous sequence: quality falls off, and the caption would be unreadable.
MAX_MS = 12_000
#: Below this a stretch is a cough or a door, not speech worth a caption.
MIN_MS = 240
#: A 20 ms analysis window, which is the usual granularity for this and divides evenly.
WINDOW_MS = 20
#: About -46 dBFS. Below room tone on any usable recording, and under even a quiet capture.
FLOOR = 0.005


@dataclass(frozen=True, slots=True)
class Stretch:
    start_ms: int
    end_ms: int


def speaking(wave: np.ndarray) -> np.ndarray:
    """Whether someone is speaking, one answer per 20 ms window — empty if nobody ever is.

    The frame-level answer `find_speech` groups into stretches, exposed on its own because a
    caption edge wants it at that resolution: an engine that rounds its word times to a tenth
    of a second is corrected by looking at which windows around the edge are speech.

    The threshold is relative to the file's own loudness, so a quiet recording works without
    a hand-set level — but relative *alone* is not enough. On a file with no speech in it both
    quantiles are room tone a hair apart, every frame clears a threshold set between them, and
    the whole file comes back as one stretch of "speech". So there is an absolute floor as
    well.

    The floor is loudness, not contrast. Contrast cannot separate the two cases: a file that
    is *entirely* speech also has its quantiles close together, and rejecting on a narrow
    spread threw away exactly the continuous delivery that most needs captioning.
    """
    window = int(SAMPLE_RATE * WINDOW_MS / 1000)
    count = len(wave) // window
    if count == 0:
        return np.zeros(0, dtype=bool)

    #: In blocks, so an hour of audio is never widened to float64 all at once.
    scale = 32768.0 if wave.dtype == np.int16 else 1.0
    energy = np.empty(count, dtype=np.float64)
    block = 30_000  # windows: ten minutes
    for a in range(0, count, block):
        b = min(count, a + block)
        frames = wave[a * window : b * window].reshape(-1, window).astype(np.float64) / scale
        energy[a:b] = np.sqrt(np.mean(np.square(frames), axis=1))

    quiet = float(np.quantile(energy, 0.10))
    loud = float(np.quantile(energy, 0.95))
    if loud < FLOOR:
        return np.zeros(count, dtype=bool)
    threshold = quiet + (loud - quiet) * 0.12
    return energy > threshold


def find_speech(wave: np.ndarray) -> list[Stretch]:
    """Stretches of speech in a mono 16 kHz signal, by short-window energy.

    Deliberately not a neural VAD: this runs beside a 2.3B model, so the marginal accuracy of
    one would be lost in the noise while its weights and dependency would not be. Which
    windows count as speech is `speaking`'s answer.
    """
    frames = speaking(wave)
    if not frames.any():
        return []
    gap = SILENCE_MS // WINDOW_MS

    out: list[Stretch] = []
    start: int | None = None
    silent = 0

    def keep(a: int, b: int) -> None:
        if (b - a) * WINDOW_MS >= MIN_MS:
            out.append(Stretch(a * WINDOW_MS, b * WINDOW_MS))

    for i, live in enumerate(frames):
        if live:
            if start is None:
                start = i
            silent = 0
        elif start is not None:
            silent += 1
            if silent >= gap or (i - start) * WINDOW_MS >= MAX_MS:
                keep(start, i - silent + 1)
                start, silent = None, 0

    if start is not None:
        keep(start, len(frames))
    return out


#: How far either side of where a word starts it accounts for the voice: a word and the
#: breath around it. Voice further than this from every word is speech nobody wrote down.
HEARD_REACH_MS = 1_000
#: The shortest stretch of such voice worth hearing again: shorter is a sigh, a laugh, the
#: tail of a word.
UNHEARD_MS = 1_200
#: Quiet this short inside unheard voice is inside one utterance — no word is loud throughout.
UNHEARD_BREAK_MS = 400


def unheard(voice: np.ndarray, starts_ms: Sequence[int]) -> list[Stretch]:
    """Stretches of voice — `speaking`'s windows — that no word an engine heard is near.

    For an engine that can drop speech without a sign: Paraformer, decoding half a minute at
    once, wrote one line and then nothing for the sixteen seconds after it, though decoded on
    their own they were a whole exchange (15 November). Loudness says someone may be speaking;
    music says so too, so what comes back is a place to listen again, not proof of a word.
    """
    if voice.size == 0:
        return []
    covered = np.zeros(voice.size, dtype=bool)
    reach = HEARD_REACH_MS // WINDOW_MS
    for ms in starts_ms:
        at = ms // WINDOW_MS
        covered[max(0, at - reach) : at + reach] = True
    open_ = voice & ~covered

    runs: list[list[int]] = []
    edges = np.flatnonzero(np.diff(np.concatenate(([0], open_.astype(np.int8), [0]))))
    for a, b in zip(edges[::2], edges[1::2], strict=True):
        if runs and (a - runs[-1][1]) * WINDOW_MS < UNHEARD_BREAK_MS:
            runs[-1][1] = int(b)
        else:
            runs.append([int(a), int(b)])
    return [
        Stretch(a * WINDOW_MS, b * WINDOW_MS) for a, b in runs if (b - a) * WINDOW_MS >= UNHEARD_MS
    ]


def split_points(wave: np.ndarray, *, max_ms: int) -> list[int]:
    """Sample offsets at which to cut a long recording into pieces no longer than `max_ms`.

    Hosted engines take a file, not a stream, and they cap its size. Groq's is 25 MB, which
    at the mono 16 kHz PCM every ASR model wants is about thirteen minutes — and it is not
    refused politely: a larger file comes back as a 502, which reaches the creator as "that
    did not work" and tells nobody anything.

    So a long file is cut (`pieces`, for any engine with a limit). Where it is cut matters:
    slicing at a round number lands mid-word about as often as not, and the two halves of that
    word are then two wrong transcriptions rather than one right one. Each boundary is
    therefore nudged to the quietest 20 ms in the half-minute before it, which on real speech
    is a pause between sentences.
    """
    if wave.size == 0:
        return []
    window = SAMPLE_RATE * WINDOW_MS // 1000
    step = int(max_ms / 1000 * SAMPLE_RATE)
    #: How far back to look for a pause. Long enough to reach one in ordinary speech, short
    #: enough that the chunk stays comfortably under the limit.
    search = 30 * SAMPLE_RATE

    cuts: list[int] = []
    at = step
    while at < wave.size:
        lo = max(cuts[-1] + window if cuts else 0, at - search)
        if lo >= at:
            cuts.append(at)
        else:
            frames = wave[lo:at]
            usable = (frames.size // window) * window
            if usable == 0:
                cuts.append(at)
            else:
                loudness = np.abs(frames[:usable].reshape(-1, window)).mean(axis=1)
                cuts.append(lo + int(np.argmin(loudness)) * window)
        at = cuts[-1] + step
    return cuts


def pieces(audio: Path, into: Path, *, longest_ms: int) -> list[tuple[Path, int]]:
    """A mono 16-bit PCM wav cut into pieces no longer than `longest_ms`, with their offsets.

    Returns `[(path, offset_ms)]` — one entry, the file itself, when it already fits. The
    offsets are what makes the result usable: each piece is heard as though it began at zero,
    so every time an engine reports for it has to be moved back to where it belongs in the
    video. Cut where `split_points` says, on a pause.
    """
    import itertools
    import wave as wavefile

    try:
        with wavefile.open(str(audio), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate()
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            if frames / rate * 1000 <= longest_ms:
                return [(audio, 0)]
            raw = handle.readframes(frames)
    except (wavefile.Error, EOFError):
        # Not a wav this can parse. Sent whole for the engine to judge — anything
        # `extract_audio` produced is parseable, so in practice this is a caller that skipped
        # it.
        return [(audio, 0)]

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)

    edges = [0, *split_points(samples, max_ms=longest_ms), samples.size]
    out: list[tuple[Path, int]] = []
    for i, (a, b) in enumerate(itertools.pairwise(edges)):
        if b <= a:
            continue
        piece = into / f"piece{i:03d}.wav"
        with wavefile.open(str(piece), "wb") as sink:
            sink.setnchannels(1)
            sink.setsampwidth(width)
            sink.setframerate(rate)
            sink.writeframes((samples[a:b] * 32768.0).astype(np.int16).tobytes())
        out.append((piece, round(a / rate * 1000)))
    return out


def read_wav(path: Path) -> np.ndarray | None:
    """A mono 16-bit wav as int16 samples, or None if it is not one this can read.

    int16 rather than float: an hour of speech is 115 MB this way and twice that as float32,
    and `speaking` scales per block anyway. None rather than an error, because every caller
    has a sensible thing to do without the audio — keep the engine's own timings.
    """
    import wave as wavefile

    try:
        with wavefile.open(str(path), "rb") as handle:
            if handle.getsampwidth() != 2 or handle.getframerate() != SAMPLE_RATE:
                return None
            channels = handle.getnchannels()
            raw = handle.readframes(handle.getnframes())
    except (wavefile.Error, EOFError, OSError):
        return None
    samples = np.frombuffer(raw, dtype=np.int16)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1).astype(np.int16)
    return samples


def silences(path: Path, *, longer_than_ms: int) -> list[Stretch]:
    """Where a 16-bit wav, at any rate, stays under `FLOOR` for longer than `longer_than_ms`.

    For a voice track this product made, not a recording: a dub or recap is written into a
    track of digital silence (`speak.place`), so between its lines there is nothing at all and
    an absolute floor finds the gaps exactly. `speaking`'s threshold, relative to the file's
    own loudness, is for a capture with room tone under it. Raises on a file that is not a
    16-bit wav: the track is ours, and a different format is a bug to see, not audio to skip.

    In blocks, as `speaking` is, so an hour at 24 kHz is never widened to float64 at once.
    """
    import wave as wavefile

    with wavefile.open(str(path), "rb") as handle:
        if handle.getsampwidth() != 2:
            raise ValueError(f"{path.name}: {handle.getsampwidth() * 8}-bit, not 16-bit")
        rate = handle.getframerate()
        channels = handle.getnchannels()
        raw = handle.readframes(handle.getnframes())
    #: The first channel only: a voice is the same in each, and this halves the work.
    samples = np.frombuffer(raw, dtype=np.int16)[::channels]
    window = rate * WINDOW_MS // 1000
    count = len(samples) // window
    if count == 0:
        return []
    loud = np.empty(count, dtype=bool)
    block = 30_000  # windows: ten minutes
    for a in range(0, count, block):
        b = min(count, a + block)
        frames = samples[a * window : b * window].reshape(-1, window).astype(np.float64) / 32768.0
        loud[a:b] = np.sqrt(np.mean(np.square(frames), axis=1)) > FLOOR

    #: Runs of quiet windows, as [start, end) window indices.
    edges = np.diff(np.concatenate(([1], loud.astype(np.int8), [1])))
    starts = np.flatnonzero(edges == -1)
    ends = np.flatnonzero(edges == 1)
    return [
        Stretch(int(a) * WINDOW_MS, int(b) * WINDOW_MS)
        for a, b in zip(starts, ends, strict=True)
        if (b - a) * WINDOW_MS > longer_than_ms
    ]
