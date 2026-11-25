"""A creator's own Burmese voice, trained on our own machine (#65).

The way ElevenLabs' professional voices are made: minutes of the creator, not a line at a time.
They read our script pages aloud (or their own script), and add recordings they already have —
talks, podcasts, videos of them speaking — each with what they said in it, its script: no engine
we run hears Burmese well enough to learn a voice from what it heard. Every recording is listened
to as it comes in (`check_recording`) and marked clean, noisy, too quiet, too loud, or too short
to use; a noisy one has its noise taken out before training unless they say not to. Thirty
minutes is enough to train, an hour is good, three hours is best.

Once they send it, our training machine takes it (`services/voice/trainer.py`). It cuts each
recording into sentences and lines each up with its known words on our own GPU — a page read here
by when the reader moved on, an upload by its script — unsure sentences left out; then it trains
a voice as M1's was trained and hands back a version after each hour. The creator hears each and
chooses one by ear; that version is their voice in every task.

Kept on the channel as `identity["training"]`. The recordings and the voice are theirs only:
no other account is offered it, and deleting it removes both.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

#: Minutes of the creator: enough to train, good, best.
NEED_MS = 10 * 60_000
GOOD_MS = 30 * 60_000
BEST_MS = 120 * 60_000
#: Versions a training hands back, one an hour.
VERSIONS = 4
#: What the creator agrees to before anything is kept. Stored with the agreement.
CONSENT = (
    "I agree that Lumina keeps the recordings I make here and uses them to make a synthetic "
    "voice from my voice, for my own use in Lumina. I can delete the recordings and the voice "
    "at any time."
)

#: One recording: shorter than this has too little to learn from; longer, split it first.
SHORTEST_MS = 20_000
LONGEST_MS = 3 * 60 * 60_000
#: A recording's checks (thresholds as the line checks learned them, research/voice_train).
QUIET_DB = -32.0  #: the loud part quieter than this: too far from the microphone
CLIPPED = 0.002  #: more than this share of samples at full scale: too loud
NOISE_DB = -45.0  #: the quiet between words louder than this: something running behind
SPOKEN = 0.05  #: less than this share of it speech: nothing much said

CHECKS = {
    "clean": "Clean",
    "noise": "Noise behind you",
    "quiet": "Too quiet",
    "loud": "Too loud",
    "short": "Too short to use",
    "silent": "No speech heard",
}
#: Checks that leave a recording out of the minutes: there is nothing in it to train on.
UNUSABLE = frozenset({"short", "silent"})
#: The longest script an upload may have: three hours of Burmese, with room to spare.
LONGEST_TEXT = 100_000

#: The script pages, in the order the page shows them; `own` is the creator's own script.
SCRIPTS = (
    ("story", "Story", ("story",)),
    ("explain", "Explaining", ("script",)),
    ("talk", "Everyday talk", ("talk",)),
    ("viewers", "Talking to viewers", ("hook", "tell")),
)
SCRIPT_KEYS = frozenset({k for k, _, _ in SCRIPTS} | {"own"})
#: Sentences a paragraph on a script page.
PER_PARAGRAPH = 4

_VOICE = re.compile(r"^own-[0-9a-f]{12}-v[1-9]$")


@cache
def lines() -> list[dict[str, str]]:
    """The recording line set (shared with the friend recorder), headings left out."""
    raw = json.loads((Path(__file__).parents[1] / "intelligence/voice_lines.json").read_text())
    return [
        {"id": r["id"], "part": r.get("part", ""), "text": r["my"], "en": r.get("en", "")}
        for r in raw
        if not r.get("heading")
    ]


@cache
def scripts() -> list[dict[str, Any]]:
    """The script pages: each a name and its paragraphs, a few sentences each, from the line
    set in reading order."""
    out = []
    for key, name, parts in SCRIPTS:
        said = [x["text"].strip() for x in lines() if x["part"] in parts and x["text"].strip()]
        paragraphs = [
            " ".join(said[i : i + PER_PARAGRAPH]) for i in range(0, len(said), PER_PARAGRAPH)
        ]
        out.append({"key": key, "name": name, "paragraphs": paragraphs})
    return out


def voice_id(channel_id: Any, version: int) -> str:
    """How a version is named on the voice server: `own-<12 hex of the channel>-v<n>`."""
    return f"own-{str(channel_id).replace('-', '')[:12]}-v{version}"


def is_voice_id(name: str) -> bool:
    return bool(_VOICE.match(name))


def state(identity: dict[str, Any] | None) -> dict[str, Any]:
    raw = (identity or {}).get("training")
    return dict(raw) if isinstance(raw, dict) else {}


def recordings(st: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in st.get("recordings") or [] if isinstance(r, dict)]


def counts(r: dict[str, Any]) -> bool:
    """Whether a recording is trained on: something in it, and its words known — read from a
    page here, or an upload with what was said in it."""
    if r.get("check") in UNUSABLE:
        return False
    return r.get("how") == "recorded" or bool(str(r.get("text") or "").strip())


def usable_ms(st: dict[str, Any]) -> int:
    """Minutes of the creator that count toward training, in ms."""
    return sum(int(r.get("ms") or 0) for r in recordings(st) if counts(r))


#: Clear sentences the training machine needs (`services/voice/trainer.py` LEAST_CLIPS): checked
#: here before a voice is sent, so it is not approved and then stopped for too few.
LEAST_SENTENCES = 100
#: Of a script's sentences, the share the training machine keeps: the first real voice gave 179
#: of 228. The rest are too short, too long, or not said as written.
KEPT = 0.75
#: No clip is shorter than this (`services/voice/words.py` SHORTEST_S): a long script on a short
#: recording does not make more sentences than the recording can hold.
SHORTEST_CLIP_MS = 2_000
_ENDS = re.compile(r"(?<=[။?!.])\s*")


def said(r: dict[str, Any]) -> str:
    """What was said in a recording: an upload's script, or the paragraphs read here."""
    if r.get("how") == "recorded":
        return " ".join(str(m.get("text") or "") for m in r.get("marks") or [])
    return str(r.get("text") or "")


