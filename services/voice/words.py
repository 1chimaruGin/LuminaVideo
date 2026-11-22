"""A creator's recordings made into sentences with their words, for training their voice (#65).

Run by `trainer.py` with the training environment's python (it has torch); everything here is
on our own GPU, nothing is paid for. For each recording, already cleaned to 16 kHz mono:

1. a page read in Lumina has its words already — the paragraphs, and when the reader moved on
   to each — so each paragraph's sentences are lined up with the voice by Meta's MMS aligner
   (`torchaudio.pipelines.MMS_FA`, on romanised text), and each sentence is cut out with its
   words;
2. a recording the creator already had comes with its script — what they said in it — and is
   walked through a paragraph at a time: where the next paragraph should be is guessed from how
   fast they speak, it is lined up within a stretch around there, and the walk goes on from
   where it was found;
3. either way, the aligner may say "something else" at each end of a stretch (MMS's `*`), so a
   re-read, an aside or a page turn is passed over rather than forced onto the words, and a
   sentence it is unsure of (skipped, stumbled, not said) is left out.

No engine we run hears Burmese well enough to learn a voice from what it heard (measured on the
owner's own recordings, 22 Nov 2026: MMS recognition got a third of the letters wrong, Seamless
a fifth), so a recording without its words is not trained on.

What comes out is the manifest VoxCPM's fine-tuning reads: one JSON line a clip, its audio, its
words and its length in seconds.

    python words.py --job job.json --clips out/clips --out out/train.jsonl

`job.json`: {"recordings": [{"id", "how", "wav", "marks": [{"at_ms", "text"}], "text"}]}.

The training environment needs `torch`, `torchaudio` and `uroman` besides VoxCPM's own
(`pip install uroman`).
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
#: The lengths a clip may be.
SHORTEST_S, LONGEST_S = 2.0, 15.0
#: Silence kept either side of a cut, so no word loses its first or last sound.
PAD_MS = 120
#: Below this, the aligner is unsure, and the sentence is left out.
ALIGN_SURE = 0.45
#: Sentences a paragraph, walking an upload's script.
PER_PARAGRAPH = 4
#: Around where a paragraph should be: this much before, and its guessed length this many
#: times over plus this much after.
BEFORE_MS, OVER, AFTER_MS = 4_000, 1.6, 6_000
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


def sentences(text: str) -> list[str]:
    """A paragraph's sentences, as the reader says them."""
    return [s.strip() for s in _ENDS.split(text) if s.strip()]


def paragraphs(text: str) -> list[list[str]]:
    """An upload's script as paragraphs of a few sentences each."""
    said = sentences(text.replace("\n", " "))
    return [said[i : i + PER_PARAGRAPH] for i in range(0, len(said), PER_PARAGRAPH)]


def around(cursor_ms: int, guess_ms: float, ms: int) -> tuple[int, int]:
    """Where to look for the next paragraph: a little before where the last one ended, to well
    past where it should end."""
    return max(0, cursor_ms - BEFORE_MS), min(ms, int(cursor_ms + guess_ms * OVER + AFTER_MS))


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

    def letters(self, sentence: str) -> int:
        """How long a sentence is to say, in romanised letters."""
        return sum(len(w) for w in self._words(sentence))

    def spans(self, x: np.ndarray, said: list[str]) -> list[tuple[int, int, float] | None]:
        """Each sentence's start and end in `x` in ms, and how sure the aligner is; None for a
        sentence with nothing to align. "Something else" may come before and after them."""
        import torch

        words = [self._words(s) for s in said]
        flat = [w for ws in words for w in ws]
        if not flat:
            return [None] * len(said)
        with torch.inference_mode():
            emission, _ = self.model(torch.from_numpy(x).unsqueeze(0).to(self.device))
            token_spans = self.align(emission[0], self.tokenizer(["*", *flat, "*"]))[1:-1]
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
            clip = cut_out(rec["id"], f"{p:03d}-{s:02d}", x, a + span[0], a + span[1], ms, clips)
            if clip:
                clip.text = sentence
                out.append(clip)
    return out


def cut_out(
    rec_id: str, name: str, x: np.ndarray, a: int, b: int, ms: int, clips: Path
) -> Clip | None:
    lo, hi = padded(a, b, ms)
    if not SHORTEST_S * 1000 <= hi - lo <= LONGEST_S * 1000 + 2 * PAD_MS:
        return None
    path = clips / f"{rec_id}-{name}.wav"
    write_wav(path, x[lo * RATE // 1000 : hi * RATE // 1000])
    return Clip(str(path.resolve()), "", (hi - lo) / 1000)


def from_text(rec: dict[str, Any], x: np.ndarray, aligner: Aligner, clips: Path) -> list[Clip]:
    """An upload, walked through by its script a paragraph at a time."""
    ms = len(x) * 1000 // RATE
    paras = paragraphs(str(rec.get("text") or ""))
    talk = spoken(loudness(x))
    if not paras or not talk.any():
        return []
    step = FRAME * 1000 // RATE
    first, last = int(np.argmax(talk)) * step, (len(talk) - int(np.argmax(talk[::-1]))) * step
    letters = [sum(aligner.letters(s) for s in p) for p in paras]
    per_letter = (last - first) / max(1, sum(letters))
    out: list[Clip] = []
    cursor = first
    for p, (said, n) in enumerate(zip(paras, letters, strict=True)):
        guess = n * per_letter
        lo, hi = around(cursor, guess, ms)
        found = aligner.spans(x[lo * RATE // 1000 : hi * RATE // 1000], said)
        sure = [(s, f) for s, f in zip(said, found, strict=True) if f and f[2] >= ALIGN_SURE]
        for k, (sentence, (a, b, _)) in enumerate(sure):
            clip = cut_out(rec["id"], f"{p:04d}-{k:02d}", x, lo + a, lo + b, ms, clips)
            if clip:
                clip.text = sentence
                out.append(clip)
        #: On from where it was found; from where it should have ended when it was not.
        cursor = lo + sure[-1][1][1] if sure else int(cursor + guess)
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
    aligner = Aligner(device)
    rows: list[dict[str, Any]] = []
    for n, rec in enumerate(recs):
        x = read_wav(Path(rec["wav"]))
        if rec.get("marks"):
            made = from_script(rec, x, aligner, clips)
        elif str(rec.get("text") or "").strip():
            made = from_text(rec, x, aligner, clips)
        else:
            #: Its words unknown: nothing to learn the voice from.
            made = []
        rows.extend(c.row() for c in made)
        print(json.dumps({"done": n + 1, "of": len(recs), "clips": len(rows)}), flush=True)
    Path(args.out).write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf8"
    )


if __name__ == "__main__":
    main()
