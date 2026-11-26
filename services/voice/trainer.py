"""Our training machine: turns a creator's recordings into their own Burmese voice (#65).

Runs on our own GPU PC, beside the research training setup — no paid API. It asks Lumina what
is waiting (`/trainer/queue`, with `TRAINER_KEY`), takes the oldest, and for it:

1. downloads every recording the creator brought, makes each 16 kHz mono and levelled — with
   its background noise taken out where they asked — and has `words.py` cut them into sentences
   lined up with their known words (a page read in Lumina by its paragraphs, an upload by its
   script; unsure sentences left out), which is the manifest VoxCPM's fine-tuning reads;
2. trains a LoRA on VoxCPM2 exactly as M1's voice was trained (r 32, lr 1e-4, 1,800 steps,
   a checkpoint every 450 — about an hour each on our GPU), telling Lumina how far it is;
3. after each checkpoint, publishes it as a version — the LoRA, its settings pointed at the base
   model the voice server holds, and a reference clip (the sentence of 6-10 s closest to the
   middle of the creator's range) — to where the voice server finds creators' voices, and tells
   Lumina, so the creator can hear it and choose by ear while the rest trains.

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
#: How long a call to Lumina keeps trying while it is away: a deploy restarts it, and a training
#: must not be marked failed, nor this trainer stop, for the minute or two that takes.
PATIENCE_S = 15 * 60


#: Sentences needed after cleaning before a voice is worth training. Speech gives about eleven
#: clear sentences a minute, so this is what the site's 10 minutes (`training.NEED_MS`) brings.
#: Kept in step with it: at 300 it asked for nearly half an hour after the site asked for ten.
LEAST_CLIPS = 100
#: What a creator is told when the training machine, not their recordings, went wrong.
OURS = (
    "Something went wrong on our training machine, not with your recordings. "
    "Send it again, and we will look at it."
)
#: The helper that finds the sentences and their words, beside this file.
WORDS = Path(__file__).with_name("words.py")


@dataclass(frozen=True)
class Job:
    channel_id: str
    recordings: list[dict[str, Any]]
    #: Versions already handed back: a restarted training goes on from the next.
    versions: int


class Api:
    """Lumina's trainer routes, with the key."""

    def __init__(self, base: str, key: str) -> None:
        self.base = base.rstrip("/")
        self.key = key

    def _ask(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """One call, tried again while Lumina is away (a 5xx or no answer), for `PATIENCE_S`.
        A refusal (4xx) is not tried again. Every call here is safe to repeat."""
        waited, wait = 0.0, 5.0
        while True:
            try:
                return self._once(method, path, body)
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or waited >= PATIENCE_S:
                    raise
                why = f"HTTP {exc.code}"
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if waited >= PATIENCE_S:
                    raise
                why = type(exc).__name__
            print(f"{method} {path}: {why}; trying again in {wait:.0f} s", flush=True)
            time.sleep(wait)
            waited += wait
            wait = min(wait * 2, 60.0)

    def _once(self, method: str, path: str, body: dict[str, Any] | None) -> Any:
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
            Job(q["channel_id"], q["recordings"], int(q.get("versions") or 0))
            for q in self._ask("GET", "/trainer/queue")
        ]

    def recording(self, channel_id: str, rec_id: str, dest: Path) -> None:
        """A recording, saved: from the signed link Lumina hands over (fetched without the key,
        which storage refuses beside a signature), or its bytes on local storage."""
        got = self._ask("GET", f"/trainer/{channel_id}/recordings/{rec_id}")
        if isinstance(got, dict) and got.get("url"):
            with urllib.request.urlopen(got["url"], timeout=600) as r, dest.open("wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        else:
            dest.write_bytes(got if isinstance(got, bytes) else json.dumps(got).encode())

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
    """One JSON line a clip: its audio, its words, its length in seconds."""
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def reference(rows: list[dict[str, Any]]) -> str | None:
    """The clip that steadies the voice: 6-10 s, nearest the middle of the creator's lengths
    (a typical sentence, not an odd one); the longest under 10 s when none is in range."""
    fits = [r for r in rows if 6 <= r["duration"] <= 10]
    if not fits:
        under = [r for r in rows if r["duration"] <= 10]
        return max(under, key=lambda r: r["duration"])["audio"] if under else None
    middle = sorted(r["duration"] for r in fits)[len(fits) // 2]
    return min(fits, key=lambda r: abs(r["duration"] - middle))["audio"]


def cleaning(denoise: bool) -> str:
    """A recording's filters: rumble cut, its noise taken out when asked, levelled."""
    steps = ["highpass=f=60"]
    if denoise:
        steps.append("afftdn=nr=12:nf=-40:tn=1")
    steps.append("loudnorm=I=-20:TP=-2")
    return ",".join(steps)


def clean(raw: Path, out: Path, denoise: bool = False) -> float:
    """A recording made 16 kHz mono and levelled, its noise taken out when asked. Its length in
    seconds."""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-vn",
            "-af", cleaning(denoise), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out),
        ],
        check=True,
    )  # fmt: skip
    return clean_len(out)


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


