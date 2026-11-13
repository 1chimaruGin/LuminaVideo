# ruff: noqa: E501
"""The Long Con, made in the Studio (`intelligence.longcon`): the steps a Series episode takes,
in the show's own way, ported from the research pipeline its first seventeen episodes were made
with (`research/motion/con_make.py`).

    research → write (the plan, then the dialogue) → board → make (→ one render)

`board` draws a picture for every story shot in the way the episode shows its story (sepia
evidence photos on the Boss's board, chalk on the gym's blackboard, slides, price tags, the
television, recipe cards, the parlour's mirror), each looked at by Claude beside its words and
drawn once more if it is wrong, then baked (the board's photos toned as old prints). `make`
reads every line in its character's own voice — ElevenLabs, with each word's time, the pauses a
line needs to land added where the voice ran on — makes the room's score, and the subtitles in
the episode's second language; the render is the `Con` composition (`services/motion`).

Nothing moves: The Long Con is stills with the camera travelling between them, as it was made.
"""

from __future__ import annotations

import asyncio
import base64
import re
import tempfile
import uuid
import wave
from itertools import pairwise
from pathlib import Path
from typing import Any

import httpx
import structlog
from pydantic import BaseModel
from sqlalchemy import func, select

from lumina.config import get_settings
from lumina.db.models import Episode
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.jobs import Stage
from lumina.domain.plan import Aspect
from lumina.execution import music as music_mod
from lumina.execution.compose.ffmpeg.process import run as ffmpeg_run
from lumina.execution.stages import like
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import longcon as lc
from lumina.intelligence import recipe as rc
from lumina.intelligence import survive
from lumina.intelligence.pricing import LONG_CON_MAKE
from lumina.platform import ai
from lumina.queue import Queue

log = structlog.get_logger(__name__)

FORMAT = "long_con"

#: Where each step leaves the episode, and where a step that fails puts it back (`like`'s).
AFTER = {"research": "facts", "write": "script", "board": "board", "animate": "clips",
         "make": "rendering"}  # fmt: skip

#: A baked evidence photo: 3:2, with room for the push-in.
PHOTO = (1140, 760)

#: The series' voice map (ElevenLabs): Harrison Gale (smooth, rich and deep) is the Boss; Harry
#: (excited but slightly anxious) Koala; Ryan (calm, dry) Capybara; Hugo (a loyal, lovable
#: henchman) Panda; Dahlia (a classic Hollywood leading lady) Madame; Tulipe (a middle-aged woman
#: with a Chinese accent) Auntie Hen.
VOICES = {
    "boss": "fCxG8OHm4STbIsWe4aT9",
    "koala": "uq0HIbNZKn11Hs5ifEdd",
    "capybara": "gBDv2oGht23KfZZMSUEi",
    "panda": "lAqElvydqyTzitpwAdj6",
    "madame": "JaagUurP1dmW3WscoJ79",
    "auntie": "ngiiW8FFLIdMew1cqwSB",
}
SETTINGS = {
    "boss": {"stability": 0.55, "similarity_boost": 0.8, "style": 0.3},
    "koala": {"stability": 0.35, "similarity_boost": 0.8, "style": 0.5},
    "capybara": {"stability": 0.6, "similarity_boost": 0.8, "style": 0.2},
    "panda": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.4},
    "madame": {"stability": 0.55, "similarity_boost": 0.8, "style": 0.3},
    "auntie": {"stability": 0.5, "similarity_boost": 0.8, "style": 0.3},
}
#: Read by ElevenLabs' expressive model, which takes a line's tone as a cue ("[shocked] ..."); it
#: is never given the lines around (it read them aloud), and the cue is cut from the timings.
EXPRESSIVE = {"madame", "auntie"}
TAG = re.compile(r"\[[^\]]*\]\s*")
#: The least silence after a word, by how it ends: a voice reading a paragraph runs its
#: sentences together, and the pauses are what make a line land.
PAUSES = (("?", 0.6), ("!", 0.5), (".", 0.5), (":", 0.35), (";", 0.3), (",", 0.12))
STAMPED = 0.85  # after a phrase that gets a stamp, so it lands
VOICE_TRIES = 3
AT_ONCE = 4

