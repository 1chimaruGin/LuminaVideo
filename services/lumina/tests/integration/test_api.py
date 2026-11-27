"""The API, against a real database.

Exercises the path the frontend will take: create a project, read its plan, price it, edit a
scene, queue a draft. Uses httpx against the ASGI app rather than a live server, so it is
fast, but nothing below the transport is faked.
"""

from __future__ import annotations

import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, User
from lumina.domain.money import Cents
from lumina.execution.compose import fonts, stickers
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")


@pytest.fixture
async def engine():
    """One engine per test, disposed after.

    The app's own engine is built from cached settings at import time, so it would connect
    to whatever DATABASE_URL happened to be set in the shell rather than to the test
    database. Overriding the dependency below makes the test say which database it means
    instead of depending on ambient environment.
    """
    eng = create_async_engine(DB or "")
    yield eng
    await eng.dispose()


@pytest.fixture
async def user_id(engine):
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Test", language="en", identity={}))
        await Ledger(s).grant(u.id, Cents(500))
        await s.commit()
        uid = u.id
    return uid


@pytest.fixture
async def api(engine, prepared):
    """The app, wired to the test database. Creating a project waits for it to be prepared
    (`conftest.Prepared`)."""
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    transport = prepared(ASGITransport(app=app))
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def client(api, user_id):
    api.headers["X-Lumina-User"] = str(user_id)
    return api


async def test_health_needs_no_auth(api):
    assert (await api.get("/health")).json() == {"status": "ok"}


async def test_unauthenticated_requests_are_rejected(api):
    assert (await api.get("/projects")).status_code == 401


async def test_create_project_returns_a_planned_storyboard(client):
    r = await client.post(
        "/projects",
        json={
            "brief": (
                "Light is fast but not instant. The Sun you see is eight minutes old. "
                "Look far enough and you are looking backwards in time."
            ),
            "recipe": "explainer",
            "language": "en",
        },
    )
    assert r.status_code == 201, r.text
    plan = r.json()

    assert plan["version"] == 1
    assert len(plan["scenes"]) >= 3
    # Scenes come back ordered and dense, which the storyboard depends on.
    assert [s["index"] for s in plan["scenes"]] == list(range(len(plan["scenes"])))
    for scene in plan["scenes"]:
        assert scene["state"] == "draft"
        assert scene["prompt"] and scene["script_line"]
        assert scene["duration_ms"] > 0


async def test_creating_a_project_answers_before_it_is_prepared(api, user_id, drained):
    """The raw contract, with a client that does not wait (every other test here does — see
    `conftest.Prepared`): 202 with the project and its steps, no plan until they have run,
    and the steps shown done only once the jobs that ran them said so."""
    who = {"X-Lumina-User": str(user_id)}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=who
    ) as raw:
        r = await raw.post(
            "/projects", json={"brief": "One. Two. Three.", "recipe": "explainer", "language": "en"}
        )
        assert r.status_code == 202, r.text
        project = r.json()
        assert project["current_plan_id"] is None
        preparing = project["phases"]["prepare"]
        assert preparing["status"] == "running"
        assert [(s["stage"], s["state"]) for s in preparing["steps"]] == [
            ("plan", "now"),
            ("translate", "todo"),
        ]
        assert preparing["steps"][0]["job_id"], "the running step names its job"

        assert (await raw.get(f"/projects/{project['id']}/plan")).status_code == 404
        polled = await raw.get(f"/projects/{project['id']}")
        assert polled.status_code == 200
        assert polled.json()["phases"]["prepare"] == preparing

        await drained(uuid.UUID(project["id"]))

        done = (await raw.get(f"/projects/{project['id']}")).json()
        assert done["phases"]["prepare"]["status"] == "ready"
        assert {s["state"] for s in done["phases"]["prepare"]["steps"]} == {"done"}
        assert done["current_plan_id"]
        assert (await raw.get(f"/projects/{project['id']}/plan")).status_code == 200


