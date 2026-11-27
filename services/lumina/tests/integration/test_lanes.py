"""The four API surfaces that did not exist: uploads, assets, per-scene actions, renders.

Against a real database and real ffmpeg. The upload tests in particular are pointless with a
mocked probe — the whole claim being tested is that we measure the file rather than trust what
the client said it was.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import subprocess
import uuid
from itertools import pairwise
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Asset, Channel, Scene, User
from lumina.domain.money import Cents
from lumina.domain.plan import Recipe
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def engine():
    eng = create_async_engine(DB or "")
    yield eng
    await eng.dispose()


@pytest.fixture
async def maker(engine):
    #: Configured as the app's own sessions are (`db.base`). With autoflush on, a query sees
    #: rows only added so far, and a test passed that the running server failed.
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


@pytest.fixture
async def user_id(maker):
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Test", language="en", identity={}))
        await Ledger(s).grant(u.id, Cents(2000))
        await s.commit()
        return u.id


@pytest.fixture
async def api(maker, prepared):
    """Creating a project waits for it to be prepared (`conftest.Prepared`)."""

    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=prepared(ASGITransport(app=app)), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    """A real 3-second 640x360 video with a tone on it."""
    out = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=30:duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(out),
        ],
        check=True,
    )
    return out


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


# --------------------------------------------------------------------------- uploads


async def test_upload_measures_the_file_rather_than_trusting_the_client(api, user_id, clip):
    """Duration and dimensions are probed, not read from the request.

    Everything downstream sizes itself from these numbers, and a mis-stated duration produces
    captions that drift further out of sync the longer the video runs.
    """
    with clip.open("rb") as fh:
        r = await api.post(
            "/uploads", headers=auth(user_id), files={"file": ("lie.mp4", fh, "video/mp4")}
        )
    assert r.status_code == 201, r.text
    body = r.json()

    assert body["kind"] == "video"
    assert 2900 <= body["duration_ms"] <= 3100
    assert (body["width"], body["height"]) == (640, 360)
    assert body["has_audio"] is True
    assert body["aspect"] == "16:9"


async def test_upload_refuses_a_type_no_stage_can_consume(api, user_id):
    """A spreadsheet is not something any stage knows how to open."""
    r = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("book.xlsx", b"PK\x03\x04", "application/vnd.ms-excel")},
    )
    assert r.status_code == 415
    assert "subtitle" in r.json()["detail"], "the refusal lists what would have worked"


async def test_upload_takes_timed_text_because_reading_beats_listening(api, user_id):
    """Subtitle and Clip are about what was said. When the creator already has that written
    down, reading it is exact, free, and works on a server with no speech engine — which is
    every server this runs on today. So text is a first-class upload, not a refusal."""
    r = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 201
    assert r.json()["kind"] == "text"


async def test_upload_takes_an_srt_the_browser_could_not_name(api, user_id):
    """`.srt` arrives as `application/x-subrip`, `application/octet-stream`, or nothing at
    all depending on the platform. Refusing on the type would refuse a working subtitle file
    on most of them."""
    r = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("ep1.srt", b"1\n00:00:01,000 --> 00:00:02,000\nHi\n", "")},
    )
    assert r.status_code == 201
    assert r.json()["kind"] == "text"


async def test_upload_refuses_something_that_is_not_media(api, user_id):
    """A file ffprobe cannot open is not media whatever it claimed. Rejecting here rather
    than storing it means the failure lands on the request at fault, not four stages later
    inside a worker."""
    r = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("fake.mp4", b"not actually an mp4", "video/mp4")},
    )
    assert r.status_code == 422


async def test_upload_refuses_an_empty_file(api, user_id):
    r = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("empty.mp4", b"", "video/mp4")}
    )
    assert r.status_code == 400


async def test_upload_enforces_its_limit_by_counting_bytes(api, user_id, monkeypatch, clip):
    """The limit is enforced against what actually arrived.

    Content-Length is a claim by the sender, and a chunked request need not send one at all —
    checking it would reject honest large files and admit dishonest ones.
    """
    from lumina.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "max_upload_bytes", 1024, raising=False)

    with clip.open("rb") as fh:
        r = await api.post(
            "/uploads", headers=auth(user_id), files={"file": ("big.mp4", fh, "video/mp4")}
        )
    assert r.status_code == 413


async def test_identical_uploads_are_one_asset(api, user_id, clip):
    """Content-addressed: the same bytes are the same asset. This is the dedup that makes
    regeneration a cache hit rather than a second charge."""
    ids = []
    for _ in range(2):
        with clip.open("rb") as fh:
            r = await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ids.append(r.json()["asset_id"])
    assert ids[0] == ids[1]


# --------------------------------------------------------------------------- assets


async def test_asset_serves_a_range_so_a_player_can_seek(api, user_id, clip):
    """A `<video>` element seeks by asking for byte windows. An endpoint that only ever
    returns 200 with the whole body gives you a player that cannot scrub."""
    with clip.open("rb") as fh:
        asset_id = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()["asset_id"]

    whole = await api.get(f"/assets/{asset_id}", headers=auth(user_id))
    assert whole.status_code == 200
    assert whole.headers["accept-ranges"] == "bytes"
    total = len(whole.content)

    part = await api.get(f"/assets/{asset_id}", headers={**auth(user_id), "Range": "bytes=0-999"})
    assert part.status_code == 206
    assert len(part.content) == 1000
    assert part.headers["content-range"] == f"bytes 0-999/{total}"
    assert part.content == whole.content[:1000]

    # A suffix range: the last N bytes, which is how a player finds a trailing moov atom.
    tail = await api.get(f"/assets/{asset_id}", headers={**auth(user_id), "Range": "bytes=-500"})
    assert tail.status_code == 206
    assert tail.content == whole.content[-500:]


async def test_a_player_gets_a_video_in_slices_and_a_download_gets_it_whole(
    api, user_id, clip, monkeypatch
):
    """`bytes=0-` from a player is answered with a slice, not the rest of the file: a response
    the player never finishes reading holds one of the browser's six connections to the API
    open, and enough open videos left the next one waiting with a black frame. The player asks
    for the next slice itself. A download, which wants the file, still gets all of it."""
    from lumina.api.routers import assets as assets_route

    monkeypatch.setattr(assets_route, "_PLAY_SLICE", 1000)
    with clip.open("rb") as fh:
        asset_id = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()["asset_id"]
    whole = (await api.get(f"/assets/{asset_id}", headers=auth(user_id))).content
    total = len(whole)
    assert total > 2000

    first = await api.get(f"/assets/{asset_id}", headers={**auth(user_id), "Range": "bytes=0-"})
    assert first.status_code == 206
    assert first.headers["content-range"] == f"bytes 0-999/{total}"
    assert first.content == whole[:1000]
    following = await api.get(
        f"/assets/{asset_id}", headers={**auth(user_id), "Range": "bytes=1000-"}
    )
    assert following.content == whole[1000:2000], "the next slice picks up where it stopped"

    asked = await api.get(
        f"/assets/{asset_id}", headers={**auth(user_id), "Range": f"bytes=0-{total - 1}"}
    )
    assert len(asked.content) == total, "an explicit range is answered as asked"

    saved = await api.get(
        f"/assets/{asset_id}?download=clip", headers={**auth(user_id), "Range": "bytes=0-"}
    )
    assert len(saved.content) == total


async def test_asset_ignores_an_unsatisfiable_range_rather_than_erroring(api, user_id, clip):
    """A player handed a 416 will not retry. Sending the bytes it asked about is better."""
    with clip.open("rb") as fh:
        asset_id = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()["asset_id"]

    r = await api.get(f"/assets/{asset_id}", headers={**auth(user_id), "Range": "bytes=99999999-"})
    assert r.status_code == 200


async def test_an_asset_needs_a_session_and_takes_it_from_the_media_cookie(api, user_id, clip):
    """A `<video src>` cannot send a bearer header, so sign-in sets the same token as a cookie
    scoped to `/assets`; without either, a leaked link is nobody's video."""
    with clip.open("rb") as fh:
        asset_id = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()["asset_id"]
    assert (await api.get(f"/assets/{asset_id}")).status_code == 401
    signed = await api.post(
        "/auth/signup",
        json={"email": f"{uuid.uuid4()}@example.com", "password": "correct-horse-battery"},
    )
    cookie = signed.cookies.get("lumina_media")
    assert cookie, "sign-up should set the media cookie"
    assert "path=/assets" in signed.headers["set-cookie"].lower()
    assert (
        await api.get(f"/assets/{asset_id}", cookies={"lumina_media": cookie})
    ).status_code == 200


async def test_an_export_holds_its_price_per_shape_and_refuses_without_it(
    api, user_id, clip, hears
):
    """Two credits a shape, held the moment the render is asked for — and refused, with the
    shortfall, when the balance cannot cover it, before anything is queued."""
    from lumina.intelligence.pricing import EXPORT

    hears("Every raindrop is a tiny prism.", "Sunlight bends as it goes in.")
    with clip.open("rb") as fh:
        asset_id = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()["asset_id"]
    created = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "x",
            "recipe": "subtitle_only",
            "language": "en",
            "source_asset_id": asset_id,
        },
    )
    assert created.status_code == 201, created.text
    project = created.json()
    before = (await api.get("/credits", headers=auth(user_id))).json()
    r = await api.post(
        f"/renders/project/{project['project_id']}",
        headers=auth(user_id),
        json={"aspects": ["9:16", "16:9"]},
    )
    assert r.status_code == 200, r.text
    after = (await api.get("/credits", headers=auth(user_id))).json()
    assert after["reserved"] - before["reserved"] == 2 * int(EXPORT)
    assert before["available"] - after["available"] == 2 * int(EXPORT)


async def test_unknown_asset_is_a_404(api, user_id):
    assert (await api.get(f"/assets/{uuid.uuid4()}", headers=auth(user_id))).status_code == 404


# --------------------------------------------------------------------------- scenes


async def _plan(api, user_id, **over):
    body = {
        "brief": "Black holes are not vacuum cleaners. "
        "Orbit one and you just orbit. "
        "The danger is only close in.",
        "recipe": "explainer",
        "target_ms": 12_000,
        **over,
    }
    r = await api.post("/projects", headers=auth(user_id), json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_move_reorders_without_breaking_the_dense_index(api, user_id, maker):
    """`index` is dense and unique per plan, so a move necessarily shifts its neighbours.

    Assigning the final indices directly would momentarily collide with a row still holding
    the target index and trip the unique constraint mid-statement, so the handler parks the
    moved scene outside the range first. This test is what would catch that regressing.
    """
    plan = await _plan(api, user_id)
    scenes = plan["scenes"]
    assert len(scenes) >= 3
    last = scenes[-1]

    r = await api.post(f"/scenes/{last['id']}/move", headers=auth(user_id), json={"index": 0})
    assert r.status_code == 200, r.text
    after = r.json()

    assert [s["index"] for s in after] == list(range(len(after))), "indices stayed dense"
    assert after[0]["id"] == last["id"], "the moved scene landed first"
    assert {s["id"] for s in after} == {s["id"] for s in scenes}, "nothing was lost"


async def test_move_past_the_end_clamps(api, user_id):
    plan = await _plan(api, user_id)
    first = plan["scenes"][0]
    r = await api.post(f"/scenes/{first['id']}/move", headers=auth(user_id), json={"index": 99})
    assert r.status_code == 200
    assert r.json()[-1]["id"] == first["id"]


async def test_upgrade_refuses_a_preview_tier(api, user_id):
    """Upgrading to a preview tier is a category error — that is what regenerate is for."""
    plan = await _plan(api, user_id)
    scene = plan["scenes"][0]
    r = await api.post(
        f"/scenes/{scene['id']}/upgrade", headers=auth(user_id), params={"tier": "image_motion"}
    )
    assert r.status_code == 400


async def test_upgrade_from_draft_is_a_conflict_not_a_crash(api, user_id):
    """A scene with no preview yet cannot be upgraded. The request was well-formed, so it is
    a 409 — usually the client simply did not know a job had not landed."""
    plan = await _plan(api, user_id)
    scene = plan["scenes"][0]
    r = await api.post(f"/scenes/{scene['id']}/upgrade", headers=auth(user_id))
    assert r.status_code == 409


async def test_revert_returns_to_the_preview_that_was_never_overwritten(api, user_id, maker):
    """A final never overwrote the preview — both assets are on the row. That is what makes
    an upgrade the user dislikes recoverable rather than a purchase they are stuck with."""
    from lumina.domain.assets import AssetKind
    from lumina.domain.plan import SceneState, Tier
    from lumina.state.assets import AssetStore

    plan = await _plan(api, user_id)
    scene_id = uuid.UUID(plan["scenes"][0]["id"])

    async with maker() as s:
        store = AssetStore(s)
        preview = await store.put_bytes(b"preview-bytes", kind=AssetKind.IMAGE, mime="image/png")
        final = await store.put_bytes(b"final-bytes", kind=AssetKind.CLIP, mime="video/mp4")
        scene = await s.get(Scene, scene_id)
        assert scene is not None
        scene.preview_asset_id, scene.final_asset_id = preview.id, final.id
        scene.tier, scene.state = Tier.MID_VIDEO.value, SceneState.FINAL.value
        await s.commit()
        preview_id = preview.id

    r = await api.post(f"/scenes/{scene_id}/revert", headers=auth(user_id))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["final_asset_id"] is None
    assert body["preview_asset_id"] == str(preview_id), "the preview survived the upgrade"
    assert body["state"] == "preview_ready"


async def test_revert_with_nothing_to_revert_is_a_conflict(api, user_id):
    plan = await _plan(api, user_id)
    r = await api.post(f"/scenes/{plan['scenes'][0]['id']}/revert", headers=auth(user_id))
    assert r.status_code == 409


# --------------------------------------------------------------------------- recipes


async def test_every_recipe_is_advertised_with_the_stages_it_runs(api):
    """The storyboard draws its pipeline from this, so a lane that skips generation shows
    four steps rather than a greyed-out fifth."""
    r = await api.get("/projects/recipes")
    assert r.status_code == 200
    lanes = {x["id"]: x for x in r.json()}

    assert set(lanes) == {
        "explainer",
        "dub",
        "narrate",
        "recap",
        "clip_long_video",
        "subtitle_only",
    }
    assert lanes["subtitle_only"]["stages"] == ["ingest", "transcribe", "captions", "compose"]
    assert "generate" not in lanes["subtitle_only"]["stages"], "subtitles never draws a frame"
    assert lanes["subtitle_only"]["needs_source"] is True
    assert lanes["explainer"]["needs_source"] is False

    # Dub is a source lane, not a scripted one. It shipped as "Voice over" — PLAN, GENERATE,
    # VOICE — which drew new footage for a video the creator had already made, and asked for
    # a script when what it needs is the video.
    assert lanes["dub"]["stages"] == ["ingest", "transcribe", "captions", "voice", "compose"]
    assert "generate" not in lanes["dub"]["stages"], "a dub keeps their frames"
    assert lanes["dub"]["needs_source"] is True
    assert lanes["dub"]["stages"].index("captions") < lanes["dub"]["stages"].index("voice"), (
        "the words have to be translated before anyone can say them"
    )

    # Narrate hears nothing and draws nothing: the creator writes the words, and the footage
    # they picked runs underneath. Its clock comes from the narration, so VOICE runs before
    # CAPTIONS — the opposite of Dub, and the reason the two cannot share a stage list.
    assert lanes["narrate"]["stages"] == ["plan", "voice", "captions", "compose"]
    assert lanes["narrate"]["needs_source"] is True, "there is nothing to narrate over"
    assert lanes["narrate"]["stages"].index("voice") < lanes["narrate"]["stages"].index(
        "captions"
    ), "the narration is what decides how long each caption is on screen"

    # Recap is a dub whose words are written: heard and looked at, then voiced on its windows.
    assert lanes["recap"]["stages"] == [
        "ingest",
        "transcribe",
        "analyze",
        "captions",
        "voice",
        "compose",
    ]
    assert lanes["recap"]["needs_source"] is True


async def test_a_source_lane_without_a_source_is_refused_with_a_next_step(api, user_id):
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "subtitle it", "recipe": "subtitle_only"},
    )
    assert r.status_code == 400
    assert "/uploads" in r.json()["detail"], "the error says what to do next"


async def test_subtitle_lane_plans_from_the_transcript_not_the_brief(api, user_id, clip, hears):
    """Otherwise "subtitle this video" is planned as though the brief were the script, and
    the captions summarise the video instead of transcribing it."""
    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()

    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "My holiday video",
            "recipe": "subtitle_only",
            "source_asset_id": up["asset_id"],
        },
    )
    assert r.status_code == 201, r.text
    plan = r.json()
    assert plan["scenes"], "the transcript produced lines"
    assert all(s["prompt"] == "" for s in plan["scenes"]), (
        "a lane that keeps the user's footage must not carry image prompts"
    )


async def test_draft_queues_only_the_stages_the_recipe_runs(api, user_id, clip, hears):
    """Queueing generate and voice for a subtitle job would charge for work whose output is
    thrown away, and leave the storyboard waiting on jobs with nothing to do."""
    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Subtitles",
            "recipe": "subtitle_only",
            "source_asset_id": up["asset_id"],
        },
    )
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    r = await api.post(f"/projects/{project['id']}/draft", headers=auth(user_id))
    assert r.status_code == 202, r.text
    body = r.json()
    assert "generate" not in body["stages"] and "voice" not in body["stages"]
    assert body["queued"] == 0, "subtitles has nothing to queue before the render"


# --------------------------------------------------------------------------- renders


async def test_render_refuses_a_storyboard_with_holes_and_says_which(api, user_id):
    """ "Generate the draft first" is actionable; "compose failed" is not."""
    plan = await _plan(api, user_id)
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    r = await api.post(
        f"/renders/project/{project['id']}", headers=auth(user_id), json={"aspects": ["9:16"]}
    )
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "1" in detail, "the message names the scenes that are not ready"
    assert len(plan["scenes"]) >= 1


async def test_render_rejects_an_unknown_aspect(api, user_id):
    plan = await _plan(api, user_id)
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]
    r = await api.post(
        f"/renders/project/{project['id']}", headers=auth(user_id), json={"aspects": ["3:7"]}
    )
    assert r.status_code == 400
    assert len(plan["scenes"]) >= 1


async def test_render_makes_one_row_per_aspect_and_queues_captions_first(api, user_id, maker):
    """One row per aspect: they finish at different times and any one can fail alone.

    Only captions is enqueued — it chains to compose once the states exist. Enqueuing both
    would race, and compose would claim its job and find nothing to burn in.
    """
    from sqlalchemy import select

    from lumina.db.models import Job

    plan = await _plan(api, user_id)
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    # Give every scene something to show, so the render is not refused for holes.
    async with maker() as s:
        from lumina.domain.assets import AssetKind
        from lumina.state.assets import AssetStore

        asset = await AssetStore(s).put_bytes(b"a-frame", kind=AssetKind.IMAGE, mime="image/png")
        for scene in plan["scenes"]:
            row = await s.get(Scene, uuid.UUID(scene["id"]))
            assert row is not None
            row.preview_asset_id = asset.id
        await s.commit()

    r = await api.post(
        f"/renders/project/{project['id']}",
        headers=auth(user_id),
        json={"aspects": ["9:16", "1:1"], "caption_style": "pop"},
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [x["aspect"] for x in rows] == ["9:16", "1:1"]
    assert all(x["status"] == "queued" and x["asset_id"] is None for x in rows)

    async with maker() as s:
        queued = list(
            await s.scalars(
                select(Job).where(
                    Job.payload["plan_id"].astext == plan["id"], Job.status == "queued"
                )
            )
        )
    stages = {j.stage for j in queued}
    assert stages == {"captions"}, f"compose must not be queued yet, got {stages}"
    assert len(queued) == 2, "one captions job per aspect"


# --------------------------------------------------------------------------- auth


def _creds(name: str = "") -> dict[str, str]:
    return {"email": f"{name or uuid.uuid4()}@example.com", "password": "a-real-password"}


async def test_signing_up_creates_the_account_its_channel_and_its_balance(api):
    body = _creds()
    r = await api.post("/auth/signup", json={**body, "display_name": "Ada"})
    assert r.status_code == 201, r.text

    out = r.json()
    assert out["token"], "a session token, not the user id"
    assert out["user_id"] not in out["token"], "the token must not simply carry the id in clear"
    assert out["channel_id"], "every user has a channel or has nothing to inherit"
    assert out["credits"] >= 100, "the free tier must be genuinely usable, not a taste"


async def test_signing_up_twice_is_refused_and_says_why(api):
    """The person needs to know they already have an account so they can sign in instead."""
    body = _creds()
    assert (await api.post("/auth/signup", json=body)).status_code == 201

    again = await api.post("/auth/signup", json=body)
    assert again.status_code == 409
    assert "already" in again.json()["detail"].lower()


async def test_the_welcome_grant_happens_once(api):
    """Getting this wrong turns a sign-in button into a money printer."""
    body = _creds()
    first = (await api.post("/auth/signup", json=body)).json()
    for _ in range(3):
        again = (await api.post("/auth/session", json=body)).json()
    assert again["user_id"] == first["user_id"]
    assert again["credits"] == first["credits"]


async def test_signing_in_needs_the_right_password(api):
    """The whole point. Before this, typing any address signed you in as its owner."""
    body = _creds()
    await api.post("/auth/signup", json=body)

    good = await api.post("/auth/session", json=body)
    assert good.status_code == 200, good.text
    assert good.json()["token"]

    bad = await api.post("/auth/session", json={**body, "password": "not-the-password"})
    assert bad.status_code == 401


async def test_a_wrong_password_and_an_unknown_account_are_indistinguishable(api):
    """Different messages would turn this endpoint into an oracle for which addresses are
    registered — which is exactly what an attacker enumerating accounts wants."""
    body = _creds()
    await api.post("/auth/signup", json=body)

    wrong = await api.post("/auth/session", json={**body, "password": "not-the-password"})
    unknown = await api.post("/auth/session", json=_creds())

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]


