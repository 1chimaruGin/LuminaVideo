"""An upload's sound with its voices taken out: what a dub keeps under its voice.

Muting the original under each line was all a dub had, and it took the score and the room
out with the voice — music that stopped at every line and came back after it. With the
voices taken out instead, the rest plays straight through and the dub sits on it, as a dub
is mixed for broadcast.

The model is `vendors.local.Spleeter`; this streams an upload through it. Decoded by one
ffmpeg, handed to the model `Spleeter.SECONDS` at a time — it decodes all it is given at
once, and a whole episode at once ran out of memory — and written by another as AAC, so
however long the upload, no more than a few seconds of it is ever in memory. Each stretch
overlaps the one before by `OVERLAP_S`, faded from one into the other (`Overlapped`): cut
back to back, every join was a click where the model had started over.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import numpy as np
import structlog

log = structlog.get_logger(__name__)

#: How far each stretch reaches back into the one before, faded across.
OVERLAP_S = 1
#: How the background is kept: AAC, which the editor plays and every export reads.
BITRATE = "192k"
#: Two channels of 32-bit floats.
_FRAME_BYTES = 2 * 4


class Overlapped:
    """The model's answers for overlapping stretches, joined into one: each stretch's first
    `over` samples are the last `over` of the stretch before, so the two are faded one into
    the other there and the rest is written as it came."""

    def __init__(self, over: int) -> None:
        self.over = over
        self._tail: np.ndarray | None = None

    def join(self, piece: np.ndarray, *, last: bool) -> np.ndarray:
        """What can be written now of `piece` (2, n): all of it if `last`, else all but the
        part the next stretch will fade into."""
        if self._tail is not None:
            k = min(self._tail.shape[1], piece.shape[1])
            rise = np.linspace(0.0, 1.0, k, dtype=np.float32)
            piece = piece.copy()
            piece[:, :k] = self._tail[:, :k] * (1 - rise) + piece[:, :k] * rise
        if last:
            self._tail = None
            return piece
        keep = min(self.over, piece.shape[1])
        self._tail = piece[:, piece.shape[1] - keep :]
        return piece[:, : piece.shape[1] - keep]

    def rest(self) -> np.ndarray:
        """What was held back for a stretch that never came: the upload ended on a join."""
        tail, self._tail = self._tail, None
        return tail if tail is not None else np.zeros((2, 0), dtype=np.float32)


async def background_of(
    video: Path,
    out: Path,
    background: Callable[[np.ndarray], np.ndarray],
    *,
    rate: int,
    seconds: int,
) -> Path:
    """Write `video`'s sound without its voices to `out` (.m4a). `background` is the model:
    float32 (2, n) at `rate` in, the same shape out."""
    chunk = seconds * rate
    over = OVERLAP_S * rate
    #: Each stretch must bring something new, or the decoder is left waiting to be read.
    if chunk <= over:
        raise ValueError(f"stretches of {seconds}s cannot overlap by {OVERLAP_S}s")
    decode = await asyncio.create_subprocess_exec(
        *("ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "2", "-ar", str(rate)),
        *("-f", "f32le", "-"),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    encode = await asyncio.create_subprocess_exec(
        *("ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "2", "-i", "-"),
        *("-c:a", "aac", "-b:a", BITRATE, "-movflags", "+faststart", str(out)),
        stdin=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert decode.stdout is not None and decode.stderr is not None
    assert encode.stdin is not None and encode.stderr is not None
    decode_err, encode_err = decode.stderr, encode.stderr
    joined = Overlapped(over)
    before = np.zeros((2, 0), dtype=np.float32)
    stretches = 0

    async def write(samples: np.ndarray) -> None:
        if samples.shape[1]:
            assert encode.stdin is not None
            encode.stdin.write(np.ascontiguousarray(samples.T, dtype=np.float32).tobytes())
            await encode.stdin.drain()

    try:
        while True:
            wanted = chunk - before.shape[1]
            try:
                raw = await decode.stdout.readexactly(wanted * _FRAME_BYTES)
            except asyncio.IncompleteReadError as short:
                raw = short.partial[: len(short.partial) // _FRAME_BYTES * _FRAME_BYTES]
            new = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).T
            if new.shape[1] == 0:
                await write(joined.rest())
                break
            stretch = np.concatenate([before, new], axis=1)
            last = new.shape[1] < wanted
            #: The model is every core for a few seconds: off the event loop.
            await write(joined.join(await asyncio.to_thread(background, stretch), last=last))
            stretches += 1
            if last:
                break
            before = stretch[:, stretch.shape[1] - over :]
        encode.stdin.close()
        _, decoded = await asyncio.gather(decode.wait(), decode_err.read())
        _, encoded = await asyncio.gather(encode.wait(), encode_err.read())
    except BaseException:
        for proc in (decode, encode):
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        await asyncio.to_thread(out.unlink, missing_ok=True)
        raise
    ok = decode.returncode == 0 and encode.returncode == 0
    if not ok or not await asyncio.to_thread(out.exists):
        await asyncio.to_thread(out.unlink, missing_ok=True)
        detail = (decoded or encoded).decode(errors="replace")[-300:]
        raise RuntimeError(f"separating the voices failed: {detail}")
    log.info("separate.done", stretches=stretches)
    return out