def sentences(r: dict[str, Any]) -> int:
    """About how many clear sentences the training machine will find in a recording."""
    if not counts(r):
        return 0
    n = sum(1 for x in _ENDS.split(said(r).replace("\n", " ")) if x.strip())
    return min(int(n * KEPT), int(r.get("ms") or 0) // SHORTEST_CLIP_MS)


def usable_sentences(st: dict[str, Any]) -> int:
    return sum(sentences(r) for r in recordings(st))


def _db(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0
    return float(20 * np.log10(max(rms, 1e-9)))


class Listened:
    """A recording heard through once, a few seconds at a time — a three-hour upload never sits
    in memory whole: the loudness of every 20 ms, and how many samples hit full scale."""

    FRAME = 320  #: 20 ms at 16 kHz

    def __init__(self) -> None:
        self.frames: list[float] = []
        self.samples = 0
        self.clipped = 0
        self._rest = np.zeros(0, dtype=np.float32)

    def feed(self, x: np.ndarray) -> None:
        x = np.concatenate([self._rest, x])
        whole = len(x) - len(x) % self.FRAME
        if whole:
            f = x[:whole].reshape(-1, self.FRAME)
            rms = np.sqrt(np.mean(np.square(f), axis=1))
            self.frames.extend((20 * np.log10(np.maximum(rms, 1e-9))).tolist())
            self.clipped += int(np.sum(np.abs(f) >= 0.99))
            self.samples += whole
        self._rest = x[whole:]

    @property
    def ms(self) -> int:
        return int((self.samples + len(self._rest)) * 1000 / 16_000)


def check_of(heard: Listened) -> str:
    """What a whole recording sounds like, as one of `CHECKS`."""
    if heard.ms < SHORTEST_MS:
        return "short"
    frames = np.array(heard.frames)
    loud = float(np.percentile(frames, 90))
    floor = float(np.percentile(frames, 10))
    #: Speech: well above the recording's own quiet. Silence, or a steady hum alone, has none.
    if float(np.mean(frames > max(floor + 10, loud - 20))) < SPOKEN or loud < -60:
        return "silent"
    if heard.clipped / max(1, heard.samples) > CLIPPED:
        return "loud"
    if loud < QUIET_DB:
        return "quiet"
    if floor > NOISE_DB and loud - floor < 25:
        return "noise"
    return "clean"


def check_samples(x: np.ndarray) -> tuple[int, str]:
    """A recording's length and check, from its samples (mono, 16 kHz, -1..1)."""
    heard = Listened()
    heard.feed(x.astype(np.float32))
    return heard.ms, check_of(heard)


async def check_recording(path: Path) -> tuple[int, str]:
    """A recording's length and check, read from the file a few seconds at a time."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path),
        "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    heard = Listened()
    assert proc.stdout is not None
    pending = b""
    try:
        while chunk := await proc.stdout.read(16_000 * 4 * 4):
            pending += chunk
            whole = len(pending) - len(pending) % 4
            heard.feed(np.frombuffer(pending[:whole], dtype=np.float32))
            pending = pending[whole:]
            if heard.ms > LONGEST_MS:
                break
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        await proc.wait()
    return heard.ms, check_of(heard)