async def test_wrong_passwords_are_limited_per_account(api):
    """Ten wrong guesses in 15 minutes, then 429 — even with the right password — and from any
    address, so a password list spread over many machines is slowed down too."""
    body = _creds()
    await api.post("/auth/signup", json=body)
    for n in range(10):
        wrong = await api.post(
            "/auth/session",
            json={**body, "password": "not-the-password"},
            headers={"X-Forwarded-For": f"10.0.0.{n}"},
        )
        assert wrong.status_code == 401
    held = await api.post("/auth/session", json=body, headers={"X-Forwarded-For": "10.0.1.1"})
    assert held.status_code == 429, held.text
    assert int(held.headers["Retry-After"]) > 0
    assert "wait" in held.json()["detail"].lower()


async def test_signups_are_limited_per_address(api):
    """One visitor can make ten accounts an hour; another visitor is not affected."""
    for _ in range(10):
        r = await api.post("/auth/signup", json=_creds(), headers={"X-Forwarded-For": "10.0.2.1"})
        assert r.status_code == 201, r.text
    held = await api.post("/auth/signup", json=_creds(), headers={"X-Forwarded-For": "10.0.2.1"})
    assert held.status_code == 429
    other = await api.post("/auth/signup", json=_creds(), headers={"X-Forwarded-For": "10.0.2.2"})
    assert other.status_code == 201


async def test_a_weak_password_is_refused_at_signup(api):
    r = await api.post(
        "/auth/signup", json={"email": f"{uuid.uuid4()}@example.com", "password": "short"}
    )
    assert r.status_code in (400, 422)


async def test_an_address_that_cannot_receive_mail_is_not_an_account(api):
    r = await api.post(
        "/auth/signup", json={"email": "not-an-email", "password": "a-real-password"}
    )
    assert r.status_code == 422


async def test_email_case_and_space_do_not_make_a_second_account(api):
    """Otherwise `Ada@example.com` and `ada@example.com` are two accounts, two welcome grants,
    and a person who cannot sign in to the one they made."""
    stem = uuid.uuid4()
    made = (
        await api.post(
            "/auth/signup", json={"email": f"{stem}@Example.COM", "password": "a-real-password"}
        )
    ).json()

    back = await api.post(
        "/auth/session", json={"email": f"  {stem}@example.com  ", "password": "a-real-password"}
    )
    assert back.status_code == 200, back.text
    assert back.json()["user_id"] == made["user_id"]


async def test_the_token_is_what_authorises_a_request(api):
    body = _creds()
    token = (await api.post("/auth/signup", json=body)).json()["token"]

    me = await api.get("/auth/session", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200, me.text
    assert me.json()["email"] == body["email"].lower()


async def test_a_tampered_or_missing_token_is_refused(api):
    body = _creds()
    token = (await api.post("/auth/signup", json=body)).json()["token"]

    assert (await api.get("/auth/session")).status_code == 401
    assert (
        await api.get("/auth/session", headers={"Authorization": f"Bearer {token}x"})
    ).status_code == 401
    assert (await api.get("/auth/session", headers={"Authorization": token})).status_code == 401, (
        "a bare token without the Bearer scheme is not a credential"
    )


async def test_an_expired_token_is_refused(api, monkeypatch):
    """A session that never expires is a credential that can never be revoked."""
    from datetime import timedelta

    from lumina.platform import auth as platform_auth

    body = _creds()
    await api.post("/auth/signup", json=body)

    monkeypatch.setattr(platform_auth, "SESSION_TTL", timedelta(seconds=-1))
    stale = platform_auth.issue(uuid.uuid4())
    r = await api.get("/auth/session", headers={"Authorization": f"Bearer {stale}"})
    assert r.status_code == 401


async def test_a_token_signed_with_another_secret_is_refused(api):
    """Pinning the algorithm and the secret is what stops a token asserting its own terms."""
    import jwt

    from lumina.platform import auth as platform_auth

    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "exp": 2**31}, "not-our-secret", algorithm="HS256"
    )
    assert platform_auth.read(forged) is None

    r = await api.get("/auth/session", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# --------------------------------------------------------------------------- identity kit


async def test_identity_merges_so_one_setting_does_not_drop_another(api, user_id):
    """A whole-document PUT loses the caption style the first time two settings screens are
    open at once. The merge is the whole reason this is a PATCH."""
    await api.patch("/channel", headers=auth(user_id), json={"identity": {"caption_style": "pop"}})
    await api.patch("/channel", headers=auth(user_id), json={"identity": {"palette": ["#ffc36b"]}})

    kit = (await api.get("/channel", headers=auth(user_id))).json()
    assert kit["identity"] == {"caption_style": "pop", "palette": ["#ffc36b"]}


async def test_identity_edit_leaves_absent_fields_alone(api, user_id):
    before = (await api.get("/channel", headers=auth(user_id))).json()
    await api.patch("/channel", headers=auth(user_id), json={"name": "Renamed"})
    after = (await api.get("/channel", headers=auth(user_id))).json()
    assert after["name"] == "Renamed"
    assert after["language"] == before["language"]


async def test_adding_a_scene_keeps_the_index_dense(api, user_id):
    """The plan is user-editable, not hidden reasoning: the user adds the shot the planner
    did not think of. Inserting shifts everything after it, which is where the unique index
    constraint gets tested."""
    plan = await _plan(api, user_id)
    before = len(plan["scenes"])

    r = await api.post(
        f"/scenes/plan/{plan['id']}",
        headers=auth(user_id),
        json={"index": 1, "script_line": "An inserted line.", "duration_ms": 3000},
    )
    assert r.status_code == 201, r.text
    assert r.json()["index"] == 1

    project = (await api.get("/projects", headers=auth(user_id))).json()[0]
    fresh = (await api.get(f"/projects/{project['id']}/plan", headers=auth(user_id))).json()
    assert len(fresh["scenes"]) == before + 1
    assert [s["index"] for s in fresh["scenes"]] == list(range(before + 1))
    assert fresh["scenes"][1]["script_line"] == "An inserted line."


async def test_adding_without_an_index_appends(api, user_id):
    plan = await _plan(api, user_id)
    r = await api.post(
        f"/scenes/plan/{plan['id']}", headers=auth(user_id), json={"script_line": "Last."}
    )
    assert r.status_code == 201
    assert r.json()["index"] == len(plan["scenes"])


async def test_deleting_a_scene_closes_the_gap(api, user_id):
    plan = await _plan(api, user_id)
    victim = plan["scenes"][0]

    r = await api.delete(f"/scenes/{victim['id']}", headers=auth(user_id))
    assert r.status_code == 204, r.text

    project = (await api.get("/projects", headers=auth(user_id))).json()[0]
    fresh = (await api.get(f"/projects/{project['id']}/plan", headers=auth(user_id))).json()
    assert [s["index"] for s in fresh["scenes"]] == list(range(len(plan["scenes"]) - 1))
    assert victim["id"] not in {s["id"] for s in fresh["scenes"]}


async def test_the_last_scene_cannot_be_deleted(api, user_id):
    """A plan with no scenes cannot be rendered, and the storyboard becomes an empty screen
    with no way back to a video."""
    plan = await _plan(api, user_id)
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    for scene in plan["scenes"][:-1]:
        assert (
            await api.delete(f"/scenes/{scene['id']}", headers=auth(user_id))
        ).status_code == 204

    last = (await api.get(f"/projects/{project['id']}/plan", headers=auth(user_id))).json()[
        "scenes"
    ]
    assert len(last) == 1
    r = await api.delete(f"/scenes/{last[0]['id']}", headers=auth(user_id))
    assert r.status_code == 409


def _frontend_recipe_ids() -> set[str] | None:
    """The ids declared in the web app's RECIPES table, or None if it is not checked out.

    Split out of the test because reading a file is blocking, and blocking IO inside an async
    function is the same mistake that matters for real in a worker.
    """
    import re
    from pathlib import Path

    data = Path(__file__).resolve().parents[4] / "apps" / "web" / "src" / "app" / "data.ts"
    if not data.is_file():
        return None

    # The RECIPES table only; other tables in the file also use `id:`.
    body = data.read_text()
    table = body[body.index("export const RECIPES") : body.index("export type BeatKind")]
    return set(re.findall(r"id: '([a-z_]+)'", table))


async def test_the_frontends_recipe_ids_are_the_api_s_recipe_ids(api):
    """The web app sends `recipe` verbatim to POST /projects, so a display slug that is not an
    API value is a 400 the user cannot act on — and it fails silently at build time, because
    the id is a plain string on both sides.

    Three of them were wrong (`talking`, `clip`, `subtitle`), which broke three of the five
    lanes on the Recipe screen. This reads the frontend's own table and compares.
    """
    declared = _frontend_recipe_ids()
    if declared is None:
        pytest.skip("frontend not present in this checkout")

    served = {r["id"] for r in (await api.get("/projects/recipes")).json()}
    assert declared == served, (
        f"frontend recipe ids {sorted(declared)} != API {sorted(served)}; "
        "the id is sent verbatim to POST /projects"
    )


# --------------------------------------------------------------------------- source footage


async def test_a_subtitled_video_is_as_long_as_the_video(api, user_id, clip, maker, hears):
    """Scene durations come from the transcript, not from reading speed.

    Letting the planner choose them produced a two-second subtitle track for an eight-second
    video — correct arithmetic, wrong question. A subtitle track is exactly as long as the
    thing it subtitles.
    """
    from sqlalchemy import select

    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()

    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Subtitles",
            "recipe": "subtitle_only",
            "source_asset_id": up["asset_id"],
        },
    )
    assert r.status_code == 201, r.text
    plan = r.json()

    async with maker() as s:
        scenes = list(
            await s.scalars(
                select(Scene).where(Scene.plan_id == uuid.UUID(plan["id"])).order_by(Scene.index)
            )
        )

    assert scenes, "the transcript produced at least one line"
    assert all(x.source_start_ms is not None for x in scenes), (
        "every scene must know where in the source it sits, or compose cuts the wrong part"
    )
    covered = sum(x.duration_ms for x in scenes)
    assert abs(covered - up["duration_ms"]) <= up["duration_ms"] * 0.2, (
        f"subtitles covered {covered}ms of a {up['duration_ms']}ms video"
    )


async def test_a_source_lane_renders_without_generating_a_frame(api, user_id, clip, maker, hears):
    """The picture for these lanes *is* the footage, so the render gate must not demand a
    generated asset. It used to, which made the cheapest thing the product sells impossible
    to actually deliver."""
    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Subtitles",
            "recipe": "subtitle_only",
            "source_asset_id": up["asset_id"],
        },
    )
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    r = await api.post(
        f"/renders/project/{project['id']}", headers=auth(user_id), json={"aspects": ["9:16"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()[0]["status"] == "queued"


async def test_the_planner_never_invents_lines_for_a_transcribed_lane(api, user_id, clip, hears):
    """Padding a short script to three beats is fine where the lines are being *written*. On a
    lane that transcribes, an invented line is a subtitle for something nobody said — and it
    gets cut against a stretch of video chosen at random."""
    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()

    plan = (
        await api.post(
            "/projects",
            headers=auth(user_id),
            json={
                "brief": "Subtitles",
                "recipe": "subtitle_only",
                "source_asset_id": up["asset_id"],
            },
        )
    ).json()

    # Three lines were heard, so the plan has three scenes. Not four, not the three-beat
    # minimum the generating lanes pad to: on a lane that transcribes, an invented line is a
    # subtitle for something nobody said.
    assert len(plan["scenes"]) == 3, f"planner invented {len(plan['scenes']) - 3} extra lines"
    assert [s["script_line"] for s in plan["scenes"]] == [
        "Light is fast.",
        "But it is not instant.",
        "That changes everything.",
    ]


# --------------------------------------------------------------------------- credits


@pytest.mark.parametrize("recipe", ["explainer"])
async def test_the_quote_is_exactly_what_gets_held(api, user_id, recipe):
    """The number shown and the number taken must be the same number.

    They are computed by one function for exactly this reason. If `/credits/quote` and the
    draft's reservation drifted apart, the way a user would find out is being quoted 36 and
    charged 41 — which is the single worst thing a product selling credits can do.
    """
    plan = await _plan(api, user_id, recipe=recipe)
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    quoted = (await api.get(f"/credits/quote/{project['id']}", headers=auth(user_id))).json()
    before = (await api.get("/credits", headers=auth(user_id))).json()

    r = await api.post(f"/projects/{project['id']}/draft", headers=auth(user_id))
    assert r.status_code == 202, r.text

    after = (await api.get("/credits", headers=auth(user_id))).json()
    assert after["reserved"] - before["reserved"] == quoted["credits"]
    assert len(quoted["per_scene"]) == len(plan["scenes"])


async def test_a_lane_that_generates_nothing_is_quoted_nothing(api, user_id, clip, hears):
    """Subtitles keeps the creator's footage: no frame is drawn and no provider is called.

    Pricing its scenes as though one would be quoted ten credits for work that costs zero and
    never runs — and the ledger then held nothing, so the screen and the ledger disagreed.
    """
    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Subtitles",
            "recipe": "subtitle_only",
            "source_asset_id": up["asset_id"],
        },
    )
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]

    quoted = (await api.get(f"/credits/quote/{project['id']}", headers=auth(user_id))).json()
    assert quoted["credits"] == 0
    assert all(c == 0 for c in quoted["per_scene"])


async def test_drafting_twice_does_not_hold_the_money_twice(api, user_id, maker):
    """Enqueuing is idempotent; reserving is not.

    Re-drafting returns the jobs that already ran, but a hold placed against a finished job is
    never discharged — nothing is going to run again to release it. Drafting twice used to
    cost the user the whole quote a second time, permanently.
    """
    from lumina.domain.assets import AssetKind
    from lumina.state.assets import AssetStore

    plan = await _plan(api, user_id)
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]
    await api.post(f"/projects/{project['id']}/draft", headers=auth(user_id))

    # Stand in for the worker finishing: every scene now has a picture.
    async with maker() as s:
        asset = await AssetStore(s).put_bytes(b"done", kind=AssetKind.IMAGE, mime="image/png")
        for scene in plan["scenes"]:
            row = await s.get(Scene, uuid.UUID(scene["id"]))
            assert row is not None
            row.preview_asset_id = asset.id
        await s.commit()

    before = (await api.get("/credits", headers=auth(user_id))).json()
    again = await api.post(f"/projects/{project['id']}/draft", headers=auth(user_id))
    after = (await api.get("/credits", headers=auth(user_id))).json()

    assert again.status_code == 202
    assert again.json()["queued"] == 0, "there is nothing left to make"
    assert after["reserved"] == before["reserved"], "the re-draft held credits nothing releases"


async def test_regenerating_without_the_credits_is_refused_not_queued(api, user_id, maker):
    """A refusal the user can act on, rather than a job that dies in a worker."""
    from sqlalchemy import delete

    from lumina.db.models import LedgerEntry

    plan = await _plan(api, user_id)
    async with maker() as s:
        await s.execute(delete(LedgerEntry).where(LedgerEntry.user_id == user_id))
        await s.commit()

    r = await api.post(f"/scenes/{plan['scenes'][0]['id']}/regenerate", headers=auth(user_id))
    assert r.status_code == 402, r.text
    assert r.json()["detail"]["short_by"] > 0

    balance = (await api.get("/credits", headers=auth(user_id))).json()
    assert balance["reserved"] == 0, "a refusal must not leave money held"


# --------------------------------------------------------------------------- cors


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5175",
        "http://127.0.0.1:5175",
        "http://127.0.1.1:5175",  # what `hostname` resolves to on many Linux boxes
        "http://192.168.1.40:5175",  # a phone on the same wifi
        "http://172.24.80.1:5175",  # WSL, opened from Windows
    ],
)
async def test_development_accepts_a_browser_that_is_not_on_this_machine(api, origin: str):
    """ "localhost" means *the browser's* machine, and the browser is not always on the server's.

    The origin pattern used to be `localhost|127.0.0.1`, which broke the moment the app was
    opened from Windows under WSL or from a phone: the preflight 400s with no
    `access-control-allow-origin`, the browser blocks the request, and `fetch` rejects with no
    response body — so the app cannot tell a refused origin from an unplugged cable and shows
    "check your connection" for a server that answered in 60 milliseconds.
    """
    r = await api.options(
        "/auth/signup",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert r.status_code == 200, f"preflight refused for {origin}"
    assert r.headers.get("access-control-allow-origin"), f"no allow-origin for {origin}"


async def test_development_cors_allows_credentials_but_never_with_a_wildcard(api):
    """The media cookie set at sign-in is stored only if the response allows credentials.
    That is safe exactly as long as the allowed origin is the one asking, echoed back, and
    never `*` — the wildcard-with-credentials pair is the hole browsers refuse."""
    origin = "http://192.168.1.40:5175"
    r = await api.options(
        "/auth/signup",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )
    assert r.headers.get("access-control-allow-credentials") == "true"
    assert r.headers.get("access-control-allow-origin") == origin


async def test_the_plan_says_which_video_it_was_made_from(api, user_id, clip, hears):
    """Otherwise the player has nothing to show until a render exists.

    Someone uploads a video to be subtitled or clipped and then cannot watch the video they
    uploaded — they get a grey plate, because the client was never told the file exists.
    """
    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()

    plan = (
        await api.post(
            "/projects",
            headers=auth(user_id),
            json={
                "brief": "Subtitles",
                "recipe": "subtitle_only",
                "source_asset_id": up["asset_id"],
            },
        )
    ).json()

    assert plan["source_asset_id"] == up["asset_id"], "the plan must name its source video"
    assert all(s["source_start_ms"] is not None for s in plan["scenes"]), (
        "every scene must say where in the source it is, or the player seeks to the wrong place"
    )


async def test_a_generated_lane_has_no_source_to_play(api, user_id):
    """The lanes that draw their own frames have no footage, and must not claim to."""
    plan = await _plan(api, user_id)
    assert plan["source_asset_id"] is None
    assert all(s["source_start_ms"] is None for s in plan["scenes"])


# --------------------------------------------------------------------------- wrong input


@pytest.mark.parametrize("recipe", ["explainer"])
async def test_a_generating_lane_refuses_footage(api, user_id, clip, recipe):
    """Explainer draws its own frames; someone else's video has no part to play.

    Passing one through anyway sent it to the transcriber, so dropping a file into Recap
    failed with a message about speech-to-text engines — for a file it never intended to
    listen to.
    """
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()

    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "A thing", "recipe": recipe, "source_asset_id": up["asset_id"]},
    )
    assert r.status_code == 400
    assert "footage" in r.json()["detail"]


async def test_a_video_can_be_generated_from_a_picture(api, user_id, tmp_path):
    """ "Make a video from this image" is the most ordinary thing to ask of a video tool, and
    it was refused outright.

    It needs nothing new downstream: composition already animates a still, so the picture
    becomes every scene's frame and the typed words become the script. It also costs nothing —
    there is no frame to generate, because the creator supplied it.
    """
    from lumina.execution.compose import ffmpeg

    still = tmp_path / "pic.png"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "gradients=s=800x600:c0=0x1b2a63:c1=0x5c3410:d=1",
        "-frames:v",
        "1",
        str(still),
    )
    with still.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("pic.png", fh, "image/png")}
            )
        ).json()

    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "This place at sunrise. The light lasts ten minutes. Get there early.",
            "recipe": "explainer",
            "source_asset_id": up["asset_id"],
        },
    )
    assert r.status_code == 201, r.text
    plan = r.json()

    assert plan["scenes"], "the typed words became the script"
    assert all(s["preview_asset_id"] == up["asset_id"] for s in plan["scenes"]), (
        "every scene should show the picture that was supplied"
    )
    assert all(s["state"] == "preview_ready" for s in plan["scenes"])

    # And nothing is queued or charged, because there is no frame left to make.
    project = (await api.get("/projects", headers=auth(user_id))).json()[0]
    quoted = (await api.get(f"/credits/quote/{project['id']}", headers=auth(user_id))).json()
    draft = await api.post(f"/projects/{project['id']}/draft", headers=auth(user_id))
    assert draft.json()["queued"] == 0
    assert quoted["credits"] >= 0

    # It can go straight to a render.
    started = await api.post(
        f"/renders/project/{project['id']}", headers=auth(user_id), json={"aspects": ["9:16"]}
    )
    assert started.status_code == 200, started.text