async def test_a_caption_language_is_shown_only_once_it_is_translated(
    api, user_id, drained, monkeypatch
):
    """Adding a caption language is a phase too: 202, the language not yet on screen — burnt
    in with no words it would export the source lines under its name — and no second change
    while it runs. Once it has, the language is there, and asking again has nothing to do."""
    from lumina.intelligence import translate

    class Fake:
        name = "fake"

        async def translate(self, lines, *, source, target, keep=(), names=None, **_):
            return [f"[{target}] {line}" for line in lines]

    monkeypatch.setattr(translate, "translator", Fake)
    who = {"X-Lumina-User": str(user_id)}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=who
    ) as raw:
        made = await raw.post(
            "/projects", json={"brief": "One. Two. Three.", "recipe": "explainer", "language": "en"}
        )
        project_id = made.json()["id"]
        await drained(uuid.UUID(project_id))

        r = await raw.post(f"/projects/{project_id}/tracks/th")
        assert r.status_code == 202, r.text
        assert [s["stage"] for s in r.json()["phases"]["tracks"]["steps"]] == ["translate"]
        plan = (await raw.get(f"/projects/{project_id}/plan")).json()
        assert "th" not in plan["caption_languages"]
        busy = await raw.put(f"/projects/{project_id}/tracks", json={"languages": ["en"]})
        assert busy.status_code == 409, "the run in flight would write over it"

        record = await drained(uuid.UUID(project_id), "tracks")
        assert record is not None and record["status"] == "ready"
        plan = (await raw.get(f"/projects/{project_id}/plan")).json()
        assert plan["caption_languages"] == ["en", "th"]
        assert all(s["translations"].get("th") for s in plan["scenes"])

        again = await raw.post(f"/projects/{project_id}/tracks/th")
        assert again.status_code == 200, "already translated: nothing to start"
        moved = await raw.put(f"/projects/{project_id}/tracks", json={"languages": ["th", "en"]})
        assert moved.status_code == 200
        plan = (await raw.get(f"/projects/{project_id}/plan")).json()
        assert plan["caption_languages"] == ["th", "en"]


async def test_someone_elses_project_is_not_there(api, user_id):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Lumina-User": str(user_id)},
    ) as raw:
        r = await raw.post("/projects", json={"brief": "One. Two.", "recipe": "explainer"})
        project_id = r.json()["id"]
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Lumina-User": str(uuid.uuid4())},
    ) as stranger:
        assert (await stranger.get(f"/projects/{project_id}")).status_code in (401, 404)


async def test_quote_prices_the_plan_without_side_effects(client):
    created = (await client.post("/projects", json={"brief": "One. Two. Three. Four."})).json()
    projects = (await client.get("/projects")).json()
    project_id = projects[0]["id"]

    before = (await client.get("/credits")).json()
    quote = (await client.get(f"/credits/quote/{project_id}")).json()
    after = (await client.get("/credits")).json()

    assert quote["credits"] > 0
    assert len(quote["per_scene"]) == len(created["scenes"])
    assert before == after, "pricing a plan moved credits"


async def test_editing_one_scene_leaves_the_others_alone(client):
    plan = (await client.post("/projects", json={"brief": "One. Two. Three."})).json()
    target, other = plan["scenes"][0], plan["scenes"][1]

    r = await client.patch(f"/scenes/{target['id']}", json={"prompt": "a new picture"})
    assert r.status_code == 200
    assert r.json()["prompt"] == "a new picture"
    # Only the named field moved.
    assert r.json()["script_line"] == target["script_line"]

    project_id = (await client.get("/projects")).json()[0]["id"]
    after = (await client.get(f"/projects/{project_id}/plan")).json()
    untouched = next(s for s in after["scenes"] if s["id"] == other["id"])
    assert untouched == other, "editing one scene changed another"


