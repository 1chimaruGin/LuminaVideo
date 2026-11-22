"""A creator's recordings made into sentences with their words, for training their voice (#65).

Run by `trainer.py` with the training environment's python (it has torch); everything here is
on our own GPU, nothing is paid for. For each recording, already cleaned to 16 kHz mono:

1. the pauses are found from its loudness, and it is cut there into pieces of 2-15 s;
2. a page read in Lumina has its words already — the paragraphs, and when the reader moved on
   to each — so each paragraph's sentences are lined up with the voice by Meta's MMS aligner
   (`torchaudio.pipelines.MMS_FA`, on romanised text), and each sentence is cut out with its
   words; a sentence the aligner is unsure of (re-read, skipped, stumbled) is left out;
3. a recording the creator already had is heard by MMS speech recognition (`facebook/mms-1b-all`,
   Burmese), a piece at a time, and a piece it is unsure of is left out.

What comes out is the manifest VoxCPM's fine-tuning reads: one JSON line a clip, its audio, its
words and its length in seconds.

    python words.py --job job.json --clips out/clips --out out/train.jsonl

`job.json`: {"recordings": [{"id", "how", "wav", "marks": [{"at_ms", "text"}]}]}.

The training environment needs `torch`, `torchaudio`, `transformers` and `uroman` besides
VoxCPM's own (`pip install transformers uroman`).
"""

from __future__ import annotations

import argparse
import json
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16_000
FRAME = 320  #: 20 ms
#: A pause long enough to cut at, and the lengths a clip may be.
PAUSE_MS = 300
SHORTEST_S, LONGEST_S = 2.0, 15.0
#: Silence kept either side of a cut, so no word loses its first or last sound.
PAD_MS = 120
#: Below these, the aligner or the recogniser is unsure, and the sentence is left out.
ALIGN_SURE = 0.45
HEAR_SURE = 0.80
#: Where Burmese (and the creator's own script) ends a sentence.
_ENDS = re.compile(r"(?<=[။?!.])\s*")


# ------------------------------------------------------------------ pieces that need no model


def loudness(x: np.ndarray) -> np.ndarray:
    """The loudness of every 20 ms, in dB."""
    whole = len(x) - len(x) % FRAME
    if not whole:
        return np.zeros(0)
    rms = np.sqrt(np.mean(np.square(x[:whole].reshape(-1, FRAME)), axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-9))


def spoken(db: np.ndarray) -> np.ndarray:
    """Which 20 ms are speech: well above the recording's own quiet."""
    if not db.size:
        return np.zeros(0, dtype=bool)
    floor = float(np.percentile(db, 10))
    loud = float(np.percentile(db, 95))
    return db > max(floor + 12, loud - 30, -55)


def pieces(db: np.ndarray) -> list[tuple[int, int]]:
    """Where to cut a recording, as (start, end) in ms: speech joined across short gaps, cut at
    pauses, each piece 2-15 s (a longer stretch without a pause is cut at its quietest point)."""
    talk = spoken(db)
    step = FRAME * 1000 // RATE
    runs: list[list[int]] = []
    i = 0
    while i < len(talk):
        if not talk[i]:
            i += 1
            continue
        j = i
        while j < len(talk) and talk[j]:
            j += 1
        if runs and (i - runs[-1][1]) * step < PAUSE_MS:
            runs[-1][1] = j
        else:
            runs.append([i, j])
        i = j
    out: list[tuple[int, int]] = []
    cur: list[int] | None = None
    for a, b in runs:
        if cur is None:
            cur = [a, b]
        elif (b - cur[0]) * step <= LONGEST_S * 1000:
            cur[1] = b
        else:
            out.extend(_fit(cur, db, step))
            cur = [a, b]
    if cur is not None:
        out.extend(_fit(cur, db, step))
    return [(a, b) for a, b in out if (b - a) >= SHORTEST_S * 1000]


def _fit(run: list[int], db: np.ndarray, step: int) -> list[tuple[int, int]]:
    """A stretch of speech in ms, cut at its quietest points until each part fits."""
    a, b = run
    if (b - a) * step <= LONGEST_S * 1000:
        return [(a * step, b * step)]
    lo, hi = a + int(SHORTEST_S * 1000 / step), b - int(SHORTEST_S * 1000 / step)
    if hi <= lo:
        return [(a * step, b * step)]
    cut = lo + int(np.argmin(db[lo:hi]))
    return _fit([a, cut], db, step) + _fit([cut, b], db, step)


def sentences(text: str) -> list[str]:
    """A paragraph's sentences, as the reader says them."""
    return [s.strip() for s in _ENDS.split(text) if s.strip()]


def windows(marks: list[dict[str, Any]], ms: int) -> list[tuple[int, int, str]]:
    """Each paragraph read here, with where it was read: from when the reader moved on to it
    until they moved on again (or the recording ended)."""
    ordered = sorted(marks, key=lambda m: m["at_ms"])
    out = []
    for k, m in enumerate(ordered):
        end = ordered[k + 1]["at_ms"] if k + 1 < len(ordered) else ms
        text = str(m.get("text", "")).strip()
        if text and end - m["at_ms"] >= 1000:
            out.append((int(m["at_ms"]), int(min(end, ms)), text))
    return out


def padded(a_ms: int, b_ms: int, ms: int) -> tuple[int, int]:
    return max(0, a_ms - PAD_MS), min(ms, b_ms + PAD_MS)


@dataclass
class Clip:
    audio: str
    text: str
    duration: float

    def row(self) -> dict[str, Any]:
        return {"audio": self.audio, "text": self.text, "duration": round(self.duration, 2)}


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1, f"{path}: not 16 kHz mono"
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


