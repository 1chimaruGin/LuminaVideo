"""The Account page's server side: passwords, joining a provider, a copy of your data,
deleting the account, and an admin giving credits. Each one acts on the signed-in account and
no other, and the ones that cannot be undone ask for proof first."""

from __future__ import annotations

import os
import unittest.mock
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lumina.api.main import app
from lumina.config import get_settings
from lumina.db.base import get_session
from lumina.db.models import (
    Asset,
    Channel,
    Episode,
    Job,
    LedgerEntry,
    OAuthIdentity,
    Project,
    User,
)
from lumina.domain.money import Cents
from lumina.platform import auth, oauth
from lumina.state.ledger import Ledger

DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="TEST_DATABASE_URL not set")

PASSWORD = "correct horse battery"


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


async def make_user(maker, *, password: str | None = PASSWORD, credits: int = 500) -> User:
    async with maker() as s:
        u = User(
            email=f"{uuid.uuid4()}@example.com",
            password_hash=auth.hash_password(password) if password else None,
        )
        s.add(u)
        await s.flush()
        s.add(Channel(user_id=u.id, name="Kyi's Kitchen", language="my", identity={}))
        await Ledger(s).grant(u.id, Cents(credits), reason="welcome")
        await s.commit()
        return u


def bearer(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {auth.issue(user.id)}"}


def an_asset() -> Asset:
    return Asset(
        kind="video",
        mime="video/mp4",
        bytes=1,
        sha256=uuid.uuid4().hex,
        storage_key=f"test/{uuid.uuid4()}.mp4",
    )


# --------------------------------------------------------------------------- password


async def test_a_new_password_needs_the_current_one(api, maker):
    user = await make_user(maker)
    wrong = await api.post(
        "/account/password", headers=bearer(user), json={"current": "nope", "new": "a new one!"}
    )
    assert wrong.status_code == 403

    ok = await api.post(
        "/account/password", headers=bearer(user), json={"current": PASSWORD, "new": "a new one!"}
    )
    assert ok.status_code == 204
    signed_in = await api.post(
        "/auth/session", json={"email": user.email, "password": "a new one!"}
    )
    assert signed_in.status_code == 200, "the new password signs in"


async def test_an_account_made_with_a_provider_sets_its_first_password_without_one(api, maker):
    user = await make_user(maker, password=None)
    assert (await api.get("/account", headers=bearer(user))).json()["has_password"] is False
    r = await api.post("/account/password", headers=bearer(user), json={"new": "first one!"})
    assert r.status_code == 204
    assert (await api.get("/account", headers=bearer(user))).json()["has_password"] is True


# --------------------------------------------------------------------------- name and picture


def a_picture(size: int = 2000) -> Asset:
    return Asset(
        kind="image",
        mime="image/jpeg",
        bytes=size,
        sha256=uuid.uuid4().hex,
        storage_key=f"test/{uuid.uuid4()}.jpg",
    )


async def _kept(maker, *assets: Asset, owner: User | None = None) -> list[uuid.UUID]:
    """Stored, and — given `owner` — recorded as that user's upload, as `/uploads` does (#27)."""
    from lumina.state import owners

    async with maker() as s:
        s.add_all(assets)
        await s.flush()
        if owner is not None:
            await owners.claim(s, owner.id, [a.id for a in assets])
        await s.commit()
        return [a.id for a in assets]


async def test_a_new_name_shows_everywhere_the_account_is_named(api, maker):
    user = await make_user(maker)
    r = await api.patch("/account", headers=bearer(user), json={"display_name": "  Kyi Thar  "})
    assert r.status_code == 200 and r.json()["display_name"] == "Kyi Thar"
    me = (await api.get("/auth/session", headers=bearer(user))).json()
    assert me["display_name"] == "Kyi Thar"
    blank = await api.patch("/account", headers=bearer(user), json={"display_name": "   "})
    assert blank.status_code == 422
    assert (await api.get("/account", headers=bearer(user))).json()["display_name"] == "Kyi Thar"


async def test_a_picture_is_set_replaced_and_taken_off(api, maker):
    user = await make_user(maker)
    first, second = await _kept(maker, a_picture(), a_picture(), owner=user)
    r = await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(first)})
    assert r.status_code == 200 and r.json()["avatar_asset_id"] == str(first)
    me = (await api.get("/auth/session", headers=bearer(user))).json()
    assert me["avatar_asset_id"] == str(first)
    #: A name alone leaves the picture where it is.
    await api.patch("/account", headers=bearer(user), json={"display_name": "Kyi"})
    assert (await api.get("/account", headers=bearer(user))).json()["avatar_asset_id"] == str(first)

    r = await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(second)})
    assert r.json()["avatar_asset_id"] == str(second)
    async with maker() as s:
        assert await s.get(Asset, first) is None, "the replaced picture is deleted"

    r = await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": None})
    assert r.json()["avatar_asset_id"] is None
    async with maker() as s:
        assert await s.get(Asset, second) is None