async def test_editing_a_line_makes_its_video_the_last_worked_on(client):
    """Home puts the video last worked on first. Editing changes the plan's scenes and leaves
    the project row alone, so the project's own `updated_at` never moved for it."""
    older = (await client.post("/projects", json={"brief": "One. Two. Three."})).json()
    await client.post("/projects", json={"brief": "Four. Five. Six."})
    listed = {p["current_plan_id"]: p for p in (await client.get("/projects")).json()}
    before = listed[older["id"]]["edited_at"]

    await client.patch(f"/scenes/{older['scenes'][0]['id']}", json={"prompt": "a new picture"})

    listed = (await client.get("/projects")).json()
    edited = next(p for p in listed if p["current_plan_id"] == older["id"])
    assert edited["edited_at"] > before
    assert edited["edited_at"] == max(p["edited_at"] for p in listed), "the last worked on"


async def test_restyling_captions_from_a_video_makes_it_the_last_worked_on(client):
    """The caption style is the channel's, so changing it from a video's editor wrote nothing
    on the video, and Home did not move it to the front."""
    older = (await client.post("/projects", json={"brief": "One. Two. Three."})).json()
    await client.post("/projects", json={"brief": "Four. Five. Six."})
    listed = (await client.get("/projects")).json()
    project_id = next(p["id"] for p in listed if p["current_plan_id"] == older["id"])

    r = await client.patch(
        "/channel", json={"identity": {"caption_style": "halo"}, "from_project": project_id}
    )
    assert r.status_code == 200

    listed = (await client.get("/projects")).json()
    edited = next(p for p in listed if p["id"] == project_id)
    assert edited["edited_at"] == max(p["edited_at"] for p in listed), "the last worked on"


async def test_draft_reserves_up_front_but_charges_nothing(client):
    """Invariant 4, and the distinction the whole ledger exists for.

    Approving a plan HOLDS what it will cost — that is what stops a user queueing a hundred
    scenes against a balance covering ten. It does not CHARGE, because nothing has run yet and
    the estimate will not be what it actually cost.

    An earlier version of this test asserted the balance was untouched, which read as
    "queueing must not charge" and was satisfied by reserving nothing at all.
    """
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]

    quote = (await client.get(f"/credits/quote/{project_id}")).json()
    before = (await client.get("/credits")).json()

    r = await client.post(f"/projects/{project_id}/draft")
    assert r.status_code == 202
    assert r.json()["queued"] >= 4, "one per scene, plus voice"

    after = (await client.get("/credits")).json()
    assert after["committed"] == before["committed"] == 0, "nothing has run, so nothing is spent"
    assert after["reserved"] == before["reserved"] + quote["credits"], (
        "the whole quote is held the moment the plan is approved"
    )
    assert after["available"] == before["available"] - quote["credits"]


async def test_a_draft_nobody_can_afford_is_refused_before_it_queues(client, engine):
    """The failure a user can act on.

    Reserving inside the worker meant an overdraft surfaced as jobs dying one by one with
    nothing on screen to explain it. Refusing here says how far short they are.
    """
    from sqlalchemy import delete
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from lumina.db.models import LedgerEntry

    await client.post("/projects", json={"brief": "One. Two. Three. Four. Five."})
    project_id = (await client.get("/projects")).json()[0]["id"]

    # Spend the balance down to nothing by removing the welcome grant.
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        await s.execute(delete(LedgerEntry))
        await s.commit()

    r = await client.post(f"/projects/{project_id}/draft")
    assert r.status_code == 402, r.text
    detail = r.json()["detail"]
    assert detail["short_by"] > 0
    assert detail["needed"] > detail["available"]

    # And nothing was queued: a refusal must not leave half the work running.
    balance = (await client.get("/credits")).json()
    assert balance["reserved"] == 0


async def test_framing_is_kept_per_export_shape(client):
    """Moving the picture for TikTok must not move it for YouTube."""
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]

    r = await client.put(
        f"/projects/{project_id}/framing/9:16", json={"x": 0.1, "y": 0.5, "zoom": 1.6}
    )
    assert r.status_code == 200, r.text
    assert r.json()["framing"] == {
        "9:16": {
            "x": 0.1,
            "y": 0.5,
            "zoom": 1.6,
            "background": "black",
            "color": "#000000",
            "blur": 40.0,
            "flip": False,
        }
    }

    # Read back, not just echoed: the endpoint has to commit, not merely flush.
    listed = next(p for p in (await client.get("/projects")).json() if p["id"] == project_id)
    assert listed["framing"]["9:16"]["zoom"] == 1.6
    assert "16:9" not in listed["framing"]