def unready(how: str) -> str | None:
    """Why a version could not be published now, or None when it could.

    Asked before a training is taken, not after its first hour: a trainer started without
    Modal's sign-in trained a voice for an hour, failed to put it anywhere, and told the creator
    it had failed (27 Nov 2026)."""
    if how != "modal":
        return None
    try:
        done = subprocess.run(
            ["uvx", "modal", "volume", "ls", VOLUME, "/"],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"modal did not run: {exc}"
    if done.returncode == 0:
        return None
    said = (done.stderr or done.stdout).strip().splitlines()
    return said[-1] if said else f"modal exited {done.returncode}"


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
    #: Absolute: the manifest's clip paths are read by the training script from another folder.
    work = Path(args.work).resolve() / job.channel_id
    raws, cleaned, clips, ckpt = work / "raw", work / "clean", work / "clips", work / "ckpt"
    for d in (raws, cleaned, clips, ckpt):
        d.mkdir(parents=True, exist_ok=True)
    api.started(job.channel_id)

    todo = []
    for n, rec in enumerate(job.recordings):
        raw = raws / f"{rec['id']}.src"
        if not raw.exists():
            api.recording(job.channel_id, rec["id"], raw)
        out = cleaned / f"{rec['id']}{'-dn' if rec.get('denoise') else ''}.wav"
        if not out.exists():
            clean(raw, out, bool(rec.get("denoise")))
        todo.append(
            {
                "id": rec["id"],
                "how": rec.get("how"),
                "wav": str(out),
                "marks": rec.get("marks") or [],
                "text": rec.get("text") or "",
            }
        )
        api.progress(
            job.channel_id, 0.03 * (n + 1) / max(1, len(job.recordings)), "Cleaning your recordings"
        )
    (work / "job.json").write_text(json.dumps({"recordings": todo}, ensure_ascii=False))
    api.progress(job.channel_id, 0.04, "Finding your sentences")
    shutil.rmtree(clips, ignore_errors=True)
    subprocess.run(
        [args.python, str(WORDS), "--job", str(work / "job.json"), "--clips", str(clips),
         "--out", str(work / "words.jsonl")],
        check=True,
        stdout=(work / "words.log").open("a"),
        stderr=subprocess.STDOUT,
    )  # fmt: skip
    rows = [
        json.loads(x)
        for x in (work / "words.jsonl").read_text(encoding="utf8").splitlines()
        if x.strip()
    ]
    rows = [r for r in rows if 0.6 <= r["duration"] <= 20]
    if len(rows) < LEAST_CLIPS:
        raise RuntimeError(
            "Too few clear sentences were found in your recordings. Record a few more pages "
            "here, in a quiet room, and send it again."
        )
    (work / "train.jsonl").write_text(manifest(rows), encoding="utf8")
    ref = reference(rows)
    if ref is None:
        raise RuntimeError(
            "No sentence was long enough to steady the voice. Read a few longer paragraphs here."
        )
    (work / "train.yaml").write_text(config(work / "train.jsonl", Path(args.pretrained), ckpt))

    started = time.monotonic()
    proc = subprocess.Popen(
        [args.python, args.script, "--config_path", str(work / "train.yaml")],
        stdout=(work / "train.log").open("a"),
        stderr=subprocess.STDOUT,
    )
    try:
        _follow(proc, job, api, args, work, ckpt, Path(ref), started)
    except BaseException:
        #: Nobody is left to publish what it makes: a training that ran on after its trainer
        #: gave up held the GPU for hours and was lost anyway (27 Nov 2026).
        stop(proc)
        raise
    proc.wait()


def _follow(
    proc: subprocess.Popen[bytes],
    job: Job,
    api: Api,
    args: argparse.Namespace,
    work: Path,
    ckpt: Path,
    ref: Path,
    started: float,
) -> None:
    """Publish each version as its checkpoint lands, until all are out."""
    made = job.versions
    while True:
        for k in range(made + 1, VERSIONS + 1):
            step = ckpt / f"step_{k * EVERY:07d}"
            if not (step / "lora_weights.safetensors").exists():
                break
            vid = voice_id(job.channel_id, k)
            folder = version_folder(step, ref, work / "versions" / vid, args.served_base)
            publish(folder, vid, args.publish, Path(args.own_dir) if args.own_dir else None)
            api.version(job.channel_id, k, round(k * EVERY / STEPS * 4, 1))
            made = k
        if made >= VERSIONS:
            return
        if proc.poll() is not None:
            raise RuntimeError(f"Training stopped after version {made}. We will look at it.")
        hours = (time.monotonic() - started) / 3600
        api.progress(
            job.channel_id,
            min(0.98, 0.05 + 0.93 * made / VERSIONS),
            f"Training · version {made + 1} of {VERSIONS} · {hours:.1f} h so far",
        )
        time.sleep(60)


def stop(proc: subprocess.Popen[bytes]) -> None:
    """End a training run, and its data loaders with it."""
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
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
    why = unready(args.publish)
    if why:
        sys.exit(
            f"Voices cannot be published to Modal: {why}\n"
            "Set MODAL_TOKEN_ID and MODAL_TOKEN_SECRET (live_trainer.sh loads them from ./.env)."
        )
    while True:
        try:
            for vid in api.forgotten():
                unpublish(vid, args.publish, Path(args.own_dir) if args.own_dir else None)
                api.removed(vid)
            jobs = api.queue()
        except urllib.error.URLError as exc:
            # Away for longer than a deploy: keep the trainer up and ask again later.
            print(f"Lumina did not answer: {exc}", flush=True)
            time.sleep(POLL_S)
            continue
        if jobs and (why := unready(args.publish)):
            # Left waiting, not failed: it is ours to fix, and the creator need not send it again.
            print(f"not training yet, Modal: {why}", flush=True)
            time.sleep(POLL_S)
            continue
        if jobs:
            job = jobs[0]
            print(f"training {job.channel_id[:8]}: {len(job.recordings)} recordings", flush=True)
            try:
                train(job, api, args)
                print("done", flush=True)
            except RuntimeError as exc:
                #: Written for the creator: what to do about their recordings.
                print(f"failed: {exc}", flush=True)
                api.failed(job.channel_id, str(exc))
            except (subprocess.CalledProcessError, urllib.error.URLError, OSError) as exc:
                #: Ours, not theirs: the command and its paths stay in this log.
                print(f"failed: {exc}", flush=True)
                api.failed(job.channel_id, OURS)
        if args.once:
            return
        if not jobs:
            time.sleep(POLL_S)


if __name__ == "__main__":
    main()
