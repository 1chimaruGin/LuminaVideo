"""Make one like this: a sample studied, and the episodes of a show made in its recipe.

    study (a sample)          what the video is: its shots, its narration, then its recipe
    cast (a show)             each role's sheet, drawn once in the show's look

    an episode, each a step the creator starts and then checks:
    research → facts → write → script → board → the storyboard → animate → the clips
             → make → the video, in every language the show is made in (`render`)

The storyboard comes before anything moves because moving is what costs: a wrong picture is
cheap to draw again, a wrong clip is not. Every picture is drawn from the sheets of the roles
in it, by the provider strongest at keeping a cast (`want: cast`), and checked against its
line; a wrong one is drawn once more. Clips are H3 Max Turbo (`quality: turbo`), each as long
as its line. The narration is spoken before the clips are made, so each clip can be.

The look, the roles, the languages and how much moves are the show's, copied onto the episode
when it starts (`Episode.character`), so a show changed later never changes an episode under
way. See `intelligence.recipe` for what Claude and Gemini each do.
"""

from __future__ import annotations

import asyncio
import base64
import math
import tempfile
import uuid
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import structlog

from lumina.db.base import sessionmaker_for
from lumina.db.models import Episode, Sample, Show
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import Aspect, Tier
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution import transcribe as hear
from lumina.execution.compose import ffmpeg
from lumina.execution.providers import GenJob
from lumina.execution.providers.base import Modality, ProviderStatus, data_uri
from lumina.execution.stages._shared import Ctx
from lumina.execution.stages.fetch import _await, _materialise
from lumina.intelligence import ads
from lumina.intelligence import director as dr
from lumina.intelligence import recipe as rc
from lumina.intelligence.pricing import RECIPE_LANGUAGE, RECIPE_MAKE
from lumina.queue import Queue

log = structlog.get_logger(__name__)

#: Shots looked at when a sample is studied, and the dozen kept to show beside its recipe.
MAX_FRAMES = 80
STRIP = 12
#: A cut this soon after the last is the same shot flickering, not a new one.
MIN_SHOT_S = 0.4
#: The engines a creator moves the pictures with, chosen on the storyboard, as fal is asked
#: for them (`GenJob.extra["quality"]`): HeyGen, H3 Max Turbo, H3 Max.
ENGINES = {"standard": "standard", "premium": "turbo", "ultra": "max"}

#: Pictures and clips asked for at once: provider calls that take seconds to a minute each.
AT_ONCE = 3
#: Silence after each line of the narration.
GAP_S = 0.25
#: Waits on a clip already asked for, through dropped connections, before giving it up.
WAIT_TRIES = 4
#: A clip runs a little past its line, so the cut never lands before the words end.
CLIP_PAD_S = 0.4

#: Where each episode step leaves it, and where it goes back to if it fails.
AFTER = {"research": "facts", "write": "script", "board": "board", "animate": "clips",
         "make": "rendering"}  # fmt: skip
BEFORE = {"research": "failed", "write": "facts", "board": "script", "animate": "board",
          "make": "clips", "redraw": "board", "reclip": "clips", "render": "clips"}  # fmt: skip


# ------------------------------------------------------------------------- samples


