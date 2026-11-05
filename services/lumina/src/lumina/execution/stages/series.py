"""A Series episode made in steps, each a job (`lumina.api.routers.series`).

    research → (the creator checks the facts) → write → (they check the script)
             → make: the pictures, the voice, the music, the subtitles → render

`research`, `write` and `make` are the light pool's: model and provider calls. `render` is the
render pool's: Remotion drawing every frame in Chromium (`services/motion`).

A step that fails puts the episode back where it was before it, with the reason, in a session
of its own — the job's session is rolled back by the failure — so the creator sees what went
wrong and can ask again; the worker refunds the step's hold.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import structlog

from lumina.db.base import sessionmaker_for
from lumina.db.models import Episode
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import Aspect, Tier
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.execution.providers import GenJob
from lumina.execution.providers.base import Modality, ProviderStatus
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.fetch import _await, _materialise
from lumina.intelligence import survive
from lumina.intelligence.languages import get_pack
from lumina.queue import Queue

log = structlog.get_logger(__name__)

#: Silence between two beats of the narration.
GAP_MS = 350
#: Where the compositions live: the repository's `services/motion`, or `LUMINA_MOTION_DIR`.
MOTION_DIR = Path(
    os.environ.get("LUMINA_MOTION_DIR") or Path(__file__).resolve().parents[5] / "motion"
)
#: A Short is about a minute; ten minutes of drawing means something is stuck.
RENDER_TIMEOUT_S = 600

#: Where each step leaves the episode when it is done, and where it goes back to if it fails.
AFTER = {"research": "facts", "write": "script", "make": "rendering", "render": "ready"}
BEFORE = {"research": "failed", "write": "facts", "make": "script", "render": "script"}


async def series(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """One light-pool step of an episode: `research`, `write` or `make`."""
    step = str(payload["step"])
    episode = await ctx.session.get(Episode, uuid.UUID(str(payload["episode_id"])))
    if episode is None:
        return {"skipped": "gone"}
    try:
        if step == "research":
            out = await _research(episode)
        elif step == "write":
            out = await _write(episode)
        elif step == "make":
            out = await _make(ctx, episode, payload)
        else:
            raise ValueError(f"no step {step!r}")
    except Exception as exc:
        await _went_wrong(episode.id, step, exc)
        if isinstance(exc, survive.SurviveError):
            raise StepFailedError(str(exc)) from exc
        raise
    episode.problem = None
    log.info("stage.series", episode=str(episode.id), step=step, state=episode.state)
    return out


async def _went_wrong(episode_id: uuid.UUID, step: str, exc: Exception) -> None:
    """The episode put back before the step, with the reason — in a session that commits."""
    message = (
        str(exc)
        if isinstance(exc, (survive.SurviveError, StepFailedError))
        else ("Something went wrong while making this. Try again.")
    )
    async with sessionmaker_for()() as fresh:
        episode = await fresh.get(Episode, episode_id)
        if episode is not None:
            episode.state = BEFORE[step]
            episode.problem = message
            await fresh.commit()


# ------------------------------------------------------------------------ steps


async def _research(episode: Episode) -> dict[str, Any]:
    facts = await survive.research(episode.topic)
    if facts.refused:
        raise survive.SurviveError(facts.refused)
    episode.facts = facts.sheet
    episode.sources = facts.sources
    episode.state = AFTER["research"]
    return {"sources": len(facts.sources)}


async def _write(episode: Episode) -> dict[str, Any]:
    film = await survive.write(episode.topic, episode.facts)
    episode.film = film.model_dump()
    episode.title = film.title
    episode.state = AFTER["write"]
    return {"beats": len(film.beats)}


async def _make(ctx: Ctx, episode: Episode, payload: dict[str, Any]) -> dict[str, Any]:
    """Everything the video is drawn from: the pictures, the voice with each beat's time, the
    music and the subtitles — then the render, queued."""
    film = survive.Film.model_validate(episode.film)
    files = dict(episode.files or {})

    #: Pictures first, all at once: each is a provider call that takes seconds.
    #: Kept one at a time after: the session is one, and two writes into it at once collide.
    wanted = [p for p in film.pictures if p.name not in files]
    drawn = await asyncio.gather(*(_draw(ctx, p, k) for k, p in enumerate(wanted)))
    for k, (p, result) in enumerate(zip(wanted, drawn, strict=True)):
        asset = await _materialise(ctx, result, SimpleNamespace(index=k))
        #: The show is ink on light paper; its words are dark. A scene drawn dark (night, space)
        #: is drawn once more, firmly on paper — and left out for plain paper if it is again.
        if p.kind == "scene" and await _dark(ctx, asset.id):
            again = p.model_copy(update={"prompt": f"{survive.ON_PAPER} {p.prompt}"})
            asset = await _materialise(
                ctx, await _draw(ctx, again, k + 50), SimpleNamespace(index=k)
            )
            if await _dark(ctx, asset.id):
                log.warning("stage.series.dark_scene", episode=str(episode.id), picture=p.name)
                continue
        files[p.name] = str(asset.id)

    #: The words as said, and as shown, in the language it is narrated in.
    english = episode.language == "en"
    screen = None if english else await survive.localize(film, episode.language)
    said = film.beats if screen is None else screen.beats
    pcm = await speak.lines(said, language=episode.language, voice=episode.voice)
    voice, beats, length = _voice(said, pcm, episode.language)
    files["voice"] = str(
        (await ctx.assets.put_bytes(speak.wav(voice), kind=AssetKind.AUDIO, mime="audio/wav")).id
    )

    if "music" not in files:
        score = await music_mod.compose(film.music)
        files["music"] = str(
            (await ctx.assets.put_bytes(score, kind=AssetKind.AUDIO, mime="audio/mpeg")).id
        )

    subs: dict[str, str] = {}
    if episode.subtitles and episode.subtitles != episode.language:
        under = (
            film.beats
            if episode.subtitles == "en"
            else await survive.subtitle(film.beats, episode.subtitles)
        )
        subs = {str(k): line for k, line in enumerate(under)}

    shots = [s.model_dump(exclude_none=True) for s in film.shots]
    #: A scene that could not be drawn light enough is plain paper instead.
    for s in shots:
        if s["bg"] != "paper" and s["bg"] not in files:
            s["bg"] = "paper"
        s["props"] = [x for x in s.get("props", []) if x["name"] in files]
    if screen is not None:
        for k, s in enumerate(shots):
            card, stat, verdict = screen.cards[k], screen.stats[k], screen.verdicts[k]
            if card and "card" in s:
                s["card"] = card.model_dump()
            if stat and "stat" in s:
                s["stat"] = stat.model_dump()
            if verdict and "verdict" in s:
                s["verdict"] = verdict
    clock = {
        "label": screen.clock if screen else "SURVIVAL CLOCK",
        "limit": film.limit,
        "last": screen.last if screen else "YOU'D LAST",
    }
    episode.files = files
    episode.timing = {
        "shots": shots,
        "beats": beats,
        "subs": subs,
        "length": length,
        "clock": clock,
        "wind": film.wind,
    }
    episode.state = AFTER["make"]
    #: The render is the render pool's, queued once this is all stored.
    await Queue(ctx.session).enqueue(
        Stage.EPISODE,
        {
            "episode_id": str(episode.id),
            "user_id": payload.get("user_id"),
            "made": payload.get("job_id"),
        },
    )
    return {"files": len(files), "length": length}


async def _draw(ctx: Ctx, picture: survive.Picture, index: int) -> Any:
    """One sketch, in the format's sketchbook style: the provider's result, to be kept."""
    scene = picture.kind == "scene"
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.TEXT_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt=f"{picture.prompt} {survive.SKETCH if scene else survive.PROP}",
        language="en",
        aspect=Aspect.VERTICAL if scene else Aspect.SQUARE,
        seed=index + 1,
    )
    handle, _ = await ctx.router.submit(job)
    result = await _await(ctx, handle)
    if result.status is not ProviderStatus.SUCCEEDED or result.url is None:
        raise survive.SurviveError("A picture could not be drawn just now. Try again.")
    return result


#: Below this mean brightness (0 black, 1 white) the show's dark ink words cannot be read.
DARK = 0.55
#: Where the words sit on a 9:16 frame, as (top, height) shares of it: the clock, the title and
#: the numbers at the top; the captions in the lower middle.
WORD_BANDS = ((0.0, 0.4), (0.6, 0.25))


async def _dark(ctx: Ctx, asset_id: Any) -> bool:
    """Whether the words would sit on dark: the mean brightness of each band they use, measured
    by ffmpeg on a thumbnail of it. A dark sky over a light ground is dark where the clock is."""
    data = await ctx.assets.read(asset_id)
    for top, height in WORD_BANDS:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-v", "error", "-i", "pipe:0",
            "-vf", f"crop=iw:ih*{height}:0:ih*{top},scale=24:12,format=gray",
            "-f", "rawvideo", "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        out, _ = await proc.communicate(data)
        if proc.returncode == 0 and out and sum(out) / (255 * len(out)) < DARK:
            return True
    return False


def _voice(
    said: list[str], pcm: list[bytes], language: str
) -> tuple[bytes, list[dict[str, Any]], float]:
    """The narration as one track, a short silence between beats, and each beat's time: word by
    word where the language puts spaces between words — each word given time by its length —
    and as the whole sentence where it does not."""
    gap = b"\x00" * (speak.RATE * speak.WIDTH * GAP_MS // 1000)
    spaced = get_pack(language).typography.space_between_units
    track, beats, at = b"", [], 0.0
    for k, (text, audio) in enumerate(zip(said, pcm, strict=True)):
        if k:
            track += gap
            at += GAP_MS / 1000
        seconds = len(audio) / (speak.RATE * speak.WIDTH)
        start, end = at, at + seconds
        beat: dict[str, Any] = {
            "text": text,
            "start": round(start, 3),
            "end": round(end, 3),
            "words": [],
        }
        if spaced:
            words = text.split()
            weights = [len(w) + 2 for w in words]
            total = sum(weights) or 1
            t = start
            for w, weight in zip(words, weights, strict=True):
                span = seconds * weight / total
                beat["words"].append(
                    {"w": w, "start": round(t, 3), "end": round(t + span * 0.92, 3)}
                )
                t += span
        else:
            beat["parts"] = [{"text": text, "start": round(start, 3), "end": round(end, 3)}]
        beats.append(beat)
        track += audio
        at = end
    return track, beats, round(at, 3)


# ----------------------------------------------------------------------- render


async def render(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Every frame drawn by the composition, from what `make` stored."""
    episode = await ctx.session.get(Episode, uuid.UUID(str(payload["episode_id"])))
    if episode is None:
        return {"skipped": "gone"}
    try:
        asset = await _render(ctx, episode)
    except Exception as exc:
        await _went_wrong(episode.id, "render", exc)
        raise
    episode.video_asset_id = asset.id
    episode.state = AFTER["render"]
    episode.problem = None
    log.info("stage.episode", episode=str(episode.id), asset=str(asset.id))
    return {"asset_id": str(asset.id)}


