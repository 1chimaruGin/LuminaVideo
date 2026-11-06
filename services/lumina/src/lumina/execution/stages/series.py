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
from lumina.db.models import Episode, LibraryItem
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import Aspect, Tier
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.compose import ffmpeg
from lumina.execution.providers import GenJob
from lumina.execution.providers.base import Modality, ProviderStatus, data_uri
from lumina.execution.stages import autopilot, like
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
    #: A sample studied, or a show's cast drawn: not an episode's step.
    if step == "study":
        return await like.study(ctx, payload)
    if step == "cast":
        return await like.cast(ctx, payload)
    episode = await ctx.session.get(Episode, uuid.UUID(str(payload["episode_id"])))
    if episode is None:
        return {"skipped": "gone"}
    try:
        if like.made_like(episode):
            out = await like.step(ctx, episode, step, payload)
        elif step == "research":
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
    #: With Autopilot on, the next step, queued by itself; a slip there never fails this one.
    try:
        await autopilot.advance(ctx, episode, step, payload.get("user_id"))
    except Exception:
        log.warning("autopilot.failed", episode=str(episode.id), step=step, exc_info=True)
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
            episode.state = (like.BEFORE if like.made_like(episode) else BEFORE).get(step, "failed")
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
    film = await survive.write(
        episode.topic, episode.facts, survive.Character.model_validate(episode.character or {})
    )
    episode.film = film.model_dump()
    episode.title = film.title
    episode.state = AFTER["write"]
    return {"beats": len(film.beats)}


async def _make(ctx: Ctx, episode: Episode, payload: dict[str, Any]) -> dict[str, Any]:
    """Everything the video is drawn from: the pictures, the voice with each beat's time, the
    music and the subtitles — then the render, queued."""
    film = survive.Film.model_validate(episode.film)
    files = dict(episode.files or {})

    character = survive.Character.model_validate(episode.character or {})
    look = character.look
    #: Who they are, as every picture of them repeats it — dressed for this story.
    design = character.design(film.costume)
    #: Where and when, said with every picture, so none drifts to another place or era.
    if film.setting.strip():
        film = film.model_copy(
            update={
                "pictures": [
                    p.model_copy(update={"prompt": f"{p.prompt} Setting: {film.setting.strip()}."})
                    if p.kind == "scene"
                    else p
                    for p in film.pictures
                ]
            }
        )

    #: Whoever "you" is, drawn once, so every picture of them is drawn from the same face.
    portrait: str | None = None
    if character.drawn:
        if "you" not in files:
            files["you"] = await _portrait(ctx, episode, character, look, design)
        portrait = files["you"]

    #: Pictures next, all at once: each is a provider call that takes seconds. Kept one at a
    #: time after: the session is one, and two writes into it at once collide.
    reference = await _reference(ctx, portrait) if portrait else None
    wanted = [p for p in film.pictures if p.name not in files]
    drawn = await asyncio.gather(
        *(_draw_twice(ctx, p, k, look, character, reference, design) for k, p in enumerate(wanted))
    )
    for k, (p, result) in enumerate(zip(wanted, drawn, strict=True)):
        if result is None:
            #: Refused or failed twice: its line shows the picture before it instead.
            log.warning("stage.series.picture_skipped", episode=str(episode.id), picture=p.name)
            continue
        asset = await _materialise(ctx, result, SimpleNamespace(index=k))
        files[p.name] = str(asset.id)
    if not any(p.name in files for p in film.pictures if p.kind == "scene"):
        raise survive.SurviveError("The pictures could not be drawn just now. Try again.")
    #: A dark picture (space, night, the deep sea) stays as drawn; the words over it go light.
    dark = {
        p.name
        for p in film.pictures
        if p.kind == "scene" and p.name in files and await _dark(ctx, uuid.UUID(files[p.name]))
    }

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
    #: A line whose picture could not be drawn shows the one before it (or the next one).
    drawn_bgs = [s["bg"] for s in shots if s["bg"] in files]
    last = drawn_bgs[0] if drawn_bgs else "paper"
    for s in shots:
        if s["bg"] in files:
            last = s["bg"]
        elif s["bg"] != "paper":
            s["bg"] = last
        s["props"] = [x for x in s.get("props", []) if x["name"] in files]
        s["dark"] = s["bg"] in dark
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
        #: Stick is drawn on top by the composition; anyone else is already in the pictures.
        "stick": not character.drawn,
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