EVIDENCE = (
    " Painted in a modern adult animated series style: painterly 2D, bold clean lines, dramatic lighting, cinematic. "
    "It looks like a faded old sepia photograph from the time, kept as evidence. Everyone is an animal in period "
    "clothes. No text, no letters, no numbers, no logos, no signs with writing."
)
CHALK = (
    " Drawn quickly in white chalk on a dusty dark green-black chalkboard that fills the whole picture edge to edge, "
    "seen straight on: loose, confident cartoon chalk lines, a little smudged, faint traces of old erased drawings "
    "around it. Any people are drawn as animals. No text, no letters, no numbers, no logos."
)
#: How each kind of story picture is drawn and sized: board photos are painted and toned like old prints; table
#: napkins are ballpoint sketches on a napkin, cut out so they can be slid across the table.
INK = (
    " Drawn quickly in black ballpoint ink on a white paper diner napkin with a crinkled scalloped edge: loose, "
    "confident cartoon lines, a little cross-hatching. Seen straight from above, the single napkin isolated on a "
    "fully transparent background. Any people are drawn as animals; never foxes or rabbits. No text, no letters, no "
    "numbers, no logos."
)
DEVICES = {
    "board": {
        "style": "",
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "a painted crime-drama animation look, toned like an old sepia photo, everyone an animal in "
        "period clothes",
    },
    "table": {
        "style": INK,
        "size": "1024x1024",
        "transparent": True,
        "ext": "png",
        "look": "a quick ballpoint-ink cartoon sketch on a paper napkin, cut out on a transparent background, "
        "everyone an animal, things and ideas may have faces",
    },
    "slides": {
        "style": " A vintage 1950s Kodachrome colour slide: rich saturated warm colours, slightly faded, a little "
        "film grain, painted in a modern adult animated series style with bold clean lines and dramatic lighting. "
        "Any people are animals in clothes of their time; never foxes or rabbits. No text, no letters, no "
        "numbers, no logos.",
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "a painted vintage colour slide (warm, saturated, a little grain), any people drawn as animals",
    },
    "tags": {
        "style": " Painted in a modern adult animated series style: painterly 2D, bold clean lines, warm cinematic "
        "lighting, rich colours. Any people are animals in clothes of their time; never foxes or rabbits. No text, "
        "no letters, no numbers, no logos, no brand names.",
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "a painted cinematic illustration on a paper price tag, any people drawn as animals",
    },
    "tv": {
        "style": " Painted in a modern adult animated series style: painterly 2D, bold clean lines, dramatic "
        "cinematic lighting, rich colours. Any people are animals in clothes of their time; never foxes or rabbits. "
        "No text, no letters, no numbers, no logos, no brand names.",
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "a painted cinematic illustration shown on a television, any people drawn as animals",
    },
    "cards": {
        "style": " Painted in a modern adult animated series style: painterly 2D, bold clean lines, warm homely "
        "lighting, rich colours, cinematic. Any people are animals in clothes of their time; never foxes or "
        "rabbits. No text, no letters, no numbers, no logos.",
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "a warm painted illustration on a recipe card, any people drawn as animals",
    },
    "mirror": {
        "style": " Painted in a modern adult animated series style: painterly 2D, bold clean lines, soft dramatic "
        "lighting, the rich elegant colours of a 1950s glamour magazine illustration, cinematic. Any people are "
        "animals in clothes of their time; never foxes or rabbits. No text, no letters, no numbers, no logos.",
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "an elegant painted illustration in rich 1950s glamour-magazine colours, any people drawn as "
        "animals",
    },
    "chalk": {
        "style": CHALK,
        "size": "1536x1024",
        "transparent": False,
        "ext": "jpg",
        "look": "a quick white chalk cartoon drawing on a dusty blackboard, any people drawn as animals, things "
        "and ideas may have faces",
    },
}
MUSIC = {
    "office": "A cool, smoky 1940s film-noir jazz score for a crime boss calmly explaining a decades-long con: a slow "
    "walking upright bass, brushed drums, sparse low piano chords, a muted trumpet answering now and then, at 84 BPM. "
    "Tense but cool.",
    "diner": "A cool late-night film-noir jazz score in an all-night 1950s diner, a crime boss explaining a con over "
    "coffee: a slow walking upright bass, brushed drums, a warm Hammond organ and soft piano, a muted trumpet now and "
    "then, at 84 BPM. Smoky, sly, a little sweet.",
    "gym": "A cool, gritty film-noir jazz score in an old boxing gym at night, a crime boss explaining a con: a slow "
    "walking upright bass, a brushed snare with a speed-bag shuffle, low piano chords, a muted trumpet now and then, "
    "at 86 BPM. Tough, sly, confident.",
    "mill": "A cool, sly film-noir jazz score in a 1950s office at night, a crime boss revealing a racket: a slow "
    "walking upright bass, brushed drums with a light typewriter-like tick, vibraphone and low piano, a muted trumpet "
    "now and then, at 86 BPM. Slick, playful, confident.",
    "store": "A cool, playful film-noir jazz score in a 1950s department store at night, a crime boss exposing a sale "
    "racket: a slow walking upright bass, brushed drums, vibraphone, a sly clarinet now and then, low piano, at 88 BPM. "
    "Glamorous, sly, a little cheeky.",
    "exchange": "A cool, tense film-noir jazz score in a 1950s brokerage office at night, a crime boss exposing a "
    "trading racket: a slow walking upright bass, brushed drums, muted trumpet, low piano and a ticking hi-hat, at 86 "
    "BPM. Slick, confident, suspenseful.",
    "kitchen": "A cool, warm film-noir jazz score in a Southeast Asian home kitchen at night, a crime boss exposing a "
    "food scare: a slow walking upright bass, brushed drums, a soft erhu-like bowed melody now and then, low piano and "
    "vibraphone, at 82 BPM. Warm, sly, homely.",
    "parlour": "A cool, elegant film-noir jazz score in a 1950s beauty parlour at night, a crime boss exposing a "
    "beauty racket: a slow walking upright bass, soft brushed drums, a sultry tenor saxophone, celesta and low piano, "
    "at 80 BPM. Glamorous, dark, poised.",
}


