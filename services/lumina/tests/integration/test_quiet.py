"""A recap's dead air: where its voice stops inside its lines, found for the editor to cut.

The voice track is written here sample by sample — a tone, with silence where it is known — so
what counts as dead air is exact: the silence inside a voiced line is, and silence where no
line is voiced is not, because the original's own sound plays there. Nothing reaches a paid
service: measuring is numpy over the track's samples.
"""

from __future__ import annotations

import io
import os
import uuid
import wave

import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.db.base import get_session
from lumina.db.models import Asset, Channel, Job, Plan, Project, Scene, User
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.plan import SceneState, Tier
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.router import Router
from lumina.execution.stages import Ctx, quiet
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

RATE = 24_000
#: Where the voice speaks, in ms: a line that ends 4 s early, then one that fills its window.
SPEAKS = [(0, 2_000), (6_000, 8_000)]
LENGTH_MS = 12_000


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


def _track() -> bytes:
    """A 16-bit mono wav: a tone where `SPEAKS` says, digital silence everywhere else — and
    random last samples, so every run's track is bytes of its own. Assets are deduplicated,
    and one random sample of nineteen values met a track an earlier run had already measured,
    which answered `ready` before anything was queued. Far below the speech floor either way."""
    t = np.arange(RATE * LENGTH_MS // 1000) / RATE
    on = np.zeros_like(t, dtype=bool)
    for a, b in SPEAKS:
        on |= (t >= a / 1000) & (t < b / 1000)
    samples = np.where(on, 8000 * np.sin(2 * np.pi * 300 * t), 0).astype(np.int16)
    samples[-16:] = np.random.default_rng().integers(1, 20, size=16)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())
    return out.getvalue()


async def _recap(maker) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A recap with a voice track: two voiced lines over 0-8 s and one unvoiced at 9-12 s."""
    async with maker() as s:
        user = User(email=f"{uuid.uuid4()}@example.com")
        s.add(user)
        await s.flush()
        channel = Channel(user_id=user.id, name="T", language="my", identity={})
        s.add(channel)
        await s.flush()
        store = AssetStore(s)
        source = await store.put_bytes(
            uuid.uuid4().bytes, kind=AssetKind.VIDEO, mime="video/mp4", duration_ms=LENGTH_MS
        )
        voice = await store.put_bytes(
            _track(), kind=AssetKind.AUDIO, mime="audio/wav", duration_ms=LENGTH_MS
        )
        project = Project(
            channel_id=channel.id,
            title="Recap",
            recipe="recap",
            language="my",
            source_asset_id=source.id,
        )
        s.add(project)
        await s.flush()
        plan = Plan(project_id=project.id, version=1, content={})
        s.add(plan)
        await s.flush()
        project.current_plan_id = plan.id
        for i, (at, ms, voiced) in enumerate(
            [(0, 6_000, True), (6_000, 2_000, True), (9_000, 3_000, False)]
        ):
            s.add(
                Scene(
                    plan_id=plan.id,
                    index=i,
                    prompt="",
                    script_line="ကျွန်မဟာ အိမ်တော်ကို ပြန်ရောက်လာခဲ့ပါတယ်။",
                    duration_ms=ms,
                    source_start_ms=at,
                    vo_asset_id=voice.id if voiced else None,
                    tier=Tier.STOCK.value,
                    state=SceneState.DRAFT.value,
                    ref_asset_ids=[],
                )
            )
        await s.commit()
        return user.id, project.id, voice.id


async def _jobs(maker, voice: uuid.UUID) -> list[Job]:
    async with maker() as s:
        rows = await s.scalars(select(Job).where(Job.stage == Stage.QUIET.value))
        return [j for j in rows if j.payload.get("asset_id") == str(voice)]


async def test_a_recaps_silence_inside_its_lines_is_found_once(api, maker) -> None:
    user, project, voice = await _recap(maker)
    headers = {"X-Lumina-User": str(user)}

    #: Not measured yet: the editor is told to wait, and the track is queued — once.
    first = await api.get(f"/projects/{project}/quiet", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json() == {"state": "finding", "spans": []}
    await api.get(f"/projects/{project}/quiet", headers=headers)
    (job,) = await _jobs(maker, voice)

    async with maker() as s:
        ctx = Ctx(
            session=s,
            router=Router(providers=[FakeProvider()]),
            assets=AssetStore(s),
            ledger=Ledger(s),
        )
        assert await quiet.run(ctx, job.payload) == {"quiet": 2}
        await s.commit()
        #: Kept on the track's row, every silence over half a second: 2-6 s and 8-12 s.
        row = await s.get(Asset, voice)
        assert row is not None
        assert row.provenance["quiet"] == [[2_000, 6_000], [8_000, 12_000]]

    #: Only the silence inside a voiced line is dead air. After 8 s the original plays: no
    #: line is voiced from 8 to 9 s, and the line at 9 s has no voice.
    done = (await api.get(f"/projects/{project}/quiet", headers=headers)).json()
    source = (await api.get(f"/projects/{project}", headers=headers)).json()["source_asset_id"]
    assert done == {
        "state": "ready",
        "spans": [{"asset_id": source, "start_ms": 2_000, "end_ms": 6_000}],
    }
