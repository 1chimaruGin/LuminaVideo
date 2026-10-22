"""The generate stage driving the fal adapter end to end — with fal answered locally.

Real Postgres, real asset store, real ledger; only the network is replaced. A still is drafted,
then upgraded to video, and the things that only show up across that whole path are checked:
the stage waits out a queued request, downloads what fal made into our own storage, hands the
video model the scene's own still, and charges exactly what it held.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.db.models import Asset, Channel, Plan, Project, Scene, User
from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.domain.plan import SceneState, Tier
from lumina.execution import stages
from lumina.execution.providers.fal import FalProvider
from lumina.execution.router import Router
from lumina.state.assets import AssetStore, LocalBlobs
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


def _media(tmp: Path, name: str, args: list[str]) -> bytes:
    out = tmp / name
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(out)], check=True)
    return out.read_bytes()


@pytest.fixture
async def session():
    engine = create_async_engine(DB or "", poolclass=None)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s
        await s.rollback()
    await engine.dispose()


@pytest.fixture
def fal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """A fal that queues once, then finishes, and serves real media at its output URLs."""
    jpeg = _media(
        tmp_path, "s.jpg", ["-f", "lavfi", "-i", "color=c=orange:s=72x128", "-frames:v", "1"]
    )
    mp4 = _media(
        tmp_path,
        "c.mp4",
        [
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=72x128:d=1",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
        ],
    )
    redrawn = _media(
        tmp_path, "k.jpg", ["-f", "lavfi", "-i", "color=c=green:s=72x128", "-frames:v", "1"]
    )
    seen: dict[str, Any] = {"bodies": [], "polls": 0}

    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "POST":
            seen["bodies"].append((url, json.loads(request.content)))
            return httpx.Response(
                200,
                json={
                    "request_id": "r",
                    "status_url": f"{url}/status",
                    "response_url": f"{url}/out",
                },
            )
        if url.endswith("/status"):
            seen["polls"] += 1
            done = seen["polls"] % 2 == 0  # each request is queued once before it finishes
            return httpx.Response(200, json={"status": "COMPLETED" if done else "IN_QUEUE"})
        if url.endswith("/out"):
            if "ai-avatar" in url:
                return httpx.Response(200, json={"video": {"url": "https://media.test/c.mp4"}})
            if "kontext" in url:
                return httpx.Response(200, json={"images": [{"url": "https://media.test/k.jpg"}]})
            if "image-to-video" in url:
                return httpx.Response(200, json={"video": {"url": "https://media.test/c.mp4"}})
            return httpx.Response(200, json={"images": [{"url": "https://media.test/s.jpg"}]})
        if url.endswith(".mp4"):
            return httpx.Response(200, content=mp4, headers={"content-type": "video/mp4"})
        if url.endswith("/k.jpg"):
            return httpx.Response(200, content=redrawn, headers={"content-type": "image/jpeg"})
        return httpx.Response(200, content=jpeg, headers={"content-type": "image/jpeg"})

    transport = httpx.MockTransport(answer)
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": transport}))

    async def no_wait(_s: float) -> None:
        return None

    monkeypatch.setattr(stages.asyncio, "sleep", no_wait)
    seen["jpeg"] = jpeg
    return seen


async def _scene(session) -> tuple[User, Scene]:
    user = User(email=f"{uuid.uuid4()}@example.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="my", identity={})
    session.add(channel)
    await session.flush()
    project = Project(channel_id=channel.id, title="Tea", recipe="explainer", language="my")
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={"title": "Tea", "aspects": ["9:16"]})
    session.add(plan)
    await session.flush()
    scene = Scene(
        plan_id=plan.id,
        index=0,
        prompt="steam rises from a cup of tea",
        script_line="",
        duration_ms=5000,
        tier=Tier.IMAGE_MOTION.value,
        state=SceneState.DRAFT.value,
        ref_asset_ids=[],
    )
    session.add(scene)
    await session.flush()
    return user, scene


async def test_a_still_then_its_video_are_made_stored_and_charged_once(session, tmp_path, fal):
    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, scene = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))

    # The draft still: queued once, then downloaded into our own storage.
    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id)})
    assert scene.state == SceneState.PREVIEW_READY.value
    still = await session.get(Asset, scene.preview_asset_id)
    assert still is not None and still.kind == AssetKind.IMAGE.value
    assert (still.width, still.height) == (72, 128)
    assert fal["bodies"][0][0].endswith("/fal-ai/flux-pro/v1.1")
    assert fal["bodies"][0][1]["image_size"] == {"width": 720, "height": 1280}

    # The paid upgrade moves *that* still — it is what the video model is handed.
    scene.tier = Tier.BUDGET_VIDEO.value
    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id)})
    assert scene.state == SceneState.FINAL.value
    clip = await session.get(Asset, scene.final_asset_id)
    assert clip is not None and clip.kind == AssetKind.CLIP.value
    assert clip.duration_ms and clip.duration_ms > 0

    url, body = fal["bodies"][1]
    assert "ltxv" in url and "image-to-video" in url
    sent = base64.b64decode(body["image_url"].split(",", 1)[1])
    assert sent == await ctx.assets.read(still.id)

    # Charged what was held — 4¢ for the still, 10¢ for five seconds of LTX — nothing left held.
    available, reserved, committed = await ctx.ledger.balance(user.id)
    assert (reserved, committed, available) == (0, 14, 486)


async def test_a_video_tier_with_no_still_says_so_before_any_money_moves(session, tmp_path, fal):
    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, scene = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))
    scene.tier = Tier.BUDGET_VIDEO.value

    with pytest.raises(ValueError, match="draft it first"):
        await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id)})
    assert not fal["bodies"], "fal was called for a scene with nothing to animate"
    assert await ctx.ledger.balance(user.id) == (500, 0, 0)
    await asyncio.sleep(0)


async def test_a_product_shot_is_redrawn_from_the_shops_photo_and_that_drawing_is_moved(
    session, tmp_path, fal
):
    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, scene = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))
    photo = await ctx.assets.put_bytes(fal["jpeg"], kind=AssetKind.IMAGE, mime="image/jpeg")
    scene.ref_asset_ids = [str(photo.id)]

    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id)})
    url, body = fal["bodies"][0]
    assert url.endswith("/fal-ai/flux-pro/kontext")
    assert base64.b64decode(body["image_url"].split(",", 1)[1]) == fal["jpeg"]
    still = await session.get(Asset, scene.preview_asset_id)
    assert still is not None and still.id != photo.id

    # Motion moves the redrawing the creator approved, not the raw photo behind it.
    scene.tier = Tier.BUDGET_VIDEO.value
    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id)})
    sent = base64.b64decode(fal["bodies"][1][1]["image_url"].split(",", 1)[1])
    assert sent == await ctx.assets.read(still.id) != fal["jpeg"]

    # 4¢ for the redrawing, 10¢ for five seconds of motion.
    assert await ctx.ledger.balance(user.id) == (486, 0, 14)


async def test_a_talking_head_is_spoken_first_then_lip_synced_to_that_speech(
    session, tmp_path, fal, monkeypatch
):
    from lumina.execution import dubtrack, speak

    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, scene = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))
    face = await ctx.assets.put_bytes(fal["jpeg"], kind=AssetKind.IMAGE, mime="image/jpeg")
    plan = await session.get(Plan, scene.plan_id)
    plan.content = {**plan.content, "tool": "talking_avatar"}
    project = await session.get(Project, plan.project_id)
    project.voice_id = "Kore"
    scene.tier, scene.state = Tier.MID_VIDEO.value, SceneState.PREVIEW_READY.value
    scene.preview_asset_id, scene.ref_asset_ids = face.id, [str(face.id)]
    scene.script_line = "Hello."

    speech = b"RIFF-not-really-a-wav"

    async def narration(_session, assets, _project, scenes):
        asset = await assets.put_bytes(speech, kind=AssetKind.AUDIO, mime="audio/wav")
        return asset, [7_200]

    monkeypatch.setattr(speak, "can_speak", lambda language: True)
    monkeypatch.setattr(dubtrack, "narration", narration)

    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id)})
    url, body = fal["bodies"][0]
    assert url.endswith("/fal-ai/kling-video/ai-avatar/v2/standard")
    assert base64.b64decode(body["image_url"].split(",", 1)[1]) == fal["jpeg"]
    assert base64.b64decode(body["audio_url"].split(",", 1)[1]) == speech
    # Timed to what was said, and the speech kept as the scene's voice.
    assert scene.duration_ms == 7_200 and scene.vo_asset_id is not None
    assert scene.state == SceneState.FINAL.value


async def test_an_editor_restyle_redraws_the_picture_from_before_it(session, tmp_path, fal):
    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, scene = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))
    still = await ctx.assets.put_bytes(fal["jpeg"], kind=AssetKind.IMAGE, mime="image/jpeg")
    scene.preview_asset_id, scene.before_asset_id = still.id, still.id
    scene.state = SceneState.PREVIEWING.value  # moved there by the request that asked
    magic = {"effect": "restyle", "refs": [str(still.id)], "prompt": "Redraw it as anime."}

    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id), "magic": magic})
    url, body = fal["bodies"][0]
    assert url.endswith("/fal-ai/flux-pro/kontext") and body["prompt"] == "Redraw it as anime."
    assert base64.b64decode(body["image_url"].split(",", 1)[1]) == fal["jpeg"]
    assert scene.state == SceneState.PREVIEW_READY.value
    assert scene.preview_asset_id != still.id and scene.before_asset_id == still.id


async def test_a_scene_of_a_narrated_video_speaks_without_taking_the_narrations_place(
    session, tmp_path, fal, monkeypatch
):
    from lumina.execution import dubtrack, speak

    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, scene = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))
    face = await ctx.assets.put_bytes(fal["jpeg"], kind=AssetKind.IMAGE, mime="image/jpeg")
    narrated = await ctx.assets.put_bytes(b"whole-track", kind=AssetKind.AUDIO, mime="audio/wav")
    project = await session.get(Project, (await session.get(Plan, scene.plan_id)).project_id)
    project.voice_id = "Kore"
    scene.tier, scene.state = Tier.MID_VIDEO.value, SceneState.UPGRADING.value
    scene.preview_asset_id, scene.vo_asset_id = face.id, narrated.id
    scene.script_line = "Hello."

    async def narration(_session, assets, _project, scenes):
        asset = await assets.put_bytes(b"one-line", kind=AssetKind.AUDIO, mime="audio/wav")
        return asset, [3_100]

    monkeypatch.setattr(speak, "can_speak", lambda language: True)
    monkeypatch.setattr(dubtrack, "narration", narration)
    magic = {"effect": "talk", "refs": [str(face.id)], "prompt": ""}

    await stages.generate(ctx, {"scene_id": str(scene.id), "user_id": str(user.id), "magic": magic})
    url, body = fal["bodies"][0]
    assert url.endswith("/fal-ai/kling-video/ai-avatar/v2/standard")
    assert base64.b64decode(body["audio_url"].split(",", 1)[1]) == b"one-line"
    assert scene.vo_asset_id == narrated.id, "the video's one narration track stays its voice"
    assert scene.duration_ms == 3_100 and scene.state == SceneState.FINAL.value


async def test_a_library_face_that_lands_queues_its_two_views_drawn_from_it(session, tmp_path, fal):
    from sqlalchemy import select as _select

    from lumina.db.models import Job

    ctx = stages.Ctx(
        session=session,
        router=Router(providers=[FalProvider(api_key="test")]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )
    user, face = await _scene(session)
    await ctx.ledger.grant(user.id, Cents(500))
    plan = await session.get(Plan, face.plan_id)
    plan.content = {**plan.content, "tool": "library"}
    views = [
        Scene(
            plan_id=face.plan_id,
            index=i,
            prompt="The same person, side profile" if i == 1 else "The same person, full body",
            script_line="",
            duration_ms=4000,
            tier=Tier.IMAGE_MOTION.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
        for i in (1, 2)
    ]
    session.add_all(views)
    await session.flush()

    await stages.generate(ctx, {"scene_id": str(face.id), "user_id": str(user.id)})
    assert face.state == SceneState.PREVIEW_READY.value
    for view in views:
        assert view.ref_asset_ids == [str(face.preview_asset_id)]
        assert view.state == SceneState.PREVIEWING.value
    queued = (
        await session.scalars(
            _select(Job).where(Job.payload["scene_id"].astext.in_([str(v.id) for v in views]))
        )
    ).all()
    assert len(queued) == 2
    _, reserved, _ = await ctx.ledger.balance(user.id)
    from lumina.intelligence.pricing import restyle_price

    each = int(restyle_price([FalProvider(api_key="test")]))
    assert reserved == 2 * each, "each view held as the restyle it is"