async def test_a_replaced_picture_still_used_elsewhere_is_kept(api, maker):
    """The same bytes are one file: another account's picture, or a Series picture."""
    user, other = await make_user(maker), await make_user(maker)
    shared, drawn, after = await _kept(maker, a_picture(), a_picture(), a_picture())
    await api.patch("/account", headers=bearer(other), json={"avatar_asset_id": str(shared)})
    await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(shared)})
    await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(after)})
    async with maker() as s:
        assert await s.get(Asset, shared) is not None, "still the other account's picture"
        channel = await s.scalar(select(Channel).where(Channel.user_id == user.id))
        assert channel is not None
        s.add(Episode(channel_id=channel.id, format="survive", topic="t", files={"0": str(drawn)}))
        await s.commit()
    await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(drawn)})
    await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": None})
    async with maker() as s:
        assert await s.get(Asset, drawn) is not None, "still an episode's picture"


async def test_only_a_picture_of_a_sensible_size_becomes_one(api, maker):
    user = await make_user(maker)
    video = an_asset()
    huge = a_picture(size=3 * 1024 * 1024)
    video_id, huge_id = await _kept(maker, video, huge)
    for aid in (video_id, huge_id, uuid.uuid4()):
        r = await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(aid)})
        assert r.status_code == 422, r.text
    assert (await api.get("/account", headers=bearer(user))).json()["avatar_asset_id"] is None


async def test_deleting_the_account_takes_its_picture(api, maker):
    user = await make_user(maker)
    (picture,) = await _kept(maker, a_picture(), owner=user)
    await api.patch("/account", headers=bearer(user), json={"avatar_asset_id": str(picture)})
    r = await api.request(
        "DELETE", "/account", headers=bearer(user),
        json={"email": user.email, "password": PASSWORD},
    )  # fmt: skip
    assert r.status_code == 204
    async with maker() as s:
        assert await s.get(Asset, picture) is None


# --------------------------------------------------------------------------- credit history


async def test_the_history_says_what_each_charge_was_and_for_which_video(api, maker):
    """A Series step's hold, its refund, and a voice spoken in the request, named."""
    user = await make_user(maker, credits=500)
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user.id))
        assert channel is not None
        episode = Episode(channel_id=channel.id, format="recipe", topic="t", title="The Slump")
        s.add(episode)
        await s.flush()
        jobs = [
            Job(
                stage="series", pool="light", idempotency_key=f"t-{uuid.uuid4()}",
                payload={"step": step, "episode_id": str(episode.id)},
            )
            for step in ("board", "animate")
        ]  # fmt: skip
        s.add_all(jobs)
        await s.flush()
        ledger = Ledger(s)
        await ledger.reserve(user.id, Cents(60), job_id=jobs[0].id)
        failed = await ledger.reserve(user.id, Cents(63), job_id=jobs[1].id)
        await ledger.refund(failed, "job_failed")
        await ledger.reserve(user.id, Cents(10), reason="speech")
        await s.commit()

    rows = (await api.get("/credits/history", headers=bearer(user))).json()
    said = [(r["kind"], r["amount"], r["step"], r["about"], r["reason"]) for r in rows]
    assert ("reserve", 60, "series.board", "The Slump", None) in said
    assert ("reserve", 63, "series.animate", "The Slump", None) in said
    #: The refund names the step it gave back, from the hold it settles.
    assert ("refund", 63, "series.animate", "The Slump", "job_failed") in said
    assert ("reserve", 10, None, None, "speech") in said
    assert ("grant", 500, None, None, "welcome") in said


