"""A creator's own Burmese voice, trained on our own machine (#65).

The creator reads the line set the friend recorder uses — half everyday talk, half narration —
one take a line. Each take is listened to as it comes in (`check`) and flagged when it is too
quiet, clipped, cut off, noisy, or too short or long, so they can record it again before
sending. Once they send it, our training machine takes it (`services/voice/trainer.py`): it
trains a voice as M1's was trained, and hands back a version after each hour. The creator
hears each and chooses one by ear; that version is their voice in every task.

Kept on the channel as `identity["training"]`. The recordings and the voice are theirs only:
no other account is offered it, and deleting it removes both.
"""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from lumina.execution.compose import ffmpeg

#: Takes needed before a voice can be trained: enough of both halves to learn the voice from.
MIN_TAKES = 200
#: Versions a training hands back, one an hour.
VERSIONS = 4
#: What the creator agrees to before anything is kept. Stored with the agreement.
CONSENT = (
    "I agree that Lumina keeps the recordings I make here and uses them to make a synthetic "
    "voice from my voice, for my own use in Lumina. I can delete the recordings and the voice "
    "at any time."
)

#: A take's checks, as the voice training learned them (research/voice_train/clean.py).
SHORTEST_MS, LONGEST_MS = 600, 20_000
QUIET_DB = -32.0  #: the loud part of the take quieter than this: too far from the microphone
CLIPPED = 0.002  #: more than this share of samples at full scale
CUT_DB = -28.0  #: still this loud in the last 120 ms: the line ran past the end
NOISE_DB = -45.0  #: the quiet between words louder than this: something running behind

FLAGS = {
    "short": "Too short",
    "long": "Too long",
    "quiet": "Too quiet",
    "clipped": "Too loud",
    "cut": "Cut off at the end",
    "noise": "Noise behind you",
}

_VOICE = re.compile(r"^own-[0-9a-f]{12}-v[1-9]$")


@cache
def lines() -> list[dict[str, str]]:
    """The line set, in reading order, headings left out."""
    raw = json.loads((Path(__file__).parents[1] / "intelligence/voice_lines.json").read_text())
    return [
        {"id": r["id"], "part": r.get("part", ""), "text": r["my"], "en": r.get("en", "")}
        for r in raw
        if not r.get("heading")
    ]


def line(line_id: str) -> dict[str, str] | None:
    return next((x for x in lines() if x["id"] == line_id), None)


def voice_id(channel_id: Any, version: int) -> str:
    """How a version is named on the voice server: `own-<12 hex of the channel>-v<n>`."""
    return f"own-{str(channel_id).replace('-', '')[:12]}-v{version}"


def is_voice_id(name: str) -> bool:
    return bool(_VOICE.match(name))


def state(identity: dict[str, Any] | None) -> dict[str, Any]:
    raw = (identity or {}).get("training")
    return dict(raw) if isinstance(raw, dict) else {}


def ready_takes(st: dict[str, Any]) -> int:
    return len(st.get("takes") or {})


def _db(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0
    return float(20 * np.log10(max(rms, 1e-9)))


def flags_of(x: np.ndarray, rate: int) -> list[str]:
    """What is wrong with a take, from its samples (mono, -1..1)."""
    ms = int(len(x) * 1000 / rate)
    if ms < SHORTEST_MS:
        return ["short"]
    out: list[str] = []
    if ms > LONGEST_MS:
        out.append("long")
    hop = max(1, rate // 100)
    frames = np.array([_db(x[i : i + hop]) for i in range(0, len(x) - hop + 1, hop)])
    if frames.size == 0:
        return ["short"]
    loud = float(np.percentile(frames, 90))
    if loud < QUIET_DB:
        out.append("quiet")
    if float(np.mean(np.abs(x) >= 0.99)) > CLIPPED:
        out.append("clipped")
    if _db(x[-int(0.12 * rate) :]) > max(CUT_DB, loud - 12):
        out.append("cut")
    if float(np.percentile(frames, 10)) > NOISE_DB and loud - float(np.percentile(frames, 10)) < 25:
        out.append("noise")
    return out


async def check(path: Path) -> tuple[int, list[str]]:
    """A take's length and what is wrong with it, read from the file."""
    with tempfile.TemporaryDirectory(prefix="lumina-take-") as tmp:
        raw = Path(tmp) / "take.f32"
        await ffmpeg.run("-i", str(path), "-ac", "1", "-ar", "16000", "-f", "f32le", str(raw))
        x = np.frombuffer(await asyncio.to_thread(raw.read_bytes), dtype=np.float32)
    return int(len(x) * 1000 / 16000), flags_of(x, 16000)