#: How each way of showing the story is drawn: its style words and what the checker is told it
#: should look like. (The diner's napkins need cut-out pictures, which the providers here do not
#: draw yet; `intelligence.longcon.ROOM_DEVICES` leaves the diner out until they do.)
STYLE: dict[str, tuple[str, str]] = {
    name: (str(d["style"] or EVIDENCE), str(d["look"])) for name, d in DEVICES.items()
}


def step_of(episode: Episode) -> bool:
    return episode.format == FORMAT


async def step(ctx: Ctx, episode: Episode, name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """One step of a Long Con episode; see the module's docstring."""
    plan = dict(episode.character or {})
    if name == "research":
        facts = await lc.research(episode.topic)
        if facts.refused:
            raise survive.SurviveError(facts.refused)
        episode.facts, episode.sources = facts.sheet, facts.sources
        episode.state = AFTER[name]
        return {"sources": len(facts.sources)}
    if name == "write":
        show = plan.get("show") or await lc.plan(episode.topic, episode.facts)
        v = await lc.write(episode.facts, show)
        episode.character = {**plan, "show": show}
        shots = [s for s in v["story"] if "pic" in s]
        #: `shots` is what the storyboard's buttons count (one picture each), as for every episode.
        episode.film = {"video": v, "shots": shots, "parts": lc.spoken(v)}
        episode.title = v["title"][:120]
        episode.files = {}
        episode.timing = {}
        episode.state = AFTER[name]
        return {"shots": len(shots), "problems": len(v.get("problems") or [])}
    if name == "board":
        return await _board(ctx, episode, plan)
    if name == "redraw":
        return await _redraw(ctx, episode, plan, int(payload["shot"]), payload.get("change"))
    if name == "animate":
        #: Nothing moves in The Long Con: the camera travels between its stills.
        episode.state = AFTER[name]
        return {"moved": 0}
    if name == "make":
        return await _make(ctx, episode, plan, payload)
    raise ValueError(f"no step {name!r}")


# --------------------------------------------------------------------- pictures


class _Check(BaseModel):
    ok: bool = True
    why: str = ""
    prompt: str = ""


def _said(v: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What is heard over each picture: a story shot's words, or the hook line it is shown under."""
    shots = {s["pic"]: s for s in v["story"] if "pic" in s}
    held = {x["still"]: x for x in v["hook"] + v["outro"] if x.get("still")}
    return {**held, **shots}


async def _look(
    image: bytes, said: dict[str, Any], narration: str, prompt: str, device: str
) -> _Check:
    """Claude looks at a picture beside its words and says whether it shows them, as the research
    pipeline asked (`con_make.check`); a check that cannot run passes the picture."""
    model = ai.text(only=lc.WRITER, needs=rc.IMAGES)
    mime = rc.image_type(image)
    if model is None or mime is None:
        return _Check()
    extra = "".join(
        f' Code adds the {k} "{said[k]}" on top.' for k in ("label", "stamp") if said.get(k)
    )
    question = (
        f'This picture is on screen while the narrator says: "{said["say"]}".{extra}\n'
        f"The whole narration: {narration}\n"
        f"It was made from this prompt: {prompt}\n"
        f"The style is deliberate and not a fault: {STYLE[device][1]}.\n"
        "Does it clearly show what is being said, as one single picture, with nothing wrong (missing "
        "the thing talked about, several panels in one, readable text, letters or numbers, broken "
        "anatomy, a human or a real person's likeness, anyone looking like a famous cartoon "
        "character, any fox or rabbit)? If not, give a corrected prompt, without style words."
    )
    try:
        answer = await model.structured(
            ai.Ask(
                parts=[ai.Image(image, mime), question],
                tier="fast",
                max_tokens=2_000,
                timeout_s=120,
            ),
            _Check,
        )
    except Exception:
        log.warning("stage.longcon.check_failed", exc_info=True)
        return _Check()
    return answer.value or _Check()


async def _draw(ctx: Ctx, prompt: str, device: str, seed: int) -> bytes | None:
    result = await like._picture(ctx, prompt + STYLE[device][0], (), Aspect.WIDE, seed)
    if result is None:
        return None
    return await like._bytes_of(result)


#: Sepia, with a little of the painting's own colour left in (0.78 of the sepia matrix, 0.22 of
#: the picture), as the research pipeline toned its evidence photos.
_SEPIA = "colorchannelmixer=.5265:.5998:.1474:0:.2722:.7551:.1310:0:.2122:.4165:.3222"


async def _bake(data: bytes, device: str) -> bytes:
    """The picture as the episode shows it: the board's an old print (sepia, a touch soft, the
    corners darkened), every other device's filling the frame, with room for the push-in."""
    w, h = PHOTO
    fit = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    chain = (
        f"{fit},eq=contrast=1.08,{_SEPIA},gblur=sigma=0.5,vignette=angle=PI/4.5"
        if device == "board"
        else fit
    )
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.png", Path(tmp) / "out.jpg"
        src.write_bytes(data)
        await ffmpeg_run("-y", "-i", str(src), "-vf", chain, "-q:v", "3", str(out))
        return out.read_bytes()


async def _one(ctx: Ctx, name: str, prompt: str, said: dict[str, Any], narration: str, device: str,
               seed: int) -> tuple[str, bytes | None, dict[str, Any]]:  # fmt: skip
    data = await _draw(ctx, prompt, device, seed)
    if data is None:
        return name, None, {"ok": False, "why": "could not be drawn"}
    verdict = await _look(data, said, narration, prompt, device)
    if verdict.ok or not verdict.prompt:
        return name, data, verdict.model_dump()
    again = await _draw(ctx, verdict.prompt, device, seed + 7)
    if again is None:
        return name, data, verdict.model_dump()
    second = await _look(again, said, narration, verdict.prompt, device)
    return name, again, {**second.model_dump(), "redrawn": True, "first": verdict.why}


async def _keep(ctx: Ctx, files: dict[str, str], name: str, data: bytes, device: str) -> None:
    files[f"pic_{name}"] = str(
        (await ctx.assets.put_bytes(data, kind=AssetKind.IMAGE, mime="image/png")).id
    )
    baked = await _bake(data, device)
    files[f"baked_{name}"] = str(
        (await ctx.assets.put_bytes(baked, kind=AssetKind.IMAGE, mime="image/jpeg")).id
    )


async def _board(ctx: Ctx, episode: Episode, plan: dict[str, Any]) -> dict[str, Any]:
    v = episode.film["video"]
    device = str((plan.get("show") or {}).get("device") or "board")
    said = _said(v)
    narration = " ".join(s["say"] for s in v["story"] if "pic" in s)
    files = dict(episode.files or {})
    wanted = [(k, p) for k, p in v["pictures"].items() if f"pic_{k}" not in files and k in said]
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(k: int, item: tuple[str, str]) -> tuple[str, bytes | None, dict[str, Any]]:
        async with gate:
            return await _one(ctx, item[0], item[1], said[item[0]], narration, device, 100 + k)

    done = await asyncio.gather(*(one(k, x) for k, x in enumerate(wanted)))
    checks = dict((episode.timing or {}).get("checks") or {})
    missing = []
    for name, data, verdict in done:
        checks[name] = verdict
        if data is None:
            missing.append(name)
            continue
        await _keep(ctx, files, name, data, device)
    episode.files = files
    #: Also in shot order, as every episode's storyboard shows its checks (`EpisodeOut.board`).
    board = [checks.get(x["pic"], {}) for x in episode.film["shots"]]
    episode.timing = {**(episode.timing or {}), "checks": checks, "board": board}
    episode.state = AFTER["board"]
    if missing and len(missing) == len(wanted):
        raise StepFailedError("The pictures could not be drawn just now. Try again.")
    if missing:
        episode.problem = f"{len(missing)} pictures could not be drawn; draw the storyboard again."
    return {"pictures": len(wanted) - len(missing)}


async def _redraw(
    ctx: Ctx, episode: Episode, plan: dict[str, Any], shot: int, change: str | None
) -> dict[str, Any]:
    v = episode.film["video"]
    device = str((plan.get("show") or {}).get("device") or "board")
    item = episode.film["shots"][shot]
    name = item["pic"]
    prompt = v["pictures"][name] + (f" Change: {change}." if change else "")
    narration = " ".join(s["say"] for s in v["story"] if "pic" in s)
    _, data, verdict = await _one(ctx, name, prompt, _said(v)[name], narration, device, 300 + shot)
    if data is None:
        raise StepFailedError("That picture could not be drawn just now. Try again.")
    files = dict(episode.files or {})
    await _keep(ctx, files, name, data, device)
    episode.files = files
    checks = {**((episode.timing or {}).get("checks") or {}), name: verdict}
    board = [checks.get(x["pic"], {}) for x in episode.film["shots"]]
    episode.timing = {**(episode.timing or {}), "checks": checks, "board": board}
    episode.state = "board"
    return {"shot": shot}


# ----------------------------------------------------------------------- voices


def _words_of(a: dict[str, Any]) -> list[dict[str, Any]]:
    """Each word with its start and end, from ElevenLabs' character times."""
    words: list[dict[str, Any]] = []
    cur, t0, prev = "", None, 0.0
    for c, s, e in zip(
        a["characters"],
        a["character_start_times_seconds"],
        a["character_end_times_seconds"],
        strict=False,
    ):
        if c.isspace():
            if cur:
                words.append({"w": cur, "start": t0, "end": prev})
            cur, t0 = "", None
            continue
        cur, t0, prev = cur + c, s if t0 is None else t0, e
    if cur:
        words.append({"w": cur, "start": t0, "end": prev})
    return words


def _untagged(a: dict[str, Any]) -> dict[str, Any]:
    """The alignment without the tone cue's characters, as if only the words had been read."""
    gone = {k for m in TAG.finditer("".join(a["characters"])) for k in range(m.start(), m.end())}
    keep = [k for k in range(len(a["characters"])) if k not in gone]
    return {key: [a[key][k] for k in keep] for key in ("characters", "character_start_times_seconds",
                                                       "character_end_times_seconds")}  # fmt: skip


async def _level(mp3: bytes) -> bytes:
    """Every line at the same loudness: the voices come out of ElevenLabs at different levels."""
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.mp3", Path(tmp) / "out.mp3"
        src.write_bytes(mp3)
        await ffmpeg_run(
            "-y",
            "-i",
            str(src),
            "-af",
            "loudnorm=I=-15:TP=-1.5:LRA=11",
            "-ar",
            "44100",
            "-b:a",
            "160k",
            str(out),
        )
        return out.read_bytes()


async def _breathe(
    mp3: bytes, words: list[dict[str, Any]], least: dict[int, float]
) -> tuple[bytes, list[dict[str, Any]]]:
    """Silence added where a pause is shorter than it should be, at the quietest point of the
    gap; the words' times move with it."""
    with tempfile.TemporaryDirectory() as tmp:
        src, raw, out = Path(tmp) / "in.mp3", Path(tmp) / "raw.wav", Path(tmp) / "out.mp3"
        src.write_bytes(mp3)
        await ffmpeg_run("-y", "-i", str(src), "-ac", "1", "-ar", "44100", str(raw))
        with wave.open(str(raw)) as w:
            params, data = w.getparams(), w.readframes(w.getnframes())
        sr = params.framerate

        def level(i: int) -> int:
            return abs(int.from_bytes(data[2 * i : 2 * i + 2], "little", signed=True))

        adds = []
        for i, (a, b) in enumerate(pairwise(words)):
            need = least.get(i, 0) - (b["start"] - a["end"])
            if need > 0.02:
                lo, hi = int(a["end"] * sr), max(int(a["end"] * sr) + 1, int(b["start"] * sr))
                at = min(range(lo, hi, 32), key=level, default=lo)
                adds.append((at, need, i))
        if not adds:
            return mp3, words
        joined, last = bytearray(), 0
        for at, need, _ in adds:
            joined += data[2 * last : 2 * at] + b"\x00\x00" * int(need * sr)
            last = at
        joined += data[2 * last :]
        with wave.open(str(raw), "wb") as w:
            w.setparams(params)
            w.writeframes(bytes(joined))
        await ffmpeg_run("-y", "-i", str(raw), "-b:a", "192k", str(out))
        moved, shift = [], 0.0
        for i, w in enumerate(words):
            moved.append({**w, "start": w["start"] + shift, "end": w["end"] + shift})
            shift += sum(need for _, need, j in adds if j == i)
        return out.read_bytes(), moved


async def _say(
    who: str, text: str, before: str, after: str, stamped: list[int]
) -> tuple[bytes, dict[str, Any]]:
    """One read, in its character's voice, with each word's time."""
    key = get_settings().elevenlabs_api_key
    if not key:
        raise StepFailedError(
            "The Long Con's voices are ElevenLabs', which this server does not have."
        )
    if who in EXPRESSIVE:
        body: dict[str, Any] = {"text": text, "model_id": "eleven_v3",
                                "voice_settings": {"stability": 0.5, "similarity_boost": 0.8}}  # fmt: skip
    else:
        body = {"text": text, "model_id": "eleven_multilingual_v2", "voice_settings": SETTINGS[who]}
        if before:
            body["previous_text"] = TAG.sub("", before)
        if after:
            body["next_text"] = TAG.sub("", after)
    async with httpx.AsyncClient(timeout=300) as client:
        for attempt in range(VOICE_TRIES):
            r = await client.post(f"https://api.elevenlabs.io/v1/text-to-speech/{VOICES[who]}/with-timestamps",
                                  headers={"xi-api-key": key}, json=body)  # fmt: skip
            if r.status_code == 200:
                break
            log.warning("stage.longcon.voice_retry", who=who, status=r.status_code, attempt=attempt)
            await asyncio.sleep(3 * (attempt + 1))
        else:
            raise StepFailedError("A voice could not be read just now. Try again.")
    data = r.json()
    mp3 = await _level(base64.b64decode(data["audio_base64"]))
    words = _words_of(_untagged(data["alignment"]))
    plain = TAG.sub("", text).split()
    if len(words) != len(plain):
        #: A voice that read its neighbours aloud, or skipped a word: read once more, alone.
        log.warning("stage.longcon.voice_words", who=who, heard=len(words), written=len(plain))
    least = {i: next((t for end, t in PAUSES if w.endswith(end)), 0.0) for i, w in enumerate(plain)}
    for i in stamped:
        least[i] = max(least.get(i, 0.0), STAMPED)
    mp3, words = await _breathe(mp3, words, least)
    return mp3, {
        "words": words,
        "end": words[-1]["end"] if words else 0.0,
        "voice": VOICES[who],
        "text": text,
    }


def _stamped(v: dict[str, Any], part: dict[str, Any]) -> list[int]:
    """The last word of each stamped phrase in a narration read, counted through the read."""
    out, ends = [], 0
    shots = [s for s in v["story"] if "pic" in s]
    for k in part.get("shots", []):
        ends += len(shots[k]["say"].split())
        if shots[k].get("stamp"):
            out.append(ends - 1)
    return out


async def _make(
    ctx: Ctx, episode: Episode, plan: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    """Every line read in its voice, the room's score, the subtitles; then the render, queued."""
    v = episode.film["video"]
    show = plan.get("show") or {}
    parts = episode.film.get("parts") or lc.spoken(v)
    files = dict(episode.files or {})
    timing = dict((episode.timing or {}).get("voices") or {})
    gate = asyncio.Semaphore(AT_ONCE)

    def toned(p: dict[str, Any]) -> str:
        return f"[{p['tone']}] {p['say']}" if p.get("tone") and p["who"] in EXPRESSIVE else p["say"]

    async def one(k: int, p: dict[str, Any]) -> tuple[str, bytes | None, dict[str, Any]]:
        text = toned(p)
        old = timing.get(p["id"]) or {}
        if (
            old.get("text") == text
            and old.get("voice") == VOICES[p["who"]]
            and f"voice_{p['id']}" in files
        ):
            return p["id"], None, old
        before = parts[k - 1]["say"] if k else ""
        after = parts[k + 1]["say"] if k + 1 < len(parts) else ""
        async with gate:
            mp3, said = await _say(p["who"], text, before, after, _stamped(v, p))
        return p["id"], mp3, said

    for name, mp3, said in await asyncio.gather(*(one(k, p) for k, p in enumerate(parts))):
        timing[name] = said
        if mp3 is not None:
            files[f"voice_{name}"] = str(
                (await ctx.assets.put_bytes(mp3, kind=AssetKind.AUDIO, mime="audio/mpeg")).id
            )
    room = str(show.get("room") or "office")
    for n in range(1, 7):
        if f"music{n}" in files:
            continue
        try:
            score = await music_mod.compose(
                f"{MUSIC.get(room, MUSIC['office'])} Part {n} of 6 of one score. Instrumental only, no "
                "vocals; sits under dialogue, no sudden loud hits."
            )
        except Exception:
            log.warning("stage.longcon.music_failed", part=n, exc_info=True)
            break
        files[f"music{n}"] = str(
            (await ctx.assets.put_bytes(score, kind=AssetKind.AUDIO, mime="audio/mpeg")).id
        )
    subs: dict[str, dict[str, str]] = dict(episode.film.get("subs") or {})
    shown = episode.subtitles
    if shown and shown != "en" and shown not in subs:
        put = await rc.localize([p["say"] for p in parts], shown)
        subs[shown] = {p["id"]: x for p, x in zip(parts, put, strict=True)}
    number = 0
    if episode.show_id:
        number = int(
            await ctx.session.scalar(
                select(func.count())
                .select_from(Episode)
                .where(Episode.show_id == episode.show_id, Episode.created_at <= episode.created_at)
            )
            or 0
        )
    episode.film = {**episode.film, "subs": subs, "number": number}
    episode.files = files
    episode.timing = {**(episode.timing or {}), "voices": timing}
    episode.versions = {}
    episode.video_asset_id = None
    episode.state = AFTER["make"]
    user = payload.get("user_id")
    held = (
        await ctx.ledger.held_for(uuid.UUID(str(payload["job_id"])))
        if payload.get("job_id")
        else []
    )
    for entry in held:
        await ctx.ledger.refund(entry, "moved to the video's render")
    render = await Queue(ctx.session).enqueue(
        Stage.EPISODE,
        {
            "episode_id": str(episode.id),
            "user_id": user,
            "made": payload.get("job_id"),
            "language": episode.language,
        },
        owner=uuid.UUID(str(user)) if user else None,
    )
    if held and user:
        await ctx.ledger.reserve(uuid.UUID(str(user)), LONG_CON_MAKE, job_id=render)
    return {"reads": len(parts)}


# ----------------------------------------------------------------------- render


def file_names(episode: Episode) -> dict[str, str]:
    """The stored files the render needs, by the path the composition loads them by."""
    out = {}
    for name, asset_id in (episode.files or {}).items():
        if name.startswith("baked_"):
            out[f"baked/{name[6:]}.jpg"] = asset_id
        elif name.startswith("voice_"):
            out[f"voice/{name[6:]}.mp3"] = asset_id
        elif name.startswith("music"):
            out[f"{name}.mp3"] = asset_id
    return out


def written(episode: Episode) -> dict[str, Any]:
    """The episode's own files the composition reads as JSON (`Con.conMetadata`)."""
    plan = episode.character or {}
    #: Its place in its show ("Ep. 3"); an explainer on its own has none.
    show = {**(plan.get("show") or {}), "number": episode.film.get("number") or 0}
    out: dict[str, Any] = {
        "video.json": episode.film["video"],
        "timing.json": (episode.timing or {}).get("voices") or {},
        "show.json": show,
    }
    for lang, subs in (episode.film.get("subs") or {}).items():
        out[f"subs.{lang}.json"] = subs
    return out


def props(episode: Episode) -> dict[str, Any]:
    shown = episode.subtitles if episode.subtitles and episode.subtitles != "en" else None
    return {"composition": "Con", "episode": "", "dir": "ep", **({"subs": shown} if shown else {})}


__all__ = ["FORMAT", "file_names", "props", "step", "step_of", "written"]