async def test_the_source_lanes_need_something_with_a_picture_in_it(api, user_id, tmp_path):
    """Cutting an audio-only file does not fail — it produces a 0x0 MP4.

    A video with no picture, handed to someone who cannot post it. That is worse than an
    error, so the source is checked for frames before any of it is read. A still is refused
    from the other direction: nothing to transcribe, no moments to rank.
    """
    from lumina.execution.compose import ffmpeg

    sound = tmp_path / "sound.m4a"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "sine=frequency=300:duration=4", "-c:a", "aac", str(sound)
    )
    still = tmp_path / "pic.png"
    await ffmpeg.run(
        "-f",
        "lavfi",
        "-i",
        "gradients=s=320x240:c0=0x111111:c1=0x222222:d=1",
        "-frames:v",
        "1",
        str(still),
    )

    for path, mime in ((sound, "audio/mp4"), (still, "image/png")):
        with path.open("rb") as fh:
            up = (
                await api.post(
                    "/uploads", headers=auth(user_id), files={"file": (path.name, fh, mime)}
                )
            ).json()

        for recipe in ("subtitle_only", "clip_long_video"):
            r = await api.post(
                "/projects",
                headers=auth(user_id),
                json={"brief": "x", "recipe": recipe, "source_asset_id": up["asset_id"]},
            )
            assert r.status_code == 400, f"{path.suffix} was accepted by {recipe}"
            assert "picture" in r.json()["detail"]


# --------------------------------------------------- what the browser believes about the API

WEB = Path(__file__).parents[4] / "apps" / "web" / "src" / "app"


def _brace(text: str, open_at: int) -> str:
    """The `{…}` starting at `open_at`, balanced. Enough for a literal with no strings in it
    containing braces, which is all these tables are."""
    depth = 0
    for i in range(open_at, len(text)):
        depth += (text[i] == "{") - (text[i] == "}")
        if depth == 0:
            return text[open_at : i + 1]
    raise AssertionError("unbalanced")


def _fields(body: str) -> dict[str, str]:
    """`key: 'value'` and `key: true` out of one object literal.

    Quoted values and bare ones are matched separately rather than by one pattern with an
    optional quote. A single character class wide enough to hold `image/*,video/*` also
    swallows the comma after `required: true`, which then reads as `"true,"` and compares
    unequal to every boolean — a parser bug that would have been reported as a mismatch
    between the browser and the server.
    """
    out = dict(re.findall(r"(\w+): '([^']*)'", body))
    out.update(dict(re.findall(r"(\w+): (true|false)\b", body)))
    return out


def _takes() -> dict[str, dict[str, str]]:
    """The Brief screen's table of what each task accepts, as data.

    Parsed rather than duplicated here: the point of the test is that this exact table agrees
    with the server, so reading anything else would defeat it.
    """
    src = (WEB / "screens" / "Brief.tsx").read_text()

    def literal(decl: str) -> str:
        at = src.index(decl)
        return _brace(src, at + src[at:].index("{"))

    defaults = _fields(literal("const PICTURE: Takes ="))
    table = literal("const TAKES: Record")
    out: dict[str, dict[str, str]] = {}
    for m in re.finditer(r"(?m)^  (\w+): (PICTURE,|\{)", table):
        name = m.group(1)
        if m.group(2) == "PICTURE,":
            out[name] = dict(defaults)
            continue
        body = _brace(table, m.start(2))
        row = dict(defaults) if "...PICTURE" in body else {}
        row.update(_fields(body))
        out[name] = row
    return out


async def test_the_browser_asks_for_exactly_the_files_the_server_accepts(api):
    """A file picker that offers a type the server refuses is a 400 the creator could not
    have predicted — it offered them the choice.

    Two tables have already drifted this way without anything failing: the recipe ids, and
    the per-recipe stage list, which drew Voice over as three steps while it ran five. The
    stage copy is gone (the screen asks the server now); this one cannot be, because the
    server has no opinion about MIME types, so it is checked instead.
    """
    lanes = {x["id"]: x for x in (await api.get("/projects/recipes")).json()}
    takes = _takes()

    assert set(takes) == set(lanes), "every task the browser draws must be one the server runs"

    for name, lane in lanes.items():
        row = takes[name]
        needs = lane["needs_source"]
        assert (row["required"] == "true") is needs, f"{name}: file requiredness disagrees"
        # A generating lane takes an optional still and refuses footage; a source lane is the
        # other way round. Both refusals live in POST /projects, so the picker must match.
        #
        # Narrate is the one lane that takes both, and it is not an exception to the rule but
        # the rule stated properly: the picker must offer exactly what `POST /projects` will
        # accept for that lane. It cuts a *sequence* — a picture or a clip per line — so both
        # are legitimate input and refusing either in the browser would hide half the feature.
        expected = "image/*,video/*" if name == "narrate" else "video/*" if needs else "image/*"
        assert row["accept"] == expected, f"{name}: wrong accept"


def test_the_browser_and_the_server_name_the_same_tasks() -> None:
    """`data.ts` sends `recipe` as an id the server has to recognise. Three of five once did
    not, so three of the five tasks 400'd on the first click."""
    src = (WEB / "data.ts").read_text()
    table = src[src.index("export const RECIPES") :].split("\nexport ")[0]
    ids = set(re.findall(r"(?m)^    id: '(\w+)',", table))
    assert ids == {x.value for x in Recipe}


async def test_the_project_list_carries_a_frame_and_a_date_to_recognise_it_by(api, user_id, maker):
    """The sequel picker shows four past projects at once. Their lane is the same word on
    every one, and their titles are near-identical by design — episodes of a series. A frame
    and a date are what actually tell them apart, so the list carries both, joined here
    rather than fetched per project by the browser."""
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "Why the sky is blue", "recipe": "explainer"},
    )
    assert made.status_code == 201
    project_id = made.json()["project_id"]

    listed = (await api.get("/projects", headers=auth(user_id))).json()
    row = next(p for p in listed if p["id"] == project_id)
    assert row["created_at"], "no date to sort or label by"
    assert row["poster_asset_id"] is None, "nothing has been drawn yet"

    # Draw the opening scene, the way the generate stage does.
    async with maker() as s:
        opening = select(Scene).where(Scene.index == 0).order_by(Scene.created_at.desc())
        scene = await s.scalar(opening)
        assert scene is not None
        asset = Asset(
            kind="image", mime="image/png", bytes=1, sha256=uuid.uuid4().hex, storage_key="x.png"
        )
        s.add(asset)
        await s.flush()
        scene.preview_asset_id = asset.id
        await s.commit()
        drawn = asset.id

    listed = (await api.get("/projects", headers=auth(user_id))).json()
    row = next(p for p in listed if p["id"] == project_id)
    assert row["poster_asset_id"] == str(drawn), "the opening frame is the poster"


async def test_an_added_video_is_named_by_when_it_was_made(api, user_id, clip, hears):
    """Named by the day and minute — "1016-0056", then "1016-0056(1)" — not after its filename,
    and not after its first line of speech: a transcript's opening words are rarely what anyone
    calls their video, and on a translation they are in a language the creator may not read."""
    import re
    from datetime import datetime

    hears("Light is fast.", "But it is not instant.", "That changes everything.")
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("ch11_20260825_1600-1605.mp4", clip.read_bytes(), "video/mp4")},
    )
    assert up.status_code == 201
    body = {
        "brief": "ch11_20260825_1600-1605.mp4",
        "recipe": "subtitle_only",
        "source_asset_id": up.json()["asset_id"],
    }
    first = await api.post("/projects", headers=auth(user_id), json=body)
    second = await api.post("/projects", headers=auth(user_id), json=body)
    assert first.status_code == second.status_code == 201

    today = datetime.now().astimezone().strftime("%m%d")
    listed = {
        p["id"]: p["title"] for p in (await api.get("/projects", headers=auth(user_id))).json()
    }
    names = [listed[first.json()["project_id"]], listed[second.json()["project_id"]]]
    # The minute is not pinned: it can turn over between the two posts and this check.
    assert all(re.fullmatch(rf"{today}-\d{{4}}(\(\d+\))?", n) for n in names), names
    assert names[0] != names[1], "two drafts in one minute get two names"
    assert first.json()["title"] == names[0], "the plan reports the project's name, not a line"


async def test_a_video_is_renamed_everywhere_at_once(api, user_id, clip, hears):
    hears("Light is fast.")
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")},
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a.mp4",
            "recipe": "subtitle_only",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]

    r = await api.patch(
        f"/projects/{project_id}", headers=auth(user_id), json={"title": "  Ep 3  "}
    )
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Ep 3"
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert plan["title"] == "Ep 3", "the editor header reads the plan"

    blank = await api.patch(f"/projects/{project_id}", headers=auth(user_id), json={"title": " "})
    assert blank.status_code == 422


# ------------------------------------------------- subtitles from a file, and other languages


async def test_subtitle_lane_works_with_no_speech_engine_when_a_file_is_attached(
    api, user_id, clip
):
    """The whole point of reading timed text.

    Note what this test does *not* use: the `hears` fixture. No speech engine is configured,
    which is the state every server this runs on is in — and until now that meant Subtitle
    refused outright with a message about ASR_ENGINE. A creator who has the .srt should never
    have needed one.
    """
    video = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("ep1.mp4", clip.read_bytes(), "video/mp4")},
    )
    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={
            "file": (
                "ep1.srt",
                b"1\n00:00:00,200 --> 00:00:01,400\nLight is fast.\n\n"
                b"2\n00:00:01,600 --> 00:00:03,000\nBut it is not instant.\n",
                "application/x-subrip",
            )
        },
    )
    assert srt.status_code == 201, srt.text

    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "ep1",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": srt.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text

    scenes = made.json()["scenes"]
    assert [s["script_line"] for s in scenes] == ["Light is fast.", "But it is not instant."]
    # The file's timings, not ours: the second caption starts when the file says it does.
    assert scenes[1]["duration_ms"] == 1_400


async def test_a_supplied_transcript_beats_the_engine_rather_than_supplementing_it(
    api, user_id, clip, hears
):
    """Order matters, and it is "read, else listen" — never both. A server *with* an engine
    must still prefer the creator's own file, which is exact where the engine is a guess."""
    hears("Something the engine invented.")
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("a.srt", b"1\n00:00:00,000 --> 00:00:02,000\nWhat was really said.\n", "")},
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": srt.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    lines = [s["script_line"] for s in made.json()["scenes"]]
    assert lines == ["What was really said."]


async def test_refusing_to_listen_points_at_the_subtitle_file_as_the_way_out(api, user_id, clip):
    """The error the creator actually met. It named an environment variable they cannot set
    and offered them nothing to do — while the thing that would have worked was a file they
    almost certainly had."""
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
        },
    )
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert ".srt" in detail, "the message offers the way out, not just the diagnosis"


async def test_a_subtitle_file_is_refused_for_a_lane_that_writes_its_own_script(api, user_id):
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("s.srt", b"1\n00:00:00,000 --> 00:00:01,000\nHi\n", "")},
    )
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "why the sky is blue",
            "recipe": "explainer",
            "transcript_asset_id": up.json()["asset_id"],
        },
    )
    assert r.status_code == 400
    assert "writes its own script" in r.json()["detail"]


async def test_a_language_with_no_pack_is_refused_before_anything_is_charged(api, user_id):
    """A project planned into a language nothing can render fails at the last stage, after
    the creator has paid for every scene in it."""
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "hello", "recipe": "explainer", "language": "kl"},
    )
    assert r.status_code == 400
    assert "language pack" in r.json()["detail"]


async def test_translating_without_an_engine_says_so_instead_of_returning_the_source(
    api, user_id, clip
):
    """The dangerous failure: captions that are correctly timed, labelled Burmese, and still
    in English. Nobody who cannot read Burmese would catch it."""
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("a.srt", b"1\n00:00:00,000 --> 00:00:02,000\nLight is fast.\n", "")},
    )
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "language": "my",
            "source_language": "en",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": srt.json()["asset_id"],
        },
    )
    assert r.status_code == 422
    assert "not available right now" in r.json()["detail"]


async def test_languages_separates_what_can_be_heard_from_what_can_be_written(api):
    """Conflating these is what made Subtitle look broken: this server renders captions in
    six languages perfectly and cannot listen to anything at all."""
    r = await api.get("/projects/languages")
    assert r.status_code == 200
    langs = {x["code"]: x for x in r.json()}

    assert set(langs) == {"en", "ja", "zh", "ko", "my", "th"}
    assert langs["my"]["name"] == "မြန်မာ", "a Burmese creator looks for မြန်မာ, not 'Burmese'"
    assert langs["ja"]["english"] == "Japanese", "and the English name for someone who is not"
    assert all(x["can_listen"] is False for x in langs.values()), "no engine in the test env"
    assert all(x["can_render"] for x in langs.values()), "make fonts has run"


async def test_languages_lead_with_the_common_answer_for_each_side(api):
    """What people film in is not what they subtitle into — Chinese and Korean are common
    sources and rare targets, Burmese and Thai the reverse. One alphabetical list would put
    the usual answer somewhere different on each side, and the list is going to keep growing.

    Ordering only: every language stays selectable on both sides, because an unusual pair is
    still a pair somebody wants.
    """
    rows = (await api.get("/projects/languages")).json()

    sources = [x["code"] for x in rows if x["common_source"]]
    targets = [x["code"] for x in rows if x["common_target"]]
    assert sources == ["en", "ja", "zh", "ko"]
    assert targets == ["en", "ja", "my", "th"]
    assert "ja" in sources and "ja" in targets, "filmed in and subtitled into"

    # The common ones come first in the payload, so a picker that does not sort still leads
    # with them.
    common = [i for i, x in enumerate(rows) if x["common_source"] or x["common_target"]]
    assert common == list(range(len(common))), [x["code"] for x in rows]


async def test_every_subtitle_line_keeps_its_own_moment(api, user_id, clip):
    """The planner must not re-derive cue boundaries.

    Subtitles were planned by handing the joined transcript to the planner as a brief, which
    split it on full stops to find its scenes. That is right for a lane writing a script and
    wrong for one reading a file: a cue ending in "!" merged with the next, a cue containing a
    "." split in two, and the scene count stopped matching the timing count. The pairing then
    truncated silently, so every caption after the first mismatch was drawn at a moment it did
    not belong to — with the words still looking perfectly correct.
    """
    # Inside the fixture's three seconds. The texts are the shapes that broke it: one ending
    # in "!" (merged with the next), and one carrying a "." in the middle (split in two).
    cues = [
        (100, 600, "And that's how you create an SRT subtitle file!"),
        (800, 600, "Keep each line short."),
        (1500, 600, "The format is hours:minutes:seconds.milliseconds."),
        (2200, 700, "Always check names and numbers."),
    ]

    def stamp(ms: int) -> str:
        m, ms = divmod(ms, 60_000)
        return f"00:{m:02d}:{ms // 1000:02d},{ms % 1000:03d}"

    srt = "\n".join(
        f"{i}\n{stamp(at)} --> {stamp(at + length)}\n{text}\n"
        for i, (at, length, text) in enumerate(cues, 1)
    )
    video = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")},
    )
    track = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.srt", srt.encode(), "")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text

    scenes = made.json()["scenes"]
    assert len(scenes) == len(cues), "one scene per cue, never merged or split"
    for scene, (at, length, text) in zip(scenes, cues, strict=True):
        assert scene["script_line"] == text, "the speaker's words, untouched"
        assert scene["source_start_ms"] == at, f"{text!r} moved to {scene['source_start_ms']}"
        assert scene["duration_ms"] == length


async def test_a_second_caption_track_shares_the_first_track_s_timings(
    api, user_id, clip, monkeypatch
):
    """A bilingual subtitle is one video, not two.

    The translation appears at the moment the thing it translates is said, for as long as it
    is said — so there is only ever one set of timings, and no second track that can drift
    out of sync with the first. That is why translations hang off the scenes rather than
    living in a plan of their own.
    """
    from lumina.intelligence import translate

    class Shouty:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            return [f"[{target}] {line}" for line in lines]

    monkeypatch.setattr(translate, "translator", Shouty)

    srt = b"1\n00:00:00,100 --> 00:00:00,900\nFirst.\n\n2\n00:00:01,200 --> 00:00:02,000\nSecond.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]
    before = made.json()["scenes"]

    added = await api.post(f"/projects/{project_id}/tracks/my", headers=auth(user_id))
    assert added.status_code == 200, added.text
    plan = added.json()

    assert plan["caption_languages"] == ["en", "my"], "primary first, then the new one"
    after = plan["scenes"]
    assert [s["source_start_ms"] for s in after] == [s["source_start_ms"] for s in before]
    assert [s["duration_ms"] for s in after] == [s["duration_ms"] for s in before]
    assert [s["script_line"] for s in after] == ["First.", "Second."], "the original untouched"
    assert [s["translations"]["my"] for s in after] == ["[my] First.", "[my] Second."]


async def test_adding_a_track_twice_does_not_translate_it_twice(api, user_id, clip, monkeypatch):
    """Translation costs money. Asking for a track that is already there returns the plan."""
    from lumina.intelligence import translate

    calls = {"n": 0}

    class Counting:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            calls["n"] += 1
            return [f"[{target}] {line}" for line in lines]

    monkeypatch.setattr(translate, "translator", Counting)

    srt = b"1\n00:00:00,100 --> 00:00:00,900\nOnly line.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]

    await api.post(f"/projects/{project_id}/tracks/th", headers=auth(user_id))
    await api.post(f"/projects/{project_id}/tracks/th", headers=auth(user_id))
    assert calls["n"] == 1, "the second ask reused what was already translated"


async def test_a_video_cannot_end_up_with_no_caption_track(api, user_id, clip):
    """Removing the last one would render a subtitle job with no subtitles."""
    srt = b"1\n00:00:00,100 --> 00:00:00,900\nOnly line.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]

    r = await api.delete(f"/projects/{project_id}/tracks/en", headers=auth(user_id))
    assert r.status_code == 400
    assert "at least one" in r.json()["detail"]


async def test_deleting_a_project_gives_back_what_it_was_holding(api, user_id, maker):
    """The credits would otherwise be held for ever.

    A reservation is released by a later commit or refund *against the job that made it*.
    Deleting a project cascades its jobs away, so nothing is left that could ever discharge
    the hold — the creator's balance would stay short, permanently, for a project that no
    longer exists.
    """
    made = await api.post("/projects", headers=auth(user_id), json={"brief": "why the sky is blue"})
    assert made.status_code == 201
    project_id = made.json()["project_id"]

    before = (await api.get("/credits", headers=auth(user_id))).json()
    drafted = await api.post(f"/projects/{project_id}/draft", headers=auth(user_id))
    assert drafted.status_code == 202, drafted.text

    held = (await api.get("/credits", headers=auth(user_id))).json()
    assert held["reserved"] > 0, "the draft reserved something to hold"
    assert held["available"] < before["available"]

    gone = await api.delete(f"/projects/{project_id}", headers=auth(user_id))
    assert gone.status_code == 204

    after = (await api.get("/credits", headers=auth(user_id))).json()
    assert after["reserved"] == 0, "nothing left holding"
    assert after["available"] == before["available"], "the creator is whole again"

    plan = await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))
    assert plan.status_code == 404
    listed = (await api.get("/projects", headers=auth(user_id))).json()
    assert all(row["id"] != project_id for row in listed)


async def test_deleting_a_project_keeps_the_record_of_what_was_spent(api, user_id, maker):
    """A spend does not stop having happened because the thing it paid for was deleted.

    The ledger is the audit trail and the basis of the balance; cascading it away would
    silently hand back money that was really spent with a provider.
    """
    from lumina.db.models import LedgerEntry

    made = await api.post("/projects", headers=auth(user_id), json={"brief": "a short"})
    project_id = made.json()["project_id"]
    await api.post(f"/projects/{project_id}/draft", headers=auth(user_id))

    async with maker() as s:
        before = len(list(await s.scalars(select(LedgerEntry))))

    assert (await api.delete(f"/projects/{project_id}", headers=auth(user_id))).status_code == 204

    async with maker() as s:
        rows = list(await s.scalars(select(LedgerEntry)))
    assert len(rows) > before, "the refunds were added, and nothing was removed"
    assert any(r.kind == "refund" and r.reason == "project_deleted" for r in rows), (
        "the release is recorded as a refund, not achieved by deleting the hold"
    )


