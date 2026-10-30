"""Score *where* subtitles land against a subtitle file a person timed.

`asr_bench.py` asks whether the words are right. This asks the other half of "is the
transcript good": does each subtitle appear when the voice starts and go when it stops, and
is each one a whole thing someone said — not half a sentence, and not two run together.

    uv run python scripts/timing_bench.py clip.mp4 --reference truth.srt --language zh

It runs the clip through the pipeline exactly as the transcribe stage does — the audio
extracted the same way, this deployment's engine for the language, then `lines.fit` — and
reports the engine's lines and the fitted ones side by side, so a change to either half is
measured on its own. `--save out.srt` writes the result for watching against the video.

What is reported, per version:

  - **start / end error**: for each reference subtitle, the heard line that overlaps it most,
    and how far its edges are from the reference's — median and 90th percentile, in ms.
  - **mid-sentence cuts**: places a heard line ends inside a reference subtitle. Each is one
    sentence split across two subtitles.
  - **run-ons**: reference boundaries that fall inside a heard line. Each is two things said
    shown as one.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import statistics
import tempfile
from dataclasses import dataclass
from pathlib import Path

from lumina.execution import subtitles
from lumina.execution.compose import ffmpeg
from lumina.execution.transcribe import transcriber
from lumina.intelligence.languages import get_pack, supported
from lumina.transcript import lines, speech
from lumina.transcript.lines import Segment

#: A boundary this close to a reference edge is the same boundary, timed slightly differently.
TOLERANCE_MS = 300


@dataclass(frozen=True, slots=True)
class Score:
    start_median: float
    start_p90: float
    end_median: float
    end_p90: float
    matched: int
    mid_cuts: int
    run_ons: int
    heard: int
    reference: int


def score(heard: list[Segment], reference: list[Segment]) -> Score:
    starts: list[int] = []
    ends: list[int] = []
    for ref in reference:
        best = max(heard, key=lambda h: _overlap(h, ref), default=None)
        if best is None or _overlap(best, ref) <= 0:
            continue
        starts.append(abs(best.start_ms - ref.start_ms))
        ends.append(abs(best.end_ms - ref.end_ms))

    ordered = sorted(heard, key=lambda h: h.start_ms)
    mid_cuts = sum(
        1
        for h in ordered[:-1]
        if any(r.start_ms + TOLERANCE_MS < h.end_ms < r.end_ms - TOLERANCE_MS for r in reference)
    )
    refs = sorted(reference, key=lambda r: r.start_ms)
    run_ons = sum(
        1
        for a, b in itertools.pairwise(refs)
        if any(
            h.start_ms + TOLERANCE_MS < (a.end_ms + b.start_ms) / 2 < h.end_ms - TOLERANCE_MS
            for h in ordered
        )
    )
    return Score(
        start_median=_median(starts),
        start_p90=_p90(starts),
        end_median=_median(ends),
        end_p90=_p90(ends),
        matched=len(starts),
        mid_cuts=mid_cuts,
        run_ons=run_ons,
        heard=len(heard),
        reference=len(reference),
    )


def to_srt(segments: list[Segment]) -> str:
    def stamp(ms: int) -> str:
        h, rest = divmod(ms, 3_600_000)
        m, rest = divmod(rest, 60_000)
        s, ms = divmod(rest, 1_000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    return "\n".join(
        f"{i}\n{stamp(s.start_ms)} --> {stamp(s.end_ms)}\n{s.text}\n"
        for i, s in enumerate(segments, start=1)
    )


def _overlap(a: Segment, b: Segment) -> int:
    return min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms)


def _median(xs: list[int]) -> float:
    return float(statistics.median(xs)) if xs else float("nan")


def _p90(xs: list[int]) -> float:
    if not xs:
        return float("nan")
    ordered = sorted(xs)
    return float(ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))])


def _report(label: str, s: Score) -> None:
    print(
        f"   {label:<8} start {s.start_median:5.0f} / {s.start_p90:5.0f} ms   "
        f"end {s.end_median:5.0f} / {s.end_p90:5.0f} ms   "
        f"mid-sentence cuts {s.mid_cuts:3d}   run-ons {s.run_ons:3d}   "
        f"lines {s.heard} (reference {s.reference}, matched {s.matched})"
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path, help="the video, or a wav")
    parser.add_argument("--reference", type=Path, required=True, help="an .srt a person timed")
    parser.add_argument("--language", required=True, choices=supported())
    parser.add_argument("--save", type=Path, help="write the fitted subtitles here as .srt")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="lumina-timing-") as tmp:
        audio = await ffmpeg.extract_audio(args.media, Path(tmp) / "speech.wav")
        wave = speech.read_wav(audio)
        duration = (len(wave) * 1000 // speech.SAMPLE_RATE) if wave is not None else 0
        reference = subtitles.parse(
            args.reference.read_text(encoding="utf-8"), duration_ms=duration or 10**9
        ).segments

        engine = transcriber(language=args.language)
        raw = await engine.hear(audio, language=args.language, duration_ms=duration)
        heard = lines.finish(raw, get_pack(args.language))
        fitted = lines.fit(heard, speech.speaking(wave) if wave is not None else None)

    print(f"── {args.media.name} · {engine.name} · {args.language}   (median / p90)")
    _report("engine", score(heard, reference))
    _report("fitted", score(fitted, reference))
    if args.save:
        args.save.write_text(to_srt(fitted), encoding="utf-8")
        print(f"   saved {args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
