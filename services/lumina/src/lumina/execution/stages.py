"""Stage handlers.

Stages are pure functions producing immutable artifacts. Each one is idempotent: re-running
with the same inputs produces the same artifact key and must not double-charge (invariant 3).

The dependencies a stage needs are passed in rather than imported, so a stage can be run in a
test against a fake provider and a temporary directory with no infrastructure at all. That is
what makes build-order step 1 — "prove a job runs end to end and produces a file" — testable.
"""

from __future__ import annotations

import asyncio
import base64
import json
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import httpx
import structlog
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.base import sessionmaker_for
from lumina.db.models import Asset, Channel, Job, LedgerEntry, Project, Render, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain import sequence as edit
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage, idempotency_key, stages_for
from lumina.domain.ledger import EntryKind
from lumina.domain.money import Cents
from lumina.domain.plan import (
    KEEPS_WHOLE_SOURCE,
    PLAYS_EDIT,
    TIMED_BY_NARRATION,
    VOICED_ON_REQUEST,
    Aspect,
    Recipe,
    SceneState,
    Tier,
    assert_transition,
)
from lumina.execution import dubtrack, speak, speech, subtitles
from lumina.execution import lines as lines_mod
from lumina.execution import music as music_mod
from lumina.execution import transcribe as transcribe_mod
from lumina.execution.compose import captions as captions_mod
from lumina.execution.compose import ffmpeg
from lumina.execution.compose import fonts as fonts_mod
from lumina.execution.providers import GenJob, Modality, ProviderStatus, data_uri
from lumina.execution.router import Router
from lumina.intelligence import moments as moments_mod
from lumina.intelligence import planner
from lumina.intelligence.cast import cast_prompt
from lumina.intelligence.estimator import scene_modality
from lumina.intelligence.languages import detect, get_pack
from lumina.intelligence.pricing import restyle_price
from lumina.intelligence.trends import TRENDS
from lumina.queue import Queue
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)


@dataclass
class Ctx:
    """Everything a stage is allowed to touch."""

    session: AsyncSession
    router: Router
    assets: AssetStore
    ledger: Ledger


class RejectedError(Exception):
    """Content policy said no. Never retry; always refund."""


async def _completed(session: AsyncSession, key: str) -> dict[str, Any] | None:
    """The result of identical work, if it has already been done.

    Deduplicating at the asset layer is not enough on its own: by the time the bytes come
    back, the provider has been called and the charge has been made. Invariant 3 says a
    re-run must not double-charge, so the check has to happen *before* anything is submitted.
    """
    job = await session.scalar(
        select(Job).where(Job.idempotency_key == key, Job.status == "succeeded")
    )
    return job.result if job is not None and job.result else None


async def _remember(session: AsyncSession, key: str, stage: Stage, result: dict[str, Any]) -> None:
    """Record finished work against its idempotency key, so a re-run is free."""
    await session.execute(
        text(
            """
            INSERT INTO jobs (id, stage, pool, payload, idempotency_key, status, result,
                              run_after, attempts, created_at, updated_at, finished_at)
            VALUES (gen_random_uuid(), :stage, 'light', '{}'::jsonb, :key, 'succeeded',
                    CAST(:result AS jsonb), now(), 1, now(), now(), now())
            ON CONFLICT (idempotency_key) DO UPDATE
               SET status = 'succeeded', result = EXCLUDED.result, finished_at = now()
            """
        ),
        {"stage": stage.value, "key": key, "result": json.dumps(result, sort_keys=True)},
    )