async def test_a_project_on_another_channel_cannot_be_deleted(api, user_id, maker):
    from lumina.db.models import Channel, User

    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Theirs", language="en", identity={}))
        await Ledger(s).grant(other.id, Cents(2000))
        await s.commit()
        theirs = other.id

    made = await api.post("/projects", headers=auth(theirs), json={"brief": "not yours"})
    project_id = made.json()["project_id"]

    r = await api.delete(f"/projects/{project_id}", headers=auth(user_id))
    assert r.status_code == 404, "someone else's project is not found, not forbidden"
    assert (await api.get(f"/projects/{project_id}/plan", headers=auth(theirs))).status_code == 200


async def test_a_translation_can_be_corrected_by_hand(api, user_id, clip, hears):
    """A machine translation is a draft.

    Until `SceneEdit.translations` existed there was no way for a person to change one — the
    map was written by the translator and by nothing else — so a Burmese line that came back
    wrong stayed wrong all the way into the burnt-in video, where the only people who could
    see the mistake were the audience.
    """
    hears("Light is fast.", "But it is not instant.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    plan = (
        await api.post(
            "/projects",
            headers=auth(user_id),
            json={
                "brief": "subtitle it",
                "recipe": "subtitle_only",
                "source_asset_id": up["asset_id"],
            },
        )
    ).json()
    scene = plan["scenes"][0]

    # Two tracks in one map, then a correction to one of them.
    await api.patch(
        f"/scenes/{scene['id']}",
        headers=auth(user_id),
        json={"translations": {"my": "မှားနေတယ်", "ja": "日本語"}},
    )
    fixed = await api.patch(
        f"/scenes/{scene['id']}",
        headers=auth(user_id),
        json={"translations": {"my": "ပြင်ပြီးပြီ"}},
    )

    assert fixed.status_code == 200
    got = fixed.json()
    assert got["translations"]["my"] == "ပြင်ပြီးပြီ"
    # Merged, not replaced: fixing Burmese must not delete the Japanese beside it.
    assert got["translations"]["ja"] == "日本語"
    # And the source line is what the translation is checked against, so it does not move.
    assert got["script_line"] == scene["script_line"]


async def test_a_translated_video_burns_in_the_translation(api, user_id, clip, hears, monkeypatch):
    """The captions that reach the video are the ones the creator asked for.

    The stage passed the *target* language where `line_for` expects the *source*, which made the
    two equal on every project — so `line_for` took its "this is not a translation" branch and
    burnt in `script_line`. A creator who asked for Burmese captions, corrected them, and paid
    for the render got the English transcript rendered onto their video instead, and nothing
    upstream of the finished file showed it.
    """
    from lumina.db.models import Scene
    from lumina.execution.stages import line_for

    hears("Light is fast.", "But it is not instant.")
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    plan = (
        await api.post(
            "/projects",
            headers=auth(user_id),
            json={
                "brief": "subtitle it",
                "recipe": "subtitle_only",
                "source_asset_id": up["asset_id"],
            },
        )
    ).json()

    scene = Scene(
        plan_id=uuid.uuid4(),
        index=0,
        prompt="",
        script_line="Light is fast.",
        translations={"my": "အလင်းက မြန်တယ်။"},
        duration_ms=1000,
    )

    # Target as source — the bug — gives back the English.
    assert line_for(scene, "my", "my") == "Light is fast."
    # The real source gives back what was asked for.
    assert line_for(scene, "my", "en") == "အလင်းက မြန်တယ်။"
    assert plan["scenes"], "the lane still plans"


def test_an_asset_is_named_and_saved_rather_than_displayed() -> None:
    """Pressing Download used to navigate the tab to the video instead of saving it.

    `<a download="...">` is ignored unless the link is same-origin, and the app and the API are
    not — so the creator left the product, landed on a bare video URL, and the browser named
    the file after the twelve characters of hash we sent as its filename, with no extension.
    """
    from lumina.api.routers.assets import _disposition

    class Fake:
        mime = "video/mp4"
        sha256 = "5baadf1234567890"

    asset = Fake()
    # Watching it: displayed, but with a name a person could live with.
    assert _disposition(asset, None) == 'inline; filename="lumina-5baadf123456.mp4"'
    # Saving it: an attachment, so the tab stays where it is.
    assert _disposition(asset, "lumina 9x16") == 'attachment; filename="lumina 9x16.mp4"'


def test_a_download_name_cannot_forge_a_header_or_escape_the_folder() -> None:
    """A header value is the wrong place to be clever: a quote or a newline in it splits the
    response, and a slash makes the browser write outside the folder it was given."""
    from lumina.api.routers.assets import _disposition

    class Fake:
        mime = "video/mp4"
        sha256 = "5baadf1234567890"

    got = _disposition(Fake(), '../../etc/passwd"; x\r\nSet-Cookie: a=b')
    #: The characters that would do harm are dropped, not replaced — so the text either side
    #: of a newline runs together, which is ugly and harmless.
    assert got == 'attachment; filename="etcpasswd xSet-Cookie ab.mp4"'
    assert '"' not in got.removeprefix('attachment; filename="').removesuffix('"')
    assert "\r" not in got and "\n" not in got and "/" not in got


async def test_a_name_the_creator_typed_is_never_overwritten(api, user_id, clip, hears):
    """Naming a video used to do nothing.

    The box on a file lane asks what to call it, the answer travelled as the brief, became the
    project's title, and was then overwritten by the plan's — which on a transcribed lane is
    that video's first caption. So a creator who named their video saw a line of their own
    transcript at the top of every screen instead, in whatever language it was spoken in.
    """
    hears("心を燃やせ。", "限界を超えろ。")
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("ds.mp4", clip.read_bytes(), "video/mp4")},
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "ds.mp4",
            "title": "Rengoku edit",
            "recipe": "subtitle_only",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert made.status_code == 201

    listed = (await api.get("/projects", headers=auth(user_id))).json()
    row = next(p for p in listed if p["id"] == made.json()["project_id"])
    assert row["title"] == "Rengoku edit", f"the plan overwrote it: {row['title']!r}"


async def test_a_speakable_language_offers_voices_and_says_why_when_one_is_not_usable(api, user_id):
    """The picker's whole job is answering "how will this sound", so it has to be honest
    about the option it cannot deliver as well as the ones it can."""
    r = await api.get("/projects/voices?language=my", headers=auth(user_id))
    assert r.status_code == 200
    voices = r.json()
    assert voices, "Burmese is speakable here and offered nothing"
    assert all(v["character"] for v in voices), "a voice with no description is unpickable"

    usable = [v for v in voices if not v["unavailable"]]
    assert usable, "every voice was marked unusable"
    assert all(not v["mine"] for v in usable), "the creator's own voice cannot be synthesized yet"
    #: Whether a dub matches the person on screen is the first thing a creator checks.
    assert all(v["gender"] in ("female", "male") for v in usable), usable
    assert {v["gender"] for v in usable} == {"female", "male"}, "both kinds are offered"


async def test_every_voice_the_picker_lists_plays_its_sample(api, user_id, monkeypatch):
    """A voice listed is a voice that can be heard before it is picked. The Free voices were
    listed but missing from what the sample route would play, so their play buttons answered
    404 and stayed silent — the one voice a creator with no credits could choose, unheard."""
    from lumina.api.routers.projects import catalogue
    from lumina.config import get_settings
    from lumina.execution import speak

    monkeypatch.setattr(get_settings(), "edge_tts_enabled", True)
    spoken: list[str] = []

    async def say(text: str, *, language: str, voice: str) -> bytes:
        spoken.append(voice)
        return b"\0\0" * speak.RATE

    #: Nothing reaches Edge or any engine: a second of silence for whoever is asked.
    monkeypatch.setattr(speak, "say", say)
    monkeypatch.setattr(catalogue, "_SAMPLES", {})

    voices = (await api.get("/projects/voices?language=my", headers=auth(user_id))).json()
    free = [v["id"] for v in voices if v["quality"] == "free"]
    assert free, "Edge is on and no Free voice was listed"

    for v in voices:
        if v["unavailable"] or v["mine"]:
            continue
        r = await api.get(f"/projects/voices/{v['id']}/sample", params={"language": "my"})
        assert r.status_code == 200, f"{v['id']} is listed but its sample answered {r.status_code}"
        assert r.headers["content-type"] == "audio/wav"
    assert set(free) <= set(spoken)


def test_the_browser_routes_dub_past_the_storyboard() -> None:
    """`data.ts` decides which screens a lane walks through, and Dub has neither a script nor
    a storyboard: its words are transcribed from the footage and its frames are the footage.

    It shipped without a funnel of its own, fell through to the generating lanes\' default,
    and put 274 transcribed lines on a screen headed "Say it out loud" under a button reading
    "Make the storyboard" — every one of them a beat to rewrite, for a video already made.
    """
    src = (WEB / "data.ts").read_text()
    table = src[src.index("const FUNNELS") : src.index("const DEFAULT_FUNNEL")]
    dub = re.search(r"(?m)^  dub: \[(.*?)\],", table)
    assert dub, "Dub has no funnel and would fall through to the generating lanes' default"

    steps = re.findall(r"\'(\w+)\'", dub.group(1))
    assert "script" not in steps, "a dub has no script to write — it is transcribed"
    assert "board" not in steps, "a dub has no storyboard — the frames are the creator's"
    assert steps[-1] == "deliver" and "captions" in steps, steps


async def test_choosing_a_voice_survives_the_request_that_chose_it(api, user_id, clip, hears):
    """A write that answers with the new value and then rolls back is the worst shape of bug:
    the screen updates, the creator believes it, and the render uses the old value.

    `get_session` hands each endpoint a session it must commit itself. This one flushed, so
    the response carried the chosen voice and the next read carried the previous one.
    """
    hears("Ancient China.", "The sun is shining.")
    with clip.open("rb") as fh:
        up = await api.post(
            "/uploads", headers=auth(user_id), files={"file": ("v.mp4", fh, "video/mp4")}
        )
    created = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            #: Not a translation: the suite runs with no keys, and a dub that also translates
            #: needs an engine. What is under test is the voice write, not the words.
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["project_id"]

    said = await api.put(f"/projects/{project_id}/voice/Kore", headers=auth(user_id))
    assert said.status_code == 200, said.text
    assert said.json()["voice_id"] == "Kore"

    listed = await api.get("/projects", headers=auth(user_id))
    mine = next(p for p in listed.json() if p["id"] == project_id)
    assert mine["voice_id"] == "Kore", "the choice was rolled back after the response was sent"

    cleared = await api.put(f"/projects/{project_id}/voice/-", headers=auth(user_id))
    assert cleared.json()["voice_id"] is None, "the picker cannot deselect"


async def test_a_voice_that_does_not_exist_is_refused(api, user_id, clip, hears):
    """The id is sent by the browser and stored verbatim, so it is worth checking here rather
    than discovering at render time that nothing can say the words."""
    hears("Ancient China.", "The sun is shining.")
    with clip.open("rb") as fh:
        up = await api.post(
            "/uploads", headers=auth(user_id), files={"file": ("v.mp4", fh, "video/mp4")}
        )
    created = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["project_id"]

    bad = await api.put(
        f"/projects/{project_id}/voice/Definitely-Not-A-Voice", headers=auth(user_id)
    )
    assert bad.status_code == 400, bad.text


async def test_a_plan_says_which_lane_it_belongs_to(api, user_id, clip, hears):
    """The editor renders a plan, and it has to know the lane to render it correctly.

    It used to look the lane up in the project *list* — a different request, with a different
    lifetime — and answer "explainer" until that arrived. The Subtitle and Dub editors are the
    same screen with different words and different controls, so on a fresh load a Dub project
    drew the Subtitle one: headed "Subtitles", offering to burn in captions, with no voice
    picker and no way to hear the dub, for as long as a list of every project on the channel
    took to come back. Sending the lane with the plan closes that window.
    """
    hears("Ancient China.", "The sun is shining.")
    with clip.open("rb") as fh:
        up = await api.post(
            "/uploads", headers=auth(user_id), files={"file": ("v.mp4", fh, "video/mp4")}
        )
    created = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["recipe"] == "dub"

    fetched = await api.get(f"/projects/{created.json()['project_id']}/plan", headers=auth(user_id))
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["recipe"] == "dub", "the editor cannot tell which screen to be"


async def _tight_subtitle_project(api, user_id, clip) -> tuple[str, list[dict]]:
    """Three lines on a 3s video: one that silence can fix, one it cannot, one already fine.

    The second is 34 characters — two seconds of English reading — squeezed between the first
    line and the third, so widening reaches both neighbours and still comes up short.
    """
    srt = (
        b"1\n00:00:00,000 --> 00:00:00,300\nTwo words.\n\n"
        b"2\n00:00:01,500 --> 00:00:01,700\nThis line is far too long to read.\n\n"
        b"3\n00:00:01,800 --> 00:00:02,900\nEnd.\n"
    )
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    return made.json()["project_id"], made.json()["scenes"]


async def test_fixing_the_pace_on_timing_only_keeps_every_word(api, user_id, clip, monkeypatch):
    """Timing only widens into silence and never rewrites — not even the line still too fast.

    A creator who picks it has said they would rather keep their wording than have it read
    comfortably, so the model is not asked at all; a line with no room stays tight.
    """
    from lumina.intelligence import translate

    async def no_rewriting(*args, **kwargs):
        raise AssertionError("timing only must not ask for a rewrite")

    monkeypatch.setattr(translate, "condense", no_rewriting)
    project_id, before = await _tight_subtitle_project(api, user_id, clip)

    fixed = await api.post(
        f"/projects/{project_id}/timing", headers=auth(user_id), params={"condense": "false"}
    )
    assert fixed.status_code == 200, fixed.text
    after = fixed.json()["scenes"]

    assert [s["script_line"] for s in after] == [s["script_line"] for s in before]
    assert [s["caption"] for s in after] == [s["caption"] for s in before], "no words changed"
    assert after[0]["duration_ms"] >= 700, "the line with silence after it was widened"
    assert after[1]["duration_ms"] < 2000, "the line with no room is left short, not rewritten"


async def test_fixing_the_pace_rewrites_only_what_widening_could_not_fix(
    api, user_id, clip, monkeypatch
):
    from lumina.intelligence import translate

    asked: list[list[str]] = []

    async def shorter(lines, budgets, *, language):
        asked.append(list(lines))
        return ["Too long." for _ in lines]

    monkeypatch.setattr(translate, "condense", shorter)
    project_id, _ = await _tight_subtitle_project(api, user_id, clip)

    fixed = await api.post(f"/projects/{project_id}/timing", headers=auth(user_id))
    assert fixed.status_code == 200, fixed.text
    after = fixed.json()["scenes"]

    assert asked == [["This line is far too long to read."]], "only the line still too fast"
    assert after[1]["caption"] == "Too long."


async def test_resetting_the_pace_puts_back_the_timings_and_words(api, user_id, clip, monkeypatch):
    from lumina.intelligence import translate

    async def shorter(lines, budgets, *, language):
        return ["Too long." for _ in lines]

    monkeypatch.setattr(translate, "condense", shorter)
    project_id, before = await _tight_subtitle_project(api, user_id, clip)
    assert not (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()[
        "pace_fixed"
    ], "nothing to put back before a fix"

    fixed = await api.post(f"/projects/{project_id}/timing", headers=auth(user_id))
    assert fixed.json()["pace_fixed"]
    #: Twice: the second fix must not make the first one the new "original".
    await api.post(f"/projects/{project_id}/timing", headers=auth(user_id))

    reset = await api.post(f"/projects/{project_id}/timing/reset", headers=auth(user_id))
    assert reset.status_code == 200, reset.text
    after = reset.json()
    shape = ("source_start_ms", "duration_ms", "caption", "script_line")
    assert [[s[k] for k in shape] for s in after["scenes"]] == [
        [s[k] for k in shape] for s in before
    ]
    assert not after["pace_fixed"]

    again = await api.post(f"/projects/{project_id}/timing/reset", headers=auth(user_id))
    assert again.status_code == 409, "nothing left to put back"


async def test_resetting_the_pace_keeps_what_was_changed_by_hand(api, user_id, clip, monkeypatch):
    """A line retyped after the fix is the creator's decision, not the fix's to take back."""
    from lumina.intelligence import translate

    async def shorter(lines, budgets, *, language):
        return ["Too long." for _ in lines]

    monkeypatch.setattr(translate, "condense", shorter)
    project_id, before = await _tight_subtitle_project(api, user_id, clip)
    fixed = (await api.post(f"/projects/{project_id}/timing", headers=auth(user_id))).json()

    edited = await api.patch(
        f"/scenes/{fixed['scenes'][1]['id']}",
        headers=auth(user_id),
        json={"caption": "Mine, by hand."},
    )
    assert edited.status_code == 200, edited.text

    after = (await api.post(f"/projects/{project_id}/timing/reset", headers=auth(user_id))).json()[
        "scenes"
    ]
    assert after[1]["caption"] == "Mine, by hand."
    assert after[1]["duration_ms"] == before[1]["duration_ms"], "its timing still goes back"
    assert after[0]["duration_ms"] == before[0]["duration_ms"]


async def test_the_editor_s_shape_is_kept_with_the_project(api, user_id, clip, hears):
    """Original when the video is new; after that, whatever was picked last."""
    hears("Light is fast.")
    up = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "a", "recipe": "subtitle_only", "source_asset_id": up.json()["asset_id"]},
    )
    project_id = made.json()["project_id"]
    assert made.json()["edit_shape"] is None, "nothing picked yet: the editor opens on original"

    picked = await api.put(f"/projects/{project_id}/shape/9:16", headers=auth(user_id))
    assert picked.status_code == 200, picked.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert plan["edit_shape"] == "9:16"

    wrong = await api.put(f"/projects/{project_id}/shape/5:4", headers=auth(user_id))
    assert wrong.status_code == 400


def test_a_download_is_named_after_the_video_in_any_script() -> None:
    """The title, as written: brackets kept, and a Burmese name whole rather than missing
    its vowels — in `filename*`, since a header cannot carry it as it is."""
    from urllib.parse import unquote

    from lumina.api.routers.assets import _disposition

    class Fake:
        mime = "video/mp4"
        sha256 = "5baadf1234567890"

    assert _disposition(Fake(), "1016-0056(1) 9x16") == (
        'attachment; filename="1016-0056(1) 9x16.mp4"'
    )

    got = _disposition(Fake(), "မြန်မာ 1016")
    got.encode("latin-1")  # a header that cannot be sent is a 500, not a download
    plain, utf8 = got.split("; filename*=UTF-8''")
    assert plain == 'attachment; filename="1016.mp4"'
    assert unquote(utf8) == "မြန်မာ 1016.mp4"


async def test_a_voice_is_previewed_by_a_job_and_the_voice_reuses_it(
    api, user_id, clip, hears, drained, monkeypatch
):
    """Hearing a voice before choosing it is speech for the whole video, so it is a job: asked
    for, the answer is 202 until the track is made — the same job however often it is asked —
    then the audio. A job that failed says why, and the next ask tries again. Voicing the dub
    afterwards in the same voice reuses the track heard rather than speaking it twice."""
    from lumina.domain.jobs import Stage
    from lumina.execution import speak

    spoken: list[str] = []
    broken = {"now": True}

    async def fake_say(text, *, language, voice):
        if broken["now"]:
            raise ValueError("the engine refused it")
        spoken.append(text)
        return hashlib.sha256(text.encode()).digest() * (speak.RATE // 16)

    monkeypatch.setattr(speak, "say", fake_say)
    run = uuid.uuid4().hex[:8]
    hears(f"Heard first {run}.", f"Heard second {run}.")
    up = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("v.mp4", clip.read_bytes(), "video/mp4")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "d",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    project_id = uuid.UUID(made.json()["project_id"])
    await api.put(f"/projects/{project_id}/voice/Kore", headers=auth(user_id))
    preview = f"/projects/{project_id}/dub-preview?voice=Kore"

    asked = await api.get(preview, headers=auth(user_id))
    assert asked.status_code == 202, asked.text
    again = await api.get(preview, headers=auth(user_id))
    assert again.json()["job_id"] == asked.json()["job_id"], "one job for the same lines"

    await drained(project_id, stage=Stage.PREVIEW)
    failed = await api.get(preview, headers=auth(user_id))
    assert failed.status_code == 503, "the job's own sentence, not a wait for ever"
    assert failed.json()["detail"]

    broken["now"] = False
    assert (await api.get(preview, headers=auth(user_id))).status_code == 202, "tried again"
    await drained(project_id, stage=Stage.PREVIEW)
    assert len(spoken) == 2, "spoken by the preview's first job"
    putting = await api.get(preview, headers=auth(user_id))
    assert putting.status_code == 202, "then put together by a job of its own"
    await drained(project_id, stage=Stage.AUDITION)
    heard = await api.get(preview, headers=auth(user_id))
    assert heard.status_code == 200, heard.text
    assert heard.headers["content-type"] == "audio/wav"
    assert len(spoken) == 2

    voiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert voiced.status_code == 200, voiced.text
    assert voiced.json()["voice_state"] == "ready"
    assert len(spoken) == 2, "the track heard is the track used"


async def test_keeping_the_voiceless_sound_on_an_older_dub_makes_it_then(api, user_id, clip, hears):
    """A dub voiced before its upload's voices could be taken out has no voiceless copy; the
    copy is made with the voice, so choosing to keep it would otherwise wait for a voice made
    again. Chosen, it is queued for the asr pool there and then — once, for that upload."""
    from lumina.db.base import sessionmaker_for
    from lumina.domain.assets import BACKGROUND

    run = uuid.uuid4().hex[:8]
    hears(f"Keep the music {run}.")
    up = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("v.mp4", clip.read_bytes(), "video/mp4")}
    )
    #: The clip's bytes are every test's, so its row is shared: whatever an earlier run made
    #: for it is taken off, and this one starts as a dub voiced before there was a copy.
    async with sessionmaker_for()() as session:
        upload = await session.get(Asset, uuid.UUID(up.json()["asset_id"]))
        assert upload is not None
        upload.provenance = {k: v for k, v in upload.provenance.items() if k != BACKGROUND}
        await session.commit()
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]
    assert made.json()["backgrounds"] == {}
    assert made.json()["separates"] is False, "no model set up in tests: not offered"

    for _ in range(2):
        chose = await api.put(
            f"/projects/{project_id}/dub-audio",
            headers=auth(user_id),
            json={"original": "background"},
        )
        assert chose.status_code == 200, chose.text
        assert chose.json()["dub_audio"]["original"] == "background"

    jobs = (await api.get(f"/jobs?project_id={project_id}", headers=auth(user_id))).json()
    queued = [j for j in jobs if j["stage"] == "separate"]
    assert len(queued) == 1, "chosen twice, made once"