# ------------------------------------------------------------------ the models


class Aligner:
    """Known words lined up with the voice: MMS forced alignment on romanised text."""

    def __init__(self, device: str) -> None:
        import torchaudio
        import uroman

        self.bundle = torchaudio.pipelines.MMS_FA
        self.model = self.bundle.get_model().to(device)
        self.tokenizer = self.bundle.get_tokenizer()
        self.align = self.bundle.get_aligner()
        self.roman = uroman.Uroman()
        self.device = device

    def _words(self, sentence: str) -> list[str]:
        latin = self.roman.romanize_string(sentence, lcode="mya").lower()
        latin = re.sub(r"[^a-z' ]", " ", latin)
        return [w for w in latin.split() if w]

    def spans(self, x: np.ndarray, said: list[str]) -> list[tuple[int, int, float] | None]:
        """Each sentence's start and end in `x` in ms, and how sure the aligner is; None for a
        sentence with nothing to align."""
        import torch

        words = [self._words(s) for s in said]
        flat = [w for ws in words for w in ws]
        if not flat:
            return [None] * len(said)
        with torch.inference_mode():
            emission, _ = self.model(torch.from_numpy(x).unsqueeze(0).to(self.device))
            token_spans = self.align(emission[0], self.tokenizer(flat))
        ratio = len(x) / RATE * 1000 / emission.size(1)
        out: list[tuple[int, int, float] | None] = []
        k = 0
        for ws in words:
            if not ws:
                out.append(None)
                continue
            mine = token_spans[k : k + len(ws)]
            k += len(ws)
            start = int(mine[0][0].start * ratio)
            end = int(mine[-1][-1].end * ratio)
            score = float(np.mean([t.score for w in mine for t in w]))
            out.append((start, end, score))
        return out


class Hearer:
    """Speech heard where the words are not known: MMS recognition, Burmese."""

    def __init__(self, device: str) -> None:
        from transformers import AutoProcessor, Wav2Vec2ForCTC

        name = "facebook/mms-1b-all"
        self.processor = AutoProcessor.from_pretrained(name, target_lang="mya")
        self.model = Wav2Vec2ForCTC.from_pretrained(
            name, target_lang="mya", ignore_mismatched_sizes=True
        ).to(device)
        self.device = device

    def hear(self, x: np.ndarray) -> tuple[str, float]:
        """The words, and how sure it is of them (the mean chance of each letter it chose)."""
        import torch

        inputs = self.processor(x, sampling_rate=RATE, return_tensors="pt").to(self.device)
        with torch.inference_mode():
            logits = self.model(**inputs).logits[0]
        probs = torch.softmax(logits, dim=-1)
        best = probs.max(dim=-1)
        blank = self.processor.tokenizer.pad_token_id
        letters = best.indices != blank
        sure = float(best.values[letters].mean()) if bool(letters.any()) else 0.0
        text = self.processor.decode(best.indices).strip()
        return text, sure


# ------------------------------------------------------------------ a recording, into clips


def from_script(rec: dict[str, Any], x: np.ndarray, aligner: Aligner, clips: Path) -> list[Clip]:
    out = []
    ms = len(x) * 1000 // RATE
    for p, (a, b, text) in enumerate(windows(rec.get("marks") or [], ms)):
        said = sentences(text)
        chunk = x[a * RATE // 1000 : b * RATE // 1000]
        for s, (sentence, span) in enumerate(zip(said, aligner.spans(chunk, said), strict=True)):
            if span is None or span[2] < ALIGN_SURE:
                continue
            lo, hi = padded(a + span[0], a + span[1], ms)
            if not SHORTEST_S * 1000 <= hi - lo <= LONGEST_S * 1000 + 2 * PAD_MS:
                continue
            path = clips / f"{rec['id']}-{p:03d}-{s:02d}.wav"
            write_wav(path, x[lo * RATE // 1000 : hi * RATE // 1000])
            out.append(Clip(str(path.resolve()), sentence, (hi - lo) / 1000))
    return out


def from_upload(rec: dict[str, Any], x: np.ndarray, hearer: Hearer, clips: Path) -> list[Clip]:
    out = []
    ms = len(x) * 1000 // RATE
    for k, (a, b) in enumerate(pieces(loudness(x))):
        lo, hi = padded(a, b, ms)
        piece = x[lo * RATE // 1000 : hi * RATE // 1000]
        text, sure = hearer.hear(piece)
        if sure < HEAR_SURE or len(text) < 4:
            continue
        path = clips / f"{rec['id']}-{k:04d}.wav"
        write_wav(path, piece)
        out.append(Clip(str(path.resolve()), text, (hi - lo) / 1000))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--job", required=True)
    parser.add_argument("--clips", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    job = json.loads(Path(args.job).read_text())
    clips = Path(args.clips).resolve()
    clips.mkdir(parents=True, exist_ok=True)
    recs = job["recordings"]
    aligner = Aligner(device) if any(r.get("marks") for r in recs) else None
    hearer = Hearer(device) if any(not r.get("marks") for r in recs) else None
    rows: list[dict[str, Any]] = []
    for n, rec in enumerate(recs):
        x = read_wav(Path(rec["wav"]))
        if rec.get("marks"):
            assert aligner is not None
            made = from_script(rec, x, aligner, clips)
        else:
            assert hearer is not None
            made = from_upload(rec, x, hearer, clips)
        rows.extend(c.row() for c in made)
        print(json.dumps({"done": n + 1, "of": len(recs), "clips": len(rows)}), flush=True)
    Path(args.out).write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf8"
    )


if __name__ == "__main__":
    main()
