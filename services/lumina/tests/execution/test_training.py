"""A creator's own voice: takes checked as they come in, the line set kept in step with the
friend recorder's, and the training machine's pieces that need no GPU."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

from lumina.execution import training

ROOT = Path(__file__).resolve().parents[4]
RATE = 16_000


def _trainer():
    spec = importlib.util.spec_from_file_location("trainer", ROOT / "services/voice/trainer.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _speech(
    seconds: float, level: float = 0.3, tail: float = 0.0, noise: float = 0.0
) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    #: Syllables: a tone that comes and goes, with quiet between.
    x = level * np.sin(2 * np.pi * 180 * t) * (np.sin(2 * np.pi * 3 * t) > 0)
    x[-int(0.3 * RATE) :] = tail * np.sin(2 * np.pi * 180 * t[-int(0.3 * RATE) :])
    rng = np.random.default_rng(1)
    return (x + noise * rng.standard_normal(len(x))).astype(np.float32)


def test_a_good_take_has_nothing_to_look_at():
    assert training.flags_of(_speech(3.0), RATE) == []


def test_takes_that_need_recording_again_say_why():
    assert training.flags_of(_speech(0.3), RATE) == ["short"]
    assert "quiet" in training.flags_of(_speech(3.0, level=0.01), RATE)
    assert "cut" in training.flags_of(_speech(3.0, tail=0.3), RATE)
    assert "noise" in training.flags_of(_speech(3.0, noise=0.05), RATE)
    loud = _speech(3.0, level=1.4).clip(-1, 1)
    assert "clipped" in training.flags_of(loud, RATE)


def test_the_line_set_is_the_friend_recorders():
    ours = json.loads(
        (ROOT / "services/lumina/src/lumina/intelligence/voice_lines.json").read_text()
    )
    theirs = json.loads((ROOT / "services/recorder/lines.json").read_text())
    assert ours == theirs
    assert len(training.lines()) == sum(1 for r in theirs if not r.get("heading"))


def test_a_version_is_named_the_same_by_lumina_and_the_trainer():
    channel = "1993bd65-f00d-46a0-9b14-ec3840099dbd"
    name = training.voice_id(channel, 2)
    assert name == "own-1993bd65f00d-v2" == _trainer().voice_id(channel, 2)
    assert training.is_voice_id(name) and not training.is_voice_id("m1")


def test_the_trainer_steadies_the_voice_with_a_typical_take():
    trainer = _trainer()
    rows = [{"audio": f"{d}.wav", "duration": d} for d in (2, 6.5, 7, 8, 9.5, 12)]
    assert trainer.reference(rows) == "8.wav"
    assert trainer.reference([{"audio": "a", "duration": 3}, {"audio": "b", "duration": 5}]) == "b"
    assert trainer.reference([{"audio": "a", "duration": 14}]) is None


def test_the_trainer_trains_as_m1_was_trained(tmp_path):
    trainer = _trainer()
    yaml = trainer.config(tmp_path / "m.jsonl", tmp_path / "base", tmp_path / "ckpt")
    for line in ("r: 32", "learning_rate: 0.0001", "max_steps: 1800", "save_interval: 450"):
        assert line in yaml
    text = trainer.manifest([{"audio": "a.wav", "text": "မင်္ဂလာပါ", "duration": 1.2}])
    assert json.loads(text) == {"audio": "a.wav", "text": "မင်္ဂလာပါ", "duration": 1.2}


def test_a_version_is_what_the_voice_server_loads(tmp_path):
    trainer = _trainer()
    step = tmp_path / "step_0000450"
    step.mkdir()
    (step / "lora_weights.safetensors").write_bytes(b"w")
    (step / "lora_config.json").write_text(json.dumps({"base_model": "/home/x", "lora_config": {}}))
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"r")
    out = trainer.version_folder(step, ref, tmp_path / "v1", "/models/voxcpm2")
    assert sorted(p.name for p in out.iterdir()) == [
        "lora_config.json",
        "lora_weights.safetensors",
        "ref.wav",
    ]
    assert json.loads((out / "lora_config.json").read_text())["base_model"] == "/models/voxcpm2"