async def test_a_dub_keeps_its_words_unless_asked_to_shorten_the_long_ones(
    api, user_id, clip, hears, monkeypatch
):
    """Generating the voice says the lines as the creator wrote them, a long one running on;
    only with "Shorten lines too long to say" on are they rewritten to fit — and then kept
    for "Reset pace"."""
    from lumina.execution import speak
    from lumina.intelligence import translate

    async def long_say(text, *, language, voice):
        #: Eight seconds a line, whatever it says: longer than any line's room in the clip.
        return hashlib.sha256(text.encode()).digest() * (speak.RATE * speak.WIDTH * 8 // 32)

    asked: list[list[str]] = []

    async def shorter(lines, budgets, *, language):
        asked.append(list(lines))
        return [line[: max(1, len(line) // 2)] for line in lines]

    monkeypatch.setattr(speak, "say", long_say)
    monkeypatch.setattr(translate, "condense", shorter)
    run = uuid.uuid4().hex[:8]
    hears(f"The first thing he said {run}.", f"And the second thing {run}.")
    up = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("v.mp4", clip.read_bytes(), "video/mp4")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]
    await api.put(f"/projects/{project_id}/voice/Kore", headers=auth(user_id))
    before = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()

    voiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert voiced.json()["voice_state"] == "ready"
    assert asked == [], "shortened without being asked"
    assert [s["translations"] for s in voiced.json()["scenes"]] == [
        s["translations"] for s in before["scenes"]
    ]
    assert voiced.json()["pace_fixed"] is False
    #: Kept as written, they cannot be said whole in a three-second clip: listed, to be fixed.
    first, second = voiced.json()["scenes"]
    assert voiced.json()["voice_cut_lines"] == [first["id"], second["id"]]
    #: With the time each needs: eight seconds of speech, at the dub's 1.5x.
    needs = round(8000 / 1.5)
    assert voiced.json()["voice_cut_needs"] == {first["id"]: needs, second["id"]: needs}
    #: One reworded is dealt with and no longer listed — the other still is, though the voice
    #: is now out of date.
    reworded = await api.patch(
        f"/scenes/{first['id']}", headers=auth(user_id), json={"caption": f"Shorter {run}."}
    )
    assert reworded.status_code == 200, reworded.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert plan["voice_state"] == "stale"
    assert plan["voice_cut_lines"] == [second["id"]]
    voiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))

    turned_on = await api.put(
        f"/projects/{project_id}/dub-audio", headers=auth(user_id), json={"fit_lines": True}
    )
    assert turned_on.json()["dub_audio"]["fit_lines"] is True
    again = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert asked, "asked to shorten, and nothing was"
    assert again.json()["pace_fixed"] is True, "the words it replaced are kept for Reset pace"


async def test_a_dub_is_voiced_when_asked_and_knows_when_its_voice_is_out_of_date(
    api, maker, user_id, clip, hears, monkeypatch
):
    """Captions first, then "Generate voice", then the export — which needs that voice, and
    needs it to say what the subtitles say now."""
    from lumina.db.models import Project
    from lumina.execution import speak

    spoken: list[str] = []
    #: How far the voice phase said it had got, read from beside it as each line is spoken.
    counted: list[dict | None] = []

    async def fake_say(text, *, language, voice):
        async with maker() as s:
            phases = await s.scalar(select(Project.phases).where(Project.id == project_id))
            counted.append((phases or {}).get("voice", {}).get("said"))
        spoken.append(text)
        #: Audio that depends on the words, as speech does. Stored audio is deduplicated by its
        #: bytes, so a constant here would land on an earlier run's line and its key.
        said = hashlib.sha256(text.encode()).digest()
        return said * (speak.RATE // 16)

    monkeypatch.setattr(speak, "say", fake_say)

    #: Lines no earlier run has said: a dub already made is reused, not spoken again — which
    #: is the cache working, and would hide whether this run spoke anything at all.
    run = uuid.uuid4().hex[:8]
    hears(f"Ancient China {run}.", f"The sun is shining {run}.")
    up = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("v.mp4", clip.read_bytes(), "video/mp4")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]
    assert made.json()["voice_state"] == "none"

    early = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert early.status_code == 409, "no voice picked, nothing to say it in"

    await api.put(f"/projects/{project_id}/voice/Kore", headers=auth(user_id))
    refused = await api.post(
        f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["original"]}
    )
    assert refused.status_code == 409, "an export without the voice ships the original audio"

    voiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert voiced.status_code == 200, voiced.text
    plan = voiced.json()
    assert plan["voice_state"] == "ready"
    assert len({s["vo_asset_id"] for s in plan["scenes"]}) == 1, "one track for the upload"
    assert sorted(spoken) == sorted([f"Ancient China {run}.", f"The sun is shining {run}."])
    #: Told as it went — none spoken of two when the first was asked for — and not left on
    #: the record once the step was done.
    assert counted[0] == {"done": 0, "of": 2}, counted
    #: Three jobs: the upload's voices taken out of its sound by the asr pool (nothing to do
    #: here: no model in tests), the lines spoken by the light pool, the track put together by
    #: the render pool — whose worker is the only one that runs `voice`.
    record = (await api.get(f"/projects/{project_id}", headers=auth(user_id))).json()
    assert record["phases"]["voice"]["done"] is None
    steps = record["phases"]["voice"]["steps"]
    assert [(s["stage"], s["state"]) for s in steps] == [
        ("separate", "done"),
        ("speak", "done"),
        ("voice", "done"),
    ]

    #: Moved, not reworded: out of date in where its lines sit, with nothing to speak — so
    #: the editor can put it right by itself, for no quota.
    first = plan["scenes"][0]
    retimed = await api.patch(
        f"/scenes/{first['id']}",
        headers=auth(user_id),
        json={"duration_ms": first["duration_ms"] + 300},
    )
    assert retimed.status_code == 200, retimed.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert (plan["voice_state"], plan["voice_unspoken"]) == ("stale", 0)
    assert plan["voice_unspoken_lines"] == [], "a moved line is not one to speak"
    replaced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert replaced.json()["voice_state"] == "ready"
    assert len(spoken) == 2, "moving a line spoke it again"

    edited = await api.patch(
        f"/scenes/{plan['scenes'][0]['id']}",
        headers=auth(user_id),
        json={"caption": f"Old China {run}."},
    )
    assert edited.status_code == 200, edited.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert plan["voice_state"] == "stale", "the voice still says the old line"
    assert plan["voice_unspoken"] == 1, "one line reworded, one line to speak"
    #: Which one, so the editor can name it rather than only count it.
    assert plan["voice_unspoken_lines"] == [plan["scenes"][0]["id"]]
    stale = await api.post(
        f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["original"]}
    )
    assert stale.status_code == 409

    again = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert again.json()["voice_state"] == "ready"
    #: Only the corrected line is spoken again; the other one's speech is reused.
    assert spoken[2:] == [f"Old China {run}."], spoken[2:]

    #: A faster voice is the same speech placed again: out of date, nothing to speak.
    spoken_before = len(spoken)
    faster = await api.put(
        f"/projects/{project_id}/dub-audio", headers=auth(user_id), json={"speed": 1.25}
    )
    assert (faster.json()["voice_state"], faster.json()["voice_unspoken"]) == ("stale", 0)
    again = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert again.json()["voice_state"] == "ready"
    assert len(spoken) == spoken_before, "changing the pace spoke lines again"

    #: Louder is the same: placed again, nothing spoken.
    louder = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={"speed": 1.25, "voice_volume": 1.5},
    )
    assert (louder.json()["voice_state"], louder.json()["voice_unspoken"]) == ("stale", 0)
    again = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert again.json()["voice_state"] == "ready"
    assert len(spoken) == spoken_before, "changing the voice's volume spoke lines again"

    shipped = await api.post(
        f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["original"]}
    )
    assert shipped.status_code == 200, shipped.text


async def test_how_a_dub_sits_over_the_original_is_kept_with_the_project(api, user_id, clip, hears):
    hears("Ancient China.")
    up = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("v.mp4", clip.read_bytes(), "video/mp4")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "dub it",
            "recipe": "dub",
            "language": "my",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]
    assert made.json()["dub_audio"] == {
        #: Left as it is unless the creator chooses otherwise.
        "original": "kept",
        "fade": True,
        "volume": 1.0,
        #: A dub's voice starts at the pace its translated lines fit (`voice_speed`).
        "speed": 1.5,
        "voice_volume": 1.0,
        #: The creator's words spoken as written unless they ask for long ones shortened.
        "fit_lines": False,
        "music": None,
        "voiceovers": [],
        "under_voiceover": 0.2,
    }

    set_ = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={
            "original": "off",
            "fade": False,
            "volume": 1.5,
            "speed": 1.25,
            "voice_volume": 0.8,
        },
    )
    assert set_.status_code == 200, set_.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert plan["dub_audio"] == {
        "original": "off",
        "fade": False,
        "volume": 1.5,
        "speed": 1.25,
        "voice_volume": 0.8,
        "fit_lines": False,
        "music": None,
        "voiceovers": [],
        "under_voiceover": 0.2,
    }

    #: Music has to be a sound file: the upload this project was made from is a video.
    not_music = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={"music": {"asset_id": up.json()["asset_id"]}},
    )
    assert not_music.status_code == 400, not_music.text
    #: And so does a voice-over.
    not_voice = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={"voiceovers": [{"id": "v", "asset_id": up.json()["asset_id"], "at_ms": 0}]},
    )
    assert not_voice.status_code == 400, not_voice.text

    loud = await api.put(
        f"/projects/{project_id}/dub-audio", headers=auth(user_id), json={"volume": 3}
    )
    assert loud.status_code == 422, "past twice as loud is distortion, not a setting"

    quick = await api.put(
        f"/projects/{project_id}/dub-audio", headers=auth(user_id), json={"speed": 10}
    )
    assert quick.status_code == 200, "any pace up to 10x is taken"
    too_quick = await api.put(
        f"/projects/{project_id}/dub-audio", headers=auth(user_id), json={"speed": 11}
    )
    assert too_quick.status_code == 422

    wrong = await api.put(
        f"/projects/{project_id}/dub-audio", headers=auth(user_id), json={"original": "loud"}
    )
    assert wrong.status_code == 422


async def test_shift_all_can_be_reset_exactly_even_past_the_start(api, user_id, clip):
    """Shifting earlier than the video starts stops the first line at 0:00, so taking the shift
    back by its total would land that line in the wrong place. Reset puts every line back
    where it was — except one retimed by hand since, which stays where the creator put it."""
    srt = b"1\n00:00:00,100 --> 00:00:01,000\nFirst.\n\n2\n00:00:01,200 --> 00:00:02,000\nSecond.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    project_id, plan_id = made.json()["project_id"], made.json()["id"]

    async def starts() -> tuple[list[int], int]:
        plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
        return [s["source_start_ms"] for s in plan["scenes"]], plan["shifted_ms"]

    assert await starts() == ([100, 1200], 0)
    await api.post(f"/scenes/plan/{plan_id}/shift?by_ms=-500", headers=auth(user_id))
    await api.post(f"/scenes/plan/{plan_id}/shift?by_ms=100", headers=auth(user_id))
    assert await starts() == ([100, 800], -400), "the first line stopped at 0:00, then moved on"

    reset = await api.post(f"/scenes/plan/{plan_id}/shift/reset", headers=auth(user_id))
    assert reset.status_code == 200, reset.text
    assert await starts() == ([100, 1200], 0), "not where they were before the shifts"

    #: Shifted again, then one line moved by hand: reset leaves that one where it was put.
    await api.post(f"/scenes/plan/{plan_id}/shift?by_ms=500", headers=auth(user_id))
    second = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    await api.patch(
        f"/scenes/{second['scenes'][1]['id']}",
        headers=auth(user_id),
        json={"source_start_ms": 2500},
    )
    await api.post(f"/scenes/plan/{plan_id}/shift/reset", headers=auth(user_id))
    assert await starts() == ([100, 2500], 0)


async def test_one_row_shows_a_long_line_in_pieces_in_the_file_and_the_preview(api, user_id, clip):
    """On one row, a line too long for it is shown in pieces, each while its own words are
    said. The preview's row is the caption box at its size; the file's is the reading norm,
    since a player draws it at its own — so the box's pieces are shorter and more of them."""
    said = "We were going to drive into town together, but the car would not start this morning."
    srt = f"1\n00:00:00,100 --> 00:00:02,900\n{said}\n".encode()
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "title": "Into town",
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]

    whole = await api.get(f"/projects/{project_id}/subtitles?format=txt", headers=auth(user_id))
    assert whole.text == f"{said}\n", "two rows, as it always was: one subtitle"

    rows = await api.get(
        f"/projects/{project_id}/subtitles?format=srt&rows=1", headers=auth(user_id)
    )
    assert rows.status_code == 200, rows.text
    cues = [c.split("\n") for c in rows.text.strip().split("\n\n")]
    assert len(cues) == 2
    assert cues[0][1].startswith("00:00:00,100 --> ") and cues[1][1].endswith("--> 00:00:02,900")
    assert cues[0][1].split(" --> ")[1] == cues[1][1].split(" --> ")[0], "back to back"
    assert f"{cues[0][2]} {cues[1][2]}" == said
    assert cues[0][2] == "We were going to drive into town together,"

    two = await api.get(f"/projects/{project_id}/caption-layout", headers=auth(user_id))
    ((line),) = two.json()["lines"].values()
    assert line["pieces"] == []
    one = await api.get(
        f"/projects/{project_id}/caption-layout", headers=auth(user_id), params={"rows": 1}
    )
    ((line),) = one.json()["lines"].values()
    pieces = line["pieces"]
    assert len(pieces) > len(cues), "a 9:16 box holds less than a player's row"
    assert (pieces[0]["start"], pieces[-1]["end"]) == (0, 1)
    assert all(a["end"] == b["start"] for a, b in pairwise(pieces)), "back to back"
    assert pieces[0]["units"][0] == "We" and pieces[0]["at"][0] == 0
    assert pieces[-1]["units"][-1] == "morning."
    assert [u for p in pieces for u in p["units"]] == said.split(" ")
    #: A wider box holds more on a row, so fewer pieces.
    wide = await api.get(
        f"/projects/{project_id}/caption-layout",
        headers=auth(user_id),
        params={"rows": 1, "aspect": "16:9"},
    )
    ((line),) = wide.json()["lines"].values()
    assert len(line["pieces"]) < len(pieces)


async def test_subtitles_download_timed_to_the_edited_video(api, user_id, clip):
    """The file goes next to the exported video, so it is timed to the *finished* video: a
    line straddling a cut keeps the half that remains, moved to where it now plays."""
    srt = b"1\n00:00:00,100 --> 00:00:01,000\nFirst.\n\n2\n00:00:01,200 --> 00:00:02,000\nSecond.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "title": "My video",
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    project_id = made.json()["project_id"]
    asset_id = video.json()["asset_id"]
    #: Keep 0 to 1.1s and 1.5 to 3s: the second line loses its first 0.3s and moves 0.4s earlier.
    edited = await api.put(
        f"/projects/{project_id}/sequence",
        headers=auth(user_id),
        json={
            "clips": [
                {"id": "a", "asset_id": asset_id, "in_ms": 0, "out_ms": 1100},
                {"id": "b", "asset_id": asset_id, "in_ms": 1500, "out_ms": 3000},
            ]
        },
    )
    assert edited.status_code == 200, edited.text

    got = await api.get(f"/projects/{project_id}/subtitles?format=srt", headers=auth(user_id))
    assert got.status_code == 200, got.text
    assert got.text == (
        "1\n00:00:00,100 --> 00:00:01,000\nFirst.\n\n2\n00:00:01,100 --> 00:00:01,600\nSecond.\n"
    )
    assert 'filename="My video en.srt"' in got.headers["content-disposition"]

    vtt = await api.get(f"/projects/{project_id}/subtitles?format=vtt", headers=auth(user_id))
    assert vtt.text.startswith("WEBVTT\n\n00:00:00.100 --> 00:00:01.000\nFirst.\n")
    txt = await api.get(f"/projects/{project_id}/subtitles?format=txt", headers=auth(user_id))
    assert txt.text == "First.\nSecond.\n"

    wrong = await api.get(f"/projects/{project_id}/subtitles?language=xx", headers=auth(user_id))
    assert wrong.status_code == 400


async def _subtitled(api, user_id, clip) -> str:
    """A one-line English subtitle project, for the tracks tests below."""
    srt = b"1\n00:00:00,100 --> 00:00:00,900\nOnly line.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    return made.json()["project_id"]


async def test_typed_words_are_spoken_as_a_voice_over_and_shown_while_heard(
    api, maker, user_id, clip, monkeypatch
):
    """The creator's commentary, typed: spoken in the voice and pace picked, put on the mix
    where they asked, charged on what was said — and its words on the picture as a text layer
    that follows the piece, whatever the editor sends."""
    from lumina.execution import speak
    from lumina.intelligence.pricing import voice_price

    async def lines(texts, *, language, voice, on_said=None):
        return [b"\0\0" * speak.RATE for _ in texts]  # each sentence one second

    monkeypatch.setattr(speak, "lines", lines)
    project_id = await _subtitled(api, user_id, clip)
    language = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()[
        "language"
    ]
    voice = (
        await api.get("/projects/voices", params={"language": language}, headers=auth(user_id))
    ).json()[0]["id"]

    async def available() -> int:
        async with maker() as s:
            return int((await Ledger(s).balance(user_id))[0])

    async def texts() -> list[dict]:
        listed = (await api.get("/projects", headers=auth(user_id))).json()
        return next(p for p in listed if p["id"] == project_id)["texts"]["layers"]

    before = await available()
    said = await api.post(
        f"/projects/{project_id}/voiceovers/say",
        headers=auth(user_id),
        json={"at_ms": 500, "text": "Watch her face. She knows.", "voice": voice},
    )
    assert said.status_code == 200, said.text
    [piece] = said.json()["dub_audio"]["voiceovers"]
    #: Two sentences of a second each, a quarter second between.
    assert piece["duration_ms"] == 2250 and piece["at_ms"] == 500
    assert piece["text"] == "Watch her face. She knows." and piece["show_text"] is True
    assert before - await available() == int(voice_price(2250, voice))
    audio = await api.get(f"/assets/{piece['asset_id']}", headers=auth(user_id))
    assert audio.content.startswith(b"RIFF")

    [layer] = await texts()
    assert layer["voiceover"] == piece["id"]
    assert (layer["text"], layer["start_ms"], layer["end_ms"]) == (piece["text"], 500, 2750)

    #: Frozen, it is heard in a hold that takes none of the video's time: its words end at its
    #: moment, on the frame the picture holds. The words sent are not the sound's, and lose.
    frozen = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={"voiceovers": [{**piece, "freeze": True, "text": "Something else"}]},
    )
    assert frozen.status_code == 200, frozen.text
    assert frozen.json()["dub_audio"]["voiceovers"][0]["text"] == "Watch her face. She knows."
    [layer] = await texts()
    assert (layer["start_ms"], layer["end_ms"]) == (380, 500)

    #: A list sent before the piece was spoken does not take its words away; one that restyles
    #: the layer keeps the style, but not other words or another time.
    stale = await api.put(
        f"/projects/{project_id}/texts", headers=auth(user_id), json={"layers": []}
    )
    assert [x["voiceover"] for x in stale.json()["texts"]["layers"]] == [piece["id"]]
    restyled = await api.put(
        f"/projects/{project_id}/texts",
        headers=auth(user_id),
        json={"layers": [{**layer, "style": "paper", "text": "Other", "start_ms": 0}]},
    )
    [layer] = restyled.json()["texts"]["layers"]
    assert (layer["style"], layer["text"], layer["start_ms"]) == ("paper", piece["text"], 380)

    #: Said again in other words: the same piece, at the same moment, with a new sound.
    again = await api.post(
        f"/projects/{project_id}/voiceovers/say",
        headers=auth(user_id),
        json={"id": piece["id"], "at_ms": 9000, "text": "Look.", "voice": voice, "freeze": True},
    )
    [redone] = again.json()["dub_audio"]["voiceovers"]
    assert (redone["id"], redone["at_ms"], redone["text"]) == (piece["id"], 500, "Look.")
    assert redone["asset_id"] != piece["asset_id"] and redone["duration_ms"] == 1000
    [layer] = await texts()
    assert (layer["text"], layer["style"]) == ("Look.", "paper")

    #: Its words hidden: the layer goes.
    hidden = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={"voiceovers": [{**redone, "show_text": False}]},
    )
    assert hidden.status_code == 200, hidden.text
    assert await texts() == []

    #: A voice this account may not use is refused before anything is said or charged.
    left = await available()
    other = await api.post(
        f"/projects/{project_id}/voiceovers/say",
        headers=auth(user_id),
        json={"text": "Hello.", "voice": "house:m1"},
    )
    assert other.status_code == 400 and await available() == left


