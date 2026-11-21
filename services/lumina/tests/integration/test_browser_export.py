"""An export made in the creator's browser: the server describes it and mixes its sound.

The server's render pool is small; the picture is the heavy part, so a browser can make it from
a description (`compose.export_plan`). These pin what the server hands over — the edit's
pieces in order, the captions where they land, the mark, the sound mixed as it would be under
the picture — and that the API takes no credits for it and keeps it to footage.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, LedgerEntry, Plan, Project, Render, Scene, User
from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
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


async def _streams(path: Path) -> list[str]:
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
        str(path), stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, _ = await proc.communicate()
    return out.decode().split()


async def _project(ctx, session, tmp_path: Path, *, sequence: dict | None, blurs: dict | None):
    """A subtitle project over a red upload with sound and a blue one without, three lines."""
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
        title="Browser",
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
            ("first", None, 0, 900),
            ("kept red", None, 1500, 1000),
            ("blue", blue_asset.id, 500, 1000),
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
    if sequence is not None:
        project.sequence = {
            "clips": [
                {"id": c[0], "asset_id": str(red_asset.id if c[1] == "red" else blue_asset.id),
                 "in_ms": c[2], "out_ms": c[3]}
                for c in sequence["clips"]
            ]
        }  # fmt: skip
    render = Render(project_id=project.id, plan_id=plan.id, aspect="16:9", target="browser")
    session.add(render)
    await session.flush()
    base = {
        "plan_id": str(plan.id),
        "language": "en",
        "aspect": "16:9",
        "sequence": project.sequence or {},
        "blurs": blurs or {},
        "render_id": str(render.id),
        "target": "browser",
    }
    return base, render, red_asset, blue_asset


async def test_an_edited_video_is_described_and_only_its_sound_is_made(
    ctx, session, tmp_path: Path
) -> None:
    edit = {"clips": [("a", "red", 1000, 3000), ("b", "blue", 0, 2000), ("c", "red", 3000, 4000)]}
    base, render, red, blue = await _project(ctx, session, tmp_path, sequence=edit, blurs=None)

    caps = await stages.captions(ctx, {**base, "caption_karaoke": False})
    out = await stages.compose(
        ctx,
        {
            **base,
            "caption_asset_ids": [s["asset_id"] for s in caps["states"]],
            "caption_windows": [[s["start_ms"], s["end_ms"]] for s in caps["states"]],
        },
    )

    assert out["described"] is True
    #: Written in the job's session, as the worker commits it after the stage.
    await session.flush()
    await session.refresh(render)
    assert render.status == "described" and render.asset_id is None, "no video is made here"
    plan = render.plan
    assert plan is not None
    #: The edit as it plays: a trim of red, blue from its start, red again.
    assert [(p["asset_id"], p["start_ms"], p["end_ms"]) for p in plan["pieces"]] == [
        (str(red.id), 1000, 3000),
        (str(blue.id), 0, 2000),
        (str(red.id), 3000, 4000),
    ]
    #: The captions where they land in the finished video — the trimmed line gone.
    assert [(c["start_ms"], c["end_ms"]) for c in plan["captions"]] == [(500, 1500), (2500, 3500)]
    #: A 640x360 upload in 16:9 is not enlarged past the 720 floor; the bitrate is for that.
    assert (plan["width"], plan["height"]) == (1280, 720)
    assert plan["bitrate"] == ffmpeg.bitrate_for(ffmpeg.Size(1280, 720), ffmpeg.Quality.RECOMMENDED)
    assert abs(plan["duration_ms"] - 5000) < 150
    #: Every unpaid channel carries our mark, sized as the server places it.
    assert plan["mark"] is not None and plan["mark"]["height"] is None
    assert plan["unsupported"] == []

    sound = tmp_path / "sound.m4a"
    sound.write_bytes(await ctx.assets.read(uuid.UUID(plan["sound_asset_id"])))
    assert await _streams(sound) == ["audio"], "the sound alone: the picture is the browser's"
    assert abs(await ffmpeg.probe_duration_ms(sound) - 5000) < 150, "2s + 2s + 1s"


async def test_an_uncut_video_is_one_piece_with_its_blurs(ctx, session, tmp_path: Path) -> None:
    region = {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2, "start_ms": 500, "end_ms": 2500}
    base, render, red, _ = await _project(
        ctx, session, tmp_path, sequence=None, blurs={"regions": [region]}
    )
    await stages.compose(ctx, {**base, "caption_asset_ids": [], "caption_windows": []})

    await session.flush()
    await session.refresh(render)
    plan = render.plan
    assert plan is not None
    [piece] = plan["pieces"]
    assert (piece["asset_id"], piece["start_ms"], piece["end_ms"]) == (str(red.id), 0, 4000)
    [blur] = piece["blurs"]
    assert (blur["start_ms"], blur["end_ms"]) == (500, 2500), "timed in the upload's own time"


async def test_text_a_sticker_and_the_cover_are_handed_over_not_held_back(
    ctx, session, tmp_path: Path
) -> None:
    """Everything an export of footage can have, described: the text layers drawn as the
    captions are, each sticker's file and its place, the cover — nothing left to the server."""
    region = {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2, "shape": "ellipse"}
    base, render, _, _ = await _project(
        ctx, session, tmp_path, sequence=None, blurs={"regions": [region]}
    )
    base = {
        **base,
        "texts": {"layers": [{"text": "PART 7", "at": {"16:9": {"x": 0.5, "y": 0.15}}}]},
        "stickers": {
            "layers": [
                {
                    "sticker": "subscribe/3d-box",
                    "at": {"16:9": {"x": 0.5, "y": 0.8}},
                    "start_ms": 500,
                    "end_ms": 3000,
                    "loop": False,
                }
            ]
        },
    }
    caps = await stages.captions(ctx, {**base, "caption_karaoke": False})
    cover = {"x": 0.1, "y": 0.7, "w": 0.8, "h": 0.2, "shape": "rounded", "strength": 60}
    await stages.compose(
        ctx,
        {
            **base,
            "caption_asset_ids": [s["asset_id"] for s in caps["states"]],
            "caption_windows": [[s["start_ms"], s["end_ms"]] for s in caps["states"]],
            "cover": cover,
        },
    )

    await session.flush()
    await session.refresh(render)
    plan = render.plan
    assert plan is not None
    assert plan["unsupported"] == [], "a browser draws all of it"
    assert plan["layers"], "the title, drawn as a still for the whole video"
    assert plan["layers"][0]["start_ms"] == 0
    [sticker] = plan["stickers"]
    #: The catalogue's box for this file, scaled to its place, held once played (no loop).
    assert sticker["crop"] == [6, 80, 484, 122]
    assert (sticker["start_ms"], sticker["end_ms"], sticker["loop"]) == (500, 3000, False)
    assert sticker["animated"] is True
    assert 0 < sticker["x"] < 1280 and 0 < sticker["y"] < 720
    assert plan["cover"] is not None and plan["cover"]["shape"] == "rounded"
    assert plan["pieces"][0]["blurs"][0]["shape"] == "ellipse"


