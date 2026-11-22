"""A creator's own voice: recordings checked as they come in, the script pages read from the
recording line set, and the training machine's pieces that need no GPU — what a paragraph's
sentences are, where to look for an upload's next paragraph, and how a recording is cleaned."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

from lumina.execution import training

ROOT = Path(__file__).resolve().parents[4]
RATE = 16_000


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"services/voice/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _trainer():
    return _load("trainer")


def _speech(seconds: float, level: float = 0.3, noise: float = 0.0, gaps: float = 0.0):
    """Syllables — a tone that comes and goes — with a pause every 3 s when `gaps` is set."""
    t = np.arange(int(seconds * RATE)) / RATE
    x = level * np.sin(2 * np.pi * 180 * t) * (np.sin(2 * np.pi * 3 * t) > 0)
    if gaps:
        x[(t % 3.0) > 3.0 - gaps] = 0
    rng = np.random.default_rng(1)
    return (x + noise * rng.standard_normal(len(x))).astype(np.float32)


def test_a_good_recording_is_clean_and_counts_its_length():
    ms, check = training.check_samples(_speech(40))
    assert check == "clean" and 39_900 <= ms <= 40_000


def test_a_recording_that_needs_doing_again_says_why():
    assert training.check_samples(_speech(10))[1] == "short"
    assert training.check_samples(_speech(40, level=0.01))[1] == "quiet"
    assert training.check_samples(_speech(40, noise=0.05))[1] == "noise"
    assert training.check_samples(_speech(40, level=1.4).clip(-1, 1))[1] == "loud"
    assert training.check_samples(np.zeros(40 * RATE, dtype=np.float32))[1] == "silent"


def test_a_long_recording_is_heard_a_little_at_a_time():
    """Fed in pieces that do not end on a frame, the answer is the same as whole."""
    x = _speech(45, noise=0.05)
    heard = training.Listened()
    for k in range(0, len(x), 12_345):
        heard.feed(x[k : k + 12_345])
    assert heard.ms == training.check_samples(x)[0]
    assert training.check_of(heard) == "noise"


def test_minutes_count_only_recordings_with_something_to_train_on():
    st = {
        "recordings": [
            {"ms": 60_000, "check": "clean", "how": "recorded"},
            {"ms": 90_000, "check": "noise", "how": "recorded"},
            {"ms": 15_000, "check": "short", "how": "recorded"},
            {"ms": 50_000, "check": "silent", "how": "recorded"},
        ]
    }
    assert training.usable_ms(st) == 150_000


def test_the_script_pages_are_the_recording_line_set():
    pages = training.scripts()
    assert [p["key"] for p in pages] == ["story", "explain", "talk", "viewers"]
    said = {x["text"].strip() for x in training.lines()}
    for page in pages:
        assert page["paragraphs"] and all(p.strip() for p in page["paragraphs"])
        first = page["paragraphs"][0]
        assert any(s and s in first for s in said)


def test_the_line_set_is_the_friend_recorders():
    ours = json.loads(
        (ROOT / "services/lumina/src/lumina/intelligence/voice_lines.json").read_text()
    )
    theirs = json.loads((ROOT / "services/recorder/lines.json").read_text())
    assert ours == theirs
    assert len(training.lines()) == sum(1 for r in theirs if not r.get("heading"))


def test_an_upload_is_walked_through_by_its_script():
    words = _load("words")
    text = "တစ်။ နှစ်။ သုံး။ လေး။ ငါး။\nခြောက်။"
    assert words.paragraphs(text) == [["တစ်။", "နှစ်။", "သုံး။", "လေး။"], ["ငါး။", "ခြောက်။"]]
    #: Around where the next paragraph should be: a little before, to well past its end.
    assert words.around(10_000, 5_000, 60_000) == (6_000, 24_000)
    assert words.around(1_000, 5_000, 12_000) == (0, 12_000)


def test_only_recordings_with_known_words_count():
    st = {
        "recordings": [
            {"ms": 60_000, "check": "clean", "how": "recorded"},
            {"ms": 90_000, "check": "clean", "how": "uploaded", "text": "တစ်။"},
            {"ms": 70_000, "check": "clean", "how": "uploaded", "text": "  "},
        ]
    }
    assert training.usable_ms(st) == 150_000


def test_a_paragraph_read_here_is_found_by_when_the_reader_moved_on():
    words = _load("words")
    marks = [{"at_ms": 0, "text": "တစ်။ နှစ်။"}, {"at_ms": 30_000, "text": "သုံး။"},
             {"at_ms": 30_400, "text": "လေး။"}, {"at_ms": 50_000, "text": ""}]  # fmt: skip
    #: A paragraph passed by in under a second was not read; an empty one has nothing to find.
    assert words.windows(marks, 60_000) == [(0, 30_000, "တစ်။ နှစ်။"), (30_400, 50_000, "လေး။")]
    assert words.sentences("တစ်။ နှစ်။ သုံး?") == ["တစ်။", "နှစ်။", "သုံး?"]
    assert words.padded(50, 2_000, 2_050) == (0, 2_050)


def test_noise_is_taken_out_only_when_asked():
    trainer = _trainer()
    assert "afftdn" in trainer.cleaning(True) and "afftdn" not in trainer.cleaning(False)
    assert trainer.cleaning(False).endswith("loudnorm=I=-20:TP=-2")


def test_a_version_is_named_the_same_by_lumina_and_the_trainer():
    channel = "1993bd65-f00d-46a0-9b14-ec3840099dbd"
    name = training.voice_id(channel, 2)
    assert name == "own-1993bd65f00d-v2" == _trainer().voice_id(channel, 2)
    assert training.is_voice_id(name) and not training.is_voice_id("m1")


def test_the_trainer_steadies_the_voice_with_a_typical_sentence():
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