def _fake_translator(monkeypatch) -> dict[str, int]:
    from lumina.intelligence import translate

    calls = {"n": 0}

    class Fake:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            calls["n"] += 1
            return [f"[{target}] {line}" for line in lines]

    monkeypatch.setattr(translate, "translator", Fake)
    return calls


async def test_setting_the_tracks_translates_new_ones_and_keeps_their_order(
    api, user_id, clip, monkeypatch
):
    """The whole list in one request: what used to be a remove and an add that raced, and
    left three languages on a video whose subtitle language was switched twice."""
    calls = _fake_translator(monkeypatch)
    project_id = await _subtitled(api, user_id, clip)

    put = await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["en", "th"]}
    )
    assert put.status_code == 200, put.text
    assert calls["n"] == 1, "only the new language is translated"
    assert put.json()["caption_languages"] == ["en", "th"]
    assert put.json()["scenes"][0]["translations"]["th"] == "[th] Only line."

    # Reordered: Thai becomes the main caption, and nothing is translated again.
    put = await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["th", "en"]}
    )
    assert put.status_code == 200, put.text
    assert put.json()["caption_languages"] == ["th", "en"]
    assert calls["n"] == 1


async def test_a_joined_video_is_captioned_in_every_language_after_the_first_ends(
    api, user_id, clip, tmp_path, monkeypatch
):
    """Joining onto a translated video used to fail outright: its new lines had no
    translations yet to add to. Now they get every caption language, not only the main one,
    and they are shown once the first video has finished, not over it."""
    from lumina.execution.compose import ffmpeg

    _fake_translator(monkeypatch)

    async def upload(name: str, data: bytes, mime: str) -> str:
        r = await api.post("/uploads", headers=auth(user_id), files={"file": (name, data, mime)})
        assert r.status_code == 201, r.text
        return r.json()["asset_id"]

    first = await upload("a.mp4", clip.read_bytes(), "video/mp4")
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "language": "my",
            "source_language": "zh",
            "source_asset_id": first,
            "transcript_asset_id": await upload(
                "a.srt", "1\n00:00:00,100 --> 00:00:00,900\n大家好。\n".encode(), ""
            ),
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]
    tracks = await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["my", "en"]}
    )
    assert tracks.status_code == 200, tracks.text

    #: A different video: the same bytes would be the same upload, and its lines would be
    #: placed in both clips.
    other = tmp_path / "second.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(other),
    )  # fmt: skip
    joined = await api.post(
        f"/projects/{project_id}/clips",
        headers=auth(user_id),
        json={
            "asset_id": await upload("b.mp4", other.read_bytes(), "video/mp4"),
            "transcript_asset_id": await upload(
                "b.srt", "1\n00:00:00,500 --> 00:00:01,500\n谢谢观看。\n".encode(), ""
            ),
        },
    )
    assert joined.status_code == 200, joined.text

    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    new = next(s for s in plan["scenes"] if s["script_line"] == "谢谢观看。")
    assert new["translations"] == {"my": "[my] 谢谢观看。", "en": "[en] 谢谢观看。"}

    first_clip = joined.json()["clips"][0]
    ends_ms = first_clip["out_ms"] - first_clip["in_ms"]
    srt = await api.get(
        f"/projects/{project_id}/subtitles?language=en&format=srt", headers=auth(user_id)
    )
    cue = next(c for c in srt.text.strip().split("\n\n") if "[en] 谢谢观看。" in c)
    start = re.search(r"(\d\d):(\d\d):(\d\d),(\d\d\d) -->", cue)
    assert start is not None, cue
    h, m, s, ms = (int(x) for x in start.groups())
    assert ((h * 60 + m) * 60 + s) * 1000 + ms == ends_ms + 500


#: "Let me tell you: though he meddles, there's one good thing", in Burmese.
_SENTENCE = "ပြောပြမယ်၊ သူက စည်းကမ်းကြီးပေမဲ့ ကောင်းတာတစ်ခုရှိတယ်"


async def test_pieces_of_a_sentence_heard_as_lines_become_one_subtitle(
    api, user_id, clip, hears, monkeypatch
):
    """Whisper cuts Chinese at every clause; the translator joins the pieces of a sentence,
    and the plan keeps one scene for them — its words all, its time from the first's start to
    the last's end — numbered in order with the rest."""
    from lumina.intelligence import translate

    asked: dict[str, object] = {}

    class Joining:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **timing):
            asked.update(timing)
            return [_SENTENCE, "", "", "[my] 他来了"]

    monkeypatch.setattr(translate, "translator", Joining)
    hears("我跟你说", "他虽然管得宽", "但有一点好", "他来了")
    up = await _upload(api, user_id, clip)
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "s",
            "recipe": "subtitle_only",
            "language": "my",
            "source_language": "zh",
            "source_asset_id": up["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()

    windows = asked["windows"]
    assert isinstance(windows, list) and len(windows) == 4, "each line with its place"
    scenes = sorted(plan["scenes"], key=lambda s: s["index"])
    assert [(s["index"], s["script_line"], s["translations"]) for s in scenes] == [
        (0, "我跟你说 他虽然管得宽 但有一点好", {"my": _SENTENCE}),
        (1, "他来了", {"my": "[my] 他来了"}),
    ]
    first, last = scenes
    assert first["source_start_ms"] == windows[0][0]
    assert first["source_start_ms"] + first["duration_ms"] == windows[2][1]
    assert last["source_start_ms"] == windows[3][0]


async def test_lines_read_from_a_subtitle_file_are_never_joined(api, user_id, clip, monkeypatch):
    """Someone chose where a subtitle file's lines break."""
    calls = _fake_translator(monkeypatch)
    from lumina.intelligence import translate

    seen: dict[str, object] = {}
    fake = translate.translator

    class Recording:
        name = "fake"

        async def translate(self, lines, **kw):
            seen.update(kw)
            return await fake().translate(lines, **kw)

    monkeypatch.setattr(translate, "translator", Recording)
    r = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={
            "file": (
                "a.srt",
                (
                    "1\n00:00:00,100 --> 00:00:00,900\n我跟你说\n\n"
                    "2\n00:00:00,950 --> 00:00:01,800\n他虽然管得宽\n"
                ).encode(),
                "",
            )
        },
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "language": "my",
            "source_language": "zh",
            "source_asset_id": r.json()["asset_id"],
            "transcript_asset_id": srt.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    assert calls["n"] == 1
    assert seen.get("windows") is None
    plan = (
        await api.get(f"/projects/{made.json()['project_id']}/plan", headers=auth(user_id))
    ).json()
    assert len(plan["scenes"]) == 2


async def test_joining_answers_at_once_and_one_join_runs_at_a_time(
    api, user_id, clip, tmp_path, drained
):
    """The raw contract, with a client that does not wait: 202 and the join phase's steps, a
    second join refused while the first runs (it would supersede it, and that video would
    never arrive), and the clip on the end of the edit once the steps have run."""
    from lumina.execution.compose import ffmpeg

    async def upload(name: str, data: bytes, mime: str) -> str:
        r = await api.post("/uploads", headers=auth(user_id), files={"file": (name, data, mime)})
        assert r.status_code == 201, r.text
        return r.json()["asset_id"]

    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "language": "en",
            "source_asset_id": await upload("a.mp4", clip.read_bytes(), "video/mp4"),
            "transcript_asset_id": await upload(
                "a.srt", b"1\n00:00:00,100 --> 00:00:00,900\nHello.\n", ""
            ),
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]

    other = tmp_path / "second.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(other),
    )  # fmt: skip
    body = {
        "asset_id": await upload("b.mp4", other.read_bytes(), "video/mp4"),
        "transcript_asset_id": await upload(
            "b.srt", b"1\n00:00:00,500 --> 00:00:01,500\nThanks for watching.\n", ""
        ),
    }
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=auth(user_id)
    ) as raw:
        started = await raw.post(f"/projects/{project_id}/clips", json=body)
        assert started.status_code == 202, started.text
        joining = started.json()["phases"]["join"]
        assert joining["status"] == "running"
        assert [s["stage"] for s in joining["steps"]] == [
            "audio",
            "transcribe",
            "plan",
            "translate",
        ]

        again = await raw.post(f"/projects/{project_id}/clips", json=body)
        assert again.status_code == 409, "a second join waits for the first"

        record = await drained(uuid.UUID(project_id), "join")
        assert record is not None and record["status"] == "ready"
        clips = (await raw.get(f"/projects/{project_id}/sequence")).json()["clips"]
        assert len(clips) == 2 and clips[1]["asset_id"] == body["asset_id"]
        plan = (await raw.get(f"/projects/{project_id}/plan")).json()
        assert "Thanks for watching." in [s["script_line"] for s in plan["scenes"]]


async def test_a_joined_video_is_heard_as_the_first_was_and_keeps_its_word_timings(
    api, user_id, clip, tmp_path, monkeypatch
):
    """A project made with "Detect it for me" stores what was detected — Chinese — and the
    joined video was then heard as Chinese, which the pack sends to Whisper: no word timings,
    looser edges, and different words from the Gemini that heard the first video. Now it is
    heard as "auto" too, and its words are kept as the first video's are."""
    from lumina.execution import stages
    from lumina.execution.compose import ffmpeg

    _fake_translator(monkeypatch)
    real = stages.transcribe
    asked: list[str] = []

    async def heard(ctx, payload):  # type: ignore[no-untyped-def]
        if payload.get("transcript_asset_id"):
            return await real(ctx, payload)
        asked.append(payload["language"])
        words = [["谢谢", 500, 900], ["观看", 900, 1500]]
        line = {"text": "谢谢观看。", "start_ms": 500, "duration_ms": 1000, "words": words}
        return {"lines": [line]}

    monkeypatch.setattr(stages, "transcribe", heard)

    async def upload(name: str, data: bytes, mime: str) -> str:
        r = await api.post("/uploads", headers=auth(user_id), files={"file": (name, data, mime)})
        assert r.status_code == 201, r.text
        return r.json()["asset_id"]

    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "language": "my",
            "source_language": "auto",
            "source_asset_id": await upload("a.mp4", clip.read_bytes(), "video/mp4"),
            "transcript_asset_id": await upload(
                "a.srt", "1\n00:00:00,100 --> 00:00:00,900\n大家好。我们去市场。\n".encode(), ""
            ),
        },
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]

    other = tmp_path / "second.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=660:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(other),
    )  # fmt: skip
    joined = await api.post(
        f"/projects/{project_id}/clips",
        headers=auth(user_id),
        json={"asset_id": await upload("b.mp4", other.read_bytes(), "video/mp4")},
    )
    assert joined.status_code == 200, joined.text
    assert asked == ["auto"]

    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    new = next(s for s in plan["scenes"] if s["script_line"] == "谢谢观看。")
    assert [w[0] for w in new["words"]] == ["谢谢", "观看"]


async def test_a_video_joined_again_after_a_failed_join_has_its_lines_once(
    api, user_id, clip, tmp_path, monkeypatch
):
    """A join whose translating failed had already laid the video's lines; adding the video
    again laid them a second time. Every caption then sat on its twin, and the export's
    captions drifted later with each pair until the last ones fell off the end."""
    from lumina.execution.compose import ffmpeg
    from lumina.intelligence import translate

    _fake_translator(monkeypatch)
    project_id = await _subtitled(api, user_id, clip)
    shown = await api.post(f"/projects/{project_id}/tracks/th", headers=auth(user_id))
    assert shown.status_code == 200, shown.text

    other = tmp_path / "second.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=550:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(other),
    )  # fmt: skip
    video = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("b.mp4", other.read_bytes(), "video/mp4")},
    )
    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("b.srt", b"1\n00:00:00,100 --> 00:00:00,900\nJoined line.\n", "")},
    )
    body = {"asset_id": video.json()["asset_id"], "transcript_asset_id": srt.json()["asset_id"]}

    class Broken:
        name = "broken"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            raise translate.TranslationUnavailableError("The translation came back short.")

    monkeypatch.setattr(translate, "translator", Broken)
    failed = await api.post(f"/projects/{project_id}/clips", headers=auth(user_id), json=body)
    assert failed.status_code == 422, failed.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert "Joined line." not in [s["script_line"] for s in plan["scenes"]], (
        "no lines left behind for a video that never joined the edit"
    )

    _fake_translator(monkeypatch)
    joined = await api.post(f"/projects/{project_id}/clips", headers=auth(user_id), json=body)
    assert joined.status_code == 200, joined.text

    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    lines = [s for s in plan["scenes"] if s["script_line"] == "Joined line."]
    assert len(lines) == 1, "the video's line once, not once per attempt"
    assert lines[0]["translations"].get("th"), "and translated by the join that worked"


async def test_a_failed_join_tried_again_lays_its_lines_and_adds_the_video(
    api, user_id, clip, tmp_path, monkeypatch, drained
):
    """Its lines came off the plan when it failed; trying the failed step again carries on from
    there, so that step lays them again before translating, and the video joins the edit."""
    from lumina.execution.compose import ffmpeg
    from lumina.intelligence import translate

    _fake_translator(monkeypatch)
    project_id = await _subtitled(api, user_id, clip)
    shown = await api.post(f"/projects/{project_id}/tracks/th", headers=auth(user_id))
    assert shown.status_code == 200, shown.text

    other = tmp_path / "third.mp4"
    await ffmpeg.run(
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=770:duration=2",
        "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(other),
    )  # fmt: skip
    video = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("c.mp4", other.read_bytes(), "video/mp4")},
    )
    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("c.srt", b"1\n00:00:00,100 --> 00:00:00,900\nRetried line.\n", "")},
    )
    body = {"asset_id": video.json()["asset_id"], "transcript_asset_id": srt.json()["asset_id"]}

    class Broken:
        name = "broken"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            raise translate.TranslationUnavailableError("The translation came back short.")

    monkeypatch.setattr(translate, "translator", Broken)
    failed = await api.post(f"/projects/{project_id}/clips", headers=auth(user_id), json=body)
    assert failed.status_code == 422, failed.text
    joining = (await api.get(f"/projects/{project_id}", headers=auth(user_id))).json()
    job_id = next(s["job_id"] for s in joining["phases"]["join"]["steps"] if s["error"])

    _fake_translator(monkeypatch)
    retried = await api.post(f"/jobs/{job_id}/retry", headers=auth(user_id))
    assert retried.status_code == 200, retried.text
    record = await drained(uuid.UUID(project_id), "join")
    assert record is not None and record["status"] == "ready", record

    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    lines = [s for s in plan["scenes"] if s["script_line"] == "Retried line."]
    assert len(lines) == 1, "laid again by the step tried again"
    assert lines[0]["translations"].get("th")
    cut = (await api.get(f"/projects/{project_id}/sequence", headers=auth(user_id))).json()
    assert video.json()["asset_id"] in [c["asset_id"] for c in cut["clips"]], "and on the edit"


async def test_a_video_is_joined_onto_subtitles_and_dubs_only(api, user_id, clip, maker):
    """A Clip's lines are the moments chosen from one video and a Recap's a story written over
    one: joined, the whole video went into the clip, and its dialogue was read out as the
    recap. Refused for both, before anything is listened to or charged."""
    from lumina.db.models import Project

    srt = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("b.srt", b"1\n00:00:00,100 --> 00:00:00,900\nMore.\n", "")},
    )
    other = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("b.mp4", clip.read_bytes(), "video/mp4")}
    )
    body = {"asset_id": other.json()["asset_id"], "transcript_asset_id": srt.json()["asset_id"]}
    for recipe in ("clip_long_video", "recap", "dub"):
        project_id = await _subtitled(api, user_id, clip)
        async with maker() as s:
            project = await s.get(Project, uuid.UUID(project_id))
            assert project is not None
            project.recipe = recipe
            await s.commit()
        joined = await api.post(f"/projects/{project_id}/clips", headers=auth(user_id), json=body)
        if recipe == "dub":
            assert joined.status_code == 200, joined.text
        else:
            assert joined.status_code == 409, (recipe, joined.text)
            assert "subtitles and dubs" in joined.json()["detail"]


async def test_the_main_subtitle_language_cannot_be_removed(api, user_id, clip, monkeypatch):
    """Only moved: put another language first, and then the old main is an ordinary track."""
    _fake_translator(monkeypatch)
    project_id = await _subtitled(api, user_id, clip)
    await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["en", "th"]}
    )

    dropped = await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["th"]}
    )
    assert dropped.status_code == 400
    assert "main subtitle language" in dropped.json()["detail"]

    await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["th", "en"]}
    )
    moved = await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["th"]}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["caption_languages"] == ["th"]


async def test_no_more_than_three_languages_are_burnt_on(api, user_id, clip, monkeypatch):
    _fake_translator(monkeypatch)
    project_id = await _subtitled(api, user_id, clip)
    put = await api.put(
        f"/projects/{project_id}/tracks",
        headers=auth(user_id),
        json={"languages": ["en", "th", "my", "ja"]},
    )
    assert put.status_code == 422


async def test_the_preview_draws_the_track_order_it_is_given(api, user_id, clip, monkeypatch):
    """A reorder shows the moment it is made: the editor sends the order it is showing, so a
    layout fetched before the reorder is saved still draws the new stack, not the old one."""
    _fake_translator(monkeypatch)
    project_id = await _subtitled(api, user_id, clip)
    await api.put(
        f"/projects/{project_id}/tracks", headers=auth(user_id), json={"languages": ["en", "th"]}
    )

    saved = await api.get(f"/projects/{project_id}/caption-layout", headers=auth(user_id))
    (line,) = saved.json()["lines"].values()
    assert [a["code"] for a in line["also"]] == ["th"], "the saved order: English main"

    given = await api.get(
        f"/projects/{project_id}/caption-layout",
        headers=auth(user_id),
        params={"tracks": "th,en"},
    )
    assert given.status_code == 200, given.text
    (line,) = given.json()["lines"].values()
    assert [a["code"] for a in line["also"]] == ["en"], "Thai main, English under it"
    assert "[th]" in "".join(line["units"])

    bad = await api.get(
        f"/projects/{project_id}/caption-layout",
        headers=auth(user_id),
        params={"tracks": "en;x"},
    )
    assert bad.status_code == 422


# ------------------------------------------------------------------ Clip: moments as the edit

#: Two stretches of speech in a thirty-second video, eleven seconds apart: two moments.
CLIP_SRT = "".join(
    f"{n}\n00:00:{a:02d},000 --> 00:00:{a + 2:02d},500\nLine {n}.\n\n"
    for n, a in enumerate([1, 4, 7, 19, 22, 25], start=1)
).encode()