# ------------------------------------------------------------------------------------ API


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


@pytest.fixture
async def api(maker):
    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def _owned(maker, tmp_path: Path, recipe: str) -> tuple[uuid.UUID, uuid.UUID]:
    """A user with credits and one prepared project of `recipe` over a short upload."""
    async with maker() as s:
        store = AssetStore(s, LocalBlobs(tmp_path / "api-blobs"))
        clip = await _video(tmp_path / f"{recipe}.mp4", "green", "640x360", 3, sound=True)
        asset = await store.put_path(
            clip, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=3000, width=640, height=360
        )
        user = User(email=f"{uuid.uuid4()}@example.com")
        s.add(user)
        await s.flush()
        await Ledger(s).grant(user.id, Cents(500))
        channel = Channel(user_id=user.id, name="T", language="en", identity={})
        s.add(channel)
        await s.flush()
        project = Project(
            channel_id=channel.id,
            title="P",
            recipe=recipe,
            language="en",
            source_asset_id=asset.id if recipe != "narrate" else None,
        )
        s.add(project)
        await s.flush()
        plan = Plan(project_id=project.id, version=1, content={})
        s.add(plan)
        await s.flush()
        project.current_plan_id = plan.id
        s.add(
            Scene(
                plan_id=plan.id,
                index=0,
                prompt="",
                script_line="Hello.",
                caption="Hello.",
                duration_ms=2000,
                source_start_ms=0 if recipe != "narrate" else None,
                preview_asset_id=asset.id if recipe == "narrate" else None,
                tier=Tier.STOCK.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
        await s.commit()
        return user.id, project.id


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


async def test_a_browser_export_holds_no_credits_and_is_described_later(
    api, maker, tmp_path: Path
) -> None:
    user_id, project_id = await _owned(maker, tmp_path, "subtitle_only")
    r = await api.post(
        f"/renders/project/{project_id}",
        headers=auth(user_id),
        json={"aspects": ["9:16"], "target": "browser"},
    )
    assert r.status_code == 200, r.text
    [render] = r.json()
    assert (render["target"], render["status"]) == ("browser", "queued")

    async with maker() as s:
        held = await s.scalars(
            select(LedgerEntry).where(LedgerEntry.user_id == user_id, LedgerEntry.kind == "reserve")
        )
        assert list(held) == [], "free: nothing is held for it"

    early = await api.get(f"/renders/{render['id']}/plan", headers=auth(user_id))
    assert early.status_code == 409, "described once the captions are drawn and the sound mixed"


async def test_a_browser_export_ends_saved_or_failed_once(api, maker, tmp_path: Path) -> None:
    """The browser says how it ended; the record is not left "described" for ever, and a
    second answer for the same export — a retry after a lost response — changes nothing."""
    user_id, project_id = await _owned(maker, tmp_path, "subtitle_only")
    [render] = (
        await api.post(
            f"/renders/project/{project_id}",
            headers=auth(user_id),
            json={"aspects": ["9:16"], "target": "browser"},
        )
    ).json()
    early = await api.post(
        f"/renders/{render['id']}/finished", headers=auth(user_id), json={"saved": True}
    )
    assert early.json()["status"] == "queued", "not described yet: nothing to end"

    async with maker() as s:
        row = await s.get(Render, uuid.UUID(render["id"]))
        assert row is not None
        row.status = "described"
        await s.commit()
    done = await api.post(
        f"/renders/{render['id']}/finished", headers=auth(user_id), json={"saved": True}
    )
    assert (done.json()["status"], done.json()["progress"]) == ("saved", 100)
    again = await api.post(
        f"/renders/{render['id']}/finished",
        headers=auth(user_id),
        json={"saved": False, "error": "late"},
    )
    assert again.json()["status"] == "saved", "the first answer stands"


async def test_a_server_export_cannot_be_ended_by_a_browser(api, maker, tmp_path: Path) -> None:
    user_id, project_id = await _owned(maker, tmp_path, "subtitle_only")
    [render] = (
        await api.post(
            f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["9:16"]}
        )
    ).json()
    r = await api.post(
        f"/renders/{render['id']}/finished", headers=auth(user_id), json={"saved": True}
    )
    assert r.status_code == 409


async def test_a_server_export_has_no_description(api, maker, tmp_path: Path) -> None:
    user_id, project_id = await _owned(maker, tmp_path, "subtitle_only")
    [render] = (
        await api.post(
            f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["9:16"]}
        )
    ).json()
    assert render["target"] == "server"
    plan = await api.get(f"/renders/{render['id']}/plan", headers=auth(user_id))
    assert plan.status_code == 404


async def test_a_narration_is_exported_on_the_server(api, maker, tmp_path: Path) -> None:
    """Its pictures are drawn and moved on the server: nothing for a browser to cut."""
    user_id, project_id = await _owned(maker, tmp_path, "narrate")
    r = await api.post(
        f"/renders/project/{project_id}",
        headers=auth(user_id),
        json={"aspects": ["9:16"], "target": "browser"},
    )
    assert r.status_code == 409
    assert "on our server" in r.json()["detail"]
