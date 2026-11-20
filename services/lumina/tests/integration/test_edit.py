"""The edit, rendered: trimming, cutting out, joining a second video — through real ffmpeg.

Two synthetic uploads that cannot be confused: a red one with sound, and a blue one at a
different size with none. Which colour plays when, how long the result is, and where each
line lands are all read back from the finished file.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.db.models import Channel, Plan, Project, Scene, User
from lumina.domain.assets import AssetKind
from lumina.domain.plan import SceneState, Tier
from lumina.execution import stages
from lumina.execution.compose import ffmpeg
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.state.assets import AssetStore, LocalBlobs
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set"),
    pytest.mark.skipif(not ffmpeg.available(), reason="ffmpeg not installed"),
]


@pytest.fixture
async def session():
    engine = create_async_engine(DB or "")
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
        await s.rollback()
    await engine.dispose()


@pytest.fixture
def ctx(session, tmp_path: Path):
    return stages.Ctx(
        session=session,
        router=Router(providers=[FakeProvider()]),
        assets=AssetStore(session, LocalBlobs(tmp_path / "blobs")),
        ledger=Ledger(session),
    )


async def _video(path: Path, colour: str, size: str, seconds: int, sound: bool) -> Path:
    args = ["-f", "lavfi", "-i", f"color=c={colour}:s={size}:d={seconds}:r=30"]
    if sound:
        args += ["-f", "lavfi", "-i", f"sine=d={seconds}:sample_rate=44100", "-c:a", "aac"]
    await ffmpeg.run(*args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(path))
    return path


async def _rgb(video: Path, at: float) -> tuple[int, int, int]:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-ss", str(at), "-i", str(video), "-frames:v", "1",
        "-vf", "format=rgb24,crop=1:1:iw/2:ih/4", "-f", "rawvideo", "-",
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, _ = await proc.communicate()
    return out[0], out[1], out[2]


@pytest.mark.parametrize("one_pass", [True, False], ids=["one pass", "cut first"])
async def test_trim_cut_and_join_render_as_one_video(
    ctx, session, tmp_path: Path, monkeypatch, one_pass: bool
) -> None:
    """In one pass up to `JOIN_MAX_PIECES`, cut first beyond it — the same video either way."""
    monkeypatch.setattr(ffmpeg, "JOIN_MAX_PIECES", 8 if one_pass else 1)
    red = await _video(tmp_path / "red.mp4", "red", "640x360", 4, sound=True)
    blue = await _video(tmp_path / "blue.mp4", "blue", "480x360", 3, sound=False)
    red_asset = await ctx.assets.put_path(
        red, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=4000, width=640, height=360
    )
    blue_asset = await ctx.assets.put_path(
        blue, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=3000, width=480, height=360
    )

    user = User(email=f"{uuid.uuid4()}@x.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Edit",
        recipe="subtitle_only",
        language="en",
        source_asset_id=red_asset.id,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={})
    session.add(plan)
    await session.flush()
    project.current_plan_id = plan.id
    for i, (text, upload, at, ms) in enumerate(
        [
            ("trimmed off", None, 0, 900),
            ("kept red", None, 1500, 1000),
            ("blue line", blue_asset.id, 500, 1000),
        ]
    ):
        session.add(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt="",
                script_line=text,
                caption=text,
                duration_ms=ms,
                source_start_ms=at,
                source_asset_id=upload,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    # Red 1-3s, then blue 0-2s, then red again 3-4s: a trim, a join, and a reused upload.
    sequence = {
        "clips": [
            {"id": "a", "asset_id": str(red_asset.id), "in_ms": 1000, "out_ms": 3000},
            {"id": "b", "asset_id": str(blue_asset.id), "in_ms": 0, "out_ms": 2000},
            {"id": "c", "asset_id": str(red_asset.id), "in_ms": 3000, "out_ms": 4000},
        ]
    }
    project.sequence = sequence
    await session.flush()

    base = {"plan_id": str(plan.id), "language": "en", "aspect": "16:9", "sequence": sequence}
    caps = await stages.captions(ctx, {**base, "caption_karaoke": False})
    windows = sorted((s["start_ms"], s["end_ms"]) for s in caps["states"])
    assert windows == [(500, 1500), (2500, 3500)], "trimmed line gone; the rest moved with the cut"

    out = await stages.compose(
        ctx,
        {
            **base,
            "caption_asset_ids": [s["asset_id"] for s in caps["states"]],
            "caption_windows": [[s["start_ms"], s["end_ms"]] for s in caps["states"]],
        },
    )
    assert abs(out["duration_ms"] - 5000) < 150, "2s + 2s + 1s"
    rendered = tmp_path / "out.mp4"
    rendered.write_bytes(await ctx.assets.read(uuid.UUID(out["asset_id"])))
    probe = await ffmpeg.probe(rendered)
    #: A 640x360 upload is not enlarged to 1080, only to the 720 an export is never below.
    assert (probe.width, probe.height) == (1280, 720)
    assert probe.has_audio, "the silent upload got a silent track instead of breaking the join"

    def red_(c: tuple[int, int, int]) -> bool:
        return c[0] > 150 and c[2] < 100

    def blue_(c: tuple[int, int, int]) -> bool:
        return c[2] > 150 and c[0] < 100

    assert red_(await _rgb(rendered, 0.3)), "opens on the trimmed red"
    assert blue_(await _rgb(rendered, 2.3)), "then the joined blue"
    assert red_(await _rgb(rendered, 4.5)), "then red again"


async def test_a_pinned_caption_is_drawn_on_the_same_spot_of_the_picture_in_every_shape(
    ctx, session, tmp_path: Path, monkeypatch
) -> None:
    """Placed on the picture, the caption is put on the same spot of it whatever the shape and
    its framing; placed only on the frame, as every caption before pinning was, it stays put."""
    red = await _video(tmp_path / "red.mp4", "red", "640x360", 1, sound=False)
    asset = await ctx.assets.put_path(
        red, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=1000, width=640, height=360
    )
    user = User(email=f"{uuid.uuid4()}@x.com")
    session.add(user)
    await session.flush()
    channel = Channel(user_id=user.id, name="T", language="en", identity={})
    session.add(channel)
    await session.flush()
    project = Project(
        channel_id=channel.id,
        title="Pin",
        recipe="subtitle_only",
        language="en",
        source_asset_id=asset.id,
    )
    session.add(project)
    await session.flush()
    plan = Plan(project_id=project.id, version=1, content={})
    session.add(plan)
    await session.flush()
    project.current_plan_id = plan.id
    session.add(
        Scene(
            plan_id=plan.id,
            index=0,
            prompt="",
            script_line="hello",
            caption="hello",
            duration_ms=800,
            source_start_ms=0,
            tier=Tier.STOCK.value,
            state=SceneState.DRAFT.value,
            ref_asset_ids=[],
        )
    )
    await session.flush()

    drawn: list[tuple[float, float]] = []
    real = stages.captions_mod.rasterize

    async def rasterize(*args, **kwargs):  # type: ignore[no-untyped-def]
        drawn.append((kwargs["x"], kwargs["bottom"]))
        return await real(*args, **kwargs)

    monkeypatch.setattr(stages.captions_mod, "rasterize", rasterize)
    pin = {"caption_pic_x": 0.3, "caption_pic_bottom": 0.2, "caption_x": 0.5}
    zoomed = {"x": 0.0, "y": 0.5, "zoom": 1.5}
    for aspect, framing in [("9:16", None), ("16:9", None), ("16:9", zoomed)]:
        base = {"plan_id": str(plan.id), "language": "en", "aspect": aspect, "framing": framing}
        await stages.captions(ctx, {**base, **pin, "caption_bottom": 0.16})
        x, bottom = drawn[-1]
        size = ffmpeg.size_for(aspect)
        assert size is not None
        rect = ffmpeg.picture_rect(size, ffmpeg.Size(640, 360), ffmpeg.Framing.of(framing))
        on_picture = ((x - rect.left) / rect.w, 1 - (1 - bottom - rect.top) / rect.h)
        assert on_picture == pytest.approx((0.3, 0.2)), (aspect, framing)

    await stages.captions(
        ctx, {"plan_id": str(plan.id), "language": "en", "aspect": "16:9", "caption_bottom": 0.16}
    )
    assert drawn[-1] == (0.5, 0.16), "not pinned: where it was put on the frame"