async def test_the_month_counts_every_entry_not_one_page(api, maker):
    user = await make_user(maker, credits=500)
    async with maker() as s:
        ledger = Ledger(s)
        for _ in range(60):
            await ledger.reserve(user.id, Cents(1))
        held = await ledger.reserve(user.id, Cents(20))
        await ledger.refund(held, "job_failed")
        await ledger.grant(user.id, Cents(100), reason="beta tester")
        await s.commit()
    r = await api.get(
        "/credits/month", headers=bearer(user), params={"since": "2000-01-01T00:00:00Z"}
    )
    assert r.json() == {"used": 60, "received": 600}
    later = await api.get(
        "/credits/month", headers=bearer(user), params={"since": "2999-01-01T00:00:00Z"}
    )
    assert later.json() == {"used": 0, "received": 0}


# --------------------------------------------------------------------------- providers


async def test_joining_a_provider_is_refused_when_the_server_has_none(api, maker):
    user = await make_user(maker)
    r = await api.post("/account/link/github", headers=bearer(user))
    assert r.status_code == 503


async def test_a_provider_joins_the_account_that_asked(api, maker):
    user = await make_user(maker)
    subject = f"sub-{uuid.uuid4()}"

    async def github(provider: str, code: str) -> oauth.Identity:
        return oauth.Identity("github", subject, "someone-else@example.com", True, "Kyi")

    with unittest.mock.patch.object(oauth, "exchange", github):
        state = oauth.issue_state("github", link_user=user.id)
        r = await api.get(
            "/auth/oauth/github/callback",
            params={"code": "c", "state": state},
            follow_redirects=False,
        )
    assert r.status_code == 303
    assert "linked=github" in r.headers["location"]
    assert "token=" not in r.headers["location"], "joining does not sign anyone in"
    linked = (await api.get("/account", headers=bearer(user))).json()["linked"]
    assert [i["provider"] for i in linked] == ["github"]


async def test_a_provider_already_on_another_account_is_not_moved(api, maker):
    owner = await make_user(maker)
    other = await make_user(maker)
    subject = f"sub-{uuid.uuid4()}"
    async with maker() as s:
        s.add(OAuthIdentity(user_id=owner.id, provider="github", subject=subject, email="o@x.io"))
        await s.commit()

    async def github(provider: str, code: str) -> oauth.Identity:
        return oauth.Identity("github", subject, "o@x.io", True, "Owner")

    with unittest.mock.patch.object(oauth, "exchange", github):
        state = oauth.issue_state("github", link_user=other.id)
        r = await api.get(
            "/auth/oauth/github/callback",
            params={"code": "c", "state": state},
            follow_redirects=False,
        )
    assert "linked=elsewhere" in r.headers["location"]
    async with maker() as s:
        row = await s.scalar(select(OAuthIdentity).where(OAuthIdentity.subject == subject))
        assert row is not None and row.user_id == owner.id


async def test_the_last_way_to_sign_in_cannot_be_taken_off(api, maker):
    user = await make_user(maker, password=None)
    async with maker() as s:
        s.add(
            OAuthIdentity(
                user_id=user.id, provider="google", subject=f"g-{uuid.uuid4()}", email=user.email
            )
        )
        await s.commit()
    r = await api.delete("/account/link/google", headers=bearer(user))
    assert r.status_code == 409


