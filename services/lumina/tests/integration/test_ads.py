"""Create → Ads: a product photo in, an ad made step by step — script, shots, video.

Claude, Gemini, speech and music are stood in; the routes, the holds, the steps, the database
and the files each leaves are the real code path. Pictures come from the fake provider.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Channel, Episode, User
from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.execution import music as music_mod
from lumina.execution import speak
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import like
from lumina.execution.stages import series as series_stage
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import ads
from lumina.intelligence import recipe as rc
from lumina.intelligence.pricing import AD_BOARD, SERIES_WRITE
from lumina.state import owners
from lumina.state.assets import AssetStore, LocalBlobs
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

#: A one-pixel PNG: what the creator uploaded as their product photo.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d4944415478da6364f8cf00000301010018dd8db0000000"
    "0049454e44ae426082"
)


@pytest.fixture
async def maker():
    eng = create_async_engine(DB or "")
    yield async_sessionmaker(eng, expire_on_commit=False, autoflush=False)
    await eng.dispose()


@pytest.fixture
async def user_id(maker):
    async with maker() as s:
        u = User(email=f"{uuid.uuid4()}@example.com")
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Shop", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(2_000))
        await s.commit()
        return u.id


@pytest.fixture
async def api(maker):
    async def override():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def stood_in(monkeypatch) -> dict[str, list]:
    """No model writes or checks (the ad's own fixed shape is written), Gemini puts the lines
    into Burmese by marking them, and speech and music answer at once."""
    asked: dict[str, list] = {"localize": [], "said": [], "check": []}

    async def localize(lines, language, mixed=False):
        asked["localize"].append(language)
        return lines if language == "en" else [f"[{language}] {x}" for x in lines]

    async def lines(texts, *, language, voice):
        asked["said"].append((language, voice, list(texts)))
        return [b"\0\0" * speak.RATE * 2 for _ in texts]

    async def compose(prompt):
        return b"ID3" + b"\0" * 64

    async def check(image, reference):
        asked["check"].append(len(reference))
        return ads.ProductVerdict(same=True)

    monkeypatch.setattr(ads.ai, "text", lambda *a, **k: None)
    monkeypatch.setattr(ads, "check", check)

    async def ad_localize(lines, language, seconds):
        asked["localize"].append((language, seconds))
        return lines if language == "en" else [f"[{language}] {x}" for x in lines]

    monkeypatch.setattr(rc, "localize", localize)
    monkeypatch.setattr(ads, "localize", ad_localize)
    monkeypatch.setattr(speak, "lines", lines)
    monkeypatch.setattr(music_mod, "compose", compose)
    return asked


def auth(user_id: uuid.UUID) -> dict[str, str]:
    return {"X-Lumina-User": str(user_id)}


def _ctx(s, tmp_path: Path) -> Ctx:
    return Ctx(
        session=s,
        router=Router(providers=[FakeProvider()]),
        assets=AssetStore(s, LocalBlobs(tmp_path)),
        ledger=Ledger(s),
    )


async def _run(maker, tmp_path: Path, payload: dict) -> dict:
    async with maker() as s:
        out = await series_stage.series(_ctx(s, tmp_path), payload)
        await s.commit()
        return out


async def _photo(maker, tmp_path: Path, owner: uuid.UUID, *, mime: str = "image/png") -> str:
    """A file uploaded by `owner`, as the upload route records it (#27)."""
    async with maker() as s:
        asset = await AssetStore(s, LocalBlobs(tmp_path)).put_bytes(
            PNG, kind=AssetKind.IMAGE if mime.startswith("image/") else AssetKind.AUDIO, mime=mime
        )
        await owners.claim(s, owner, [asset.id])
        await s.commit()
        return str(asset.id)


async def _available(maker, user_id) -> int:
    async with maker() as s:
        available, _, _ = await Ledger(s).balance(user_id)
        return int(available)


def _ad(photo: str, **more) -> dict:
    return {
        "format": "ad",
        "language": "my",
        "voice": "m1",
        "ad": {
            "photo_asset_ids": [photo],
            "product": "HANA Rice Water Toner",
            "price": "12,900 Ks",
            "was": "16,500 Ks",
            "offer": "This week only",
            "order": "m.me/hanabeauty",
            "kind": "problem",
            **more,
        },
    }


async def test_an_ad_is_made_from_a_product_photo_step_by_step(
    api, maker, user_id, stood_in, tmp_path
):
    photo = await _photo(maker, tmp_path, user_id)
    before = await _available(maker, user_id)
    r = await api.post("/series/episodes", json=_ad(photo), headers=auth(user_id))
    assert r.status_code == 201, r.text
    ep = r.json()
    eid = ep["id"]
    #: Written straight away from the creator's own words: nothing is looked up.
    assert (ep["format"], ep["state"]) == ("ad", "writing")
    assert ep["topic"] == "HANA Rice Water Toner"
    assert before - await _available(maker, user_id) == int(SERIES_WRITE)
    plan = ep["character"]
    assert plan["look"] == "product" and plan["motion"] == "stills" and plan["one_voice"]
    #: The creator's photo is the product's sheet: nothing is drawn before the shots.
    assert plan["roles"][0]["sheet"] == photo
    assert plan["fonts"] == {"title": "fraunces", "caption": "sagar"}
    run = lambda step, **x: _run(maker, tmp_path, {"step": step, "episode_id": eid, **x})  # noqa: E731

    await run("write")
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(eid))
    #: Five lines for fifteen seconds, each over the product, the offer and the ask last.
    assert e.state == "script" and len(e.film["shots"]) == 5
    assert e.film["ad_roles"][-2:] == ["offer", "order"]
    assert all(s["who"] == ["product"] for s in e.film["shots"])
    assert "12,900 Ks" in e.film["shots"][3]["say"]
    assert "m.me/hanabeauty" in e.film["shots"][4]["say"]
    assert e.film["spoken"][0].startswith("[my]")
    #: Put into Burmese the ad's own short way, for fifteen seconds.
    assert ("my", 15) in stood_in["localize"]

    before = await _available(maker, user_id)
    r = await api.post(f"/series/episodes/{eid}/board", headers=auth(user_id))
    assert r.status_code == 200 and r.json()["state"] == "drawing"
    assert before - await _available(maker, user_id) == int(AD_BOARD)
    await run("board")
    out = (await api.get(f"/series/episodes/{eid}", headers=auth(user_id))).json()
    assert out["state"] == "board", out["problem"]
    assert all(f"pic_{k}" in out["files"] for k in range(5))
    assert out["files"]["sheet_product"] == photo

    r = await api.post(f"/series/episodes/{eid}/animate", headers=auth(user_id))
    assert r.status_code == 200, r.text
    await run("animate")
    r = await api.post(f"/series/episodes/{eid}/make", json={"voice": "m1"}, headers=auth(user_id))
    assert r.status_code == 200, r.text
    await run("make")
    async with maker() as s:
        e = await s.get(Episode, uuid.UUID(eid))
    #: One voice says every line (the episode's own; M1 is not offered here, so it is unset).
    assert len({voice for _, voice, _ in stood_in["said"]}) == 1
    props = like.props(e, "my")
    assert props["composition"] == "Recipe" and len(props["shots"]) == 5
    #: The creator's words, as they typed them, over the offer's shot and on the end card.
    assert props["ad"] == {
        "product": "HANA Rice Water Toner",
        "price": "12,900 Ks",
        "was": "16,500 Ks",
        "offer": "This week only",
        "order": "m.me/hanabeauty",
        "tag_shots": [3],
    }
    #: Sagar for the Burmese captions, falling back to the language's own sans.
    assert props["fonts"]["caption"][0] == "Myanmar Sagar"
    assert "Noto Sans Myanmar" in props["fonts"]["caption"]
    assert props["fonts"]["title"][0] == "Fraunces"
    files = {f["file"] for f in props["font_files"]}
    assert {"fonts/MyanmarSagar-Regular.ttf", "fonts/Fraunces-Regular.ttf"} <= files


async def test_an_ad_needs_a_photo_of_the_product(api, maker, user_id, stood_in, tmp_path):
    r = await api.post("/series/episodes", json={"format": "ad", "language": "my"},
                       headers=auth(user_id))  # fmt: skip
    assert r.status_code == 400
    sound = await _photo(maker, tmp_path, user_id, mime="audio/wav")
    r = await api.post("/series/episodes", json=_ad(sound), headers=auth(user_id))
    assert r.status_code == 400
    r = await api.post("/series/episodes", json=_ad(str(uuid.uuid4())), headers=auth(user_id))
    assert r.status_code == 400


async def test_an_ad_s_fonts_are_the_creator_s_and_an_unknown_one_falls_back(
    api, maker, user_id, stood_in, tmp_path
):
    photo = await _photo(maker, tmp_path, user_id)
    r = await api.post(
        "/series/episodes",
        json=_ad(photo, title_font="bodoni", caption_font="pyidaungsu", seconds=30),
        headers=auth(user_id),
    )
    assert r.status_code == 201, r.text
    assert r.json()["character"]["fonts"] == {"title": "bodoni", "caption": "pyidaungsu"}
    r = await api.post(
        "/series/episodes", json=_ad(photo, caption_font="comic"), headers=auth(user_id)
    )
    assert r.json()["character"]["fonts"]["caption"] == "sans"
