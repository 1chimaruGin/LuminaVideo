"""Lumina's own trained voices, spoken over HTTP: the `house` speech engine's other half.

One process holds the VoxCPM2 base model once and every trained voice beside it. Each voice is a
LoRA of the same shape, so changing voice is copying 72 MB of weights in place, not loading a
model. Lines are spoken one at a time, because there is one GPU.

What a voice is made of — its checkpoint, the reference clip that steadies it, the languages it
was trained on — is read from a config file kept with the voices, outside the repository; nothing
here names a voice or its recordings.

    research/voice_train/.venv/bin/python services/voice/server.py --config CONFIG.json [--port 8010]

The config:

    {"voices": {"m1": {"ckpt": "/abs/ckpt/dir", "ref": "/abs/ref.wav", "languages": ["my"]}, ...}}

`HOUSE_VOICE_KEY` in the environment, when set, is the bearer token every request but /health
must carry.

How a line is read follows what was learned making the voices by ear:

- Sentence by sentence, each its own take, joined with a half-second gap — the reading the
  voices were judged on.
- A take with a stray sound after its last word is read again with the next seed, up to three
  times; after that the first take is kept whole. Never cut: the closing "t" of a final တယ်
  looks exactly like a stray ending, and trimming cut real words.
- Known misreadings are respelled in the text the voice is given, and only there: the captions
  keep the real spelling. The list is the creator's, a word at a time, and grows by ear.
- No time-stretching: a stretched clone stops sounding like the person.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

log = logging.getLogger("house-voice")

#: Silence between two sentences of one line, as the voices were heard and approved.
GAP_S = 0.5
#: Seeds tried, in order, before the first take is kept whole.
SEEDS = (7, 8, 9)
#: The longest line taken. A dub line is a sentence or two; a page of text is a mistake.
MAX_CHARS = 1_000

#: Spoken differently from how it is written, by language: what the voice is given instead.
#: The creator's list — add a word only when they have heard it wrong.
RESPELL: dict[str, dict[str, str]] = {
    "my": {"နာရီ": "နာယီ"},
}
#: Marks a reader pauses at and the model reads as noise, by language: what it is given instead.
PAUSES: dict[str, list[tuple[str, str]]] = {
    "my": [(" — ", "၊ "), ("—", "၊"), (":", "၊"), ("…", "၊")],
}
#: Where a line is split into sentences: after each of these.
_SENTENCE = re.compile(r"(?<=[။?!\n])")


@dataclass(frozen=True)
class Voice:
    id: str
    ckpt: Path
    ref: Path
    languages: tuple[str, ...]


def read_config(path: Path) -> dict[str, Voice]:
    data = json.loads(path.read_text())
    voices = {}
    for vid, v in data["voices"].items():
        voice = Voice(vid, Path(v["ckpt"]), Path(v["ref"]), tuple(v.get("languages", ["my"])))
        if not (voice.ckpt / "lora_weights.safetensors").exists():
            raise SystemExit(f"{vid}: no lora_weights.safetensors in its ckpt folder")
        if not voice.ref.exists():
            raise SystemExit(f"{vid}: its reference clip is missing")
        voices[vid] = voice
    if not voices:
        raise SystemExit("no voices in the config")
    return voices


def spoken(text: str, language: str) -> str:
    """The text as the voice is given it: pauses as pauses, known misreadings respelled."""
    for mark, pause in PAUSES.get(language, []):
        text = text.replace(mark, pause)
    for wrong, right in RESPELL.get(language, {}).items():
        text = text.replace(wrong, right)
    return " ".join(text.split())


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


# The stray-ending check, as research/voice_train/stray.py measures it (thresholds tuned by ear).
HOP_S, QUIET_DB, MIN_GAP_S, MAX_BURST_S = 0.01, -35.0, 0.05, 0.2
LONG_GAP_S, MAX_LONG_BURST_S = 0.3, 0.8


def stray_start(x: np.ndarray, sr: int) -> int | None:
    """The sample where the gap before a stray ending begins, or None if the take ends cleanly.
    Only ever a reason to read again — never a place to cut."""
    hop = int(HOP_S * sr)
    db = np.array(
        [20 * np.log10(np.sqrt(np.mean(x[i : i + hop] ** 2)) + 1e-9) for i in range(0, len(x) - hop, hop)]
    )
    loud = np.where(db > QUIET_DB)[0]
    if not len(loud):
        return None
    end = loud[-1]
    i = end
    while i >= 0 and (end - i) * HOP_S <= MAX_LONG_BURST_S:
        if db[i] <= QUIET_DB:
            j = i
            while j >= 0 and db[j] <= QUIET_DB:
                j -= 1
            gap, burst = (i - j) * HOP_S, (end - i) * HOP_S
            if j >= 0 and (gap >= LONG_GAP_S or (gap >= MIN_GAP_S and burst <= MAX_BURST_S)):
                return (j + 1) * hop
            i = j
        else:
            i -= 1
    return None


class Speaker:
    """The model, the voice it currently wears, and the lock that keeps the GPU to one line."""

    def __init__(self, voices: dict[str, Voice]) -> None:
        from voxcpm import VoxCPM
        from voxcpm.model.voxcpm2 import LoRAConfig

        self.voices = voices
        first = next(iter(voices.values()))
        info = json.loads((first.ckpt / "lora_config.json").read_text())
        for v in voices.values():
            other = json.loads((v.ckpt / "lora_config.json").read_text())
            if other != info:
                raise SystemExit(f"{v.id}: its LoRA is not the same shape as {first.id}'s")
        started = time.monotonic()
        self.model = VoxCPM.from_pretrained(
            hf_model_id=info["base_model"],
            load_denoiser=False,
            optimize=True,
            lora_config=LoRAConfig(**info["lora_config"]),
            lora_weights_path=str(first.ckpt),
        )
        self.rate = self.model.tts_model.sample_rate
        self.wearing = first.id
        self.lock = threading.Lock()
        log.info("loaded %d voices in %.0fs", len(voices), time.monotonic() - started)

    def _wear(self, voice: Voice) -> None:
        if self.wearing != voice.id:
            _loaded, skipped = self.model.load_lora(str(voice.ckpt))
            if skipped:
                raise RuntimeError(f"{voice.id}: {len(skipped)} LoRA weights did not fit the model")
            self.wearing = voice.id

    def _take(self, text: str, voice: Voice) -> tuple[np.ndarray, int]:
        first = None
        for n, seed in enumerate(SEEDS, 1):
            x = np.asarray(
                self.model.generate(
                    text=text,
                    cfg_value=2.0,
                    inference_timesteps=10,
                    seed=seed,
                    reference_wav_path=str(voice.ref),
                ),
                dtype=np.float32,
            )
            if stray_start(x, self.rate) is None:
                return x, n
            first = x if first is None else first
        assert first is not None
        return first, len(SEEDS)

    def say(self, text: str, voice: Voice, language: str) -> tuple[bytes, int]:
        """The line as a 16-bit mono WAV, and how many takes it needed."""
        parts = sentences(spoken(text, language))
        gap = np.zeros(int(GAP_S * self.rate), dtype=np.float32)
        out: list[np.ndarray] = []
        takes = 0
        with self.lock:
            self._wear(voice)
            for k, sentence in enumerate(parts):
                x, n = self._take(sentence, voice)
                takes += n
                out += [gap, x] if k else [x]
        audio = np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
        buf = io.BytesIO()
        sf.write(buf, np.clip(audio, -1.0, 1.0), self.rate, subtype="PCM_16", format="WAV")
        return buf.getvalue(), takes


class Line(BaseModel):
    voice: str
    text: str = Field(max_length=MAX_CHARS)
    language: str = "my"


#: A voice trained from a creator's own recordings (#65): `own-<12 hex>-v<n>`, kept under the
#: own-voices folder by the training machine (`trainer.py`), found when first asked for.
OWN = re.compile(r"^own-[0-9a-f]{12}-v[1-9]$")


def own_voice(root: Path | None, vid: str) -> Voice | None:
    """A creator's trained voice from the own-voices folder, if it is there and whole."""
    if root is None or not OWN.match(vid):
        return None
    folder = root / vid
    if not (folder / "lora_weights.safetensors").exists() or not (folder / "ref.wav").exists():
        return None
    return Voice(vid, folder, folder / "ref.wav", ("my",))


