"""Reaching providers: the references a scene sends, and the results it brings back."""

from __future__ import annotations

import asyncio
import base64
import tempfile
import uuid
from pathlib import Path
from typing import Any

import httpx

from lumina.db.models import Asset, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.plan import (
    Aspect,
)
from lumina.execution import dubtrack, speak
from lumina.execution.compose import ffmpeg
from lumina.execution.providers import Modality, ProviderStatus, data_uri
from lumina.execution.stages._shared import (
    _PALETTE,
    Ctx,
    _plan_project,
    _voice_of,
)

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
    #: Create → Trends, "Copy a trend": the photo does what the creator's trend video does.
    "moves": Modality.MOTION_TRANSFER,
    "lipsync": Modality.LIP_SYNC,
}


#: The editor's changes to one scene, by the kind of job each is.
MAGIC_MODALITY: dict[str, Modality] = {
    "restyle": Modality.IMAGE_TO_IMAGE,
    "face_swap": Modality.FACE_SWAP,
    "talk": Modality.TALKING_HEAD,
}


async def _magic_refs(ctx: Ctx, scene: Scene, magic: dict[str, Any]) -> tuple[str, ...]:
    """An editor change's inputs: the picture as it was before it (first), then a face; a
    talking head is given the scene's line, spoken, in place of a second input."""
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