async def study(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """A sample read as a recipe: its shots found, its narration heard, a frame of each shot
    and the narration given to Claude, and a dozen frames kept to show beside it."""
    sample = await ctx.session.get(Sample, uuid.UUID(str(payload["sample_id"])))
    if sample is None or sample.video_asset_id is None:
        return {"skipped": "gone"}
    try:
        with tempfile.TemporaryDirectory(prefix="lumina-sample-") as tmp:
            root = Path(tmp)
            video = await ctx.assets.save_to(sample.video_asset_id, root / "sample.mp4")
            length = (await ffmpeg.probe_duration_ms(video)) / 1000
            transcript = await _heard(root, video, length)
            cuts = await _cuts(video, length)
            frames = await _frames(root, video, cuts)
            tiles = await _tiles(root, frames)
            strip = []
            for k in _spread(len(frames), STRIP):
                asset = await ctx.assets.put_bytes(
                    frames[k][1], kind=AssetKind.IMAGE, mime="image/jpeg"
                )
                strip.append({"asset_id": str(asset.id), "at": round(frames[k][0], 1)})
            shots = "\n".join(f"{a:.1f}-{b:.1f}" for a, b in cuts)
            recipe = await rc.study(tiles, shots, transcript, length)
    except Exception as exc:
        await _sample_failed(sample.id, exc)
        if isinstance(exc, rc.RecipeError):
            raise StepFailedError(str(exc)) from exc
        raise
    sample.recipe = recipe.model_dump()
    sample.strip = strip
    sample.state = "ready"
    sample.problem = None
    log.info("stage.like.studied", sample=str(sample.id), shots=len(cuts), roles=len(recipe.roles))
    return {"shots": len(cuts)}


async def _sample_failed(sample_id: uuid.UUID, exc: Exception) -> None:
    message = (
        str(exc)
        if isinstance(exc, (rc.RecipeError, StepFailedError))
        else "Something went wrong while reading this video. Try again."
    )
    async with sessionmaker_for()() as fresh:
        sample = await fresh.get(Sample, sample_id)
        if sample is not None:
            sample.state = "failed"
            sample.problem = message
            await fresh.commit()


async def _heard(root: Path, video: Path, length: float) -> str:
    """What the narrator says, in ten-second pieces with their times; nothing when there is no
    speech (a sample with only music is still a sample)."""
    audio = root / "audio.wav"
    try:
        #: A video with no sound at all has no audio to take out: nothing is heard.
        await _ffmpeg("-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(audio))
        engine = hear.transcriber(language=hear.AUTO)
        heard = await hear.heard(engine, audio, language=hear.AUTO, duration_ms=int(length * 1000))
    except Exception:
        log.warning("stage.like.not_heard", exc_info=True)
        return ""
    timed = [(w.start_ms, w.text) for w in heard.words] or [
        (s.start_ms, s.text) for s in heard.lines
    ]
    pieces: dict[int, list[str]] = {}
    for ms, text in timed:
        pieces.setdefault(int(ms // 10_000) * 10, []).append(text)
    return "\n".join(f"[{k}s] {' '.join(v)}" for k, v in sorted(pieces.items()))


async def _cuts(video: Path, length: float) -> list[tuple[float, float]]:
    """Where its shots begin and end: ffmpeg's scene change score over a small copy."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-i", str(video), "-an",
        "-vf", "scale=240:-2,select='gt(scene,0.3)',showinfo", "-f", "null", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    _, err = await proc.communicate()
    times = [0.0]
    for line in err.decode(errors="ignore").splitlines():
        if "pts_time:" in line:
            t = float(line.split("pts_time:")[1].split()[0])
            if t - times[-1] >= MIN_SHOT_S:
                times.append(t)
    times.append(length)
    return [(a, b) for a, b in pairwise(times) if b - a >= MIN_SHOT_S / 2]


def _spread(n: int, k: int) -> list[int]:
    """k indexes spread evenly over n (all of them when there are fewer)."""
    if n <= k:
        return list(range(n))
    return [round(i * (n - 1) / (k - 1)) for i in range(k)]


async def _frames(
    root: Path, video: Path, cuts: list[tuple[float, float]]
) -> list[tuple[float, bytes]]:
    """One frame from the middle of each shot (of at most MAX_FRAMES, spread evenly), labelled
    with its number and the second it starts, as Claude reads them."""
    out = []
    for n, k in enumerate(_spread(len(cuts), MAX_FRAMES)):
        a, b = cuts[k]
        path = root / f"f{n:03d}.jpg"
        label = f"{k + 1} @{a:.0f}s"
        await _ffmpeg(
            "-ss", f"{(a + b) / 2:.2f}", "-i", str(video), "-frames:v", "1",
            "-vf", f"scale=300:-2,drawtext=text='{label}':x=4:y=4:fontsize=16:fontcolor=yellow:"
            "box=1:boxcolor=black", "-q:v", "4", str(path),
        )  # fmt: skip
        if path.exists():
            out.append((a, path.read_bytes()))
    return out


async def _tiles(root: Path, frames: list[tuple[float, bytes]]) -> list[bytes]:
    """The frames four across and five down, so 80 shots are four pictures, not eighty."""
    tiles = []
    for t in range(0, len(frames), 20):
        group = root / f"t{t}"
        group.mkdir()
        for j, (_, data) in enumerate(frames[t : t + 20]):
            (group / f"{j:02d}.jpg").write_bytes(data)
        out = root / f"tile{t}.jpg"
        await _ffmpeg(
            "-pattern_type", "glob", "-i", str(group / "*.jpg"),
            "-vf", "scale=300:-2,tile=4x5", "-frames:v", "1", "-q:v", "4", str(out),
        )  # fmt: skip
        tiles.append(out.read_bytes())
    return tiles


async def _ffmpeg(*args: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-loglevel", "error", "-y", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg: {err.decode(errors='ignore')[-300:]}")


# ------------------------------------------------------------------------- shows


async def cast(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Each role that stays in every episode, drawn once in the show's look — from the
    creator's own picture when they gave one (a Library character, an upload), from its
    description when not."""
    show = await ctx.session.get(Show, uuid.UUID(str(payload["show_id"])))
    if show is None:
        return {"skipped": "gone"}
    recipe = rc.Recipe.model_validate(show.recipe)
    roles = [dict(r) for r in show.roles]
    #: Only the roles that stay: one that changes with the topic is drawn for each episode,
    #: from what its topic needs (a duck for a duck story), never in advance.
    for role in roles:
        if role.get("when") == "every" and not role.get("sheet"):
            role["sheet"] = await _sheet(ctx, role, show.look, recipe)
    show.roles = roles
    return {"sheets": len(roles)}


async def _sheet(ctx: Ctx, role: dict[str, Any], look: str, recipe: rc.Recipe) -> str:
    """One character, whole, alone, in the look: the asset every picture of them is drawn from."""
    refs: tuple[str, ...] = ()
    if role.get("ref"):
        refs = (await _inline(ctx, role["ref"]),)
    who = role.get("description") or role.get("title", "a character")
    prompt = (
        ("The same character as in the reference image (same face, body, hair, clothes, colours "
         "and props), redrawn. " if refs else "")
        + f"Character sheet: one character, full body, standing, facing the viewer, alone on a "
        f"plain background. {who}. Drawn strictly in this style, exactly like every other "
        f"character of this video, whatever their age or kind — never realistic unless the "
        f"style is: {rc.look_prompt(look, recipe)}. No text, letters or numbers."
    )  # fmt: skip
    result = await _picture(ctx, prompt, refs, Aspect.VERTICAL, seed=1)
    if result is None:
        raise rc.RecipeError(f"{role.get('title', 'A character')} could not be drawn. Try again.")
    #: A sheet drawn in another style (a realistic man among cartoons) is drawn once more: every
    #: picture of them is drawn from it.
    verdict = await rc.check(await _bytes_of(result), "", f"A character sheet of {who}", {},
                             None, rc.look_prompt(look, recipe))  # fmt: skip
    if verdict.problem == "wrong_style":
        again = await _picture(ctx, prompt, refs, Aspect.VERTICAL, seed=11)
        result = again or result
    return await _keep(ctx, result, 0)


async def _thing_sheet(ctx: Ctx, thing: dict[str, Any], look: str, recipe: rc.Recipe) -> str:
    """One object, whole and alone, or one place, empty: what every picture of it is drawn from."""
    what = thing.get("description") or thing.get("id", "an object")
    prompt = (
        f"Reference picture of one object, whole, alone and clearly seen on a plain background: "
        f"{what}."
        if thing.get("kind") != "place"
        else f"Reference picture of a place, empty of people, seen whole: {what}."
    ) + f" Style: {rc.look_prompt(look, recipe)}. No text, letters or numbers."
    result = await _picture(ctx, prompt, (), Aspect.VERTICAL, seed=2)
    if result is None:
        raise rc.RecipeError(f"The {thing.get('id', 'object')} could not be drawn. Try again.")
    return await _keep(ctx, result, 0)


# ------------------------------------------------------------------------ episodes


def made_like(episode: Episode) -> bool:
    """Made in a recipe: a sample's, or a built-in format's (`intelligence.formats`). Episodes
    of Could You Survive? made before 6 Nov 2026 have no recipe and were made the old way."""
    #: The Long Con is made in steps of its own (`execution.stages.longcon`), the same ones.
    return episode.format in ("recipe", "long_con") or bool((episode.character or {}).get("recipe"))


async def step(ctx: Ctx, episode: Episode, name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """One step of an episode made in a recipe; see the module's docstring."""
    plan = dict(episode.character or {})
    recipe = rc.Recipe.model_validate(plan.get("recipe") or {})
    roles = [rc.Role.model_validate(r) for r in plan.get("roles", [])]
    if name == "research":
        given = str(plan.get("material") or "")
        facts = await rc.research(episode.topic, recipe, *([given] if given else []))
        if facts.refused:
            raise rc.RecipeError(facts.refused)
        episode.facts, episode.sources = facts.sheet, facts.sources
        episode.state = AFTER[name]
        return {"sources": len(facts.sources)}
    if name == "write":
        own = [str(x) for x in plan.get("script") or []]
        ad_roles: list[str] = []
        if plan.get("ad"):
            #: Create → Ads: the ad's own writer, from the creator's product and offer.
            script, ad_roles = await ads.write(dict(plan["ad"]), episode.language)
            review = None
        elif own:
            #: The creator's own script: their lines word for word, the director's shots.
            script = await rc.stage(
                own, recipe, roles, str(plan.get("motion", "all")),
                rules=str(plan.get("rules", "")), extras=list(plan.get("extras") or []),
            )  # fmt: skip
            #: A story's own script says who says each line (`formats.speakers_of`).
            for shot, who in zip(script.shots, plan.get("speakers") or [], strict=False):
                shot.speaker = who
            review = None
        else:
            script, review = await rc.write(
                episode.topic, episode.facts, recipe, roles, int(plan.get("seconds", 60)),
                episode.language, str(plan.get("motion", "all")),
                rules=str(plan.get("rules", "")), extras=list(plan.get("extras") or []),
                joke=str(plan.get("joke") or ""),
            )  # fmt: skip
        film = script.model_dump()
        #: What the director made of it, shown with the script before anything is drawn.
        film["director"] = review.model_dump() if review else None
        film["own"] = bool(own)
        if ad_roles:
            film["ad_roles"] = ad_roles
        if own and episode.language != "en" and not rc.in_latin(" ".join(own)):
            #: Written in the episode's own language: said as written, and every other
            #: language put from these words.
            film["spoken"] = own
            film["edited"] = list(range(len(own)))
        elif plan.get("ad"):
            #: An ad's lines, short enough to be said in its length (`ads.localize`).
            film["spoken"] = await ads.localize(
                [s.say for s in script.shots], episode.language, int(plan.get("seconds") or 15)
            )
        else:
            film["spoken"] = await rc.localize([s.say for s in script.shots], episode.language)
        if plan.get("extras"):
            film["screen"] = {episode.language: await _screen(film, episode.language, _words(plan))}
        episode.film = film
        episode.title = plan.get("title") or script.title
        #: A new script draws new pictures and clips; the sheets of the roles that stay are kept.
        #: Its storyboard checks, voices and lengths were the old script's, so they go too.
        episode.files = {k: v for k, v in (episode.files or {}).items() if k.startswith("sheet_")}
        episode.timing = {}
        episode.state = AFTER[name]
        return {"shots": len(script.shots)}
    if name == "board":
        return await _board(ctx, episode, plan, recipe)
    if name == "redraw":
        return await _redraw(
            ctx, episode, plan, recipe, int(payload["shot"]), payload.get("change")
        )
    if name == "animate":
        engine = str(payload.get("engine") or plan.get("engine") or "standard")
        episode.character = plan = {**plan, "engine": engine}
        return await _animate(ctx, episode, plan, recipe)
    if name == "reclip":
        return await _clip_again(ctx, episode, plan, recipe, int(payload["shot"]))
    if name == "make":
        return await _make(ctx, episode, plan, payload)
    raise ValueError(f"no step {name!r}")


def _cast_of(episode: Episode, plan: dict[str, Any]) -> dict[str, str]:
    """Each role's description for this episode: the show's for those that stay, the script's
    for those that change with the topic."""
    out = {r["id"]: r.get("description", "") for r in plan.get("roles", [])}
    for c in (episode.film or {}).get("cast", []):
        out[c["id"]] = c["description"]
    return out


async def _board(
    ctx: Ctx, episode: Episode, plan: dict[str, Any], recipe: rc.Recipe
) -> dict[str, Any]:
    """The storyboard: this topic's characters drawn, then a picture for every line, each
    checked against it and drawn once more if it is wrong."""
    files = dict(episode.files or {})
    cast = _cast_of(episode, plan)
    for role in plan.get("roles", []):
        key = f"sheet_{role['id']}"
        if key in files:
            continue
        if role.get("when") == "every" and role.get("sheet"):
            files[key] = role["sheet"]
        else:
            files[key] = await _sheet(ctx, {**role, "description": cast.get(role["id"], "")},
                                      plan["look"], recipe)  # fmt: skip
    #: Everyone else the script gave a card (a passer-by, a painter) is drawn once too, so they
    #: look the same in every picture they are in.
    roles = {r["id"] for r in plan.get("roles", [])}
    for c in episode.film.get("cast", []):
        if c["id"] not in roles and f"sheet_{c['id']}" not in files:
            files[f"sheet_{c['id']}"] = await _sheet(
                ctx, {"title": c["id"], "description": c["description"]}, plan["look"], recipe
            )
    #: Every object and place seen in two or more pictures is drawn once too, and every picture
    #: of it is drawn from that (`_drawn_and_checked`): a lighter never becomes a torch.
    shown = [t for s in episode.film["shots"] for t in s.get("things", [])]
    for thing in episode.film.get("things", []):
        key = f"sheet_thing_{thing['id']}"
        if key not in files and shown.count(thing["id"]) >= 2:
            files[key] = await _thing_sheet(ctx, thing, plan["look"], recipe)
    episode.files = dict(files)
    shots = episode.film["shots"]
    #: A check for every shot: those kept from a board drawn before, the rest empty.
    before = list((episode.timing or {}).get("board") or [])[: len(shots)]
    checks: list[dict[str, Any]] = before + [{}] * (len(shots) - len(before))
    wanted = [k for k in range(len(shots)) if f"pic_{k}" not in files]
    sem = asyncio.Semaphore(AT_ONCE)

    sheets = await _sheets(ctx, files)

    async def one(k: int) -> tuple[int, Any, dict[str, Any]]:
        async with sem:
            return k, *await _drawn_and_checked(ctx, episode, plan, recipe, k, sheets, cast)

    for k, result, verdict in await asyncio.gather(*(one(k) for k in wanted)):
        if result is not None:
            files[f"pic_{k}"] = await _keep(ctx, result, k)
        checks[k] = verdict
    if not any(f"pic_{k}" in files for k in range(len(shots))):
        raise rc.RecipeError("The pictures could not be drawn just now. Try again.")
    episode.files = dict(files)
    episode.timing = {**(episode.timing or {}), "board": checks}
    episode.state = AFTER["board"]
    return {"pictures": len(wanted)}


def _things_in(shot: dict[str, Any], things: dict[str, str]) -> dict[str, str]:
    """The named objects and places this picture shows, each by its one description."""
    return {t: things[t] for t in shot.get("things", []) if t in things}


def _things_of(film: dict[str, Any]) -> dict[str, str]:
    return {t["id"]: t["description"] for t in film.get("things", [])}


def _shot_prompt(shot: dict[str, Any], cast: dict[str, str], look: str, recipe: rc.Recipe,
                 with_refs: bool, things: dict[str, str] | None = None) -> str:  # fmt: skip
    who = " ".join(f"{w}: {cast.get(w, '')}." for w in shot.get("who", []))
    lead = (
        "Use the character(s) and object(s) in the reference image(s) exactly as they are: the "
        "same face, body, colours and clothes, the same objects. "
        if with_refs
        else ""
    )
    place = f" Where they are: {shot['place']}" if shot.get("place") else ""
    props = f" {shot['props']}." if shot.get("props") else ""
    seen = _things_in(shot, things or {})
    named = (
        " Objects and places, exactly as described: "
        + " ".join(f"{k}: {v.rstrip('.')}." for k, v in seen.items())
        if seen
        else ""
    )
    size = f"{dr.SIZES.get(shot.get('size', ''), dr.SIZES['medium'])}. "
    return (
        f"{lead}{size}{shot['picture']} {who}{place}{props}{named} Only these characters "
        "appear, each once. "
        f"Style: {rc.look_prompt(look, recipe)}. Vertical 9:16 frame filled with the scene to "
        "every edge, the subject in the upper two thirds; the bottom fifth shows the scene going "
        "on (the body, the floor, the ground) with no face or key action in it (subtitles go "
        "there), never a blank, faded or empty strip, and no one cut off above it. One clear "
        "moment. No text, letters, numbers or logos anywhere."
    )


def _clip_prompt(shot: dict[str, Any], cast: dict[str, str], look: str, recipe: rc.Recipe,
                 seconds: float, things: dict[str, str] | None = None) -> str:  # fmt: skip
    """What a video model is told to do with one picture, whole and in a fixed order, the way
    stickman-video-director writes its clips (`research/stickman-video-director`): the length,
    the look, everyone in it described in full (never "the same characters"), where they stand,
    what happens second by second, who holds what, how it ends, and what must never happen.
    A video model knows only the picture and these words: a shot that said only "he leans
    closer" had two people merge into one."""
    steps = shot.get("steps") or [shot.get("motion", "")]
    n = max(1, len(steps))
    edges = [round(seconds * k / n) for k in range(n + 1)]
    edges[-1] = max(edges[-1], 1)
    timed = " ".join(
        f"[{a}-{max(b, a + 1)}s] {step.strip().rstrip('.')}." for a, b, step in
        zip(edges, edges[1:], steps, strict=False)
    )  # fmt: skip
    who = " ".join(f"{w.upper()}: {cast[w].strip().rstrip('.')}." for w in shot.get("who", [])
                   if cast.get(w))  # fmt: skip
    parts = [
        f"Vertical 9:16 animation, about {seconds:.0f} seconds, one continuous shot, no cuts.",
        f"Style, unchanged from first frame to last: {rc.look_prompt(look, recipe).rstrip('.')}.",
        f"Who and what is in the shot, and nothing more: {who}" if who else "",
        f"Where they are: {shot['place'].strip().rstrip('.')}." if shot.get("place") else "",
        f"Objects: {shot['props'].strip().rstrip('.')}." if shot.get("props") else "",
        (
            "Named objects and places, unchanged throughout: "
            + " ".join(f"{k}: {v.rstrip('.')}." for k, v in _things_in(shot, things or {}).items())
        )
        if _things_in(shot, things or {})
        else "",
        f"What happens: {timed}",
        f"It ends with: {shot['ends'].strip().rstrip('.')}." if shot.get("ends") else "",
        f"Rule: {shot['rule'].strip().rstrip('.')}." if shot.get("rule") else "",
        f"Camera: {dr.MOVES[dr.settle(str(shot.get('move', 'still')), True)]}, never cutting.",
        "Every character keeps the same face, body, clothes and colours throughout. Characters "
        "never merge, overlap or pass through each other; nobody enters or leaves; no extra "
        "people, limbs or copies of any object. No text, letters, numbers, subtitles, logos or "
        "speech bubbles.",
    ]
    return " ".join(x for x in parts if x)


async def _sheets(ctx: Ctx, files: dict[str, str]) -> dict[str, str]:
    """Every cast sheet, read once as providers take it, before the drawing starts: several
    pictures are drawn at once, and the one database session cannot be used from them all."""
    return {k: await _inline(ctx, v) for k, v in files.items() if k.startswith("sheet_")}


async def _drawn_and_checked(ctx: Ctx, episode: Episode, plan: dict[str, Any],
                             recipe: rc.Recipe, k: int, sheets: dict[str, str],
                             cast: dict[str, str],
                             change: str | None = None) -> tuple[Any, dict[str, Any]]:  # fmt: skip
    """One picture of the storyboard, checked against its line and drawn once more if it is
    wrong. It runs beside the others, so it uses the providers but never the database
    (`_sheets`)."""
    shot = dict(episode.film["shots"][k])
    if change:
        shot["picture"] = f"{shot['picture']} Change: {change}"
    if plan.get("ad"):
        return await _ad_picture(ctx, plan, shot, k, sheets)
    things = _things_of(episode.film)
    #: The characters' sheets first, then the named things' (at most four in all).
    refs = tuple(([sheets[f"sheet_{w}"] for w in shot.get("who", []) if f"sheet_{w}" in sheets]
                  + [sheets[f"sheet_thing_{t}"] for t in shot.get("things", [])
                     if f"sheet_thing_{t}" in sheets])[:4])  # fmt: skip
    result = await _picture(ctx, _shot_prompt(shot, cast, plan["look"], recipe, bool(refs), things),
                            refs, Aspect.VERTICAL, seed=k + 1)  # fmt: skip
    if result is None:
        return None, {"ok": False, "why": "It could not be drawn; the picture before is shown."}
    image = await _bytes_of(result)
    verdict = await rc.check(image, shot["say"], shot["picture"], cast, _things_in(shot, things),
                             rc.look_prompt(plan["look"], recipe))  # fmt: skip
    if verdict.ok or not verdict.picture:
        return result, {"ok": True}
    again = {**shot, "picture": verdict.picture}
    fixed = _shot_prompt(again, cast, plan["look"], recipe, bool(refs), things)
    second = await _picture(ctx, fixed, refs, Aspect.VERTICAL, seed=k + 101)
    return (second or result), {"ok": False, "why": verdict.why}


async def _ad_picture(ctx: Ctx, plan: dict[str, Any], shot: dict[str, Any], k: int,
                      sheets: dict[str, str]) -> tuple[Any, dict[str, Any]]:  # fmt: skip
    """One shot of an ad: the creator's product redrawn into its scene from their photos, then
    compared with the first photo, and drawn once more if the product changed (`ads.check`)."""
    ad = dict(plan["ad"])
    refs = tuple(sheets[f"sheet_{w}"] for w in shot.get("who", []) if f"sheet_{w}" in sheets)[:4]
    prompt = ads.shot_prompt(shot, ad, len(refs))
    result = await _picture(ctx, prompt, refs, Aspect.VERTICAL, seed=k + 1)
    if result is None:
        return None, {"ok": False, "why": "It could not be drawn; the picture before is shown."}
    reference = sheets.get("sheet_product", "")
    if not reference.startswith("data:"):
        return result, {"ok": True}
    photo = base64.b64decode(reference.partition(",")[2])
    verdict = await ads.check(await _bytes_of(result), photo)
    if verdict.same and not verdict.extra_text:
        return result, {"ok": True}
    again = (
        f"{prompt} The product must match the reference exactly: {verdict.why}"
        if verdict.why
        else prompt
    )
    second = await _picture(ctx, again, refs, Aspect.VERTICAL, seed=k + 101)
    return (second or result), {"ok": False, "why": verdict.why or "Added words were drawn."}


async def _redraw(ctx: Ctx, episode: Episode, plan: dict[str, Any], recipe: rc.Recipe, k: int,
                  change: str | None) -> dict[str, Any]:  # fmt: skip
    """One picture of the storyboard drawn again, with the creator's change if they gave one.
    Its clip, if there was one, goes too: it showed the old picture."""
    files = dict(episode.files or {})
    result, verdict = await _drawn_and_checked(
        ctx, episode, plan, recipe, k, await _sheets(ctx, files), _cast_of(episode, plan), change
    )
    if result is None:
        raise rc.RecipeError("That picture could not be drawn just now. Try again.")
    files[f"pic_{k}"] = await _keep(ctx, result, k)
    files.pop(f"clip_{k}", None)
    checks = list((episode.timing or {}).get("board") or [])
    if k < len(checks):
        checks[k] = {**verdict, "redrawn": True}
    episode.files = dict(files)
    episode.timing = {**(episode.timing or {}), "board": checks}
    episode.state = "board" if episode.state in ("drawing", "board") else episode.state
    return {"shot": k}


#: When only some shots move, never more than this share of them.
SOME_AT_MOST = 0.45


def _moving(plan: dict[str, Any], shots: list[dict[str, Any]]) -> set[int]:
    """Which shots move: all of them; none; or, animated and still together, the ones the
    writer marked as needing motion — the opening always — up to SOME_AT_MOST of them, and the
    opening, the turn and the ending if it marked none."""
    n = len(shots)
    motion = plan.get("motion", "all")
    if motion == "stills":
        return set()
    if motion in ("some", "key"):
        marked = [k for k, s in enumerate(shots) if s.get("moves")]
        if not marked:
            return {0, n // 2, n - 1}
        cap = max(3, math.ceil(n * SOME_AT_MOST))
        return set(sorted({0, *marked})[:cap])
    return set(range(n))


async def _animate(
    ctx: Ctx, episode: Episode, plan: dict[str, Any], recipe: rc.Recipe
) -> dict[str, Any]:
    """The narration spoken, then each picture that moves made into a clip as long as its line,
    and music for the whole."""
    files = dict(episode.files or {})
    spoken = episode.film["spoken"]
    pcm = await _voiced(spoken, episode.film, plan, episode.language, episode.voice)
    lengths = [len(a) / (speak.RATE * speak.WIDTH) for a in pcm]
    track, beats, length = _track(spoken, pcm)
    files[f"voice_{episode.language}"] = str(
        (await ctx.assets.put_bytes(speak.wav(track), kind=AssetKind.AUDIO, mime="audio/wav")).id
    )
    shots = episode.film["shots"]
    cast = _cast_of(episode, plan)
    moving = [k for k in sorted(_moving(plan, shots)) if f"pic_{k}" in files
              and f"clip_{k}" not in files]  # fmt: skip
    sem = asyncio.Semaphore(AT_ONCE)
    pics = {k: await _inline(ctx, files[f"pic_{k}"]) for k in moving}

    async def one(k: int) -> tuple[int, Any]:
        async with sem:
            return k, await _clip(ctx, pics[k], shots[k], cast, plan["look"], recipe,
                                  lengths[k] + CLIP_PAD_S, k, plan.get("engine"),
                                  _things_of(episode.film))  # fmt: skip

    for k, result in await asyncio.gather(*(one(k) for k in moving)):
        if result is not None:
            files[f"clip_{k}"] = await _keep(ctx, result, k)
    #: The clips are paid for: kept before the music is asked for, so a music service that
    #: fails (8 Nov 2026: Lyria's prepaid credits ran out after eleven HeyGen clips were made,
    #: and the whole step was lost) leaves the video without music rather than without clips.
    episode.files = dict(files)
    if "music" not in files:
        try:
            score = await music_mod.compose(
                f"Instrumental underscore for a short narrated explainer. {recipe.sound} Quiet "
                "under a voice, no vocals, no sudden hits."
            )
        except Exception:
            log.warning("stage.like.no_music", episode=str(episode.id), exc_info=True)
        else:
            files["music"] = str(
                (await ctx.assets.put_bytes(score, kind=AssetKind.AUDIO, mime="audio/mpeg")).id
            )
    episode.files = dict(files)
    episode.timing = {**(episode.timing or {}), "lengths": lengths,
                      "voices": {episode.language: {"beats": beats, "length": length}}}  # fmt: skip
    episode.state = AFTER["animate"]
    return {"clips": len(moving), "length": length}


async def _clip_again(ctx: Ctx, episode: Episode, plan: dict[str, Any], recipe: rc.Recipe,
                      k: int) -> dict[str, Any]:  # fmt: skip
    files = dict(episode.files or {})
    lengths = (episode.timing or {}).get("lengths") or []
    if f"pic_{k}" not in files or k >= len(lengths):
        raise rc.RecipeError("That shot has no picture to move yet.")
    result = await _clip(ctx, await _inline(ctx, files[f"pic_{k}"]), episode.film["shots"][k],
                         _cast_of(episode, plan), plan["look"], recipe, lengths[k] + CLIP_PAD_S,
                         k + 1000, plan.get("engine"), _things_of(episode.film))  # fmt: skip
    if result is None:
        raise rc.RecipeError("That clip could not be made just now. Try again.")
    files[f"clip_{k}"] = await _keep(ctx, result, k)
    episode.files = dict(files)
    episode.state = "clips"
    return {"shot": k}


async def _make(
    ctx: Ctx, episode: Episode, plan: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    """The video's parts in each language the episode is made in — the spoken one and the
    show's others: the same pictures and clips, the words put into each language, voiced and
    timed — then one render for each, queued."""
    timing = dict(episode.timing or {})
    voices = dict(timing.get("voices") or {})
    files = dict(episode.files or {})
    languages = [episode.language, *[x for x in plan.get("also", []) if x != episode.language]]
    for lang in languages[1:]:
        if lang in voices:
            continue
        said = await rc.localize(
            _sources(episode.film), lang, mixed=bool(episode.film.get("edited"))
        )
        voice = speak.voices_for(lang)
        if not voice:
            log.warning("stage.like.cannot_speak", language=lang)
            continue
        pcm = await _voiced(said, episode.film, plan, lang, voice[0].id, main=False)
        track, beats, length = _track(said, pcm)
        files[f"voice_{lang}"] = str(
            (
                await ctx.assets.put_bytes(speak.wav(track), kind=AssetKind.AUDIO, mime="audio/wav")
            ).id
        )
        voices[lang] = {"beats": beats, "length": length}
        if plan.get("extras"):
            film = dict(episode.film)
            film["screen"] = {
                **(film.get("screen") or {}),
                lang: await _screen(film, lang, _words(plan)),
            }
            episode.film = film
    shown = episode.subtitles
    if shown and shown != episode.language:
        #: Subtitles in another language under the spoken one (English under Burmese): each
        #: line's words in that language, shown while the line is said.
        film = dict(episode.film)
        edited = bool(film.get("edited"))
        #: The creator's own English script is shown as they wrote it, even where they
        #: corrected its translation: those corrections are of the voice, not the story.
        theirs = bool(film.get("own")) and rc.in_latin(" ".join(x["say"] for x in film["shots"]))
        words = (
            [x["say"] for x in film["shots"]]
            if shown == "en" and (theirs or not edited)
            else await rc.localize(_sources(film), shown, mixed=edited)
        )
        film["shown"] = {shown: words}
        episode.film = film
    episode.files = dict(files)
    episode.timing = {**timing, "voices": voices}
    episode.versions = {}
    episode.video_asset_id = None
    episode.state = AFTER["make"]
    #: What this step holds is for the videos, so it moves to their renders: each render's
    #: share is booked when its video is drawn and handed back if it cannot be (the worker's
    #: rule for every job), rather than booked here before any video exists. A language that
    #: could not be spoken is never rendered, so its share is simply handed back.
    user = payload.get("user_id")
    held = (
        await ctx.ledger.held_for(uuid.UUID(str(payload["job_id"])))
        if payload.get("job_id")
        else []
    )
    for entry in held:
        await ctx.ledger.refund(entry, "moved to the video's renders")
    for lang in voices:
        render = await Queue(ctx.session).enqueue(
            Stage.EPISODE,
            {
                "episode_id": str(episode.id),
                "user_id": user,
                "made": payload.get("job_id"),
                "language": lang,
            },
        )
        if held and user:
            share = RECIPE_MAKE if lang == episode.language else RECIPE_LANGUAGE
            await ctx.ledger.reserve(uuid.UUID(str(user)), share, job_id=render)
    return {"languages": list(voices)}


#: The words a format's extras always show, besides what the writer put on its cards; a
#: format may say its own (`formats.LABELS`, kept in the episode's plan as `labels`).
SCREEN_WORDS = {"clock": "SURVIVAL CLOCK", "last": "YOU'D LAST"}


def _words(plan: dict[str, Any]) -> dict[str, str]:
    """This episode's words for its extras: Could You Survive?'s, or its format's own."""
    return {**SCREEN_WORDS, **(plan.get("labels") or {})}


async def _screen(
    film: dict[str, Any], language: str, words: dict[str, str] = SCREEN_WORDS
) -> dict[str, Any]:
    """The words of a format's on-screen extras in one language: the clock's label, the line
    over the verdict, and each shot's card, number card and verdict — put into the language by
    Gemini with the narration's care. A big number stays as written ("-30°C"): the narration's
    rule of numbers as words is for what is said, not for what is shown."""
    texts = [words["clock"], words["last"]]
    where: list[tuple[int, str, str]] = []
    for k, shot in enumerate(film.get("shots", [])):
        for part, fields in (("card", ("kicker", "big", "small")), ("stat", ("small",))):
            for field in fields:
                if (shot.get(part) or {}).get(field):
                    where.append((k, part, field))
                    texts.append(shot[part][field])
        if shot.get("verdict"):
            where.append((k, "verdict", ""))
            texts.append(shot["verdict"])
    said = texts if language == "en" else await rc.localize(texts, language)
    shots: list[dict[str, Any]] = [
        {"card": dict(s["card"]) if s.get("card") else None,
         "stat": dict(s["stat"]) if s.get("stat") else None,
         "verdict": s.get("verdict") or ""}
        for s in film.get("shots", [])
    ]  # fmt: skip
    for (k, part, field), text in zip(where, said[2:], strict=True):
        if part == "verdict":
            shots[k]["verdict"] = text
        else:
            shots[k][part][field] = text
    return {"clock": said[0], "last": said[1], "shots": shots}


def _sources(film: dict[str, Any]) -> list[str]:
    """The lines the episode's other languages are put from: the writer's English, but the
    creator's own words where they changed a line."""
    edited = set(film.get("edited") or [])
    spoken = film.get("spoken") or []
    return [
        spoken[k] if k in edited and k < len(spoken) else s["say"]
        for k, s in enumerate(film["shots"])
    ]


def _track(said: list[str], pcm: list[bytes]) -> tuple[bytes, list[dict[str, Any]], float]:
    """The lines as one track with a breath after each, and each line's time."""
    size = int(speak.RATE * speak.WIDTH * GAP_S)
    gap = b"\x00" * (size - size % speak.WIDTH)
    track, beats, at = b"", [], 0.0
    for text, audio in zip(said, pcm, strict=True):
        seconds = len(audio) / (speak.RATE * speak.WIDTH)
        beats.append({"text": text, "start": round(at, 3), "end": round(at + seconds, 3)})
        track += audio + gap
        at += seconds + GAP_S
    return track, beats, round(at, 3)


# ------------------------------------------------------------------------ the render


def props(episode: Episode, language: str) -> dict[str, Any]:
    """What the `Recipe` composition is given for one language's version: each shot's time and
    its clip or picture, the words shown, and the sound."""
    timing = episode.timing or {}
    voice = (timing.get("voices") or {})[language]
    files = episode.files or {}
    shots, last_pic = [], None
    planned = (episode.film or {}).get("shots") or []
    extras = list((episode.character or {}).get("extras") or [])
    screen = ((episode.film or {}).get("screen") or {}).get(language) or {}
    for k, beat in enumerate(voice["beats"]):
        pic = f"pic_{k}" if f"pic_{k}" in files else last_pic
        last_pic = pic or last_pic
        end = voice["beats"][k + 1]["start"] if k + 1 < len(voice["beats"]) else voice["length"]
        plan_k = planned[k] if k < len(planned) else {}
        shot = {"start": beat["start"], "end": end, "pic": f"{pic}.png" if pic else None,
                "clip": f"clip_{k}.mp4" if f"clip_{k}" in files else None,
                "move": plan_k.get("move", "push_in")}  # fmt: skip
        #: The format's on-screen extras, as the writer set them for this shot, in its words.
        words = screen["shots"][k] if k < len(screen.get("shots", [])) else {}
        for extra in extras:
            shot[extra] = words[extra] if extra in words else plan_k.get(extra)
        shots.append(shot)
    #: The spoken language's version shows the episode's subtitles when they are in another
    #: language; every other version, its own words.
    under = episode.subtitles if language == episode.language else None
    shown = ((episode.film or {}).get("shown") or {}).get(under or "")
    if not shown or len(shown) != len(voice["beats"]):
        shown, under = None, None
    ad = dict((episode.character or {}).get("ad") or {})
    return {
        **(_ad_props(episode, ad, len(shots)) if ad else {}),
        "composition": "Recipe",
        "length": voice["length"],
        "shots": shots,
        "subs": [
            {"text": shown[k] if shown else b["text"], "start": b["start"], "end": b["end"]}
            for k, b in enumerate(voice["beats"])
        ],
        "subs_language": under or language,
        "voice": f"voice_{language}.wav",
        "music": "music.mp3" if "music" in files else None,
        "language": language,
        "extras": extras,
        "limit": (episode.film or {}).get("limit", ""),
        "labels": {k: screen.get(k, v) for k, v in _words(dict(episode.character or {})).items()},
    }


def _ad_props(episode: Episode, ad: dict[str, Any], shots: int) -> dict[str, Any]:
    """An ad's words on screen, as the creator typed them, and the fonts they are drawn in:
    the price tag over the offer's shots, the end card over the last."""
    from lumina.execution.compose import fonts

    roles = list((episode.film or {}).get("ad_roles") or [])
    offer = [k for k, r in enumerate(roles) if r == "offer"] or ([shots - 2] if shots > 1 else [])
    chosen = dict((episode.character or {}).get("fonts") or ads.fonts_for(ad, episode.language))
    families = {role: fonts.stack(episode.language, typeface) for role, typeface in chosen.items()}
    return {
        "ad": {
            "product": ad.get("product", ""),
            "price": ad.get("price", ""),
            "was": ad.get("was", ""),
            "offer": ad.get("offer", ""),
            "order": ad.get("order", ""),
            "tag_shots": offer,
        },
        "fonts": families,
        "font_files": font_files(families),
    }


def font_files(families: dict[str, list[str]]) -> list[dict[str, str]]:
    """The bundled faces an ad's fonts need, for the composition to load (`series._render`
    copies them beside the pictures): each family's files, by the name it is loaded as."""
    from lumina.execution.compose import fonts

    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for stack in families.values():
        for family in stack:
            face = fonts.CATALOGUE.get(family)
            if face is None or family in seen:
                continue
            seen.add(family)
            for name, _ in face.files():
                weight = "700" if name.rsplit(".", 1)[0].endswith("-Bold") else "400"
                if len(face.weights) == 1:
                    #: One file: a variable face holds every weight; a display face has one.
                    weight = "100 900"
                out.append({"family": family, "file": f"fonts/{name}", "weight": weight})
    return out


def file_names(episode: Episode, language: str) -> dict[str, str]:
    """The stored files the render needs, by the name the composition loads them by."""
    out = {}
    for name, asset_id in (episode.files or {}).items():
        if name.startswith("pic_"):
            out[f"{name}.png"] = asset_id
        elif name.startswith("clip_"):
            out[f"{name}.mp4"] = asset_id
        elif name == f"voice_{language}":
            out[f"{name}.wav"] = asset_id
        elif name == "music":
            out["music.mp3"] = asset_id
    return out


# ------------------------------------------------------------------------ the voices


def voices_of(
    film: dict[str, Any], plan: dict[str, Any], language: str, narrator: str, *, main: bool = True
) -> dict[str, str]:
    """Who speaks in which voice: the narrator in the episode's; each character in the voice the
    creator gave them (in the episode's own language), or one of the language's voices of their
    sex, a different one for each, never the narrator's while another is free."""
    speakers = list(dict.fromkeys(s.get("speaker") or "" for s in film.get("shots", [])))
    speakers = [x for x in speakers if x]
    out: dict[str, str] = {"": narrator}
    if not speakers:
        return out
    #: A story is told by one voice, the narrator's, characters and all, unless the creator gave a
    #: character a voice or asked for each their own (8 Nov 2026: "I asked you to use M1 only" —
    #: the genie joke had given the husband, the wife and the genie three other voices).
    if plan.get("one_voice"):
        given = dict(plan.get("voices") or {}) if main else {}
        return out | {who: given.get(who) or narrator for who in speakers}
    sex = {r["id"]: r.get("sex", "other") for r in plan.get("roles", [])}
    sex |= {c["id"]: c.get("sex", "other") for c in film.get("cast", [])}
    #: The creator's picks are voices of the episode's own language; another language's are chosen.
    given = dict(plan.get("voices") or {}) if main else {}
    pool = speak.voices_like(language, narrator)
    used = {narrator, *given.values()}
    for who in speakers:
        if given.get(who):
            out[who] = given[who]
            continue
        wanted = sex.get(who, "other")
        fits = [v for v in pool if v.id not in used and (wanted == "other" or v.gender == wanted)]
        free = [v for v in pool if v.id not in used]
        choice = fits or free or pool
        out[who] = choice[0].id if choice else narrator
        used.add(out[who])
    return out


async def _voiced(
    lines: list[str],
    film: dict[str, Any],
    plan: dict[str, Any],
    language: str,
    narrator: str,
    *,
    main: bool = True,
) -> list[bytes]:
    """Every line said in its speaker's voice, in order: the lines of each voice read together,
    so a story of four voices is four reads, not one a line."""
    voices = voices_of(film, plan, language, narrator, main=main)
    shots = film.get("shots", [])
    each = [voices.get((shots[k].get("speaker") or "") if k < len(shots) else "", narrator)
            for k in range(len(lines))]  # fmt: skip
    out: list[bytes] = [b""] * len(lines)
    for voice in dict.fromkeys(each):
        at = [k for k, v in enumerate(each) if v == voice]
        pcm = await speak.lines([lines[k] for k in at], language=language, voice=voice)
        for k, audio in zip(at, pcm, strict=True):
            out[k] = audio
    return out


# ------------------------------------------------------------------------- helpers


async def _picture(
    ctx: Ctx, prompt: str, refs: tuple[str, ...], aspect: Aspect, seed: int
) -> Any | None:
    """A picture from whichever provider keeps a cast best, asked twice with new seeds before
    giving up on it."""
    for attempt in range(2):
        job = GenJob(
            scene_id=uuid.uuid4(),  # type: ignore[arg-type]
            modality=Modality.IMAGE_TO_IMAGE if refs else Modality.TEXT_TO_IMAGE,
            tier=Tier.IMAGE_MOTION,
            prompt=prompt,
            language="en",
            aspect=aspect,
            ref_urls=refs,
            seed=seed + attempt * 1000,
            extra={"want": "cast"},
        )
        try:
            handle, _ = await ctx.router.submit(job)
            result = await _await(ctx, handle)
        except Exception:
            log.warning("stage.like.picture_retry", attempt=attempt, exc_info=True)
            continue
        if result.status is ProviderStatus.SUCCEEDED and result.url:
            return result
        log.warning(
            "stage.like.picture_failed", status=str(result.status), error=(result.error or "")[:200]
        )
    return None


async def _clip(ctx: Ctx, pic: str, shot: dict[str, Any], cast: dict[str, str], look: str,
                recipe: rc.Recipe, seconds: float, seed: int,
                engine: str | None = None,
                things: dict[str, str] | None = None) -> Any | None:  # fmt: skip
    """One picture moved for `seconds` by the chosen engine, keeping its look and its cast."""
    seconds = min(10.0, max(2.0, seconds))
    job = GenJob(
        scene_id=uuid.uuid4(),  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_VIDEO,
        tier=Tier.PREMIUM_VIDEO,
        prompt=_clip_prompt(shot, cast, look, recipe, seconds, things),
        language="en",
        aspect=Aspect.VERTICAL,
        duration_ms=int(seconds * 1000),
        #: Read before the clips are asked for (`_animate`): they run side by side.
        ref_urls=(pic,),
        seed=seed,
        #: Written out in full: taken as it is, not rewritten by the model first.
        extra={"quality": ENGINES.get(engine or "standard", "standard"), "expand": "off"},
    )
    try:
        handle, _ = await ctx.router.submit(job)
    except Exception:
        log.warning("stage.like.clip_failed", exc_info=True)
        return None
    #: The clip is paid for once it is asked for: a dropped connection while waiting for it is
    #: waited out on the same job, never asked for (and paid for) again.
    for attempt in range(WAIT_TRIES):
        try:
            result = await _await(ctx, handle)
            break
        except httpx.TransportError:
            log.warning("stage.like.clip_wait_again", attempt=attempt)
            await asyncio.sleep(5 * (attempt + 1))
        except Exception:
            log.warning("stage.like.clip_failed", exc_info=True)
            return None
    else:
        return None
    if result.status is ProviderStatus.SUCCEEDED and result.url:
        return result
    log.warning(
        "stage.like.clip_failed", status=str(result.status), error=(result.error or "")[:200]
    )
    return None


async def _inline(ctx: Ctx, asset_id: str) -> str:
    """A stored picture as providers take a reference: its bytes, inline."""
    data = await ctx.assets.read(uuid.UUID(asset_id))
    return data_uri(data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")


async def _bytes_of(result: Any) -> bytes:
    """A provider's picture as bytes, to check before it is kept — without the database: the
    storyboard draws several at once, and one session cannot be written from all of them."""
    url = str(result.url or "")
    if url.startswith("data:"):
        return base64.b64decode(url.partition(",")[2])
    if url.startswith(("https://", "http://")):
        async with httpx.AsyncClient(timeout=120) as client:
            got = await client.get(url, follow_redirects=True)
            got.raise_for_status()
            return got.content
    #: The fake provider's pictures have no bytes until they are kept; nothing to look at.
    return b""


async def _keep(ctx: Ctx, result: Any, index: int) -> str:
    """A provider's result stored as our own asset; its id."""
    asset = await _materialise(ctx, result, SimpleNamespace(index=index))  # type: ignore[arg-type]
    return str(asset.id)


__all__ = ["cast", "file_names", "made_like", "props", "step", "study"]
