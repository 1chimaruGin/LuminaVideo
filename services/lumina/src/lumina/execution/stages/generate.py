"""The generate stage: one scene's picture or clip, from the cheapest provider that can make it."""

from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

from lumina.db.models import Scene
from lumina.domain.jobs import Stage, idempotency_key
from lumina.domain.money import Cents
from lumina.domain.plan import (
    SceneState,
    Tier,
    assert_transition,
)
from lumina.execution.providers import GenJob, Modality, ProviderStatus
from lumina.execution.stages._shared import (
    Ctx,
    log,
)
from lumina.execution.stages.context import (
    RejectedError,
    _completed,
    _remember,
)
from lumina.execution.stages.fetch import (
    EFFECT_MODALITY,
    MAGIC_MODALITY,
    _aspect,
    _await,
    _magic_refs,
    _materialise,
    _media,
    _ref,
    _spoken,
    _still,
    _tool,
)
from lumina.execution.stages.library import (
    queue_library_views,
    release_cast_scenes,
)
from lumina.execution.stages.scenes import (
    _attach,
    _extra,
    _held,
)
from lumina.intelligence.estimator import scene_modality
from lumina.intelligence.trends import TRENDS


async def _after(ctx: Ctx, scene: Scene, prompt: str, photo: str, video: GenJob) -> str | None:
    """A trend's last picture, drawn from the photo by the image model; None if it cannot be
    drawn (the clip is then made from the photo alone, as before)."""
    job = GenJob(
        scene_id=scene.id,  # type: ignore[arg-type]
        modality=Modality.IMAGE_TO_IMAGE,
        tier=Tier.IMAGE_MOTION,
        prompt=prompt,
        language=video.language,
        aspect=video.aspect,
        ref_urls=(photo,),
        seed=video.seed,
    )
    try:
        handle, _ = await ctx.router.submit(job)
        result = await _await(ctx, handle)
    except Exception:
        log.warning("stage.generate.after_failed", scene=str(scene.id), exc_info=True)
        return None
    if result.status is not ProviderStatus.SUCCEEDED or not result.url:
        log.warning("stage.generate.after_failed", scene=str(scene.id), status=str(result.status))
        return None
    return str(result.url)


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
    if trend is not None and not magic and trend.after and refs:
        #: The trend changes how they look: its last picture is drawn from the photo first, and
        #: the clip runs from the photo to it, so the face is theirs at both ends.
        end = await _after(ctx, scene, trend.after_for(scene.script_line or ""), refs[0], job)
        if end:
            job = replace(job, extra={**job.extra, "end_image": end})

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
        reserve = await ctx.ledger.reserve(
            uuid.UUID(payload["user_id"]), candidates[0][1], reason="scene"
        )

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