# --------------------------------------------------------------------------- your data


async def test_a_copy_of_your_data_has_your_videos_and_credits(api, maker):
    user = await make_user(maker)
    async with maker() as s:
        channel = await s.scalar(select(Channel).where(Channel.user_id == user.id))
        assert channel is not None
        s.add(Project(channel_id=channel.id, title="Street food", recipe="dub", language="my"))
        await s.commit()
    r = await api.get("/account/export", headers=bearer(user))
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    body = r.json()
    assert body["account"]["email"] == user.email
    assert [v["title"] for v in body["videos"]] == ["Street food"]
    assert body["credits"]["balance"] == 500


# --------------------------------------------------------------------------- leaving


async def test_deleting_asks_for_the_email_and_the_password(api, maker):
    user = await make_user(maker)
    wrong_email = await api.request(
        "DELETE",
        "/account",
        headers=bearer(user),
        json={"email": "not-me@example.com", "password": PASSWORD},
    )
    assert wrong_email.status_code == 422
    wrong_password = await api.request(
        "DELETE", "/account", headers=bearer(user), json={"email": user.email, "password": "no"}
    )
    assert wrong_password.status_code == 403
    async with maker() as s:
        assert await s.get(User, user.id) is not None, "nothing went on a refusal"


async def test_deleting_takes_everything_and_only_files_nobody_else_uses(api, maker):
    user = await make_user(maker)
    neighbour = await make_user(maker)
    async with maker() as s:
        mine, shared = an_asset(), an_asset()
        s.add_all([mine, shared])
        await s.flush()
        channel = await s.scalar(select(Channel).where(Channel.user_id == user.id))
        theirs = await s.scalar(select(Channel).where(Channel.user_id == neighbour.id))
        assert channel is not None and theirs is not None
        s.add(
            Project(
                channel_id=channel.id,
                title="Mine",
                recipe="dub",
                language="my",
                source_asset_id=mine.id,
                sequence={"clips": [{"asset_id": str(shared.id)}]},
            )
        )
        # The same upload, by content, behind someone else's video.
        s.add(
            Project(
                channel_id=theirs.id,
                title="Theirs",
                recipe="dub",
                language="my",
                source_asset_id=shared.id,
            )
        )
        await s.commit()
        mine_id, shared_id = mine.id, shared.id

    r = await api.request(
        "DELETE", "/account", headers=bearer(user), json={"email": user.email, "password": PASSWORD}
    )
    assert r.status_code == 204

    async with maker() as s:
        assert await s.get(User, user.id) is None
        left = await s.scalars(select(LedgerEntry).where(LedgerEntry.user_id == user.id))
        assert not left.all(), "the credit history went with the account"
        assert await s.scalar(select(Project).where(Project.title == "Mine")) is None
        assert await s.get(Asset, mine_id) is None, "a file only this account used is gone"
        assert await s.get(Asset, shared_id) is not None, "a file someone else uses stays"
    assert (await api.get("/account", headers=bearer(user))).status_code == 401


# --------------------------------------------------------------------------- the team


async def test_only_an_admin_gives_credits(api, maker, monkeypatch):
    admin = await make_user(maker)
    creator = await make_user(maker, credits=0)
    body = {"email": creator.email, "amount": 2000, "reason": "beta tester"}

    refused = await api.post("/admin/credits", headers=bearer(creator), json=body)
    assert refused.status_code == 403

    monkeypatch.setattr(get_settings(), "admin_emails", f"x@y.z, {admin.email.upper()}")
    given = await api.post("/admin/credits", headers=bearer(admin), json=body)
    assert given.status_code == 200, given.text
    assert given.json()["balance"] == 2000
    assert (await api.get("/account", headers=bearer(admin))).json()["is_admin"] is True

    nobody = await api.post(
        "/admin/credits", headers=bearer(admin), json={**body, "email": "nobody@example.com"}
    )
    assert nobody.status_code == 404