async def _draw(
    ctx: Ctx,
    picture: survive.Picture,
    index: int,
    look: str,
    character: survive.Character,
    reference: str | None,
    design: str = "",
) -> Any:
    """One picture in the episode's look: the provider's result, to be kept. A picture with
    "you" in it is drawn from their portrait, with their design said again, so it is the same
    character in every scene."""
    scene = picture.kind == "scene"
    style = survive.LOOKS.get(look, survive.LOOKS["sketch"])
    cartoon = look != "sketch"
    avoid = f" {survive.CARTOON_AVOID}" if cartoon else ""
    calm = f" {survive.CALM}" if scene else ""
    with_you = bool(reference) and picture.you and character.drawn
    if with_you:
        prompt = (
            f"The character in the reference image, drawn exactly as there — {design}. In this "
            f"scene: {picture.prompt} {style}{calm}{avoid}"
        )
    else:
        nobody = "" if character.drawn else f" {survive.NOBODY}"
        prompt = f"{picture.prompt} {style}{nobody}{calm}{avoid}"
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_IMAGE if with_you else Modality.TEXT_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt=prompt,
        language="en",
        aspect=Aspect.VERTICAL if scene else Aspect.SQUARE,
        ref_urls=(reference,) if with_you and reference else (),
        seed=index + 1,
    )
    handle, _ = await ctx.router.submit(job)
    result = await _await(ctx, handle)
    if result.status is not ProviderStatus.SUCCEEDED or result.url is None:
        log.warning(
            "stage.series.picture_failed",
            picture=picture.name,
            provider=handle.provider,
            status=str(result.status),
            error=(result.error or "")[:300],
            with_you=with_you,
        )
        raise survive.SurviveError("A picture could not be drawn just now. Try again.")
    return result


async def _draw_twice(
    ctx: Ctx,
    picture: survive.Picture,
    index: int,
    look: str,
    character: survive.Character,
    reference: str | None,
    design: str = "",
) -> Any | None:
    """A picture, asked for again with a new seed if the first try fails; None if both do."""
    for attempt in range(2):
        try:
            return await _draw(
                ctx, picture, index + attempt * 100, look, character, reference, design
            )
        except Exception:
            log.warning("stage.series.picture_retry", picture=picture.name, attempt=attempt)
    return None


async def _portrait(
    ctx: Ctx, episode: Episode, character: survive.Character, look: str, design: str
) -> str:
    """ "You", drawn once — or taken from the creator's Library — as the asset every picture of
    them is drawn from."""
    if character.kind == "library" and character.library_item_id:
        item = await ctx.session.get(LibraryItem, uuid.UUID(character.library_item_id))
        views = [v for v in (item.views if item else []) if v]
        if not item or item.channel_id != episode.channel_id or not views:
            raise survive.SurviveError("That character is not ready in your Library.")
        #: The full body when there is one: it shows the clothes as well as the face.
        return str(views[2] if len(item.views) > 2 and item.views[2] else views[0])
    sitter = survive.Picture(
        name="you",
        kind="scene",
        prompt=(
            f"Character design: {design}. Standing, the whole figure from head to feet, facing "
            "the viewer, alone on a plain light background."
        ),
    )
    result = await _draw(ctx, sitter, 0, look, character, None, design)
    return str((await _materialise(ctx, result, SimpleNamespace(index=0))).id)


async def _reference(ctx: Ctx, asset_id: str) -> str:
    """The portrait as the image providers take a reference: its bytes, inline."""
    data = await ctx.assets.read(uuid.UUID(asset_id))
    return data_uri(data, "image/png")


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
    language = str(payload.get("language") or episode.language)
    try:
        asset = await _render(ctx, episode, language)
    except Exception as exc:
        #: Another language's version failing leaves the main one standing.
        if language == episode.language:
            await _went_wrong(episode.id, "render", exc)
        raise
    episode.versions = {**(episode.versions or {}), language: str(asset.id)}
    if language == episode.language:
        episode.video_asset_id = asset.id
        episode.state = AFTER["render"]
        episode.problem = None
    log.info("stage.episode", episode=str(episode.id), asset=str(asset.id))
    return {"asset_id": str(asset.id)}


async def _render(ctx: Ctx, episode: Episode, language: str = "") -> Any:
    if not (MOTION_DIR / "node_modules").exists():
        raise StepFailedError("The video renderer is not installed on this server.")
    node = shutil.which("node")
    if node is None:
        raise StepFailedError("The video renderer needs Node, which this server does not have.")
    with tempfile.TemporaryDirectory(prefix="lumina-episode-") as tmp:
        root = Path(tmp)
        files = root / "files"
        files.mkdir()
        if like.made_like(episode):
            for name, asset_id in like.file_names(episode, language).items():
                await ctx.assets.save_to(uuid.UUID(asset_id), files / name)
            given: dict[str, Any] = like.props(episode, language)
        else:
            for name, asset_id in (episode.files or {}).items():
                ext = "wav" if name == "voice" else "mp3" if name == "music" else "png"
                await ctx.assets.save_to(uuid.UUID(asset_id), files / f"{name}.{ext}")
            given = dict(episode.timing or {})
        props = root / "props.json"
        props.write_text(json.dumps(given))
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