async def test_a_clip_is_cut_to_its_moments_and_the_creator_chooses_them(
    api, user_id, maker, tmp_path, monkeypatch
):
    """Clip plans like Subtitle — every line near a moment a scene, at the time it was said —
    and its moments are the project's edit: edited on the same timeline, rendered through the
    same path. Ticking moments rebuilds the edit; a clip with no edit is never rendered, as
    that would be the whole long video."""
    from lumina.intelligence import moments

    async def no_model(*_, **__):
        return None

    #: The measured ranking, never a real model, whatever keys the environment has.
    monkeypatch.setattr(moments, "ranked_by_model", no_model)
    from lumina.execution.compose import ffmpeg

    video = tmp_path / "long.mp4"
    await ffmpeg.run(
        *("-f", "lavfi", "-i", "testsrc=size=640x360:rate=10:duration=30"),
        *("-f", "lavfi", "-i", "sine=frequency=440:duration=30"),
        *("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(video)),
    )
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("long.mp4", video.read_bytes(), "video/mp4")},
    )
    track = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("long.srt", CLIP_SRT, "")}
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "clip_long_video",
            "source_asset_id": up.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    plan, project_id = made.json(), made.json()["project_id"]

    #: Every line is a scene at its own time — not one scene per moment, first line only.
    assert [s["source_start_ms"] for s in plan["scenes"]] == [1000, 4000, 7000, 19000, 22000, 25000]
    moments_found = plan["moments"]
    assert len(moments_found) == 2 and all(m["chosen"] and m["reason"] for m in moments_found)
    first, second = sorted(moments_found, key=lambda m: m["start_ms"])
    assert (first["start_ms"], first["end_ms"]) == (1000, 9500)
    assert (second["start_ms"], second["end_ms"]) == (19000, 27500)

    async def edit() -> list[tuple[int, int]]:
        got = await api.get(f"/projects/{project_id}/sequence", headers=auth(user_id))
        assert got.status_code == 200, got.text
        return [(c["in_ms"], c["out_ms"]) for c in got.json()["clips"]]

    #: The edit is the moments, on the same timeline Subtitle is trimmed on.
    assert await edit() == [(1000, 9500), (19000, 27500)]
    assert plan["duration_ms"] == 17000, "the clip's length, not the whole video's"

    #: Ticking one out cuts the clip to the other.
    chose = await api.put(
        f"/projects/{project_id}/moments",
        headers=auth(user_id),
        json={"chosen": [second["start_ms"]]},
    )
    assert chose.status_code == 200, chose.text
    assert await edit() == [(19000, 27500)]
    assert [m["chosen"] for m in sorted(chose.json()["moments"], key=lambda m: m["start_ms"])] == [
        False,
        True,
    ]
    assert chose.json()["duration_ms"] == 8500

    #: Every line of the moment captioned when it is said in the clip, placed through the edit
    #: as the export places them: lines 4-6, at 0, 3 and 6 seconds into it.
    srt = await api.get(f"/projects/{project_id}/subtitles?format=srt", headers=auth(user_id))
    assert srt.status_code == 200, srt.text
    assert srt.text == (
        "1\n00:00:00,000 --> 00:00:02,500\nLine 4.\n\n"
        "2\n00:00:03,000 --> 00:00:05,500\nLine 5.\n\n"
        "3\n00:00:06,000 --> 00:00:08,500\nLine 6.\n"
    )

    none = await api.put(
        f"/projects/{project_id}/moments", headers=auth(user_id), json={"chosen": []}
    )
    assert none.status_code == 422
    stray = await api.put(
        f"/projects/{project_id}/moments", headers=auth(user_id), json={"chosen": [12345]}
    )
    assert stray.status_code == 400

    #: No edit stored reads as the whole upload — for a clip, never rendered.
    from lumina.db.models import Project

    async with maker() as s:
        row = await s.get(Project, uuid.UUID(project_id))
        assert row is not None
        row.sequence = {}
        await s.commit()
    refused = await api.post(
        f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["9:16"]}
    )
    assert refused.status_code == 409
    assert "moments" in refused.json()["detail"]


async def test_narrate_reads_the_script_as_written_when_no_length_is_asked(
    api, user_id, monkeypatch
):
    """The Narrate form says "read word for word" and asks for no length. The schema's default
    of a minute used to have a model write eleven more lines under a four-line script."""
    from lumina.intelligence import translate

    async def padded(lines, *, language, needed_seconds):
        return [*lines, "A line nobody wrote."], [len(lines)]

    monkeypatch.setattr(translate, "expand", padded)
    script = "Heat kills batteries. Keep your phone cool. Shade it in the car. Charge it slowly."
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": script, "recipe": "narrate", "language": "en"},
    )
    assert r.status_code == 201, r.text
    said = [x["script_line"] for x in sorted(r.json()["scenes"], key=lambda x: x["index"])]
    assert said == [
        "Heat kills batteries.",
        "Keep your phone cool.",
        "Shade it in the car.",
        "Charge it slowly.",
    ]
    asked = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": script, "recipe": "narrate", "language": "en", "target_ms": 60_000},
    )
    assert asked.json()["scenes"][-1]["script_line"] == "A line nobody wrote.", (
        "a length the creator asked for is still filled out"
    )


async def test_narrate_without_footage_goes_on_a_background_and_a_line_can_change_it(api, user_id):
    """A creator with a script and nothing filmed still gets a video, and can put any of the
    video's own pictures under any line — and nothing that is not one of them."""
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Heat kills batteries. Keep your phone cool.",
            "recipe": "narrate",
            "language": "en",
            "target_ms": 5_000,
        },
    )
    assert r.status_code == 201, r.text
    plan = r.json()
    pool = [p["id"] for p in plan["pictures"]]
    assert len(pool) == 4 and not any(p["is_clip"] for p in plan["pictures"])
    assert {s["preview_asset_id"] for s in plan["scenes"]} == {pool[0]}

    project_id, line = plan["project_id"], plan["scenes"][-1]["id"]
    moved = await api.put(
        f"/projects/{project_id}/scenes/{line}/picture",
        headers=auth(user_id),
        json={"asset_id": pool[2]},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["scenes"][-1]["preview_asset_id"] == pool[2]

    foreign = await api.put(
        f"/projects/{project_id}/scenes/{line}/picture",
        headers=auth(user_id),
        json={"asset_id": str(uuid.uuid4())},
    )
    assert foreign.status_code == 400


async def test_a_large_file_arrives_in_pieces_that_can_be_retried_and_resumed(
    api, user_id, clip, monkeypatch
):
    """A video too large for one request comes in pieces: any order, any piece sent twice,
    the server says which have arrived, and the joined file is measured like any upload."""
    import uuid as _uuid

    from lumina.api.routers import uploads

    monkeypatch.setattr(uploads, "CHUNK_BYTES", 32 * 1024)
    data = clip.read_bytes()
    size = len(data)
    begun = await api.post(
        "/uploads/sessions",
        headers=auth(user_id),
        json={"filename": "long.mp4", "size": size, "mime": "video/mp4"},
    )
    assert begun.status_code == 201, begun.text
    s = begun.json()
    n, step, uid = s["chunks"], s["chunk_bytes"], s["upload_id"]
    assert n == -(-size // step) and n > 2

    def piece(i):
        return data[i * step : (i + 1) * step]

    # Out of order, and the first piece twice — a retry after a timeout.
    for i in [*reversed(range(1, n)), 0, 0]:
        r = await api.put(
            f"/uploads/sessions/{uid}/chunks/{i}", headers=auth(user_id), content=piece(i)
        )
        assert r.status_code == 204, r.text
        if i == n - 1:
            early = await api.post(f"/uploads/sessions/{uid}/complete", headers=auth(user_id))
            assert early.status_code == 409, "joined before every piece arrived"

    status = await api.get(f"/uploads/sessions/{uid}", headers=auth(user_id))
    assert status.json()["received"] == list(range(n))

    wrong = await api.put(
        f"/uploads/sessions/{uid}/chunks/0", headers=auth(user_id), content=b"short"
    )
    assert wrong.status_code == 400
    assert (await api.get(f"/uploads/sessions/{uid}", headers=auth(_uuid.uuid4()))).status_code in (
        401,
        404,
    )

    done = await api.post(f"/uploads/sessions/{uid}/complete", headers=auth(user_id))
    assert done.status_code == 200, done.text
    out = done.json()
    assert out["kind"] == "video" and out["bytes"] == size and out["duration_ms"] > 2_000
    gone = await api.get(f"/uploads/sessions/{uid}", headers=auth(user_id))
    assert gone.status_code == 404, "the pieces are cleared once the file is kept"


async def test_a_resumable_upload_refuses_what_is_too_big_or_not_media(api, user_id, monkeypatch):
    from lumina.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_bytes", 1_000)
    big = await api.post(
        "/uploads/sessions",
        headers=auth(user_id),
        json={"filename": "huge.mp4", "size": 5_000, "mime": "video/mp4"},
    )
    assert big.status_code == 413
    odd = await api.post(
        "/uploads/sessions",
        headers=auth(user_id),
        json={"filename": "x.exe", "size": 10, "mime": "application/x-msdownload"},
    )
    assert odd.status_code == 415


# --------------------------------------------------------------------------- R2, for real
#
# Skipped unless REAL_R2=1: what matters can only be shown against the real bucket — that a
# browser can send pieces to signed part URLs, that R2 joins them, and that the links it hands
# back can be read from the app's origin. Run with the bucket's keys in `.env`.


@pytest.fixture
def r2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point storage at the real bucket for one test — the suite blanks it otherwise."""
    from dotenv import dotenv_values

    from lumina.config import get_settings

    env = dotenv_values(Path(__file__).parents[4] / ".env")
    settings = get_settings()
    monkeypatch.setattr(settings, "storage", "s3")
    monkeypatch.setattr(settings, "local_media_root", str(tmp_path / "media"))
    for field, name in (
        ("s3_endpoint_url", "S3_ENDPOINT_URL"),
        ("s3_bucket", "S3_BUCKET"),
        ("s3_access_key_id", "S3_ACCESS_KEY_ID"),
        ("s3_secret_access_key", "S3_SECRET_ACCESS_KEY"),
    ):
        monkeypatch.setattr(settings, field, env[name])


@pytest.fixture
def eleven_mb(tmp_path: Path) -> Path:
    out = tmp_path / "eleven.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", "6", "-c:v", "libx264", "-preset", "ultrafast", "-b:v", "14M",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out),
        ],
        check=True,
    )  # fmt: skip
    return out


@pytest.mark.skipif(
    not os.environ.get("REAL_R2"), reason="REAL_R2 not set: it uses the real bucket"
)
@pytest.mark.usefixtures("r2")
async def test_an_upload_goes_to_r2_in_pieces_and_plays_back_from_it(
    api, user_id, eleven_mb, monkeypatch, tmp_path
):
    from lumina.api.routers import uploads

    monkeypatch.setattr(uploads, "CHUNK_BYTES", 5 * 1024 * 1024)  # R2's smallest part
    data = eleven_mb.read_bytes()
    begun = await api.post(
        "/uploads/sessions",
        headers=auth(user_id),
        json={"filename": "r2.mp4", "size": len(data), "mime": "video/mp4"},
    )
    assert begun.status_code == 201, begun.text
    s = begun.json()
    assert len(s["part_urls"]) == s["chunks"] >= 2
    step, origin = s["chunk_bytes"], {"Origin": "https://app.lumina-video.app"}

    etags = []
    async with httpx.AsyncClient(timeout=120) as web:
        for i, url in enumerate(s["part_urls"]):
            put = await web.put(url, content=data[i * step : (i + 1) * step], headers=origin)
            assert put.status_code == 200, put.text
            assert put.headers.get("access-control-expose-headers", "").lower().count("etag")
            etags.append(put.headers["etag"])

        done = await api.post(
            f"/uploads/sessions/{s['upload_id']}/complete",
            headers=auth(user_id),
            json={"etags": etags},
        )
        assert done.status_code == 200, done.text
        out = done.json()
        assert out["kind"] == "video" and out["bytes"] == len(data) and out["duration_ms"] > 5_000

        moved = await api.get(f"/assets/{out['asset_id']}", headers=auth(user_id))
        assert moved.status_code == 302 and ".r2.cloudflarestorage.com" in moved.headers["location"]
        #: A player in CORS mode — an editor tab from before the switch — is answered here,
        #: from the cache, because a redirect would reach R2 as `Origin: null` and fail.
        cors = await api.get(
            f"/assets/{out['asset_id']}",
            headers={**auth(user_id), **origin, "Range": "bytes=0-99"},
        )
        assert cors.status_code == 206 and cors.content == data[:100]

        link = (await api.get(f"/assets/{out['asset_id']}/link", headers=auth(user_id))).json()
        assert link["direct"] is True
        part = await web.get(link["url"], headers={**origin, "Range": "bytes=0-1023"})
        assert part.status_code == 206 and len(part.content) == 1024
        assert part.headers["access-control-allow-origin"] == origin["Origin"]
        assert part.headers["content-range"].endswith(f"/{len(data)}")

    from lumina.db.base import sessionmaker_for
    from lumina.db.models import Asset
    from lumina.state.assets import AssetStore

    async with sessionmaker_for()() as session:
        asset = await session.get(Asset, out["asset_id"])
        copy = await AssetStore(session).save_to(asset.id, tmp_path / "back.mp4")
        assert copy.read_bytes() == data, "streamed back from the cache, byte for byte"
        from lumina.state.assets import S3Blobs

        S3Blobs().drop(asset.storage_key)


# --------------------------------------------------------------------------- retention


async def _age(maker, project_id: str, days: int) -> None:
    """Make a project look untouched for `days` days — its row, plans, lines and renders."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from lumina.db.models import Plan, Project, Render, Scene

    then = datetime.now(UTC) - timedelta(days=days)
    pid = uuid.UUID(project_id)
    async with maker() as s:
        await s.execute(update(Project).where(Project.id == pid).values(updated_at=then))
        await s.execute(update(Plan).where(Plan.project_id == pid).values(updated_at=then))
        plans = select(Plan.id).where(Plan.project_id == pid)
        await s.execute(update(Scene).where(Scene.plan_id.in_(plans)).values(updated_at=then))
        await s.execute(update(Render).where(Render.project_id == pid).values(updated_at=then))
        await s.commit()


async def test_an_unused_original_is_deleted_and_the_project_says_so(
    api, user_id, clip, hears, maker
):
    """Only footage nobody has touched for the whole period goes; a project still in use keeps
    it alive; and once it is gone the files say so and nothing new is made from it."""
    from lumina.state import retention

    hears("One line.", "Two lines.")
    #: Its own bytes: the shared fixture is the source of every other test's projects, and
    #: those — correctly — keep it alive.
    own = clip.with_name("own.mp4")
    await asyncio.to_thread(
        subprocess.run,
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(clip), "-c", "copy",
         "-metadata", f"comment={uuid.uuid4()}", str(own)],
        check=True,
    )  # fmt: skip
    with own.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    made = []
    for _ in range(2):  # two projects from the same upload
        r = await api.post(
            "/projects",
            headers=auth(user_id),
            json={"brief": "x", "recipe": "subtitle_only", "source_asset_id": up["asset_id"]},
        )
        assert r.status_code == 201, r.text
        made.append(r.json()["project_id"])

    await _age(maker, made[0], 40)
    async with maker() as s:
        found = {a.id for a in await retention.expired(s, 30)}
    assert uuid.UUID(up["asset_id"]) not in found, "the second project was used just now"

    await _age(maker, made[1], 40)
    async with maker() as s:
        found = await retention.expired(s, 30)
        assert uuid.UUID(up["asset_id"]) in {a.id for a in found}
        await retention.purge(s, [a for a in found if str(a.id) == up["asset_id"]], 30)

    gone = await api.get(f"/assets/{up['asset_id']}", headers=auth(user_id))
    assert gone.status_code == 410 and "upload the video again" in gone.json()["detail"]
    plan = (await api.get(f"/projects/{made[0]}/plan", headers=auth(user_id))).json()
    assert plan["footage_gone"] is True
    refused = await api.post(
        f"/renders/project/{made[0]}", headers=auth(user_id), json={"aspects": ["9:16"]}
    )
    assert refused.status_code == 409 and "upload the video again" in refused.json()["detail"]
    async with maker() as s:
        again = {a.id for a in await retention.expired(s, 30)}
    assert uuid.UUID(up["asset_id"]) not in again, "deleted once, not reported again"


async def test_an_export_is_never_an_expired_original(api, user_id, maker):
    """Even if a finished video were somehow attached as a source, it is never deleted."""
    from lumina.db.models import Asset, Plan, Project, Render
    from lumina.state import retention

    async with maker() as s:
        asset = Asset(
            sha256=uuid.uuid4().hex * 2,
            kind="video",
            storage_key="video/x.mp4",
            bytes=10,
            mime="video/mp4",
            provenance={},
        )
        s.add(asset)
        await s.flush()
        channel = await s.scalar(select(Channel).where(Channel.user_id == user_id))
        project = Project(
            channel_id=channel.id,
            title="t",
            recipe="subtitle_only",
            language="en",
            source_asset_id=asset.id,
        )
        s.add(project)
        await s.flush()
        plan = Plan(project_id=project.id, version=1, content={})
        s.add(plan)
        await s.flush()
        s.add(
            Render(
                project_id=project.id,
                plan_id=plan.id,
                aspect="9:16",
                status="ready",
                asset_id=asset.id,
            )
        )
        await s.commit()
        pid = str(project.id)
    await _age(maker, pid, 90)
    async with maker() as s:
        assert asset.id not in {a.id for a in await retention.expired(s, 30)}


# --------------------------------------------------------------------------- per-minute prices


@pytest.fixture
async def five_minutes(tmp_path: Path) -> Path:
    """A real five-minute video, tiny on disk: one frame a second at 64x36."""
    out = tmp_path / "five.mp4"
    await asyncio.to_thread(
        subprocess.run,
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", "color=c=blue:s=64x36:r=1",
         "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=8000",
         "-t", "300", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "16k",
         "-metadata", f"comment={uuid.uuid4()}", str(out)],
        check=True,
    )  # fmt: skip
    return out


async def _upload(api, user_id, path: Path) -> dict:
    with path.open("rb") as fh:
        r = await api.post(
            "/uploads", headers=auth(user_id), files={"file": (path.name, fh, "video/mp4")}
        )
    assert r.status_code == 201, r.text
    return r.json()


async def _spent(api, user_id) -> int:
    b = (await api.get("/credits", headers=auth(user_id))).json()
    return 2000 - b["available"]


async def test_a_long_video_pays_by_the_minute_and_a_short_one_does_not(
    api, user_id, clip, five_minutes, hears, monkeypatch
):
    from lumina.intelligence import translate

    async def fake_translate(segments, **_):
        return [type(x)(f"[ja] {x.text}", x.start_ms, x.duration_ms) for x in segments]

    monkeypatch.setattr(translate, "translate_segments", fake_translate)
    hears("One.", "Two.", "Three.", "Four.", "Five.")
    short = await _upload(api, user_id, clip)
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "s", "recipe": "subtitle_only", "source_asset_id": short["asset_id"]},
    )
    assert r.status_code == 201, r.text
    assert await _spent(api, user_id) == 0, "a short is free to prepare, as it always was"

    long = await _upload(api, user_id, five_minutes)
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "l", "recipe": "subtitle_only", "source_asset_id": long["asset_id"]},
    )
    assert r.status_code == 201, r.text
    assert await _spent(api, user_id) == 3, "five minutes heard: three past the included two"
    plan = r.json()
    assert plan["export_credits"] == 2 + 3, "an export of it: the minimum, then per minute"

    held = await api.post(
        f"/renders/project/{plan['project_id']}",
        headers=auth(user_id),
        json={"aspects": ["9:16", "1:1"]},
    )
    assert held.status_code == 200, held.text
    assert await _spent(api, user_id) == 3 + 2 * 5, "each shape holds its own price"

    tr = await api.post(f"/projects/{plan['project_id']}/tracks/ja", headers=auth(user_id))
    assert tr.status_code == 200, tr.text
    once = await _spent(api, user_id)
    assert once > 3 + 10, "a translated language is charged"
    again = await api.post(f"/projects/{plan['project_id']}/tracks/ja", headers=auth(user_id))
    assert again.status_code == 200
    assert await _spent(api, user_id) == once, "and never twice for the same language"


async def test_a_balance_that_cannot_pay_is_refused_before_anything_is_heard(
    api, maker, five_minutes, hears, monkeypatch
):
    from lumina.execution import transcribe as tr

    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Poor", language="en", identity={}))
        await Ledger(s).grant(u.id, Cents(1))
        await s.commit()
        poor = u.id
    heard = []
    hears("Never.")
    real = tr.transcriber
    monkeypatch.setattr(tr, "transcriber", lambda *a, **k: heard.append(1) or real(*a, **k))
    up = await _upload(api, poor, five_minutes)
    r = await api.post(
        "/projects",
        headers=auth(poor),
        json={"brief": "x", "recipe": "subtitle_only", "source_asset_id": up["asset_id"]},
    )
    assert r.status_code == 402, r.text
    assert r.json()["detail"]["short_by"] == 2
    assert not heard, "refused before the speech engine was asked"