async def generate(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Produce one scene's picture or clip.

    Reserve → submit → poll → commit, in that order. The reservation happens before the
    provider is ever called, which is invariant 4 and the reason this function is long.
    """
    scene_id = uuid.UUID(payload["scene_id"])
    scene = await ctx.session.get(Scene, scene_id)
    if scene is None:
        raise ValueError(f"scene {scene_id} is gone")

    tier = Tier(scene.tier)
    #: A change made to this one scene in the editor — see `api.routers.generate.magic`. It
    #: names its own kind of job and inputs, whatever made the plan.
    magic: dict[str, Any] | None = payload.get("magic")
    tool = await _tool(ctx, scene)
    talking = tool == "talking_avatar"
    effect = EFFECT_MODALITY.get(tool or "")
    trend = TRENDS.get(tool or "")
    #: An explainer's shots are made from their words — real moving footage, no still first.
    explained = (
        not magic and tool == "explainer" and tier is Tier.PREMIUM_VIDEO and not scene.ref_asset_ids
    )
    modality = (
        Modality.TEXT_TO_VIDEO
        if explained
        else (
            MAGIC_MODALITY[magic["effect"]]
            if magic
            else Modality.TALKING_HEAD
            if talking
            else effect or scene_modality(tier, bool(scene.ref_asset_ids))
        )
    )
    if magic:
        refs = await _magic_refs(ctx, scene, magic)
    elif effect is Modality.LIP_SYNC:
        # The video first, then its new words — spoken before the job is sent, as for a
        # talking head, so the clip is timed to what is said.
        refs = await _media(ctx, scene, 0) + await _spoken(ctx, scene)
    elif effect is not None:
        refs = await _media(ctx, scene, 0) + await _media(ctx, scene, 1)
    elif talking:
        # Spoken first: the speech is half of what the model is given, and its length is the
        # clip's — so the scene is timed to it before the job is priced or sent.
        refs = await _still(ctx, scene) + await _spoken(ctx, scene)
    elif explained:
        refs = ()
    elif trend is not None and trend.frame:
        #: A trend from two people's photos: both go, and the provider draws them together
        #: first — see `providers.omni`.
        refs = await _ref(ctx, scene)
    elif modality is Modality.IMAGE_TO_VIDEO:
        refs = await _still(ctx, scene)
    elif modality is Modality.IMAGE_TO_IMAGE:
        refs = await _ref(ctx, scene)
    else:
        refs = ()
    job = GenJob(
        scene_id=scene.id,  # type: ignore[arg-type]
        modality=modality,
        tier=tier,
        prompt=str((magic or {}).get("prompt") or scene.prompt),
        language=payload.get("language", "en"),
        aspect=await _aspect(ctx, scene),
        duration_ms=scene.duration_ms,
        ref_urls=refs,
        seed=payload.get("seed"),
        extra=await _extra(ctx, scene, trend),
    )

    key = idempotency_key(
        Stage.GENERATE,
        {
            "scene": str(scene.id),
            "prompt": scene.prompt,
            "tier": scene.tier,
            "seed": payload.get("seed"),
            **({"magic": magic} if magic else {}),
        },
    )

    #: An explainer's shot is its scene's first picture, though a moving one: it is drawn,
    #: not upgraded from a still, so it goes the way a drawing goes.
    preview_tier = tier in (Tier.STOCK, Tier.IMAGE_MOTION) or explained
    target = SceneState.PREVIEWING if preview_tier else SceneState.UPGRADING

    cached = await _completed(ctx.session, key)
    if cached is not None:
        # Identical work already produced an artifact. Reattach it and charge nothing —
        # no reservation, no provider call, no commit.
        _attach(scene, uuid.UUID(cached["asset_id"]), preview_tier)
        log.info("stage.generate.cached", scene=str(scene.id), key=key)
        return cached
    #: Already there when the request that queued this moved the scene itself, as the
    #: editor's changes do so the scene shows as working from the moment it is asked for.
    if SceneState(scene.state) is not target:
        assert_transition(SceneState(scene.state), target)
    scene.state = target.value

    candidates = ctx.router.candidates(job)
    if not candidates:
        raise ValueError("no capable provider")

    # The hold this job was queued with, if it was queued through the draft. Approving the
    # plan is what reserves (invariant 4), so the normal path finds one already waiting and
    # must NOT take a second — that would hold twice the money for one picture.
    #
    # Falling back to reserving here covers the paths that enqueue a single job without going
    # through the draft. Those check the balance at the API before enqueuing, so this is a
    # backstop rather than the rule.
    reserve = await _held(ctx, payload)
    if reserve is None:
        reserve = await ctx.ledger.reserve(uuid.UUID(payload["user_id"]), candidates[0][1])

    # Failure handling is the worker's, not this function's.
    #
    # It used to be here: refund, mark the scene FAILED, raise. None of it survived — the
    # exception rolled back this session, so a provider error held the user's credits for ever
    # and left the scene looking like one that had simply never started. The worker fails the
    # job in a session that actually commits, and releases the hold and marks the scene there.
    #
    # So this raises and nothing else. The distinctions that matter to the caller are carried
    # by the exception type: `RejectedError` must never be retried, because a content-policy
    # refusal will refuse again and each attempt is paid for.
    handle, _ = await ctx.router.submit(job)
    result = await _await(ctx, handle)

    if result.status is ProviderStatus.REJECTED:
        raise RejectedError(result.error or "content policy")

    if result.status is not ProviderStatus.SUCCEEDED or result.url is None:
        raise RuntimeError(result.error or "generation failed")

    asset = await _materialise(ctx, result, scene)

    _attach(scene, asset.id, preview_tier)

    #: Booked at the amount held — the tariff the creator was quoted — never at what the
    #: provider charged us. Booking the provider's price made a 4-credit draft cost 57 once
    #: twelve scenes each committed their own five or six cents. What it really cost is kept
    #: beside it in the log, which is where margin gets watched.
    await ctx.ledger.commit(reserve, Cents(reserve.amount))
    log.info(
        "stage.generate.cost",
        scene=str(scene.id),
        charged=int(reserve.amount),
        provider_cents=int(result.actual_cost or Cents(candidates[0][1])),
    )
    if tool == "library" and scene.index == 0 and preview_tier:
        await queue_library_views(ctx, scene, asset.id, payload)
        await release_cast_scenes(ctx, scene, asset.id)
    out = {"asset_id": str(asset.id), "storage_key": asset.storage_key}
    await _remember(ctx.session, key, Stage.GENERATE, out)
    log.info("stage.generate", scene=str(scene.id), asset=asset.storage_key)
    return out


async def queue_library_views(
    ctx: Ctx, face: Scene, asset_id: uuid.UUID, payload: dict[str, Any]
) -> None:
    """A library person's face has landed: draw their side and full-body views from it.

    Queued here, the moment the face exists, so the three pictures are one person — the views
    are redrawn *from* the face, never imagined beside it. Each is its own job under its own
    hold, priced as the restyle it is; the creator was quoted all three when they asked.
    """
    views = list(
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == face.plan_id, Scene.index > 0)
            .order_by(Scene.index)
        )
    )
    if not views:
        return
    queue = Queue(ctx.session)
    price = restyle_price(list(ctx.router.providers))
    user_id = uuid.UUID(str(payload["user_id"]))
    for view in views:
        view.ref_asset_ids = [str(asset_id)]
        view.preview_asset_id, view.error = None, None
        view.state = SceneState.PREVIEWING.value
        await ctx.session.flush()
        job = await queue.enqueue(
            Stage.GENERATE,
            {
                "scene_id": str(view.id),
                "user_id": str(user_id),
                "language": payload.get("language", "en"),
                "seed": uuid.uuid4().int % 10_000,
            },
            project=await _plan_project(ctx, face.plan_id),
        )
        await ctx.ledger.reserve(user_id, price, job_id=job)
    log.info("stage.library.views", face=str(face.id), views=len(views))


async def release_cast_scenes(ctx: Ctx, face: Scene, asset_id: uuid.UUID) -> None:
    """A cast member's picture has landed: the scenes waiting for it take it as a reference."""
    await cast_settled(ctx.session, face, asset_id)


async def cast_settled(session: AsyncSession, face: Scene, asset_id: uuid.UUID | None) -> None:
    """A cast member's picture is settled — drawn (`asset_id`), or failed for good (None).

    "Draw it" queued each scene with someone in it to wait (`run_after` far off), credits
    held, and wrote down on the story's plan whom each one waits for (`waiting`); each member's
    own picture keeps a note of the scenes (`then`). A drawn picture joins each scene's
    references. A scene is released once nobody it waits for is still being drawn — with
    every picture that made it, or, if they all failed, from its words — so one character's
    failure never strands a scene.
    """
    workshop = await session.get(PlanRow, face.plan_id)
    then = list(((workshop.content if workshop else None) or {}).get("then") or [])
    if workshop is None or not then:
        return
    queue = Queue(session)
    item_id = str(then[0].get("item_id") or "")
    released = 0
    stories: set[uuid.UUID] = set()
    for note in then:
        target = await session.get(Scene, uuid.UUID(str(note["scene_id"])))
        story = await session.get(PlanRow, uuid.UUID(str(note["plan_id"])))
        if target is None or story is None:
            continue
        stories.add(story.id)
        waiting = dict((story.content or {}).get("waiting") or {})
        entry = waiting.get(str(target.id))
        if entry is None:
            continue
        if asset_id is not None:
            refs = list(target.ref_asset_ids or [])
            target.ref_asset_ids = [*refs, str(asset_id)] if str(asset_id) not in refs else refs
        rest = [i for i in entry["items"] if i != str(note["item_id"])]
        if rest:
            waiting[str(target.id)] = {**entry, "items": rest}
        else:
            waiting.pop(str(target.id))
            if target.ref_asset_ids:
                target.prompt = cast_prompt(target.prompt)
            target.state = SceneState.PREVIEWING.value
            await queue.release(uuid.UUID(str(entry["job"])))
            released += 1
        story.content = {**(story.content or {}), "waiting": waiting}
    if asset_id is not None:
        for story_id in stories:
            story = await session.get(PlanRow, story_id)
            if story is None:
                continue
            members = [
                {**m, "face": str(asset_id)} if m["id"] == item_id else m
                for m in (story.content or {}).get("cast") or []
            ]
            story.content = {**(story.content or {}), "cast": members}
    workshop.content = {**workshop.content, "then": []}
    log.info("stage.cast.settled", face=str(face.id), drawn=asset_id is not None, released=released)


async def _extra(ctx: Ctx, scene: Scene, trend: Any) -> dict[str, str]:
    """What a job carries beside its prompt: a trend's first picture, the place a shot shows
    when it is Myanmar — so it goes to a model that draws a longyi as a longyi — and the
    quality the creator picked, Standard or Premium."""
    out: dict[str, str] = {}
    if trend is not None and trend.frame:
        out["frame"] = trend.frame
    if trend is not None and trend.local:
        out["local"] = trend.local
    plan = await ctx.session.get(PlanRow, scene.plan_id)
    content = (plan.content if plan else None) or {}
    if str(scene.id) in content.get("local_scenes", []):
        out["local"] = "my"
    if content.get("quality") == "premium":
        out["quality"] = "premium"
    return out


async def _held(ctx: Ctx, payload: dict[str, Any]) -> LedgerEntry | None:
    """The reservation already made for this job, if there is one.

    Matched on `job_id` and filtered to reserves that have not been discharged. Without the
    discharge filter a retry of an already-committed job would find the spent hold and try to
    commit it twice, which the single-discharge index rejects — correctly, but as a database
    error rather than as the "this was already paid for" that it actually is.
    """
    job_id = payload.get("job_id")
    if not job_id:
        return None

    discharged = select(LedgerEntry.reserve_entry_id).where(
        LedgerEntry.kind.in_(("commit", "refund")),
        LedgerEntry.reserve_entry_id.is_not(None),
    )
    found: LedgerEntry | None = await ctx.session.scalar(
        select(LedgerEntry).where(
            LedgerEntry.job_id == uuid.UUID(str(job_id)),
            LedgerEntry.kind == "reserve",
            LedgerEntry.id.not_in(discharged),
        )
    )
    return found


def _attach(scene: Scene, asset_id: uuid.UUID, preview: bool) -> None:
    """Point the scene at its new artifact.

    A final never overwrites a preview — both are kept, which is what makes revert possible.
    """
    if preview:
        scene.preview_asset_id = asset_id
        scene.state = SceneState.PREVIEW_READY.value
    else:
        scene.final_asset_id = asset_id
        scene.state = SceneState.FINAL.value
    scene.error = None


#: Deterministic palette for placeholder frames, taken from the design's scene gradients.
_PALETTE = [
    ("0x1b2a63", "0x070b1e"),
    ("0x5c3410", "0x120a04"),
    ("0x2a1f5e", "0x0a0718"),
    ("0x7a2f3c", "0x170609"),
    ("0x6b4a0d", "0x150e02"),
    ("0x0f2547", "0x04060f"),
]


async def ingest(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Take in a file the user already has.

    The entry point for every recipe that starts from existing media rather than from an
    idea — Subtitles only, and Clip my long video. It probes the real duration and dimensions
    rather than trusting what the client claimed, because everything downstream sizes itself
    from those numbers.
    """
    source = Path(payload["path"])
    # Even a stat is blocking, and this runs on the light pool's loop alongside thousands of
    # in-flight provider calls.
    if not await asyncio.to_thread(source.is_file):
        raise ValueError(f"nothing at {source}")

    duration = await ffmpeg.probe_duration_ms(source)
    asset = await ctx.assets.put_path(
        source,
        kind=AssetKind.VIDEO,
        mime=payload.get("mime", "video/mp4"),
        duration_ms=duration,
    )
    log.info("stage.ingest", asset=asset.storage_key, ms=duration)
    return {"asset_id": str(asset.id), "storage_key": asset.storage_key, "duration_ms": duration}


#: The preview copy's short side, in pixels. Sharp enough to judge a caption by on a laptop,
#: and a fraction of a 4K upload's bytes — which is what makes play and scrub instant.
PROXY_SHORT_SIDE = 540


async def proxy(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """A light copy of an upload, for the editor to play.

    The creator's file plays as they filmed it — often 1080p or 4K at a high bitrate with a
    keyframe every few seconds — so the editor waited to start, stuttered while scrubbing and
    landed seeks late. The copy is 540p with a keyframe every second and the index at the
    front, so playing starts at once and every seek lands on a nearby frame. Exports never
    use it: they render from the original.

    The copy's id is kept on the original's provenance, which is what the edit's video list
    reads to tell the editor which file to play.
    """
    asset_id = uuid.UUID(str(payload["asset_id"]))
    source_row = await ctx.session.get(Asset, asset_id)
    if source_row is None:
        return {"skipped": "gone"}
    if (source_row.provenance or {}).get("proxy"):
        return {"proxy": source_row.provenance["proxy"]}
    with tempfile.TemporaryDirectory(prefix="lumina-proxy-") as tmp:
        work = Path(tmp)
        source = await ctx.assets.save_to(asset_id, work / "source")
        out = work / "proxy.mp4"
        side = PROXY_SHORT_SIDE
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
            "-vf", f"scale='if(gt(iw,ih),-2,{side})':'if(gt(iw,ih),{side},-2)'",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-g", "30",
            "-keyint_min", "30", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(out),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        _, err = await proc.communicate()
        if proc.returncode != 0 or not out.exists():
            raise RuntimeError(f"proxy encode failed: {err.decode('utf-8', 'replace')[-300:]}")
        made = await ctx.assets.put_path(
            out,
            kind=AssetKind.VIDEO,
            mime="video/mp4",
            duration_ms=source_row.duration_ms,
        )
    source_row.provenance = {**(source_row.provenance or {}), "proxy": str(made.id)}
    log.info("stage.proxy", source=str(asset_id), proxy=str(made.id))
    return {"proxy": str(made.id)}


async def transcribe(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Speech to timed text.

    Only the recipes that start from existing media need this. Where the narration is our own
    TTS the script is already known, and forced alignment against known text is both cheaper
    and more accurate than transcribing it back — a distinction that matters most in the
    languages where ASR is weakest, which are exactly the ones the language packs target.

    The engine sits behind `Transcriber`; nothing here knows which one is running. Audio is
    extracted to mono 16 kHz first because that is what every ASR model wants, it is the same
    conversion for all of them, and doing it once means a re-transcribe never re-decodes the
    video.
    """
    asset_id = uuid.UUID(payload["asset_id"])
    duration = int(payload.get("duration_ms", 0))
    language = payload.get("language", "en")

    # A file the creator already has beats listening every time: it is exact, it is free, and
    # it works on a server with no speech engine installed — which is the only kind this
    # product has today. Listening is the fallback.
    supplied = payload.get("transcript_asset_id")
    if supplied:
        raw = (await ctx.assets.read(uuid.UUID(str(supplied)))).decode("utf-8", "replace")
        read = subtitles.parse(raw, duration_ms=duration, language=language)
        lines = [
            {"text": x.text, "start_ms": x.start_ms, "duration_ms": x.duration_ms}
            for x in read.segments
        ]
        log.info("stage.transcribe", asset=str(asset_id), lines=len(lines), engine=read.format)
        return {"lines": lines, "engine": read.format, "timed": read.timed}

    # Language-aware: the pack ranks the engines that can read its script, and the
    # environment says which of those are configured. See `transcribe.transcriber`.
    engine = transcribe_mod.transcriber(payload.get("text") or "", language=language)

    if isinstance(engine, transcribe_mod.EvenSplit):
        # The split reads no audio, so the bytes are never fetched. Not an optimisation worth
        # skipping: the asset here is the creator's whole upload, and pulling a gigabyte out
        # of storage to ignore it would dominate the runtime of every development run.
        segments = await engine.transcribe(Path(), language=language, duration_ms=duration)
    else:
        with tempfile.TemporaryDirectory(prefix="lumina-asr-") as tmp:
            work = Path(tmp)
            source = work / "source"
            await ctx.assets.save_to(asset_id, source)
            audio = await ffmpeg.extract_audio(source, work / "speech.wav")
            segments = await engine.transcribe(audio, language=language, duration_ms=duration)
            # Every engine's edges onto the voice and spaced like subtitles — Whisper's whole
            # segments as much as Gemini's word-grouped lines. See `execution/lines.py`.
            wave = await asyncio.to_thread(speech.read_wav, audio)
            #: Loudness, not a neural detector. Silero VAD was tried and measured worse: on
            #: the same dialogue under music and noise it ended subtitles 70-120 ms late,
            #: where loudness landed within 10-30 ms. See `scripts/timing_bench.py`.
            voice = await asyncio.to_thread(speech.speaking, wave) if wave is not None else None
            segments = lines_mod.fit(segments, voice)

    lines = [
        {
            "text": s.text,
            "start_ms": s.start_ms,
            "duration_ms": s.duration_ms,
            #: Only when the engine timed them; see `Scene.words`.
            **({"words": [[w.text, w.start_ms, w.end_ms] for w in s.words]} if s.words else {}),
        }
        for s in segments
    ]
    log.info("stage.transcribe", asset=str(asset_id), lines=len(lines), engine=engine.name)
    return {"lines": lines, "engine": engine.name, "timed": True}


async def analyze(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Find the moments worth posting inside a long video.

    The Clip lane's whole value. Ranking is a judgement, so the score and its reason are
    returned alongside each moment rather than used to silently discard anything — a creator
    who disagrees with the ranking needs to see that it was a guess. See `intelligence.moments`
    for where a moment can be and how they are ranked.
    """
    moments = await moments_mod.find(
        payload.get("lines") or [],
        language=str(payload.get("language") or "en"),
        #: The clip's length, which caps how long one moment may run.
        target_ms=int(payload.get("target_ms") or payload.get("window_ms") or 40_000),
        video_ms=int(payload.get("duration_ms") or 0),
    )
    log.info("stage.analyze", found=len(moments))
    return {"moments": moments}


#: Where each stage's work falls in a render's 0-100. Captions are a few seconds of a render
#: that takes a minute or more; the final encode is nearly all of the rest, so it gets nearly
#: all of the range. Getting to it — downloads, cuts, the caption overlay — is the gap between.
CAPTIONS_PROGRESS = (0, 10)
PREPARE_PROGRESS = 10
ENCODE_PROGRESS = (15, 99)


def _progress(render_id: object, start: int, end: int) -> ffmpeg.Progress | None:
    """A reporter that writes a render's progress as a stage gets through its share.

    Its own session and its own commit: the stage's session commits only when the stage ends,
    and a number nobody can read until the render is finished is no progress bar. Only whole
    percents, only forwards, and never over a render that is already ready. A write that fails
    is logged and dropped — the progress bar is not worth a failed render.
    """
    if not render_id:
        return None
    rid = uuid.UUID(str(render_id))
    told = -1

    async def report(share: float) -> None:
        nonlocal told
        pct = start + int((end - start) * min(1.0, max(0.0, share)))
        if pct <= told:
            return
        told = pct
        try:
            async with sessionmaker_for()() as session:
                await session.execute(
                    update(Render)
                    .where(Render.id == rid, Render.status != "ready")
                    .values(progress=pct)
                )
                await session.commit()
        except Exception:
            log.warning("render.progress_failed", render_id=str(rid), progress=pct)

    return report


async def captions(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Rasterize the caption track for a plan.

    Every recipe ends here, which is why it is the stage all five have in common. States are
    stored as assets so a re-render reuses them: changing the caption style re-runs this and
    `compose`, and nothing else.
    """
    scenes = (
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == uuid.UUID(payload["plan_id"]))
            .order_by(Scene.index)
        )
    ).all()
    if not scenes:
        raise ValueError("nothing to caption")

    style = payload.get("style") or captions_mod.DEFAULT_STYLE
    # Where the creator dragged the caption to, as a share of the frame from the bottom.
    bottom = float(payload.get("caption_bottom", 0.16))
    scale = float(payload.get("caption_scale", 1.0))
    #: The caption box's width and where its middle sits, as shares of the frame's width.
    box = float(payload.get("caption_width", captions_mod.CAPTION_WIDTH))
    box_x = float(payload.get("caption_x", captions_mod.CAPTION_X))
    #: Word-by-word highlighting, or the whole line held still. The first is the short-form
    #: convention; the second is what a documentary or anything read rather than skimmed
    #: wants — and it is the cheaper of the two by a factor of the words in a line.
    karaoke = bool(payload.get("caption_karaoke", False))
    #: Off for a video made without subtitles: nothing is drawn, and compose burns nothing in.
    shown = payload.get("captions", True) is not False
    #: The face the captions are set in; the language pack says what it means for the script.
    #: An unknown one is the default rather than a failed render.
    typeface = str(payload.get("caption_typeface") or "sans")
    if typeface not in fonts_mod.TYPEFACES:
        typeface = "sans"
    #: The creator's own colour and weight for the words, over the style's.
    color = payload.get("caption_color") or None
    bold = bool(payload.get("caption_bold", False))
    italic = bool(payload.get("caption_italic", False))
    #: Plate and shadow over the style's, each a colour and a number or nothing.
    background = payload.get("caption_background") or None
    background_opacity = payload.get("caption_background_opacity")
    shadow = payload.get("caption_shadow") or None
    shadow_blur = payload.get("caption_shadow_blur")
    stroke = payload.get("caption_stroke") or None
    stroke_width = payload.get("caption_stroke_width") or None
    #: A second outline outside the first, and the spoken word's colour; None for neither.
    ring = payload.get("caption_ring") or None
    ring_width = payload.get("caption_ring_width") or None
    highlight = payload.get("caption_highlight") or None

    # Where each caption sits in the finished video, and the two lanes disagree about it.
    #
    # Normally scenes are laid end to end, so a caption starts where everything before it
    # ended. Subtitling does not re-cut anything — the video comes out whole — so a cue belongs
    # at the timestamp it has *in the source*. Accumulating there would drift every caption
    # later than the speech it belongs to, by the length of every gap before it.
    project = await ctx.session.get(Project, await _plan_project(ctx, scenes[0].plan_id))
    #: Every lane that plays the creator's footage through its edit — Clip's moments too.
    whole = project is not None and Recipe(project.recipe) in PLAYS_EDIT
    source = await source_size(ctx.session, project)
    size = ffmpeg.size_for(payload.get("aspect", "9:16"), source) or ffmpeg.ASPECTS["9:16"]
    #: Pinned to the picture where the creator put it, so it lands on the same spot of the
    #: footage in every shape — see `captions.on_frame`. Footage only: narrated pictures are
    #: many, each framed for itself, and there is no one picture to pin to.
    pic_x, pic_bottom = payload.get("caption_pic_x"), payload.get("caption_pic_bottom")
    if whole and source is not None and pic_x is not None and pic_bottom is not None:
        rect = ffmpeg.picture_rect(size, source, ffmpeg.Framing.of(payload.get("framing")))
        box_x, bottom = captions_mod.on_frame(float(pic_x), float(pic_bottom), rect)

    # Which languages are burnt in, primary first. Empty means just the project's own, which
    # is every ordinary video; more than one is a bilingual subtitle.
    tracks = list(project.caption_languages) if project is not None else []
    primary = tracks[0] if tracks else payload.get("language", "en")
    secondary = tracks[1:]
    pack = get_pack(primary)

    #: What was *spoken*, which is what tells a translation apart from the scene's own words.
    #:
    #: This used to be `payload["language"]` — the language the captions come out as. Passing
    #: the target where `line_for` expects the source made the two equal on every project, so
    #: `line_for` took its "this is not a translation" path and burnt in `script_line`: the
    #: creator asked for Burmese captions, paid for them, and got the English transcript
    #: rendered onto the video.
    #:
    #: And the project's language when no other was spoken, not `primary`: once the main track
    #: can be reordered, a translation can be first, and taking it as the spoken language burnt
    #: the untranslated line in under its name — the same bug from the other side.
    spoken = (project.source_language or project.language) if project is not None else primary

    #: On a lane that keeps the footage, a line is where it was said — run through the edit,
    #: so a trimmed-off line is not drawn and a line after a cut moves up with its picture.
    cut = (
        await sequence_of(ctx.session, project, payload.get("sequence"))
        if whole and project is not None
        else None
    )

    at = 0
    lines: list[captions_mod.Line] = []
    for scene in scenes:
        if cut is not None and project is not None and scene.source_start_ms is not None:
            spans = placements(cut, project, scene)
        else:
            spans = [(at, at + scene.duration_ms)]
        also = [(code, line_for(scene, code, spoken)) for code in secondary]
        for a, b in spans:
            line = captions_mod.word_timings(line_for(scene, primary, spoken), a, b - a, pack)
            lines.append(replace(line, also=also))
        at += scene.duration_ms
    lines.sort(key=lambda x: x.start_ms)

    if not shown:
        lines = []
    with tempfile.TemporaryDirectory(prefix="lumina-caps-") as tmp:
        states = await captions_mod.rasterize(
            lines,
            Path(tmp),
            width=size.w,
            height=size.h,
            style=style,
            language=primary,
            bottom=bottom,
            scale=scale,
            box=box,
            x=box_x,
            karaoke=karaoke,
            typeface=typeface,
            color=color,
            bold=bold,
            italic=italic,
            background=background,
            background_opacity=background_opacity,
            shadow=shadow,
            shadow_blur=shadow_blur,
            stroke=stroke,
            stroke_width=stroke_width,
            ring=ring,
            ring_width=ring_width,
            highlight=highlight,
            on_progress=_progress(payload.get("render_id"), *CAPTIONS_PROGRESS),
        )
        stored = [
            {
                "asset_id": str(
                    (await ctx.assets.put_path(s.png, kind=AssetKind.IMAGE, mime="image/png")).id
                ),
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
            }
            for s in states
        ]

    # Hand off. Compose needs these states, and enqueuing both from the API would race —
    # compose would claim its job and find no captions to burn in. Chaining here means the
    # dependency is expressed once, by the stage that satisfies it.
    if payload.get("render_id"):
        #: Tied to its project like every other job, so deleting the project finds the export
        #: hold that moves onto it below, and the project's job list shows it.
        project_id = await ctx.session.scalar(
            select(PlanRow.project_id).where(PlanRow.id == uuid.UUID(str(payload["plan_id"])))
        )
        compose_job = await Queue(ctx.session).enqueue(
            Stage.COMPOSE,
            {
                "plan_id": payload["plan_id"],
                "aspect": payload.get("aspect", "9:16"),
                "render_id": payload["render_id"],
                "caption_asset_ids": [s["asset_id"] for s in stored],
                "caption_windows": [[s["start_ms"], s["end_ms"]] for s in stored],
                #: The blur hiding the footage's own subtitles, where the captions were drawn.
                "cover": captions_mod.cover_box(
                    size.w,
                    size.h,
                    cover=str(payload.get("caption_cover") or "off"),
                    language=primary,
                    bottom=bottom,
                    scale=scale,
                    box=box,
                    x=box_x,
                    drawn=max((st.tall for st in states), default=0.0),
                )
                if lines
                else None,
                #: Passed through: compose places the picture by it. The captions were
                #: already placed on it above.
                "framing": payload.get("framing"),
                "texts": payload.get("texts"),
                "blurs": payload.get("blurs"),
                "sequence": payload.get("sequence"),
                "dub_audio": payload.get("dub_audio"),
            },
            project=project_id,
        )
        #: The export's credits were held against *this* job, because it is the one the API
        #: could name. The work that can fail expensively is compose, so the hold moves with
        #: it: compose succeeding settles it, compose failing refunds it.
        if payload.get("job_id"):
            await ctx.session.execute(
                update(LedgerEntry)
                .where(
                    LedgerEntry.job_id == uuid.UUID(str(payload["job_id"])),
                    LedgerEntry.kind == EntryKind.RESERVE.value,
                )
                .values(job_id=compose_job)
            )

    log.info("stage.captions", scenes=len(scenes), states=len(stored), style=style)
    return {"states": stored, "count": len(stored)}


async def plan(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Brief -> a stored, versioned plan with its scenes.

    The plan is a user-editable artifact, not hidden reasoning (invariant 5), so it is
    persisted as rows the moment it exists: a `plans` row for the authored content and one
    `scenes` row each, so that regenerating scene four later takes a lock on scene four and
    nothing else.
    """
    project_id = uuid.UUID(payload["project_id"])
    project = await ctx.session.get(Project, project_id)
    if project is None:
        raise ValueError(f"project {project_id} is gone")

    drafted = await planner.plan(
        payload["brief"],
        recipe=Recipe(payload.get("recipe", project.recipe)),
        language=payload.get("language", project.language),
        target_ms=int(payload.get("target_ms", 60_000)),
        # Set only by the lanes whose lines are given rather than written. See planner.plan.
        lines=payload.get("lines"),
    )

    # A new version rather than an edit in place, so earlier versions stay readable and the
    # user can revert to the plan they already approved.
    highest = await ctx.session.scalar(
        select(func.max(PlanRow.version)).where(PlanRow.project_id == project_id)
    )
    row = PlanRow(
        project_id=project_id,
        version=(highest or 0) + 1,
        content={
            "title": drafted.title,
            "summary": drafted.summary,
            "recipe": drafted.recipe.value,
            "language": drafted.language,
            "aspects": [a.value for a in drafted.aspects],
            #: Indices of lines the planner added rather than the creator writing them.
            #: Carried on the plan so it survives a reload — see `written_by_us` in the API.
            "written_by_us": payload.get("written_by_us") or [],
        },
    )
    ctx.session.add(row)
    await ctx.session.flush()

    for s in drafted.scenes:
        ctx.session.add(
            Scene(
                plan_id=row.id,
                index=s.index,
                prompt=s.prompt,
                script_line=s.script_line,
                caption=s.caption,
                duration_ms=s.duration_ms,
                tier=s.tier.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    project.current_plan_id = row.id
    # The project takes the plan's name — unless the creator gave it one.
    #
    # Until it was planned all we had was the brief, so the title was its first 80 characters,
    # which for a lane whose whole input is a file meant projects listed as
    # "ch11_20260825_1600-1605.mp4". The planner writes a real short title, so it wins over a
    # filename. It does not win over a person: a typed name used to be overwritten by the
    # plan's, which on a transcribed lane is that video's first caption — so naming a video
    # did nothing, and the header showed a line of the transcript instead.
    if drafted.title.strip() and not payload.get("keep_title"):
        project.title = drafted.title.strip()[:80]
    await ctx.session.flush()

    log.info("stage.plan", plan=str(row.id), version=row.version, scenes=len(drafted.scenes))
    return {
        "plan_id": str(row.id),
        "version": row.version,
        "scenes": len(drafted.scenes),
        "title": drafted.title,
        "summary": drafted.summary,
    }


async def sequence_of(
    session: AsyncSession, project: Project, stored: object = None
) -> edit.Sequence:
    """The project's edit, or its whole upload once when it has not been edited. `stored`
    overrides the project's own — a render's snapshot of the edit it was asked for."""
    length = None
    if project.source_asset_id is not None:
        source = await session.get(Asset, project.source_asset_id)
        length = source.duration_ms if source is not None else None
    return edit.Sequence.of(
        stored if stored is not None else project.sequence, project.source_asset_id, length
    )


def placements(seq: edit.Sequence, project: Project, scene: Scene) -> list[tuple[int, int]]:
    """Where a line said in an upload lands in the finished video — once, never (it was cut
    out), or more than once (that stretch was used twice). See `edit.Sequence.place`."""
    if scene.source_start_ms is None:
        return []
    start, end = scene.source_start_ms, scene.source_start_ms + scene.duration_ms
    asset = scene.source_asset_id or project.source_asset_id
    #: No edit to apply — no upload on record, so nothing to cut — means the line is exactly
    #: where it was said. Dropping it instead drew no captions at all.
    if asset is None or not seq.clips:
        return [(start, end)]
    return seq.place(asset, start, end)


def line_for(scene: Scene, language: str, source_language: str) -> str:
    """This scene's line in one language.

    The scene's own text is already in the source language, so that one is not a translation
    and is never looked up — which also means a project whose primary track *is* the spoken
    language keeps working with no translations stored at all.
    """
    if language == source_language:
        return scene.caption or scene.script_line
    return scene.translations.get(language) or scene.caption or scene.script_line


#: The largest output we will take in. A five-second clip is a few megabytes; anything near
#: this is a vendor bug, and streaming it to disk unbounded is how a worker fills its volume.
MAX_OUTPUT_BYTES = 200 * 1024 * 1024
#: How long a submitted job may take before we stop waiting. Video vendors quote 20 s to
#: 10 min; past this the job is failed (and its hold released) rather than held for ever.
AWAIT_TIMEOUT_S = 15 * 60


async def _aspect(ctx: Ctx, scene: Scene) -> Aspect:
    """The shape this scene is made in: the plan's first delivery shape."""
    plan = await ctx.session.get(PlanRow, scene.plan_id)
    shapes = (plan.content or {}).get("aspects") if plan is not None else None
    try:
        return Aspect(shapes[0]) if shapes else Aspect.VERTICAL
    except ValueError:
        return Aspect.VERTICAL


async def _tool(ctx: Ctx, scene: Scene) -> str | None:
    """The Generate tool that made this scene's plan, if one did."""
    plan = await ctx.session.get(PlanRow, scene.plan_id)
    tool = (plan.content or {}).get("tool") if plan is not None else None
    return str(tool) if tool else None


async def _spoken(ctx: Ctx, scene: Scene, *, own_voice: bool = True) -> tuple[str, ...]:
    """A talking head's line, said in its project's voice — from the narration cache, so a
    retry speaks nothing again. The scene takes the speech's length, and the speech is kept
    as the scene's voice, so the clip and anything composed from it agree on what was said.

    Not kept (`own_voice=False`) for one scene of a narrated video, whose voice is the one
    track every scene shares: the line is said there at the same pace, so the lips agree.
    """
    project = await ctx.session.get(Project, await _plan_project(ctx, scene.plan_id))
    if project is None or not _voice_of(project) or not speak.can_speak(project.language):
        raise ValueError("there is no voice to say this in")
    asset, spans = await dubtrack.narration(ctx.session, ctx.assets, project, [scene])
    scene.duration_ms = spans[0]
    if own_voice:
        scene.vo_asset_id = asset.id
    return (data_uri(await ctx.assets.read(asset.id), asset.mime),)


async def _still(ctx: Ctx, scene: Scene) -> tuple[str, ...]:
    """The picture a video tier moves: the still on the storyboard — which, for a scene drawn
    from the creator's own photo, is that photo or the redrawing of it they approved — else
    the photo itself. Without either there is nothing to animate, and that is a plain error
    rather than a silent switch to inventing footage."""
    ref = scene.ref_asset_ids[0] if scene.ref_asset_ids else None
    asset_id = scene.preview_asset_id or (uuid.UUID(str(ref)) if ref else None)
    if asset_id is None:
        raise ValueError("this scene has no still to move yet — draft it first")
    return await _uri(ctx, asset_id)


async def _ref(ctx: Ctx, scene: Scene) -> tuple[str, ...]:
    """The pictures a still is drawn from: the creator's own, or everyone in the scene — up to
    three, which the router trims for a provider that takes fewer."""
    out: tuple[str, ...] = ()
    for ref in list(scene.ref_asset_ids)[:3]:
        out += await _uri(ctx, uuid.UUID(str(ref)))
    return out


#: The trend tools that are their own kind of job, by the tool that made the plan.
EFFECT_MODALITY: dict[str, Modality] = {
    "face_swap": Modality.FACE_SWAP,
    "dance": Modality.MOTION_TRANSFER,
    "lipsync": Modality.LIP_SYNC,
}


#: The editor's changes to one scene, by the kind of job each is.
MAGIC_MODALITY: dict[str, Modality] = {
    "restyle": Modality.IMAGE_TO_IMAGE,
    "face_swap": Modality.FACE_SWAP,
    "talk": Modality.TALKING_HEAD,
    "dance": Modality.MOTION_TRANSFER,
}


async def _magic_refs(ctx: Ctx, scene: Scene, magic: dict[str, Any]) -> tuple[str, ...]:
    """An editor change's inputs: the picture as it was before it (first), then a face or a
    dance; a talking head is given the scene's line, spoken, in place of a second input."""
    ids = [uuid.UUID(str(x)) for x in magic["refs"]]
    if magic["effect"] == "talk":
        return await _link(ctx, ids[0]) + await _spoken(ctx, scene, own_voice=False)
    out: tuple[str, ...] = ()
    for asset_id in ids:
        out += await _link(ctx, asset_id)
    return out


async def _media(ctx: Ctx, scene: Scene, i: int) -> tuple[str, ...]:
    """The scene's i-th input of the creator's, as a provider can fetch it."""
    return await _link(ctx, uuid.UUID(str(scene.ref_asset_ids[i])))


async def _link(ctx: Ctx, asset_id: uuid.UUID) -> tuple[str, ...]:
    """An asset as a provider can fetch it: a signed link where storage can make one — a
    video is too large to send inline — else inline."""
    asset = await ctx.session.get(Asset, asset_id)
    if asset is None:
        raise ValueError(f"the input {asset_id} is gone")
    link = ctx.assets.link(asset)
    if link:
        return (link,)
    return (data_uri(await ctx.assets.read(asset_id), asset.mime),)


async def _uri(ctx: Ctx, asset_id: uuid.UUID) -> tuple[str, ...]:
    asset = await ctx.session.get(Asset, asset_id)
    if asset is None:
        raise ValueError(f"the still {asset_id} is gone")
    return (data_uri(await ctx.assets.read(asset_id), asset.mime),)


async def _materialise(ctx: Ctx, result: Any, scene: Scene) -> Any:
    """Turn a provider result into stored bytes.

    A real adapter's output is a URL that expires, so it is downloaded now and kept as our own
    content-addressed asset. The fake provider has nothing to download, so a frame is
    synthesized instead — deliberately a real PNG rather than a placeholder string, because
    composition downstream has to have something it can actually render.
    """
    url = str(result.url or "")
    if url.startswith(("https://", "http://")):
        return await _download(ctx, url, result.kind or AssetKind.IMAGE)
    if url.startswith("data:"):
        return await _inline(ctx, url)
    if not url.startswith("fake://"):
        raise ValueError(f"cannot store provider output at {url[:40]!r}")

    c0, c1 = _PALETTE[scene.index % len(_PALETTE)]
    with tempfile.TemporaryDirectory(prefix="lumina-still-") as tmp:
        frame = await ffmpeg.still(Path(tmp) / "frame.png", ffmpeg.ASPECTS["9:16"], c0, c1)
        if result.kind is AssetKind.CLIP:
            #: A clip was asked for, so a clip comes back — a short real video, not a frame.
            #: Otherwise a screen that plays the result shows a broken player in development.
            clip = await ffmpeg.held(
                frame, Path(tmp) / "clip.mp4", ms=2000, size=ffmpeg.ASPECTS["9:16"]
            )
            return await ctx.assets.put_path(
                clip,
                kind=AssetKind.CLIP,
                mime="video/mp4",
                width=1080,
                height=1920,
                duration_ms=2000,
            )
        return await ctx.assets.put_path(
            frame, kind=AssetKind.IMAGE, mime="image/png", width=1080, height=1920
        )


async def _inline(ctx: Ctx, url: str) -> Any:
    """A picture or a clip a provider answered with inline (Gemini, Omni), stored and
    measured like a download."""
    head, _, data = url.partition(",")
    mime = head[5:].split(";")[0] or "image/png"
    clip = mime.startswith("video/")
    with tempfile.TemporaryDirectory(prefix="lumina-out-") as tmp:
        name = "clip.mp4" if clip else ("still.png" if mime == "image/png" else "still.jpg")
        path = Path(tmp) / name
        path.write_bytes(base64.b64decode(data))
        info = await ffmpeg.probe(path)
        meta: dict[str, int | None] = {"width": info.width or None, "height": info.height or None}
        if clip:
            meta["duration_ms"] = info.duration_ms or None
        return await ctx.assets.put_path(
            path, kind=AssetKind.CLIP if clip else AssetKind.IMAGE, mime=mime, **meta
        )


async def _download(ctx: Ctx, url: str, kind: AssetKind) -> Any:
    """Fetch a provider's output to disk, measure it, and store it.

    Streamed, and capped, so a large clip never sits in memory and a runaway one never fills
    the disk. Measured with ffprobe rather than trusted from the vendor: every later step sizes
    itself from these numbers.
    """
    with tempfile.TemporaryDirectory(prefix="lumina-out-") as tmp:
        path = Path(tmp) / ("clip.mp4" if kind is AssetKind.CLIP else "still.jpg")
        mime = "video/mp4" if kind is AssetKind.CLIP else "image/jpeg"
        size = 0
        async with (
            httpx.AsyncClient(timeout=120, follow_redirects=True) as client,
            client.stream("GET", url) as resp,
        ):
            resp.raise_for_status()
            mime = resp.headers.get("content-type", mime).split(";")[0].strip() or mime
            with path.open("wb") as out:
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_OUTPUT_BYTES:
                        raise ValueError("provider output is larger than we accept")
                    out.write(chunk)
        info = await ffmpeg.probe(path)
        meta: dict[str, int | None] = {"width": info.width or None, "height": info.height or None}
        if kind is AssetKind.CLIP:
            meta["duration_ms"] = info.duration_ms or None
        return await ctx.assets.put_path(path, kind=kind, mime=mime, **meta)


async def _await(ctx: Ctx, handle: Any) -> Any:
    """Poll the provider that owns this handle until it settles.

    Backs off from one second to five: images land in seconds, video in a minute or more, and
    polling a queue every second for ten minutes is just noise. Gives up after
    `AWAIT_TIMEOUT_S`, cancelling at the vendor so a forgotten job stops costing anything.
    """
    provider = next(p for p in ctx.router.providers if p.name == handle.provider)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + AWAIT_TIMEOUT_S
    wait = 1.0
    while True:
        result = await provider.poll(handle)
        if result.status not in (ProviderStatus.PENDING, ProviderStatus.RUNNING):
            return result
        if loop.time() > deadline:
            await provider.cancel(handle)
            minutes = AWAIT_TIMEOUT_S // 60
            raise TimeoutError(f"{handle.provider} took longer than {minutes} minutes")
        await asyncio.sleep(wait)
        wait = min(5.0, wait * 1.5)


#: How loud made music sits under the voice. Lyria masters loud (about -12 LUFS against a
#: narrator's -17), so lower than an upload's 30%.
MADE_MUSIC_VOLUME = 0.2


async def music(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Music made for a video, set under it.

    Written from the kind of video and its look (`music.prompt_for`), stored as an audio
    asset and put in the project's mix as its music, looped and ducking under the voice. A
    creator's own music is kept unless this was asked for in its place (`replace`): music
    made with a story never covers a track someone chose.
    """
    project = await ctx.session.get(Project, uuid.UUID(str(payload["project_id"])))
    if project is None:
        return {"skipped": "gone"}
    current = (project.dub_audio or {}).get("music")
    if current and not payload.get("replace"):
        return {"skipped": "has music"}
    prompt = str(payload.get("prompt") or "")
    data = await music_mod.compose(prompt)
    asset = await ctx.assets.put_bytes(data, kind=AssetKind.AUDIO, mime="audio/mpeg")
    with tempfile.TemporaryDirectory(prefix="lumina-music-") as tmp:
        path = Path(tmp) / "music.mp3"
        path.write_bytes(data)
        duration = await ffmpeg.probe_duration_ms(path)
    asset.provenance = {**(asset.provenance or {}), "music": "lyria", "prompt": prompt}
    project.dub_audio = {
        **(project.dub_audio or {}),
        "music": {
            "asset_id": str(asset.id),
            "name": "Made for this video",
            "duration_ms": duration,
            "volume": MADE_MUSIC_VOLUME,
            "duck": True,
            "loop": True,
            "fade_out": True,
        },
    }
    log.info("stage.music", project=str(project.id), asset=str(asset.id), ms=duration)
    return {"asset_id": str(asset.id)}


async def voice(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Narrate the whole plan in one pass, then split per scene.

    Two lanes arrive here from opposite directions, and the difference decides what happens
    when there is no real speech to write. Explainer and Recap generate every frame, so the
    video has no audio of its own and a silent track of the right length is the honest
    placeholder — compose muxes against its duration. Dub does have audio: the creator's. Its
    words are also a translation, not a script anyone authored, so what gets spoken is the
    line in the project's language rather than `script_line`.

    Spoken in the project's language, never the first caption track: that is what is burnt
    on ("Subtitled in"), and English subtitles on a Burmese dub must not make it English —
    `dubtrack` builds the editor's voice the same way.
    """
    scenes = (
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == uuid.UUID(payload["plan_id"]))
            .order_by(Scene.index)
        )
    ).all()
    if not scenes:
        raise ValueError("nothing to narrate")
    try:
        return await _voice(ctx, payload, scenes)
    except Exception as exc:
        if speak.is_quota(exc):
            raise RuntimeError(VOICE_ALLOWANCE) from exc
        raise


#: Said the same way wherever speech runs out, so a creator reads a limit and not a fault.
VOICE_ALLOWANCE = (
    "The voice service's allowance is used up for now. It refills every minute and allows "
    "about a hundred lines a day on this key — try again shortly."
)


async def _voice(ctx: Ctx, payload: dict[str, Any], scenes: Any) -> dict[str, Any]:
    project = await ctx.session.get(Project, await _plan_project(ctx, scenes[0].plan_id))
    speaking = project.language if project is not None else payload.get("language", "en")
    heard = (project.source_language if project is not None else None) or speaking
    script = " ".join(line_for(s, speaking, heard) for s in scenes)
    total_ms = sum(s.duration_ms for s in scenes)

    #: Spoken here rather than through the router because a dub is not one utterance: every
    #: line has to land at its own cue, and the router's job shape — one prompt, one clip —
    #: cannot express that. The generating lanes still go through the router, which is why
    #: both paths exist below rather than one replacing the other.
    asset: Any | None = None
    #: An explainer is timed by its voice too: each shot lasts as long as its line is said.
    plan_row = await ctx.session.get(PlanRow, scenes[0].plan_id)
    explainer = ((plan_row.content if plan_row else None) or {}).get("tool") == "explainer"
    narrating = project is not None and (Recipe(project.recipe) in TIMED_BY_NARRATION or explainer)

    if (
        narrating
        and project is not None
        and speak.can_speak(speaking)
        and (voice := _voice_of(project))
    ):
        #: The clock is made here. Every other lane arrives with timings already decided by
        #: the source; this one has none until the words have been said, so the durations come
        #: back with the audio and are written onto the scenes before anything downstream —
        #: captions, compose — asks how long the video is.
        #: From the per-line cache, at the creator's pace and level — see `dubtrack.narration`.
        asset, spans = await dubtrack.narration(ctx.session, ctx.assets, project, scenes)
        at = 0
        for scene, span in zip(sorted(scenes, key=lambda s: s.index), spans, strict=True):
            scene.duration_ms = span
            scene.source_start_ms = None
            at += span
        for s in scenes:
            s.vo_asset_id = asset.id
        await ctx.session.flush()
        log.info("stage.voice.narrated", scenes=len(scenes), voice=voice, ms=at)
        return {"asset_id": str(asset.id), "duration_ms": at}

    keeps_footage = project is not None and Recipe(project.recipe) in KEEPS_WHOLE_SOURCE
    if (
        keeps_footage
        and project is not None
        and speak.can_speak(speaking)
        and (voice := _voice_of(project))
    ):
        #: One track per upload, in that upload's own time — never laid out against the
        #: edit. Compose cuts each clip's slice of its upload's track with the same in and
        #: out points as its picture, so trimming, cutting or reordering never needs the
        #: dub made again; only a newly joined video needs its lines spoken.
        by_upload: dict[uuid.UUID | None, list[Scene]] = {}
        for sc in scenes:
            by_upload.setdefault(sc.source_asset_id or project.source_asset_id, []).append(sc)
        made_any = False
        for upload, group in by_upload.items():
            cues = [
                speak.Cue(
                    text=line_for(sc, speaking, heard),
                    start_ms=sc.source_start_ms or 0,
                    duration_ms=sc.duration_ms,
                )
                for sc in group
            ]
            length = max((c.start_ms + c.duration_ms for c in cues), default=0)
            if upload is not None:
                footage = await ctx.session.get(Asset, upload)
                if footage is not None and footage.duration_ms:
                    length = max(length, footage.duration_ms)
            dub_asset, made = await dubtrack.build(
                ctx.session, ctx.assets, cues, voice=voice, language=speaking, total_ms=length
            )
            made_any = made_any or made
            for sc in group:
                sc.vo_asset_id = dub_asset.id
        log.info(
            "stage.voice.spoken",
            scenes=len(scenes),
            uploads=len(by_upload),
            voice=voice,
            language=speaking,
            synthesized=made_any,
        )
        return {"tracks": len(by_upload)}

    if speak.can_speak(speaking) and (voice := _voice_of(project)):
        cues = [
            speak.Cue(
                text=line_for(s, speaking, heard),
                start_ms=s.source_start_ms if s.source_start_ms is not None else at,
                duration_ms=s.duration_ms,
            )
            for s, at in zip(scenes, _laid_end_to_end(scenes), strict=True)
        ]
        #: The same track the creator auditioned, if they auditioned this voice on these
        #: lines. Speech is quota'd per request and a dub is one request per line, so
        #: re-synthesizing here spent a second full allowance to produce audio we already had
        #: — the difference between dubbing two videos a day and dubbing one.
        asset, made = await dubtrack.build(
            ctx.session,
            ctx.assets,
            cues,
            voice=voice,
            language=speaking,
            total_ms=await _track_length(ctx, project, cues),
        )
        log.info(
            "stage.voice.spoken",
            scenes=len(scenes),
            voice=voice,
            language=speaking,
            synthesized=made,
        )
    else:
        job = GenJob(
            scene_id=scenes[0].id,
            modality=Modality.TEXT_TO_SPEECH,
            tier=Tier.IMAGE_MOTION,
            prompt=script,
            language=speaking,
            duration_ms=total_ms,
        )
        handle, _estimate = await ctx.router.submit(job)
        result = await _await(ctx, handle)
        if result.status is not ProviderStatus.SUCCEEDED:
            raise RuntimeError(result.error or "voice failed")
        asset = await _speech(ctx, result, total_ms)

    if asset is None:
        # No adapter can say these words yet. A lane that kept the creator's footage still has
        # the creator's audio on it, and laying silence over that would take away a working
        # video to stand in for one we cannot make: leave `vo_asset_id` unset and compose
        # copies the original track through.
        #: Nothing was spoken, so nothing is paid for: the narration held at approval goes
        #: back. Settled as a success, it charged for a voice-over nobody heard.
        if (hold := await _held(ctx, payload)) is not None:
            await ctx.ledger.refund(hold, "nothing_voiced")
        if project is not None and Recipe(project.recipe) in KEEPS_WHOLE_SOURCE:
            log.info("stage.voice.kept_source", scenes=len(scenes), language=speaking)
            return {"asset_id": None, "kept_source_audio": True}
        with tempfile.TemporaryDirectory(prefix="lumina-voice-") as tmp:
            track = await ffmpeg.silence(Path(tmp) / "vo.m4a", total_ms)
            asset = await ctx.assets.put_path(
                track, kind=AssetKind.AUDIO, mime="audio/mp4", duration_ms=total_ms
            )

    for s in scenes:
        s.vo_asset_id = asset.id
    log.info("stage.voice", scenes=len(scenes), asset=asset.storage_key)
    return {"asset_id": str(asset.id)}


def _voice_of(project: Project | None) -> str | None:
    """Which voice this project is dubbed in, if its creator has chosen one.

    None is a real answer and not a default to paper over: nobody has said how the video
    should sound, so nothing should be spoken over it yet.
    """
    return project.voice_id if project is not None and project.voice_id else None


def _laid_end_to_end(scenes: Sequence[Scene]) -> list[int]:
    """Where each scene starts when they are simply concatenated.

    The fallback for a scene with no timestamp of its own. A lane that keeps the whole source
    has `source_start_ms` on every scene and never reaches this; one that does not has no
    original clock to sync to, so the only meaningful position is "after the one before".
    """
    at, out = 0, []
    for scene in scenes:
        out.append(at)
        at += scene.duration_ms
    return out


async def _track_length(ctx: Ctx, project: Project | None, cues: Sequence[speak.Cue]) -> int:
    """How long the narration track has to be.

    As long as the video, on a lane that keeps the video. Not the sum of the line durations,
    and not the last line's end either — `stitch` passes `-shortest`, so a narration track
    that stops when the talking stops *truncates the picture there*. An eight-second video
    whose last line ended at 5.8s came back 5.8 seconds long, missing its final shot, with
    nothing in the logs to say why.

    Falling back to the last cue's end covers a lane with no source to measure, where the
    lines are the only clock there is.
    """
    longest = max((c.start_ms + c.duration_ms for c in cues), default=0)
    if project is not None and project.source_asset_id is not None:
        source = await ctx.session.get(Asset, project.source_asset_id)
        if source is not None and source.duration_ms:
            return max(longest, source.duration_ms)
    return longest


async def _speech(ctx: Ctx, result: Any, total_ms: int) -> Any | None:
    """The narration a provider actually produced, or None when none of it was real.

    Returning None rather than a silent stand-in is what lets `voice` tell its two cases
    apart. Deciding that inside this helper — where the provider result is — keeps the caller
    from having to ask a vendor question it has no business asking (invariant 2).
    """
    if not result.url or str(result.url).startswith("fake://"):
        return None
    raise NotImplementedError("downloading real speech lands with the TTS adapter")


async def compose(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Assemble the scenes into one deliverable.

    This is where most videos are actually made: stills plus programmatic motion, at roughly
    one percent of the cost of premium video generation. Every scene becomes a Ken Burns
    clip, the clips are concatenated, and the narration is muxed over the result.

    Zoom direction alternates between scenes. A sequence of identical pushes reads as a
    slideshow with an effect stuck on, which is the tell of an auto-generated video.
    """
    aspect = payload.get("aspect", "9:16")
    #: Where the creator put the picture in this shape, as it was when they asked for the
    #: render — a snapshot taken by the API, so dragging the preview while this job waits in
    #: the queue cannot change a render already requested. Applies to the creator's footage
    #: only; a generated still has its own motion and no crop to choose.
    framing = ffmpeg.Framing.of(payload.get("framing"))

    scenes = (
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == uuid.UUID(payload["plan_id"]))
            .order_by(Scene.index)
        )
    ).all()
    if not scenes:
        raise ValueError("nothing to compose")
    #: The captions are drawn; this is the rest. Said at once so the number does not sit at
    #: the captions' end while the footage is fetched and cut.
    if (
        prepare := _progress(payload.get("render_id"), PREPARE_PROGRESS, PREPARE_PROGRESS)
    ) is not None:
        await prepare(0)
    #: Kept whole: `scenes` is emptied below once the footage is laid out, and the dub tracks
    #: still have to be found on it.
    all_scenes = list(scenes)

    # The lanes that keep the creator's footage cut from it; the lanes that generate frames
    # animate stills. Which one applies is a property of the project, not a branch on the
    # recipe name — a scene either points into a source video or it does not.
    project = await ctx.session.get(Project, (await _plan_project(ctx, scenes[0].plan_id)))
    source_id = project.source_asset_id if project is not None else None
    size = (
        ffmpeg.size_for(aspect, await source_size(ctx.session, project)) or ffmpeg.ASPECTS["9:16"]
    )

    with tempfile.TemporaryDirectory(prefix="lumina-compose-") as tmp:
        work = Path(tmp)
        clips: list[Path] = []

        #: Fetched when some scene points into it — or when the whole lane is *about* the
        #: footage. Narrate's scenes carry no source timestamps at all (its clock comes from
        #: the narration), so the "does anything point into it" test alone left the bed
        #: unfetched and the lane with nothing to draw.
        narrated = project is not None and Recipe(project.recipe) in TIMED_BY_NARRATION
        #: A video Generate made: its pictures drawn, its words spoken over them end to end.
        generated = project is not None and Recipe(project.recipe) is Recipe.EXPLAINER
        #: How its scenes move and meet — Preview's Timing: `camera` push or still,
        #: `transition` cut or fade. Read off the plan, set there by the creator.
        plan_row = await ctx.session.get(PlanRow, uuid.UUID(str(payload["plan_id"])))
        motion = dict(((plan_row.content if plan_row else None) or {}).get("motion") or {})
        source: Path | None = None
        if source_id is not None and (
            narrated or any(s.source_start_ms is not None for s in scenes)
        ):
            source = work / "source.mp4"
            await ctx.assets.save_to(source_id, source)
        #: Regions of the footage to blur, measured against the footage itself: they are
        #: placed on the source picture, so the chain needs its real size in pixels.
        blurs = [
            b
            for b in (ffmpeg.Blur.of(r) for r in (payload.get("blurs") or {}).get("regions", []))
            if b is not None
        ]
        probes: dict[Path, ffmpeg.Probe] = {}

        async def probed(path: Path) -> ffmpeg.Probe:
            if path not in probes:
                probes[path] = await ffmpeg.probe(path)
            return probes[path]

        async def unblur(path: Path, asset: uuid.UUID | None, offset_ms: int = 0) -> str:
            """The blur chain for a stretch of one upload starting at `offset_ms` — only the
            regions placed on that upload, measured against its own picture."""
            mine = [b for b in blurs if (b.asset_id or str(source_id)) == str(asset)]
            if not mine:
                return ""
            p = await probed(path)
            if not (p.width and p.height):
                return ""
            return ffmpeg.blur_chain(mine, p.width, p.height, offset_ms=offset_ms)

        # The footage, through the project's edit: the whole video for Subtitle and Dub until
        # someone cuts it, the chosen moments for Clip. Never the captioned scenes' own spans —
        # on Subtitle that made a sixty-second video with two cues come out five seconds long,
        # holding only the two moments that happened to have captions.
        whole = project is not None and Recipe(project.recipe) in PLAYS_EDIT and source is not None
        #: Reframing folded into the caption pass for the lane that keeps the whole video.
        #:
        #: This used to call `cut` first — a full re-encode of the entire video to scale and
        #: crop it — and then re-encode all of it again to burn the captions on. Two passes
        #: over a three-minute file, the second undoing none of the first, and a generation of
        #: lossy quality given away in between. The scale and crop are a filter; they belong
        #: in the graph that is already running.
        reframe = ""
        #: Narration is read off the scenes, and the whole-source path empties them below, so
        #: the answer is taken before they go. Keeping every *frame* and keeping the original
        #: *sound* are two different things and only Subtitle wants both: a dub keeps the
        #: picture precisely so it can replace what is heard over it. Reading this after the
        #: blanking silently discarded the dubbed track — the video came back in its original
        #: voice, which is the one outcome that lane exists to prevent.
        #:
        #: Only on a lane that speaks. A Subtitle project can carry a voice — it was a dub
        #: until the creator removed it (`switch_lane`) — and its lines keep that voice so
        #: adding it back costs nothing; its export must still be the original sound.
        speaks = project is None or Stage.VOICE in stages_for(project.recipe)
        narration = next((s.vo_asset_id for s in scenes if s.vo_asset_id), None) if speaks else None
        #: Where a dub speaks, per upload, in that upload's own time. The creator's sound
        #: stays everywhere else — music, the room, a line left untranslated — and is
        #: silenced only under the voice that replaces it, exactly as the editor plays it.
        #: The creator's choice (`api.schemas.DubAudio`), snapshotted into the render: the
        #: original kept under the voice or muted throughout, and faded or switched.
        mix = payload.get("dub_audio") or {}
        fade_ms = ffmpeg.DUB_FADE_MS if mix.get("fade", True) is not False else 0
        original_volume = min(2.0, max(0.0, float(mix.get("volume", 1.0))))
        is_dub = project is not None and Recipe(project.recipe) in VOICED_ON_REQUEST
        spoken: dict[uuid.UUID | None, list[tuple[int, int]]] = {}
        if is_dub:
            spans: dict[uuid.UUID | None, list[tuple[int, int]]] = {}
            for sc in all_scenes:
                if sc.vo_asset_id is not None and sc.source_start_ms is not None:
                    spans.setdefault(sc.source_asset_id or source_id, []).append(
                        (sc.source_start_ms, sc.source_start_ms + sc.duration_ms)
                    )
            spoken = {k: ffmpeg.spoken_windows(v) for k, v in spans.items()}
        dub_windows: dict[uuid.UUID | None, list[tuple[int, int]]] | None = (
            spoken if is_dub and mix.get("original", "under") != "off" else None
        )
        #: Where the voice speaks in the *finished* video, and how long that is — what music
        #: dips under and is cut to. Set once the edit is known, below.
        edit_windows: list[tuple[int, int]] = []
        edit_ms = 0
        if narrated or generated:
            #: A narration is laid end to end and *is* the video's length: each line spoken in
            #: its own span, the breath after it the only quiet.
            for sc in sorted(all_scenes, key=lambda x: x.index):
                spoken_ms = max(0, sc.duration_ms - dubtrack.NARRATION_GAP_MS)
                edit_windows.append((edit_ms, edit_ms + spoken_ms))
                edit_ms += sc.duration_ms
            edit_windows = ffmpeg.spoken_windows(edit_windows)

        #: The lane where the script decides the length. The footage is a bed rather than the
        #: subject: looped if the script outruns it, cut short if it does not. The scenes are
        #: emptied for the same reason the whole-source lane empties them — there is one clip,
        #: not one per line — but the reason differs, so the two paths stay separate.
        #: A bed is the *fallback*, not the design.
        #:
        #: Real faceless video changes visual every three to six seconds, so a narrated video
        #: is normally a sequence: one picture per beat, each held for as long as its line
        #: takes to say. Looping a single clip under the whole thing is right for exactly one
        #: genre — narration over gameplay — and reads as low effort everywhere else. So the
        #: bed runs only when the creator gave nothing to cut to.
        if narrated and not any(s.preview_asset_id or s.final_asset_id for s in scenes):
            if source is None:
                raise ValueError("nothing to narrate over")
            spoken_ms = sum(s.duration_ms for s in scenes)
            clips.append(
                await ffmpeg.bed(
                    source,
                    work / "bed.mp4",
                    ms=spoken_ms,
                    size=size,
                    framing=framing,
                    pre=await unblur(source, source_id),
                )
            )
            scenes = []
        elif whole and source is not None:
            #: The edit, as it was when the render was asked for.
            stored = payload.get("sequence")
            if stored is None and project is not None:
                stored = project.sequence
            length = (await probed(source)).duration_ms
            cut = edit.Sequence.of(stored, source_id, length)
            #: The spoken windows carried through the edit: each clip's share of its upload's
            #: windows, moved to where that clip plays.
            for piece in cut.clips:
                for a, b in spoken.get(piece.asset_id, []):
                    lo, hi = max(a, piece.in_ms), min(b, piece.out_ms)
                    if hi > lo:
                        edit_windows.append(
                            (edit_ms + lo - piece.in_ms, edit_ms + hi - piece.in_ms)
                        )
                edit_ms += piece.out_ms - piece.in_ms
            edit_windows = ffmpeg.spoken_windows(edit_windows)
            if cut.is_whole(source_id, length):
                # Untouched: one pass, the reframe folded into the caption graph.
                clips.append(source)
                reframe = ffmpeg.place(size, framing, await unblur(source, source_id))
            else:
                #: Each clip cut from its own upload — trimmed, framed and blurred — and the
                #: pieces joined. Uploads are fetched once however many clips use them.
                files: dict[uuid.UUID, Path] = {source_id: source} if source_id else {}
                #: Which uploads have a dub, and its track: one per upload, in that upload's
                #: own time (see `voice`), so each clip takes the matching slice of it.
                #: None on a lane that does not speak, whatever voice its lines still carry.
                dub_of: dict[uuid.UUID, uuid.UUID] = {}
                for sc in all_scenes if speaks else []:
                    upload = sc.source_asset_id or source_id
                    if sc.vo_asset_id is not None and upload is not None:
                        dub_of.setdefault(upload, sc.vo_asset_id)
                dubbed: dict[uuid.UUID, Path | None] = dict.fromkeys(dub_of)
                for i, piece in enumerate(cut.clips):
                    path = files.get(piece.asset_id)
                    if path is None:
                        path = work / f"upload-{len(files)}.mp4"
                        await ctx.assets.save_to(piece.asset_id, path)
                        files[piece.asset_id] = path
                    #: A dub's voice for this upload, cut at the same points as the picture.
                    voice_track = dubbed.get(piece.asset_id)
                    if piece.asset_id in dubbed and voice_track is None:
                        voice_track = work / f"dub-{len(files)}-{i}.wav"
                        await ctx.assets.save_to(dub_of[piece.asset_id], voice_track)
                        dubbed[piece.asset_id] = voice_track
                    clips.append(
                        await ffmpeg.cut(
                            path,
                            work / f"seq-{i:03d}.mp4",
                            start_ms=piece.in_ms,
                            end_ms=piece.out_ms,
                            size=size,
                            framing=framing,
                            pre=await unblur(path, piece.asset_id, piece.in_ms),
                            silent=not (await probed(path)).has_audio,
                            audio=voice_track,
                            keep_under=(
                                dub_windows.get(piece.asset_id, [])
                                if dub_windows is not None
                                else None
                            ),
                            fade_ms=fade_ms,
                            volume=original_volume,
                        )
                    )
                #: The clips carry their own sound now — the dub cut with each one, or the
                #: upload's own — so nothing is laid over the joined video afterwards.
                narration = None
            scenes = []

        #: A narrated video's pictures are framed and blurred once the creator does either —
        #: the shape's framing set, or a region placed. Until then they keep the look they
        #: always had: covering the frame, with a slow Ken Burns move. Regions are on the
        #: picture showing, timed on the narration's clock, so each line's picture takes the
        #: ones live while it is on screen.
        picture_blurs = [b for b in blurs if b.asset_id in (None, str(source_id))]
        framed_pictures = narrated and (payload.get("framing") is not None or bool(picture_blurs))
        line_at = 0
        for i, scene in enumerate(scenes):
            starts_at, line_at = line_at, line_at + scene.duration_ms
            if source is not None and scene.source_start_ms is not None:
                # Cut and reframe. Re-encoded rather than stream-copied because a copy can
                # only cut on a keyframe, which moves the real start by seconds — fatal when
                # the whole point is that the first line lands immediately.
                clips.append(
                    await ffmpeg.cut(
                        source,
                        work / f"clip-{i:03d}.mp4",
                        start_ms=scene.source_start_ms,
                        end_ms=scene.source_start_ms + scene.duration_ms,
                        size=size,
                        framing=framing,
                        pre=await unblur(source, source_id, scene.source_start_ms),
                    )
                )
                continue

            asset_id = scene.final_asset_id or scene.preview_asset_id
            if asset_id is None:
                raise ValueError(f"scene {scene.index} has no picture to compose")

            #: A beat's picture may be a clip the creator uploaded rather than a still.
            #:
            #: Ken Burns takes a frame, so a video handed to it would be decoded as a single
            #: image — the first frame, held silently for the whole beat. Cut to length and
            #: looped if the beat outlasts it, which is what `bed` already does. A clip a
            #: provider made at a video tier moves for the same reason and is cut the same way.
            picture = await ctx.session.get(Asset, asset_id)
            moving = picture is not None and picture.kind in (
                AssetKind.VIDEO.value,
                AssetKind.CLIP.value,
            )
            if framed_pictures:
                shown = work / (f"shot-{i:03d}.mp4" if moving else f"frame-{i:03d}.png")
                await ctx.assets.save_to(asset_id, shown)
                p = await probed(shown)
                placed_as = (
                    framing
                    if payload.get("framing") is not None
                    else ffmpeg.Framing(zoom=ffmpeg.fill_zoom(p.width, p.height, size))
                )
                pre = (
                    ffmpeg.blur_chain(picture_blurs, p.width, p.height, offset_ms=starts_at)
                    if picture_blurs and p.width and p.height
                    else ""
                )
                make = ffmpeg.bed if moving else ffmpeg.held
                clips.append(
                    await make(
                        shown,
                        work / f"clip-{i:03d}.mp4",
                        ms=scene.duration_ms,
                        size=size,
                        framing=placed_as,
                        pre=pre,
                    )
                )
                continue
            if moving:
                shot = work / f"shot-{i:03d}.mp4"
                await ctx.assets.save_to(asset_id, shot)
                clips.append(
                    await ffmpeg.shot(
                        shot, work / f"clip-{i:03d}.mp4", ms=scene.duration_ms, size=size
                    )
                )
                continue

            frame = work / f"frame-{i:03d}.png"
            await ctx.assets.save_to(asset_id, frame)
            if motion.get("camera") == "still":
                p = await probed(frame)
                clips.append(
                    await ffmpeg.held(
                        frame,
                        work / f"clip-{i:03d}.mp4",
                        ms=scene.duration_ms,
                        size=size,
                        framing=ffmpeg.Framing(zoom=ffmpeg.fill_zoom(p.width, p.height, size)),
                    )
                )
                continue
            clips.append(
                await ffmpeg.ken_burns(
                    frame,
                    work / f"clip-{i:03d}.mp4",
                    ms=scene.duration_ms,
                    size=size,
                    zoom_in=i % 2 == 0,
                )
            )

        if motion.get("transition") == "fade" and len(clips) > 1:
            clips = [
                await ffmpeg.fade_edges(
                    c, work / f"fade-{i:03d}.mp4", ms=await ffmpeg.probe_duration_ms(c)
                )
                for i, c in enumerate(clips)
            ]

        audio: Path | None = None
        if narration is not None:
            audio = work / "narration.m4a"
            await ctx.assets.save_to(narration, audio)
        mark = await _watermark(ctx, project, work)
        #: How long the finished video runs, measured off the clips rather than added up from
        #: the plan: the timed tracks are padded to it so nothing lingers past its window.
        span_ms = sum([await ffmpeg.probe_duration_ms(c) for c in clips])
        layers = await _text_track(payload, project, work, size, aspect, span_ms)
        overlay = await _caption_overlay(ctx, payload, work, size, reframe, mark, layers, span_ms)
        #: Only over the whole, untouched upload — an edited video's clips already carry
        #: their sound, mixed as each was cut — and only when there is a sound to keep.
        keep_under = (
            dub_windows.get(source_id, [])
            if dub_windows is not None
            and audio is not None
            and len(clips) == 1
            and clips[0] == source
            and (await probed(source)).has_audio
            else None
        )
        #: Music, when the creator added some — on any lane: under a dub or a narration, or
        #: under a subtitled video's or a clip's own sound. Snapshotted with the render like
        #: everything else in `dub_audio`, wherever the finished video's length is known; it
        #: dips only where a voice speaks, so with none it plays at its level throughout.
        bed: ffmpeg.MusicBed | None = None
        music = mix.get("music") or None
        if music and edit_ms > 0:
            track = work / "music"
            await ctx.assets.save_to(uuid.UUID(str(music["asset_id"])), track)
            bed = ffmpeg.MusicBed(
                path=track,
                total_ms=edit_ms,
                volume=min(1.0, max(0.0, float(music.get("volume", 0.3)))),
                duck=music.get("duck", True) is not False,
                loop=music.get("loop", True) is not False,
                fade_out=music.get("fade_out", True) is not False,
                windows=tuple(edit_windows),
                start_ms=max(0, int(music.get("start_ms") or 0)),
                in_ms=max(0, int(music.get("in_ms") or 0)),
                end_ms=None if music.get("end_ms") is None else int(music["end_ms"]),
            )
            #: Trimmed to nothing, or moved past the end: no music, rather than an empty input.
            if bed.span[1] - bed.span[0] <= 0:
                bed = None
        out = await ffmpeg.stitch(
            clips,
            audio,
            work / "out.mp4",
            work,
            captions=overlay,
            keep_under=keep_under,
            fade_ms=fade_ms,
            volume=original_volume,
            music=bed,
            #: Cut clips always carry a track, silent if their upload had none.
            has_sound=not (clips == [source] and source is not None)
            or (await probed(source)).has_audio,
            #: The untouched upload's own sound at the creator's level, where no voice goes
            #: over it. Cut clips were leveled as each was cut (`ffmpeg.cut`), so not twice.
            level=original_volume if clips == [source] and source is not None else 1.0,
            #: The final encode is most of the render's time, so most of its progress bar.
            total_ms=span_ms,
            on_progress=_progress(payload.get("render_id"), *ENCODE_PROGRESS),
        )
        duration = await ffmpeg.probe_duration_ms(out)
        asset = await ctx.assets.put_path(
            out,
            kind=AssetKind.VIDEO,
            mime="video/mp4",
            duration_ms=duration,
            width=size.w,
            height=size.h,
        )

    # Close out the delivery this render was started for. Done here rather than by the worker
    # so the row and the asset it points at commit together — a render marked ready whose
    # asset id is still null is a download button that 404s.
    render_id = payload.get("render_id")
    if render_id:
        render = await ctx.session.get(Render, uuid.UUID(str(render_id)))
        if render is not None:
            render.asset_id = asset.id
            render.status = "ready"
            render.progress = 100

    #: Every scene the plan had — `scenes` is emptied once the footage is laid out through the
    #: edit, and a render of thirty captioned lines reported "0 scenes".
    log.info("stage.compose", scenes=len(all_scenes), ms=duration, asset=asset.storage_key)
    return {
        "asset_id": str(asset.id),
        "storage_key": asset.storage_key,
        "scenes": len(all_scenes),
        "duration_ms": duration,
        "aspect": aspect,
    }


async def _has_purchased(ctx: Ctx, user_id: uuid.UUID) -> bool:
    """Whether this account has ever bought credits — a grant with reason `purchase`."""
    found = await ctx.session.scalar(
        select(LedgerEntry.id).where(
            LedgerEntry.user_id == user_id,
            LedgerEntry.kind == EntryKind.GRANT.value,
            LedgerEntry.reason == "purchase",
        )
    )
    return found is not None


async def _watermark(ctx: Ctx, project: Project | None, work: Path) -> Path | None:
    """The mark to burn into this render, if any.

    Three answers, and the default is ours: a channel that has said nothing gets the Lumina
    mark. `own` uses the logo on the identity kit — falling back to ours rather than to
    nothing if that logo has gone missing, because a render is not the place to discover that
    an asset was deleted. `none` is none.

    Who is *allowed* to choose is deliberately not decided here. That is a billing question
    and there is no plan on an account yet — only a credit ledger — so this honours whatever
    the channel says and the paywall goes in front of the control that sets it.
    """
    if project is None:
        return ffmpeg.own_logo()
    channel = await ctx.session.get(Channel, project.channel_id)
    if channel is None:
        return ffmpeg.own_logo()

    choice = str(channel.identity.get("watermark", "lumina"))
    #: Taking the mark off is what a paid account buys. Until the ledger holds a purchase the
    #: choice is kept — the control stays honest about what was picked — and the mark stays.
    if choice != "lumina" and not await _has_purchased(ctx, channel.user_id):
        return ffmpeg.own_logo()
    if choice == "none":
        return None
    if choice == "own" and channel.logo_asset_id is not None:
        logo = work / "logo.png"
        try:
            await ctx.assets.save_to(channel.logo_asset_id, logo)
        except Exception:
            log.warning("compose.logo_missing", channel=str(channel.id))
            return ffmpeg.own_logo()
        return logo
    return ffmpeg.own_logo()


async def _text_track(
    payload: dict[str, Any],
    project: Project | None,
    work: Path,
    size: ffmpeg.Size,
    aspect: str,
    span_ms: int,
) -> list[captions_mod.CaptionState] | None:
    """The project's text layers for this render, drawn once per stretch of time — or None.

    Each layer sits where the creator put it in *this* shape, falling back to wherever it was
    put in another one: a layer placed only on the TikTok preview still belongs on the YouTube
    export, just not necessarily at the same spot.
    """
    raw = (payload.get("texts") or {}).get("layers") or []
    fallback = project.language if project is not None else "en"
    timed: list[tuple[captions_mod.Layer, int, int]] = []
    for item in raw:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        at = item.get("at") or {}
        spot = at.get(aspect) or next(iter(at.values()), None) or {"x": 0.5, "y": 0.15}
        layer = captions_mod.Layer(
            text=text,
            x=float(spot.get("x", 0.5)),
            y=float(spot.get("y", 0.15)),
            size=float(item.get("size") or 1.0),
            style=str(item.get("style") or "title"),
            color=item.get("color") or None,
            bold=bool(item.get("bold")),
            italic=bool(item.get("italic")),
            background=item.get("background") or None,
            background_opacity=item.get("background_opacity"),
            shadow=item.get("shadow") or None,
            shadow_blur=item.get("shadow_blur"),
            stroke=item.get("stroke") or None,
            stroke_width=item.get("stroke_width") or None,
            ring=item.get("ring") or None,
            ring_width=item.get("ring_width") or None,
            typeface=str(item.get("typeface") or "sans"),
            #: In the language it is written in, which is not always the project's: an English
            #: video with a Burmese title is ordinary, and needs the Myanmar face.
            language=detect(text) or fallback,
        )
        start = max(0, int(item.get("start_ms") or 0))
        end = item.get("end_ms")
        timed.append((layer, start, span_ms if end is None else min(int(end), span_ms)))

    windows = captions_mod.layer_windows([t for t in timed if t[2] > t[1]], span_ms)
    if not windows:
        return None
    return await captions_mod.rasterize_layers(windows, work, width=size.w, height=size.h)


async def _caption_overlay(
    ctx: Ctx,
    payload: dict[str, Any],
    work: Path,
    size: ffmpeg.Size,
    base: str = "",
    watermark: Path | None = None,
    layers: list[captions_mod.CaptionState] | None = None,
    span_ms: int | None = None,
) -> tuple[list[str], str] | None:
    """Materialise the caption states this render was handed, ready for the filter graph.

    Returns None when there are none, so an uncaptioned render still stream-copies its video
    instead of paying for a re-encode that changes nothing.
    """
    ids = payload.get("caption_asset_ids") or []
    windows = payload.get("caption_windows") or []
    if not ids or len(ids) != len(windows):
        #: Still a graph when the frames need reframing — see `overlay_filter`.
        inputs, graph = captions_mod.overlay_filter(
            [],
            work,
            (size.w, size.h),
            fps=ffmpeg.FPS,
            base=base,
            watermark=watermark,
            layers=layers,
            span_ms=span_ms,
        )
        return (inputs, graph) if graph else None

    states: list[captions_mod.CaptionState] = []
    for i, (asset_id, (start_ms, end_ms)) in enumerate(zip(ids, windows, strict=True)):
        png = work / f"cap-{i:04d}.png"
        await ctx.assets.save_to(uuid.UUID(str(asset_id)), png)
        states.append(
            captions_mod.CaptionState(png=png, start_ms=int(start_ms), end_ms=int(end_ms))
        )

    inputs, graph = captions_mod.overlay_filter(
        states,
        work,
        (size.w, size.h),
        fps=ffmpeg.FPS,
        base=base,
        watermark=watermark,
        layers=layers,
        span_ms=span_ms,
        cover=payload.get("cover"),
    )
    return (inputs, graph) if graph else None


async def source_size(session: AsyncSession, project: Project | None) -> ffmpeg.Size | None:
    """The size of the footage a project was made from, as measured on upload — what an
    "original aspect ratio" export is shaped like. None for a project with no footage."""
    if project is None or project.source_asset_id is None:
        return None
    asset = await session.get(Asset, project.source_asset_id)
    if asset is None or not asset.width or not asset.height:
        return None
    return ffmpeg.Size(asset.width, asset.height)


async def _plan_project(ctx: Ctx, plan_id: uuid.UUID) -> uuid.UUID | None:
    """Which project a plan belongs to. One column, so a scalar rather than a whole row."""
    found: uuid.UUID | None = await ctx.session.scalar(
        select(PlanRow.project_id).where(PlanRow.id == plan_id)
    )
    return found


async def record_cost(
    session: AsyncSession, job_id: uuid.UUID, provider: str, est: int, act: int
) -> None:
    """COGS telemetry. The monthly reconciliation is a query over these columns."""
    job = await session.get(Job, job_id)
    if job is None:
        return
    job.provider = provider
    job.estimated_cents = est
    job.actual_cents = act