async def test_framing_refuses_a_shape_that_cannot_be_exported(client):
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]

    assert (await client.put(f"/projects/{project_id}/framing/4:5", json={})).status_code == 400
    too_far = await client.put(f"/projects/{project_id}/framing/9:16", json={"zoom": 11})
    assert too_far.status_code == 422
    plaid = await client.put(f"/projects/{project_id}/framing/9:16", json={"background": "plaid"})
    assert plaid.status_code == 422


async def test_text_layers_are_a_list_like_subtitles(client):
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]

    top = {"9:16": {"x": 0.5, "y": 0.15}}
    layers = [
        {"id": "a", "text": "A title", "style": "title", "size": 1.4, "at": top},
        {
            "id": "b",
            "text": "PART - 7",
            "style": "outline",
            "color": "#ff8800",
            "bold": True,
            "start_ms": 1000,
            "end_ms": 4000,
        },
        {"id": "c", "text": "third", "style": "pop"},
    ]
    r = await client.put(f"/projects/{project_id}/texts", json={"layers": layers})
    assert r.status_code == 200, r.text
    listed = next(p for p in (await client.get("/projects")).json() if p["id"] == project_id)
    got = listed["texts"]["layers"]
    assert [x["id"] for x in got] == ["a", "b", "c"]
    assert got[1]["color"] == "#ff8800" and got[1]["end_ms"] == 4000
    assert got[0]["at"]["9:16"] == {"x": 0.5, "y": 0.15}

    bad = {"id": "x", "text": "t", "start_ms": 3000, "end_ms": 1000}
    r = await client.put(f"/projects/{project_id}/texts", json={"layers": [bad]})
    assert r.status_code == 400
    r = await client.put(
        f"/projects/{project_id}/texts", json={"layers": [{"id": "x", "style": "comic"}]}
    )
    assert r.status_code == 422


@pytest.fixture
def sticker_catalogue(tmp_path, monkeypatch):
    """Two stickers of the tests' own, so these do not depend on what is in `stickers/`."""
    (tmp_path / "bell").mkdir()
    (tmp_path / "bell" / "neon.webm").write_bytes(b"webm")
    (tmp_path / "like").mkdir()
    (tmp_path / "like" / "red.png").write_bytes(b"png")
    found = {
        "bell/neon": stickers.Sticker(
            key="bell/neon", path=tmp_path / "bell" / "neon.webm", animated=True,
            duration_ms=2000, width=512, height=288, box=(96, 118, 338, 140),
        ),
        "like/red": stickers.Sticker(
            key="like/red", path=tmp_path / "like" / "red.png", animated=False,
            duration_ms=0, width=512, height=512, box=(0, 0, 512, 512),
        ),
    }  # fmt: skip
    monkeypatch.setattr(stickers, "catalogue", lambda: found)
    return found