def make_app(
    voices: dict[str, Voice],
    own_root: Path | None = None,
    refresh: Callable[[], None] | None = None,
) -> FastAPI:
    """The server. `own_root` is where creators' trained voices are put; `refresh`, when the
    folder is a shared volume, sees what was put there since this server started."""
    app = FastAPI(title="Lumina house voices", docs_url=None, redoc_url=None)
    key = os.environ.get("HOUSE_VOICE_KEY", "")
    speaker: dict[str, Speaker] = {}

    def allowed(authorization: str | None = Header(default=None)) -> None:
        if key and authorization != f"Bearer {key}":
            raise HTTPException(401, "wrong or missing key")

    @app.on_event("startup")
    def load() -> None:
        speaker["it"] = Speaker(voices)

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"ready": "it" in speaker}

    @app.get("/voices", dependencies=[Depends(allowed)])
    def listed() -> list[dict[str, object]]:
        return [{"id": v.id, "languages": list(v.languages)} for v in voices.values()]

    def find(vid: str) -> Voice | None:
        voice = voices.get(vid) or own_voice(own_root, vid)
        if voice is None and refresh is not None and OWN.match(vid):
            refresh()
            voice = own_voice(own_root, vid)
        return voice

    @app.post("/speak", dependencies=[Depends(allowed)])
    def speak(line: Line) -> Response:
        voice = find(line.voice)
        if voice is None:
            raise HTTPException(404, f"no voice {line.voice!r}")
        if line.language not in voice.languages:
            raise HTTPException(400, f"{line.voice} does not speak {line.language!r}")
        if not line.text.strip():
            raise HTTPException(400, "nothing to say")
        it = speaker.get("it")
        if it is None:
            raise HTTPException(503, "still loading", headers={"Retry-After": "20"})
        started = time.monotonic()
        wav, takes = it.say(line.text, voice, line.language)
        log.info(
            "said voice=%s chars=%d takes=%d in %.1fs",
            voice.id,
            len(line.text),
            takes,
            time.monotonic() - started,
        )
        return Response(wav, media_type="audio/wav", headers={"X-Takes": str(takes)})

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--own", type=Path, default=None, help="creators' trained voices")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    app = make_app(read_config(args.config), own_root=args.own)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
