"""The house voices on Modal: the same server as `server.py`, on a GPU there only while used.

Never always on (the user, 10 Nov 2026): no container is kept warm. The first line after a quiet
spell waits while the model loads (about three minutes); the GPU goes away five minutes after the
last line. One container at most, so a burst of lines queues instead of starting more GPUs.

What lives where:
  - the base model, VoxCPM2 at a pinned revision, is baked into the image (no download per start);
  - each voice's LoRA weights, its settings and its reference clip are in the private Modal volume
    `lumina-voices` (`/m1`, `/m2`, `/f1`, `/f2`), uploaded by hand; nothing here names a voice's
    recordings;
  - voices trained from creators' own recordings (#65) are put in the same volume under `/own`
    by our training machine (`trainer.py`), and found when first asked for;
  - the bearer key is the Modal secret `lumina-house-voice` (`HOUSE_VOICE_KEY`), the same key
    Lumina sends (`HOUSE_VOICE_KEY` in its settings).

    uvx modal deploy services/voice/modal_app.py
"""

from __future__ import annotations

from pathlib import Path

import modal

#: VoxCPM2 as the voices were trained on it, and the library at the commit they were made with.
REVISION = "32279effe8c19989596f05d353d1447f51d9e915"
LIBRARY = "voxcpm @ git+https://github.com/OpenBMB/VoxCPM@cce58a5"
BASE = "/models/voxcpm2"
VOICES = "/voices"
IDS = ("m1", "m2", "f1", "f2")


def _base() -> None:
    from huggingface_hub import snapshot_download

    snapshot_download("openbmb/VoxCPM2", revision=REVISION, local_dir=BASE)


image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "ffmpeg", "libsndfile1")
    .pip_install(LIBRARY, "fastapi", "uvicorn", "soundfile", "numpy", "huggingface_hub")
    .run_function(_base)
    .add_local_file(Path(__file__).with_name("server.py"), "/root/server.py")
)
app = modal.App("lumina-house-voices", image=image)
volume = modal.Volume.from_name("lumina-voices")


#: Any of these, whichever Modal has free first. L4 alone once left a line queued 24 minutes
#: (11 Nov 2026) while the region had none; all three hold VoxCPM2 in bfloat16.
@app.cls(
    gpu=["L4", "A10G", "L40S"],
    volumes={VOICES: volume},
    secrets=[modal.Secret.from_name("lumina-house-voice")],
    scaledown_window=300,
    min_containers=0,
    max_containers=1,
    timeout=600,
)
@modal.concurrent(max_inputs=8)
class Voices:
    @modal.enter()
    def load(self) -> None:
        """The model loaded before the first request is let in: nobody is told "still loading"."""
        import sys

        sys.path.insert(0, "/root")
        import server

        voices = {
            vid: server.Voice(vid, Path(VOICES) / vid, Path(VOICES) / vid / "ref.wav", ("my",))
            for vid in IDS
        }
        self.web_app = server.make_app(voices, own_root=Path(VOICES) / "own", refresh=volume.reload)
        for start in list(self.web_app.router.on_startup):
            start()
        self.web_app.router.on_startup.clear()

    @modal.asgi_app()
    def web(self):  # type: ignore[no-untyped-def]
        return self.web_app