async def test_stickers_are_a_list_like_text_layers(client, sticker_catalogue):
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]

    layers = [
        {"id": "a", "sticker": "bell/neon", "size": 1.5, "at": {"9:16": {"x": 0.5, "y": 0.8}}},
        {"id": "b", "sticker": "like/red", "loop": False, "start_ms": 1000, "end_ms": 4000},
    ]
    r = await client.put(f"/projects/{project_id}/stickers", json={"layers": layers})
    assert r.status_code == 200, r.text
    listed = next(p for p in (await client.get("/projects")).json() if p["id"] == project_id)
    got = listed["stickers"]["layers"]
    assert [x["id"] for x in got] == ["a", "b"]
    assert got[0]["size"] == 1.5 and got[0]["loop"] is True
    assert got[1]["loop"] is False and got[1]["end_ms"] == 4000

    def put(*layer: dict[str, object]):
        return client.put(f"/projects/{project_id}/stickers", json={"layers": list(layer)})

    assert (await put({"id": "x", "sticker": "bell/gold"})).status_code == 400, "not one"
    late = {"id": "x", "sticker": "bell/neon", "start_ms": 3000, "end_ms": 1000}
    assert (await put(late)).status_code == 400
    odd = {"id": "x", "sticker": "bell/neon", "at": {"3:7": {"x": 0.5, "y": 0.5}}}
    assert (await put(odd)).status_code == 400
    assert (await put({"id": "x", "sticker": "../etc/passwd"})).status_code == 422
    many = [{"id": str(i), "sticker": "bell/neon"} for i in range(11)]
    assert (await put(*many)).status_code == 422, "ten at most: each is an overlay"


async def test_the_sticker_catalogue_and_its_files_are_public(api, sticker_catalogue):
    """The editor plays the file the renderer burns in, from a `<video>` with no credentials —
    so asked here with none."""
    client = api
    listed = (await client.get("/stickers")).json()
    assert [s["key"] for s in listed] == ["bell/neon", "like/red"]
    bell = listed[0]
    assert (bell["kind"], bell["style"], bell["animated"]) == ("bell", "neon", True)
    assert bell["box"] == [96, 118, 338, 140]

    r = await client.get(bell["url"])
    assert r.status_code == 200 and r.content == b"webm"
    assert r.headers["content-type"] == "video/webm"
    assert (await client.get("/stickers/like/red.png")).headers["content-type"] == "image/png"
    assert (await client.get("/stickers/bell/gold.webm")).status_code == 404
    assert (await client.get("/stickers/bell/..%2Findex.json")).status_code == 404


async def test_text_styles_carry_the_renderers_css(client):
    styles = (await client.get("/projects/text-styles")).json()
    ids = {x["id"] for x in styles}
    assert {"title", "outline", "tag", "halo"} <= ids
    assert "pop" not in ids, "the amber plate is gone"
    assert all(x["css"] for x in styles)


async def test_fonts_are_served_to_the_editor(api):
    """Public — a web font carries no account data — and only catalogue names are served."""
    listing = (await api.get("/fonts")).json()
    assert {t["id"] for t in listing["typefaces"]} == {"sans", "serif", *fonts.SCRIPT_FACES}
    my = next(x for x in listing["languages"] if x["code"] == "my")
    assert my["stacks"]["serif"][0] == "Noto Serif Myanmar"
    #: A Burmese face leads a Burmese line, with its own centring for the preview.
    assert my["stacks"]["khyay"][0] == "Myanmar Khyay"
    assert my["ink_shifts"]["khyay"] == fonts.SCRIPT_FACES["khyay"].ink_shift
    assert (await api.get("/fonts/..%2F..%2Fpyproject.toml")).status_code == 404
    assert (await api.get("/fonts/NotARealFace-Bold.ttf")).status_code == 404


async def test_replace_all_rewrites_many_lines_in_one_go(client):
    """Find-and-replace's write: every changed line in one request, into the field the renderer
    burns in — and the same call with the old words is its undo."""
    r = await client.post("/projects", json={"brief": "Ko Ko went home. Ko Ko slept. The end."})
    assert r.status_code == 201, r.text
    project_id = (await client.get("/projects")).json()[0]["id"]
    plan = (await client.get(f"/projects/{project_id}/plan")).json()
    before = {s["id"]: s["script_line"] for s in plan["scenes"]}
    edits = [
        {"scene_id": sid, "text": text.replace("Ko Ko", "Aung Aung")}
        for sid, text in before.items()
        if "Ko Ko" in text
    ]
    assert len(edits) == 2

    r = await client.post(f"/projects/{project_id}/lines", json={"lines": edits})
    assert r.status_code == 200, r.text
    assert r.json() == {"changed": 2}
    after = (await client.get(f"/projects/{project_id}/plan")).json()["scenes"]
    renamed = [s for s in after if "Aung Aung" in s["script_line"]]
    assert len(renamed) == 2
    assert all(s["caption"] == s["script_line"] for s in renamed), "the burnt-in field too"

    undo = [{"scene_id": e["scene_id"], "text": before[e["scene_id"]]} for e in edits]
    r = await client.post(f"/projects/{project_id}/lines", json={"lines": undo})
    assert r.status_code == 200
    restored = (await client.get(f"/projects/{project_id}/plan")).json()["scenes"]
    assert {s["id"]: s["script_line"] for s in restored} == before

    stranger = {"scene_id": str(uuid.uuid4()), "text": "x"}
    r = await client.post(f"/projects/{project_id}/lines", json={"lines": [stranger]})
    assert r.status_code == 400