async def _render(ctx: Ctx, episode: Episode) -> Any:
    if not (MOTION_DIR / "node_modules").exists():
        raise StepFailedError("The video renderer is not installed on this server.")
    node = shutil.which("node")
    if node is None:
        raise StepFailedError("The video renderer needs Node, which this server does not have.")
    with tempfile.TemporaryDirectory(prefix="lumina-episode-") as tmp:
        root = Path(tmp)
        files = root / "files"
        files.mkdir()
        for name, asset_id in (episode.files or {}).items():
            ext = "wav" if name == "voice" else "mp3" if name == "music" else "png"
            await ctx.assets.save_to(uuid.UUID(asset_id), files / f"{name}.{ext}")
        props = root / "props.json"
        props.write_text(json.dumps(episode.timing))
        out = root / "episode.mp4"
        proc = await asyncio.create_subprocess_exec(
            node,
            str(MOTION_DIR / "render.mjs"),
            str(props),
            str(files),
            str(out),
            cwd=str(MOTION_DIR),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), RENDER_TIMEOUT_S)
        except TimeoutError:
            proc.kill()
            raise StepFailedError("Drawing the video took too long. Try again.") from None
        if proc.returncode != 0 or not out.exists():
            log.warning(
                "stage.episode.render_failed",
                episode=str(episode.id),
                error=stderr.decode(errors="ignore")[-800:],
            )
            raise StepFailedError("The video could not be drawn. Try again.")
        ms = await ffmpeg.probe_duration_ms(out)
        return await ctx.assets.put_path(
            out, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=ms
        )