async def test_a_local_media_link_is_a_path_the_app_joins_to_its_own_api_address(
    api, user_id, clip
):
    """Built from PUBLIC_BASE_URL it named `localhost` to an app on `127.0.0.1`, and the session
    cookie — set on the host the app talks to — never went with the video."""
    up = await _upload(api, user_id, clip)
    link = (await api.get(f"/assets/{up['asset_id']}/link", headers=auth(user_id))).json()
    assert link == {"url": f"/assets/{up['asset_id']}", "direct": False, "expires_in": 0}


def _long_clip(tmp_path: Path, seconds: int) -> Path:
    """A real video long enough to need several recap slots."""
    out = tmp_path / f"long-{seconds}.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size=320x180:rate=15:duration={seconds}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-shortest",
            str(out),
        ],
        check=True,
    )
    return out


async def test_a_retell_is_spoken_fast_with_no_words_on_screen(api, user_id, tmp_path, hears):
    """The short-drama channels' retell: written for a voice half as fast again, spoken that
    fast, over no original sound and with no captions — each a setting the creator can undo."""
    from lumina.intelligence import recap

    run = uuid.uuid4().hex[:8]
    hears(*(f"Part {i}: he buys all twenty vans for one lakh each {run}." for i in range(4)))
    video = _long_clip(tmp_path, 30)
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("part13.mp4", video.read_bytes(), "video/mp4")},
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Part 13",
            "recipe": "recap",
            "language": "en",
            "source_language": "auto",
            "source_asset_id": up.json()["asset_id"],
            "narrator": "retell",
        },
    )
    assert made.status_code == 201, made.text
    plan = made.json()
    assert plan["dub_audio"]["original"] == "off"
    assert plan["dub_audio"]["speed"] == recap.PACE["retell"] == 1.5
    assert plan["captions_shown"] is False


async def test_a_narrated_dub_has_no_words_on_screen_and_a_fast_voice(
    api, user_id, tmp_path, hears
):
    """One voice for every character: heard, not read, so captions start hidden — and spoken
    half as fast again, as a retell is, so a scene's lines fit."""
    run = uuid.uuid4().hex[:8]
    hears(*(f"Line {i}: has your mother been poisoned {run}?" for i in range(4)))
    video = _long_clip(tmp_path, 30)
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("part40.mp4", video.read_bytes(), "video/mp4")},
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "Part 40",
            "recipe": "recap",
            "language": "en",
            "source_language": "auto",
            "source_asset_id": up.json()["asset_id"],
            "narrator": "voiced",
        },
    )
    assert made.status_code == 201, made.text
    plan = made.json()
    assert plan["captions_shown"] is False
    assert plan["dub_audio"]["original"] == "off"
    assert plan["dub_audio"]["speed"] == 1.5


async def test_a_recap_is_written_over_the_whole_video_and_voiced_like_a_dub(
    api, user_id, tmp_path, hears, monkeypatch
):
    """Heard, written across every stretch of the video, reviewed, then voiced on request —
    and the export needs that voice, as a dub's does."""
    from lumina.execution import speak
    from lumina.intelligence.pricing import voice_price

    spoken: list[str] = []

    async def fake_say(text, *, language, voice):
        spoken.append(text)
        return hashlib.sha256(text.encode()).digest() * (speak.RATE // 16)

    monkeypatch.setattr(speak, "say", fake_say)

    run = uuid.uuid4().hex[:8]
    hears(*(f"Part {i} of the story {run}." for i in range(6)))
    video = _long_clip(tmp_path, 40)
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("film.mp4", video.read_bytes(), "video/mp4")},
    )
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "recap it",
            "recipe": "recap",
            "language": "en",
            "source_language": "auto",
            "source_asset_id": up.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    plan = made.json()
    project_id = plan["project_id"]

    scenes = sorted(plan["scenes"], key=lambda s: s["index"])
    assert len(scenes) > 1, "a forty-second video is more than one stretch"
    assert all(s["source_start_ms"] is not None for s in scenes), "every line has its window"
    assert scenes[0]["source_start_ms"] == 0
    last = scenes[-1]
    assert last["source_start_ms"] + last["duration_ms"] == up.json()["duration_ms"], (
        "the recap runs to the end of the video"
    )
    assert plan["source_language"] is None, "written in its own language, not translated"
    assert plan["dub_audio"]["original"] == "off"
    assert plan["written_by_us"] == list(range(len(scenes)))
    assert plan["voice_state"] == "none"

    await api.put(f"/projects/{project_id}/voice/Kore", headers=auth(user_id))
    refused = await api.post(
        f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["original"]}
    )
    assert refused.status_code == 409, "an export before the voice has nothing to say"

    async def balance() -> int:
        return int((await api.get("/credits", headers=auth(user_id))).json()["available"])

    before = await balance()
    voiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert voiced.status_code == 200, voiced.text
    assert voiced.json()["voice_state"] == "ready"
    said_ms = sum(s["duration_ms"] for s in scenes)
    assert before - await balance() == int(voice_price(said_ms)), "charged on what was said"
    kept = sorted(voiced.json()["scenes"], key=lambda s: s["index"])
    assert [s["source_start_ms"] for s in kept] == [s["source_start_ms"] for s in scenes], (
        "voicing a recap keeps every line where it was placed"
    )

    #: Moved, not reworded: the editor places the voice again by itself, and that must be free
    #: — it used to charge the whole track, every time a line was dragged.
    second = kept[1]
    moved = await api.patch(
        f"/scenes/{second['id']}",
        headers=auth(user_id),
        json={"source_start_ms": second["source_start_ms"] + 300},
    )
    assert moved.status_code == 200, moved.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert (plan["voice_state"], plan["voice_unspoken"]) == ("stale", 0)
    before = await balance()
    placed = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert placed.json()["voice_state"] == "ready"
    assert await balance() == before, "placing lines already spoken costs nothing"

    edited = await api.patch(
        f"/scenes/{kept[0]['id']}",
        headers=auth(user_id),
        json={"script_line": f"It begins {run}.", "caption": f"It begins {run}."},
    )
    assert edited.status_code == 200, edited.text
    plan = (await api.get(f"/projects/{project_id}/plan", headers=auth(user_id))).json()
    assert (plan["voice_state"], plan["voice_unspoken"]) == ("stale", 1)

    before = await balance()
    again = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert again.json()["voice_state"] == "ready"
    assert spoken[-1] == f"It begins {run}.", "only the reworded line is spoken again"
    assert before - await balance() == int(voice_price(kept[0]["duration_ms"])), (
        "one reworded line is charged as one line, not as the whole track"
    )

    shipped = await api.post(
        f"/renders/project/{project_id}", headers=auth(user_id), json={"aspects": ["original"]}
    )
    assert shipped.status_code == 200, shipped.text


# ------------------------------------------------------- Subtitle and Dub: one project, two lanes


async def test_a_subtitled_video_becomes_a_dub_and_back_keeping_everything(api, user_id, clip):
    """A dub is the subtitle with a voice on it, so the switch is in place: the same lines,
    timing and edit, the voice tools on or off. No other lane switches."""
    srt = b"1\n00:00:00,100 --> 00:00:01,000\nFirst.\n\n2\n00:00:01,200 --> 00:00:02,000\nSecond.\n"
    video = await api.post(
        "/uploads", headers=auth(user_id), files={"file": ("a.mp4", clip.read_bytes(), "video/mp4")}
    )
    track = await api.post("/uploads", headers=auth(user_id), files={"file": ("a.srt", srt, "")})
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "a",
            "recipe": "subtitle_only",
            "source_asset_id": video.json()["asset_id"],
            "transcript_asset_id": track.json()["asset_id"],
        },
    )
    assert made.status_code == 201, made.text
    project_id, before = made.json()["project_id"], made.json()

    #: A subtitled video has no voice to make.
    no_voice = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert no_voice.status_code == 409

    dub = await api.put(f"/projects/{project_id}/lane/dub", headers=auth(user_id))
    assert dub.status_code == 200, dub.text
    assert dub.json()["recipe"] == "dub"
    #: Everything the creator did carries over: the same lines, at the same moments.
    assert [(s["id"], s["source_start_ms"]) for s in dub.json()["scenes"]] == [
        (s["id"], s["source_start_ms"]) for s in before["scenes"]
    ]
    #: Now it is a dub, it asks for its voice — the same step as any dub.
    unvoiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert unvoiced.status_code == 409 and "voice" in unvoiced.json()["detail"]

    #: The original turned down to sit under the voice, and the fade switched off.
    mixed = await api.put(
        f"/projects/{project_id}/dub-audio",
        headers=auth(user_id),
        json={"volume": 0.3, "fade": False},
    )
    assert mixed.status_code == 200, mixed.text

    back = await api.put(f"/projects/{project_id}/lane/subtitle_only", headers=auth(user_id))
    assert back.status_code == 200 and back.json()["recipe"] == "subtitle_only"
    #: With no voice the original is the whole soundtrack, so it is back at full; the rest of
    #: the creator's mix stays as they left it.
    assert back.json()["dub_audio"]["volume"] == 1.0
    assert back.json()["dub_audio"]["fade"] is False

    for lane, status in (("narrate", 409), ("clip_long_video", 409), ("karaoke", 400)):
        refused = await api.put(f"/projects/{project_id}/lane/{lane}", headers=auth(user_id))
        assert refused.status_code == status, (lane, refused.text)


async def test_removing_the_voice_makes_the_spoken_export_out_of_date(maker):
    """Back to subtitles, the lines keep their voice but the export drops it — so the export
    made as a dub is not the video any more, and Deliver must say so rather than offer it."""
    from lumina.api.routers.renders import _look_of, fingerprint
    from lumina.db.models import Plan, Project, Scene
    from lumina.domain.assets import AssetKind
    from lumina.state.assets import AssetStore

    async with maker() as s:
        user = User(email=f"{uuid.uuid4()}@example.com")
        s.add(user)
        await s.flush()
        channel = Channel(user_id=user.id, name="T", language="en", identity={})
        s.add(channel)
        await s.flush()
        project = Project(channel_id=channel.id, title="T", recipe="dub", language="my")
        s.add(project)
        await s.flush()
        plan = Plan(project_id=project.id, version=1, content={})
        s.add(plan)
        await s.flush()
        project.current_plan_id = plan.id
        voice = await AssetStore(s).put_bytes(
            b"RIFF" + uuid.uuid4().bytes, kind=AssetKind.AUDIO, mime="audio/wav"
        )
        s.add(
            Scene(
                plan_id=plan.id,
                index=0,
                prompt="",
                script_line="Line.",
                caption="Line",
                duration_ms=1000,
                source_start_ms=0,
                vo_asset_id=voice.id,
                tier="stock",
                state="draft",
                ref_asset_ids=[],
            )
        )
        await s.flush()

        spoken = await fingerprint(s, project, "9:16", _look_of(channel))
        project.recipe = Recipe.SUBTITLE_ONLY.value
        assert await fingerprint(s, project, "9:16", _look_of(channel)) != spoken
        project.recipe = Recipe.DUB.value
        assert await fingerprint(s, project, "9:16", _look_of(channel)) == spoken, (
            "adding the voice back makes the dub export current again"
        )
        await s.rollback()


# ------------------------------------------------------------------ voice quality: three prices


async def test_natural_voices_are_offered_in_two_qualities_and_rest_when_spent(
    api, user_id, monkeypatch
):
    """Basic is Gemini; Standard and Premium are the same ElevenLabs voices on two models, so
    switching quality keeps who is speaking. Once the month's allowance is nearly gone they
    stay listed, with the reason, rather than failing a dub half way."""
    from lumina.config import get_settings
    from lumina.execution import speak

    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "test-key")
    monkeypatch.setattr(speak, "eleven_left", _returns(100_000))
    voices = (await api.get("/projects/voices?language=my", headers=auth(user_id))).json()
    by = {q: [v for v in voices if v["quality"] == q] for q in ("basic", "standard", "premium")}
    assert by["basic"] and {v["per_minute"] for v in by["basic"]} == {5}
    assert {v["per_minute"] for v in by["standard"]} == {10}
    assert {v["per_minute"] for v in by["premium"]} == {20}
    #: The same people at both qualities, named, and Burmese's own speakers.
    assert [v["id"].split(":")[1] for v in by["standard"]] == [
        v["id"].split(":")[1] for v in by["premium"]
    ]
    assert "Moe Moe" in {v["name"] for v in by["premium"]}
    assert not any(v["unavailable"] for v in by["standard"] + by["premium"])

    monkeypatch.setattr(speak, "eleven_left", _returns(0))
    voices = (await api.get("/projects/voices?language=my", headers=auth(user_id))).json()
    natural = [v for v in voices if v["quality"] != "basic"]
    assert natural and all(v["unavailable"] == speak.ELEVEN_SPENT for v in natural)
    assert all(not v["unavailable"] for v in voices if v["quality"] == "basic")

    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "")
    voices = (await api.get("/projects/voices?language=my", headers=auth(user_id))).json()
    assert {v["quality"] for v in voices} == {"basic"}, "no key, no natural voices offered"


async def test_a_dub_in_a_standard_voice_is_charged_the_standard_rate(
    api, user_id, clip, hears, monkeypatch
):
    from lumina.execution import speak

    async def fake_say(text, *, language, voice):
        return hashlib.sha256(f"{voice}{text}".encode()).digest() * (speak.RATE // 16)

    monkeypatch.setattr(speak, "say", fake_say)
    run = uuid.uuid4().hex[:8]
    hears(f"A natural voice {run}.")
    up = await _upload(api, user_id, clip)
    made = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "dub", "recipe": "dub", "language": "my", "source_asset_id": up["asset_id"]},
    )
    assert made.status_code == 201, made.text
    project_id = made.json()["project_id"]

    chosen = await api.put(
        f"/projects/{project_id}/voice/eleven-turbo:M9ZxXsceMdJnjsiiIWd0", headers=auth(user_id)
    )
    assert chosen.status_code == 200, chosen.text
    quoted = (await api.get(f"/projects/{project_id}/voice-price", headers=auth(user_id))).json()
    assert quoted == {"free": 0, "basic": 5, "standard": 10, "premium": 20}
    before = await _spent(api, user_id)
    voiced = await api.post(f"/projects/{project_id}/voice", headers=auth(user_id))
    assert voiced.status_code == 200, voiced.text
    #: A three-second clip is one started minute, at Standard's ten — the price quoted.
    assert await _spent(api, user_id) - before == quoted["standard"]

    unknown = await api.put(f"/projects/{project_id}/voice/eleven:nobody", headers=auth(user_id))
    assert unknown.status_code == 400, "a voice the language does not list is refused"


def _returns(value):
    async def give(*_, **__):
        return value

    return give


async def test_a_heard_line_comes_back_with_the_words_it_was_said_in(
    api, user_id, clip, monkeypatch
):
    """The editor cuts the video by its transcript, so every heard line carries its words and
    the moment each was said — on the source's clock, whatever happens to the line's edges."""
    from lumina.execution import transcribe as tr
    from lumina.transcript.lines import Word

    said = (
        Word("Um,", 100, 400),
        Word("light", 600, 900),
        Word("is", 950, 1_050),
        Word("fast.", 1_100, 1_600),
    )

    class Engine:
        name = "test-engine"
        hears = tr.Hears(timing="words", detects=False, runs="here")

        async def hear(self, audio, *, language, duration_ms):
            return tr.Heard(lines=(tr.Segment("Um, light is fast.", 100, 1_500, said),))

    monkeypatch.setattr(tr, "transcriber", lambda known_text="", language="en": Engine())
    with clip.open("rb") as fh:
        up = (
            await api.post(
                "/uploads", headers=auth(user_id), files={"file": ("a.mp4", fh, "video/mp4")}
            )
        ).json()
    r = await api.post(
        "/projects",
        headers=auth(user_id),
        json={"brief": "Subtitles", "recipe": "subtitle_only", "source_asset_id": up["asset_id"]},
    )
    assert r.status_code == 201, r.text
    scenes = r.json()["scenes"]
    assert scenes[0]["words"] == [[w.text, w.start_ms, w.end_ms] for w in said]


async def test_a_watched_recap_is_refused_without_gemini_and_charged_on_top_with_it(
    api, user_id, tmp_path, hears, monkeypatch
):
    """Watching is the creator's choice and costs more; a server that cannot watch says so
    rather than quietly using stills it then charges for as watching."""
    from lumina.intelligence import recap
    from lumina.intelligence.pricing import recap_watch_price

    hears(*(f"Line {i} {uuid.uuid4().hex[:6]}." for i in range(4)))
    video = _long_clip(tmp_path, 40)
    up = await api.post(
        "/uploads",
        headers=auth(user_id),
        files={"file": ("film.mp4", video.read_bytes(), "video/mp4")},
    )

    async def balance() -> int:
        return int((await api.get("/credits", headers=auth(user_id))).json()["available"])

    async def made(look: str) -> tuple[int, int]:
        before = await balance()
        r = await api.post(
            "/projects",
            headers=auth(user_id),
            json={
                "brief": "recap it",
                "recipe": "recap",
                "language": "en",
                "source_language": "auto",
                "source_asset_id": up.json()["asset_id"],
                "look": look,
            },
        )
        return r.status_code, before - await balance()

    refused = await api.post(
        "/projects",
        headers=auth(user_id),
        json={
            "brief": "recap it",
            "recipe": "recap",
            "language": "en",
            "source_asset_id": up.json()["asset_id"],
            "look": "watch",
        },
    )
    assert refused.status_code == 400 and "Gemini" in refused.json()["detail"]
    tariff = (await api.get("/credits/tariff")).json()
    assert tariff["can_watch"] is False

    monkeypatch.setattr(recap, "can_watch", lambda: True)
    real_write = recap.write
    watch_works = {"ok": True}

    async def write(*args, look="frames", on_look=None, **kw):
        #: The recap reports how it really looked: watched when the watch worked, stills when
        #: it fell back.
        if on_look is not None:
            on_look("watch" if look == "watch" and watch_works["ok"] else "frames")
        return await real_write(*args, **kw)

    monkeypatch.setattr(recap, "write", write)
    status_frames, stills = await made("frames")
    status_watch, watched = await made("watch")
    assert (status_frames, status_watch) == (201, 201)
    assert watched - stills == int(recap_watch_price(up.json()["duration_ms"]))

    #: A watch that failed and fell back to stills is not charged as watching.
    watch_works["ok"] = False
    status_fell_back, fell_back = await made("watch")
    assert status_fell_back == 201
    assert fell_back == stills, "charged for watching that did not happen"


async def test_the_next_episode_gets_the_channel_s_keep_as_is_list(
    api, user_id, clip, hears, monkeypatch
):
    """Saved once while editing an earlier episode, the list is the channel's: every lane that
    translates a new video translates it with the list, a new recap is written with it, and a
    subtitle language added later is translated with that language's spellings."""
    from lumina.intelligence import recap, translate
    from lumina.intelligence.recap import Written

    saved = await api.patch(
        "/channel",
        headers=auth(user_id),
        json={
            "identity": {
                "glossary": [
                    "CBD",
                    {"term": "顾怀安", "as": {"my": "ဂူဟွိုင်းအန်း", "th": "กู้ไหวอัน"}},
                ],
            }
        },
    )
    assert saved.status_code == 200, saved.text

    translated: list[dict[str, object]] = []

    async def fake_translate(segments, **kwargs):
        translated.append(kwargs)
        return list(segments)

    monkeypatch.setattr(translate, "translate_segments", fake_translate)
    written: list[dict[str, object]] = []

    async def fake_write(source, lines, **kwargs):
        written.append(kwargs)
        return [Written("ဂူဟွိုင်းအန်း ရောက်လာတယ်။", 0, 3_000)]

    monkeypatch.setattr(recap, "write", fake_write)
    hears("顾怀安来了。", "他去了CBD。")
    up = await _upload(api, user_id, clip)

    burmese = {"keep": ["CBD"], "names": {"顾怀安": "ဂူဟွိုင်းအန်း"}}
    made: dict[str, str] = {}
    for recipe in ("subtitle_only", "dub", "clip_long_video", "recap"):
        translated.clear()
        r = await api.post(
            "/projects",
            headers=auth(user_id),
            json={
                "brief": "episode two",
                "recipe": recipe,
                "language": "my",
                "source_language": "zh",
                "source_asset_id": up["asset_id"],
            },
        )
        assert r.status_code == 201, (recipe, r.text)
        made[recipe] = r.json()["project_id"]
        if recipe == "recap":
            assert written and {k: written[0][k] for k in burmese} == burmese
            assert not translated, "a recap is written in its language, not translated"
        else:
            assert translated, f"{recipe} translated nothing"
            assert {k: translated[0][k] for k in burmese} == burmese, recipe

    translated.clear()
    added = await api.post(f"/projects/{made['subtitle_only']}/tracks/th", headers=auth(user_id))
    assert added.status_code == 200, added.text
    assert translated and translated[0]["target"] == "th"
    assert translated[0]["names"] == {"顾怀安": "กู้ไหวอัน"}, "the added language's spelling"