async def test_blur_regions_are_kept_on_the_project(client):
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]
    regions = [
        {"id": "a", "shape": "rect", "x": 0.1, "y": 0.8, "w": 0.8, "h": 0.15},
        {"id": "b", "shape": "ellipse", "x": 0.8, "y": 0.05, "w": 0.15, "h": 0.1,
         "strength": 80, "start_ms": 1000, "end_ms": 3000},
    ]  # fmt: skip
    r = await client.put(f"/projects/{project_id}/blurs", json={"regions": regions})
    assert r.status_code == 200, r.text
    listed = next(p for p in (await client.get("/projects")).json() if p["id"] == project_id)
    assert [x["shape"] for x in listed["blurs"]["regions"]] == ["rect", "ellipse"]

    off = {"id": "c", "x": 0.9, "y": 0.1, "w": 0.5, "h": 0.1}
    r = await client.put(f"/projects/{project_id}/blurs", json={"regions": [off]})
    assert r.status_code == 400, "runs off the picture"


async def _upload_video(client, tmp_path, name: str, seconds: int):
    from lumina.execution.compose import ffmpeg

    path = tmp_path / name
    await ffmpeg.run(
        "-f", "lavfi", "-i", f"color=c=gray:s=320x180:d={seconds}:r=10",
        "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(path),
    )  # fmt: skip
    r = await client.post("/uploads", files={"file": (name, path.read_bytes(), "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["asset_id"]


async def _upload_srt(client, text: str):
    r = await client.post(
        "/uploads", files={"file": ("t.srt", text.encode(), "application/x-subrip")}
    )
    assert r.status_code == 201, r.text
    return r.json()["asset_id"]


async def test_the_edit_trims_and_joins_through_the_api(client, tmp_path):
    first = await _upload_video(client, tmp_path, "one.mp4", 4)
    srt = await _upload_srt(client, "1\n00:00:00,500 --> 00:00:01,500\nHello there\n")
    r = await client.post(
        "/projects",
        json={
            "brief": "one.mp4",
            "recipe": "subtitle_only",
            "source_asset_id": first,
            "transcript_asset_id": srt,
        },
    )
    assert r.status_code == 201, r.text
    project_id = r.json()["project_id"]

    seq = (await client.get(f"/projects/{project_id}/sequence")).json()
    assert len(seq["clips"]) == 1 and seq["total_ms"] > 3900, "untouched: the whole upload"

    second = await _upload_video(client, tmp_path, "two.mp4", 3)
    srt2 = await _upload_srt(client, "1\n00:00:01,000 --> 00:00:02,000\nSecond video\n")
    r = await client.post(
        f"/projects/{project_id}/clips", json={"asset_id": second, "transcript_asset_id": srt2}
    )
    assert r.status_code == 200, r.text
    joined = r.json()
    assert [c["asset_id"] for c in joined["clips"]] == [first, second]
    plan = (await client.get(f"/projects/{project_id}/plan")).json()
    assert any(
        s["script_line"] == "Second video" and s["source_asset_id"] == second
        for s in plan["scenes"]
    ), "the joined video's lines, marked as its own"

    trimmed = [
        {**joined["clips"][0], "in_ms": 1000},
        joined["clips"][1],
    ]
    r = await client.put(f"/projects/{project_id}/sequence", json={"clips": trimmed})
    assert r.status_code == 200, r.text
    assert r.json()["total_ms"] == joined["total_ms"] - 1000

    stranger = await _upload_video(client, tmp_path, "three.mp4", 2)
    bad = [{"id": "x", "asset_id": stranger, "in_ms": 0, "out_ms": 1000}]
    r = await client.put(f"/projects/{project_id}/sequence", json={"clips": bad})
    assert r.status_code == 400, "only uploads joined to this project"
    past = [{**joined["clips"][0], "out_ms": 99_000}]
    assert (
        await client.put(f"/projects/{project_id}/sequence", json={"clips": past})
    ).status_code == 400


async def test_editing_is_for_footage_projects(client):
    await client.post("/projects", json={"brief": "One. Two. Three."})
    project_id = (await client.get("/projects")).json()[0]["id"]
    assert (await client.get(f"/projects/{project_id}/sequence")).status_code == 409


async def test_your_videos_knows_which_were_exported(client, engine, tmp_path):
    """Your videos shelves a project under "Exported" once a shape has a finished file —
    and only then: a render that is still queued is work in progress, not an export."""
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from lumina.db.models import Render

    video = await _upload_video(client, tmp_path, "e.mp4", 3)
    srt = await _upload_srt(client, "1\n00:00:00,500 --> 00:00:01,500\nHello\n")
    r = await client.post(
        "/projects",
        json={
            "brief": "e.mp4",
            "recipe": "subtitle_only",
            "source_asset_id": video,
            "transcript_asset_id": srt,
        },
    )
    project_id = r.json()["project_id"]

    def row():
        return next(p for p in listed if p["id"] == project_id)

    listed = (await client.get("/projects")).json()
    assert (row()["exported"], row()["exported_at"]) == ([], None)

    await client.post(f"/renders/project/{project_id}", json={"aspects": ["9:16", "16:9"]})
    listed = (await client.get("/projects")).json()
    assert row()["exported"] == [], "queued is not exported"

    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        await s.execute(
            update(Render)
            .where(Render.project_id == project_id, Render.aspect == "9:16")
            .values(status="ready")
        )
        await s.commit()
    listed = (await client.get("/projects")).json()
    assert row()["exported"] == ["9:16"]
    assert row()["exported_at"] is not None


async def test_a_render_made_before_an_edit_is_marked_out_of_date(client, engine, tmp_path):
    """The delivery screen showed an older file as the video while the editor showed the edits.
    A render remembers what it was made from; one made before the latest edits is `stale`,
    for the shape the edit touched — and putting the edit back makes it current again."""
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from lumina.db.models import Render

    video = await _upload_video(client, tmp_path, "s.mp4", 3)
    srt = await _upload_srt(client, "1\n00:00:00,500 --> 00:00:01,500\nHello\n")
    r = await client.post(
        "/projects",
        json={
            "brief": "s.mp4",
            "recipe": "subtitle_only",
            "source_asset_id": video,
            "transcript_asset_id": srt,
        },
    )
    assert r.status_code == 201, r.text
    project_id = r.json()["project_id"]
    look = {"caption_style": "outline", "caption_bottom": 0.16, "caption_scale": 1.0}
    r = await client.post(
        f"/renders/project/{project_id}", json={"aspects": ["9:16", "16:9"], **look}
    )
    assert r.status_code in (200, 201), r.text
    # Mark them finished, as the render pool would.
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        await s.execute(update(Render).values(status="ready"))
        await s.commit()

    def stale(rows):
        return {x["aspect"]: x["stale"] for x in rows}

    rows = (await client.get(f"/renders/project/{project_id}")).json()
    assert stale(rows) == {"9:16": False, "16:9": False}, "made from what the editor shows"

    await client.put(f"/projects/{project_id}/framing/9:16", json={"zoom": 2.0})
    assert stale((await client.get(f"/renders/project/{project_id}")).json()) == {
        "9:16": True,
        "16:9": False,
    }, "only the shape the edit touched"

    await client.put(f"/projects/{project_id}/framing/9:16", json={})
    assert not any(stale((await client.get(f"/renders/project/{project_id}")).json()).values())

    # A caption face is part of the look, so choosing another puts every shape out of date.
    await client.patch("/channel", json={"identity": {"caption_typeface": "serif"}})
    assert all(stale((await client.get(f"/renders/project/{project_id}")).json()).values())
    await client.patch("/channel", json={"identity": {"caption_typeface": "sans"}})
    assert not any(stale((await client.get(f"/renders/project/{project_id}")).json()).values())

    # So are the captions' own colour and weight.
    await client.patch("/channel", json={"identity": {"caption_color": "#ff3366"}})
    assert all(stale((await client.get(f"/renders/project/{project_id}")).json()).values())


async def test_someone_elses_project_is_answered_as_if_it_did_not_exist(client, engine):
    """Every route that takes a project, plan, scene, render or job id checks whose it is.

    Several did not: the scene routes, the plan, its quote, its exports, its event stream and
    every job took any id from anyone — and `GET /jobs` listed every account's jobs. 404, not
    403, so an id that leaked does not even confirm the thing exists.
    """
    plan = (await client.post("/projects", json={"brief": "One. Two. Three."})).json()
    project_id = (await client.get("/projects")).json()[0]["id"]
    scene_id, plan_id = plan["scenes"][0]["id"], plan["id"]
    queued = await client.post(f"/projects/{project_id}/draft")
    assert queued.status_code == 202
    mine = (await client.get("/jobs", params={"project_id": project_id})).json()
    assert mine, "the owner sees their own jobs"
    job_id = mine[0]["id"]

    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        other = User(email=f"{uuid.uuid4()}@example.com")
        s.add(other)
        await s.flush()
        s.add(Channel(user_id=other.id, name="Other", language="en", identity={}))
        await Ledger(s).grant(other.id, Cents(500))
        await s.commit()
        stranger = str(other.id)

    tries = [
        ("GET", f"/projects/{project_id}/plan"),
        ("POST", f"/projects/{project_id}/draft"),
        ("GET", f"/credits/quote/{project_id}"),
        ("GET", f"/renders/project/{project_id}"),
        ("POST", f"/renders/project/{project_id}"),
        ("GET", f"/events/plan/{plan_id}"),
        ("GET", f"/scenes/{scene_id}"),
        ("PATCH", f"/scenes/{scene_id}"),
        ("DELETE", f"/scenes/{scene_id}"),
        ("POST", f"/scenes/{scene_id}/name-source"),
        ("POST", f"/scenes/{scene_id}/revert"),
        ("POST", f"/scenes/{scene_id}/move"),
        ("POST", f"/scenes/{scene_id}/regenerate"),
        ("POST", f"/scenes/plan/{plan_id}"),
        ("POST", f"/scenes/plan/{plan_id}/shift"),
        ("POST", f"/scenes/plan/{plan_id}/shift/reset"),
        ("GET", f"/jobs/{job_id}"),
        ("POST", f"/jobs/{job_id}/retry"),
        ("GET", f"/jobs?project_id={project_id}"),
    ]
    bodies = {
        "PATCH": {"prompt": "taken over"},
        "POST": {"spelled": "x", "line": "x", "index": 0, "prompt": "x", "aspects": ["9:16"]},
    }
    for method, path in tries:
        r = await client.request(
            method,
            path,
            headers={"X-Lumina-User": stranger},
            json=bodies.get(method),
        )
        assert r.status_code == 404, (method, path, r.status_code, r.text[:200])

    everything = (await client.get("/jobs", headers={"X-Lumina-User": stranger})).json()
    assert everything == [], "an unscoped job list is the asker's own jobs, not everyone's"
    still = (await client.get(f"/scenes/{scene_id}")).json()
    assert still["prompt"] != "taken over"
