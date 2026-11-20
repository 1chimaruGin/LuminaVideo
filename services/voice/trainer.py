"""Our training machine: turns a creator's recordings into their own Burmese voice (#65).

Runs on our own GPU PC, beside the research training setup — no paid API. It asks Lumina what
is waiting (`/trainer/queue`, with `TRAINER_KEY`), takes the oldest, and for it:

1. downloads every take the creator kept, makes each 16 kHz mono, levelled, with the silence at
   its ends trimmed, and writes the manifest VoxCPM's fine-tuning reads (audio, text, duration);
2. trains a LoRA on VoxCPM2 exactly as M1's voice was trained (r 32, lr 1e-4, 1,800 steps,
   a checkpoint every 450 — about an hour each on our GPU), telling Lumina how far it is;
3. after each checkpoint, publishes it as a version — the LoRA, its settings pointed at the base
   model the voice server holds, and a reference clip (the take of 6-10 s closest to the middle
   of the creator's range) — to where the voice server finds creators' voices, and tells Lumina,
   so the creator can hear it and choose by ear while the rest trains.

Strictly one training at a time: the GPU is shared with everything else on this machine.

    TRAINER_KEY=… python services/voice/trainer.py \\
        --api https://api.lumina-video.app \\
        --python research/voice_train/.venv/bin/python \\
        --script research/voice_train/repo/scripts/train_voxcpm_finetune.py \\
        --pretrained ~/.cache/huggingface/hub/models--openbmb--VoxCPM2/snapshots/<rev> \\
        --work /data/lumina-train \\
        --publish modal            # or: --publish dir --own-dir /path/the/server/reads

`--once` takes one training and stops; without it, it asks every few minutes. It also removes
the published versions of voices their creators deleted (`/trainer/forgotten`).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: As M1's voice was trained (research/voice_train/lora_m1.yaml, lora_friend3.yaml).
STEPS = 1_800
EVERY = 450
VERSIONS = STEPS // EVERY
#: What the served voices load the LoRA onto: the base model baked into the Modal image.
SERVED_BASE = "/models/voxcpm2"
#: The Modal volume the voice server reads, and where creators' voices go in it.
VOLUME = "lumina-voices"
OWN = "own"
#: How often an idle trainer asks for work.
POLL_S = 180


@dataclass(frozen=True)
class Job:
    channel_id: str
    lines: list[dict[str, Any]]
    #: Versions already handed back: a restarted training goes on from the next.
    versions: int


class Api:
    """Lumina's trainer routes, with the key."""

    def __init__(self, base: str, key: str) -> None:
        self.base = base.rstrip("/")
        self.key = key

    def _ask(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=data,
            method=method,
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return (
                json.loads(raw)
                if raw and r.headers.get_content_type() == "application/json"
                else raw
            )

    def queue(self) -> list[Job]:
        return [
            Job(q["channel_id"], q["lines"], int(q.get("versions") or 0))
            for q in self._ask("GET", "/trainer/queue")
        ]

    def take(self, channel_id: str, line_id: str) -> bytes:
        got = self._ask("GET", f"/trainer/{channel_id}/takes/{line_id}")
        return got if isinstance(got, bytes) else json.dumps(got).encode()

    def started(self, channel_id: str) -> None:
        self._ask("POST", f"/trainer/{channel_id}/start", {})

    def progress(self, channel_id: str, progress: float, note: str) -> None:
        self._ask("POST", f"/trainer/{channel_id}/progress", {"progress": progress, "note": note})

    def version(self, channel_id: str, version: int, hours: float) -> None:
        self._ask("POST", f"/trainer/{channel_id}/versions", {"version": version, "hours": hours})

    def failed(self, channel_id: str, why: str) -> None:
        self._ask("POST", f"/trainer/{channel_id}/failed", {"why": why[:300]})

    def forgotten(self) -> list[str]:
        return list(self._ask("GET", "/trainer/forgotten"))

    def removed(self, voice: str) -> None:
        self._ask("DELETE", f"/trainer/forgotten/{voice}")


def voice_id(channel_id: str, version: int) -> str:
    """As Lumina names it (`execution.training.voice_id`)."""
    return f"own-{channel_id.replace('-', '')[:12]}-v{version}"


def config(manifest: Path, pretrained: Path, ckpt: Path) -> str:
    """The fine-tuning settings, as YAML."""
    return "\n".join(
        [
            f"pretrained_path: {pretrained}",
            f"train_manifest: {manifest}",
            "val_manifest: null",
            "sample_rate: 16000",
            "out_sample_rate: 48000",
            "batch_size: 1",
            "grad_accum_steps: 16",
            "num_workers: 4",
            "preprocessing_num_workers: 4",
            f"num_iters: {STEPS}",
            "log_interval: 10",
            f"valid_interval: {EVERY}",
            f"save_interval: {EVERY}",
            "learning_rate: 0.0001",
            "weight_decay: 0.01",
            "warmup_steps: 120",
            f"max_steps: {STEPS}",
            "max_batch_tokens: 4096",
            "max_grad_norm: 1.0",
            f"save_path: {ckpt}",
            f"tensorboard: {ckpt.parent / 'tb'}",
            "lambdas:",
            "  loss/diff: 1.0",
            "  loss/stop: 1.0",
            "lora:",
            "  enable_lm: true",
            "  enable_dit: true",
            "  enable_proj: false",
            "  r: 32",
            "  alpha: 32",
            "  dropout: 0.0",
            "",
        ]
    )


def manifest(rows: list[dict[str, Any]]) -> str:
    """One JSON line a take: its audio, its words, its length in seconds."""
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def reference(rows: list[dict[str, Any]]) -> str | None:
    """The take that steadies the voice: 6-10 s, nearest the middle of the creator's lengths
    (a typical take, not an odd one); the longest under 10 s when none is in range."""
    fits = [r for r in rows if 6 <= r["duration"] <= 10]
    if not fits:
        under = [r for r in rows if r["duration"] <= 10]
        return max(under, key=lambda r: r["duration"])["audio"] if under else None
    middle = sorted(r["duration"] for r in fits)[len(fits) // 2]
    return min(fits, key=lambda r: abs(r["duration"] - middle))["audio"]


def clean(raw: Path, out: Path) -> float:
    """A take made 16 kHz mono, levelled, its silent ends trimmed. Its length in seconds."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw),
            "-af",
            "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.15,"
            "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.2,"
            "areverse,loudnorm=I=-20:TP=-2",
            "-ac", "1", "-ar", "16000", str(out),
        ],
        check=True,
    )  # fmt: skip
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        check=True,
        capture_output=True,
        text=True,
    )
    return round(float(probe.stdout.strip() or 0), 2)


def publish(folder: Path, vid: str, how: str, own_dir: Path | None) -> None:
    """A version put where the voice server finds creators' voices."""
    if how == "dir":
        assert own_dir is not None
        dest = own_dir / vid
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(folder, dest)
    else:
        subprocess.run(
            ["uvx", "modal", "volume", "put", "--force", VOLUME, str(folder), f"/{OWN}/{vid}"],
            check=True,
        )


def unpublish(vid: str, how: str, own_dir: Path | None) -> None:
    if how == "dir":
        assert own_dir is not None
        shutil.rmtree(own_dir / vid, ignore_errors=True)
    else:
        subprocess.run(["uvx", "modal", "volume", "rm", "-r", VOLUME, f"/{OWN}/{vid}"], check=False)


def version_folder(step_dir: Path, ref: Path, out: Path, served_base: str) -> Path:
    """What the voice server loads: the LoRA, its settings on the served base, the reference."""
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(step_dir / "lora_weights.safetensors", out / "lora_weights.safetensors")
    settings = json.loads((step_dir / "lora_config.json").read_text())
    settings["base_model"] = served_base
    (out / "lora_config.json").write_text(json.dumps(settings, indent=2))
    shutil.copy2(ref, out / "ref.wav")
    return out


def train(job: Job, api: Api, args: argparse.Namespace) -> None:
    work = Path(args.work) / job.channel_id
    takes, clips, ckpt = work / "raw", work / "clips", work / "ckpt"
    for d in (takes, clips, ckpt):
        d.mkdir(parents=True, exist_ok=True)
    api.started(job.channel_id)

    rows: list[dict[str, Any]] = []
    for n, line in enumerate(job.lines):
        raw = takes / f"{line['id']}.audio"
        if not raw.exists():
            raw.write_bytes(api.take(job.channel_id, line["id"]))
        out = clips / f"{line['id']}.wav"
        if not out.exists():
            clean(raw, out)
        rows.append({"audio": str(out), "text": line["text"], "duration": clean_len(out)})
        if n % 25 == 0:
            api.progress(job.channel_id, 0.02 * n / max(1, len(job.lines)), "Cleaning your takes")
    rows = [r for r in rows if 0.6 <= r["duration"] <= 20]
    if len(rows) < 150:
        raise RuntimeError(
            "Too few usable takes after cleaning. Record more lines and send it again."
        )
    (work / "train.jsonl").write_text(manifest(rows), encoding="utf8")
    ref = reference(rows)
    if ref is None:
        raise RuntimeError(
            "No take was long enough to steady the voice. Record a few longer lines."
        )
    (work / "train.yaml").write_text(config(work / "train.jsonl", Path(args.pretrained), ckpt))

    started = time.monotonic()
    proc = subprocess.Popen(
        [args.python, args.script, "--config_path", str(work / "train.yaml")],
        stdout=(work / "train.log").open("a"),
        stderr=subprocess.STDOUT,
    )
    made = job.versions
    while True:
        for k in range(made + 1, VERSIONS + 1):
            step = ckpt / f"step_{k * EVERY:07d}"
            if not (step / "lora_weights.safetensors").exists():
                break
            vid = voice_id(job.channel_id, k)
            folder = version_folder(step, Path(ref), work / "versions" / vid, args.served_base)
            publish(folder, vid, args.publish, Path(args.own_dir) if args.own_dir else None)
            api.version(job.channel_id, k, round(k * EVERY / STEPS * 4, 1))
            made = k
        if made >= VERSIONS:
            break
        if proc.poll() is not None:
            if made >= VERSIONS:
                break
            raise RuntimeError(f"Training stopped after version {made}. We will look at it.")
        hours = (time.monotonic() - started) / 3600
        api.progress(
            job.channel_id,
            min(0.98, 0.05 + 0.93 * made / VERSIONS),
            f"Training · version {made + 1} of {VERSIONS} · {hours:.1f} h so far",
        )
        time.sleep(60)
    proc.wait()


def clean_len(path: Path) -> float:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return round(float(probe.stdout.strip() or 0), 2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", required=True)
    parser.add_argument("--python", required=True, help="the VoxCPM training environment's python")
    parser.add_argument("--script", required=True, help="VoxCPM's train_voxcpm_finetune.py")
    parser.add_argument("--pretrained", required=True, help="VoxCPM2 base model folder")
    parser.add_argument("--work", required=True)
    parser.add_argument("--publish", choices=("modal", "dir"), default="modal")
    parser.add_argument("--own-dir", default=None, help="with --publish dir: the server's --own")
    parser.add_argument("--served-base", default=SERVED_BASE)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    key = os.environ.get("TRAINER_KEY", "")
    if not key:
        sys.exit("TRAINER_KEY is not set")
    if args.publish == "dir" and not args.own_dir:
        sys.exit("--publish dir needs --own-dir")
    api = Api(args.api, key)
    while True:
        for vid in api.forgotten():
            unpublish(vid, args.publish, Path(args.own_dir) if args.own_dir else None)
            api.removed(vid)
        jobs = api.queue()
        if jobs:
            job = jobs[0]
            print(f"training {job.channel_id[:8]}: {len(job.lines)} takes", flush=True)
            try:
                train(job, api, args)
                print("done", flush=True)
            except (RuntimeError, subprocess.CalledProcessError, urllib.error.URLError) as exc:
                print(f"failed: {exc}", flush=True)
                api.failed(job.channel_id, str(exc))
        if args.once:
            return
        if not jobs:
            time.sleep(POLL_S)


if __name__ == "__main__":
    main()
