"""Your account: how you sign in, a copy of your data, and leaving. And, for the team, credits.

Everything here acts on the signed-in account and nothing else. The two that cannot be undone
— a new password, and deleting the account — ask for proof first: the current password, and
for deletion the account's own address typed out as well, so a tap in the wrong place is not
enough.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from sqlalchemy import String, cast, delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from lumina.api.deps import CurrentChannel, CurrentUser, Session
from lumina.api.schemas import (
    AccountIn,
    AccountOut,
    DeleteAccountIn,
    GrantIn,
    GrantOut,
    LinkedOut,
    LinkOut,
    PasswordIn,
    ProviderOut,
)
from lumina.config import get_settings
from lumina.db.models import (
    Asset,
    Channel,
    Episode,
    LedgerEntry,
    OAuthIdentity,
    Plan,
    Project,
    Render,
    Sample,
    Scene,
    Show,
    User,
)
from lumina.domain.money import Cents
from lumina.execution import clone
from lumina.platform import auth, oauth
from lumina.state.channels import clone_of
from lumina.state.ledger import Ledger
from lumina.state.retention import delete_bytes

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/account", tags=["account"])

#: Said for a wrong current password, here and on deletion alike.
_WRONG_PASSWORD = "That is not your current password"


#: A picture bigger than this is not an avatar: the Studio sends a 256-pixel square.
_AVATAR_MOST = 2 * 1024 * 1024


@router.get("", response_model=AccountOut)
async def account(session: Session, user: CurrentUser) -> AccountOut:
    """How this account signs in, which providers could be added, and whether it is an admin."""
    return await _account_out(session, user)


@router.patch("", response_model=AccountOut)
async def edit_account(body: AccountIn, session: Session, user: CurrentUser) -> AccountOut:
    """A new name, or a new picture (uploaded first through `/uploads`), or the picture off.

    A picture replaced or taken off is deleted when nothing else uses the same file.
    """
    sent = body.model_fields_set
    if "display_name" in sent:
        name = (body.display_name or "").strip()
        if not name:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Type a name")
        user.display_name = name
    old = user.avatar_asset_id
    if "avatar_asset_id" in sent:
        if body.avatar_asset_id is not None:
            picture = await session.get(Asset, body.avatar_asset_id)
            if picture is None or not picture.mime.startswith("image/"):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a picture")
            if picture.bytes > _AVATAR_MOST:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "That picture is too big"
                )
        user.avatar_asset_id = body.avatar_asset_id
    await session.commit()
    if old is not None and old != user.avatar_asset_id:
        await _drop_unused(session, [old])
    log.info("account.edited", user=str(user.id), changed=sorted(sent))
    return await _account_out(session, user)


async def _account_out(session: Session, user: User) -> AccountOut:
    linked = list(
        await session.scalars(select(OAuthIdentity).where(OAuthIdentity.user_id == user.id))
    )
    joined = {i.provider for i in linked}
    return AccountOut(
        email=user.email,
        display_name=user.display_name,
        avatar_asset_id=user.avatar_asset_id,
        has_password=bool(user.password_hash),
        linked=[LinkedOut(provider=i.provider, email=i.email) for i in linked],
        linkable=[
            ProviderOut(**p) for p in oauth.available() if p["enabled"] and p["id"] not in joined
        ],
        is_admin=get_settings().is_admin(user.email),
    )


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(body: PasswordIn, session: Session, user: CurrentUser) -> Response:
    """Set a new password.

    The current one is required when there is one, so a session left open on a shared screen
    cannot be turned into a lost account. An account made with Google or GitHub has none, and
    sets its first one here without it.
    """
    if user.password_hash and not auth.verify_password(user.password_hash, body.current or ""):
        raise HTTPException(status.HTTP_403_FORBIDDEN, _WRONG_PASSWORD)
    user.password_hash = auth.hash_password(body.new)
    await session.commit()
    log.info("account.password", user=str(user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/link/{provider}", response_model=LinkOut)
async def link(provider: str, user: CurrentUser, next: str | None = None) -> LinkOut:
    """Where to send the browser to join a provider to this account.

    A POST that returns the address, not a redirect: the browser cannot attach the session to a
    plain navigation, and the state minted here is what says which account asked.
    """
    if provider not in oauth.PROVIDERS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown provider {provider}")
    if not oauth.configured(provider):
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"{provider} sign-in is not configured on this server",
        )
    state = oauth.issue_state(provider, next, link_user=user.id)
    return LinkOut(url=oauth.authorize_url(provider, state))


@router.delete("/link/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink(provider: str, session: Session, user: CurrentUser) -> Response:
    """Take a provider off the account — unless it is the only way left to sign in."""
    linked = list(
        await session.scalars(select(OAuthIdentity).where(OAuthIdentity.user_id == user.id))
    )
    gone = [i for i in linked if i.provider == provider]
    if not gone:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "that provider is not joined")
    if not user.password_hash and len(linked) == len(gone):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Set a password first — otherwise there would be no way left to sign in",
        )
    for i in gone:
        await session.delete(i)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/export")
async def export(session: Session, user: CurrentUser, channel: CurrentChannel) -> Response:
    """Everything the account holds, as one JSON file to keep.

    The words of every video, every credit movement, the channel's settings and which videos
    were exported. The video files themselves are not inside — they are large, and each one
    downloads from its video's Export page; the file lists them so nothing is a surprise.
    """
    projects = list(
        await session.scalars(
            select(Project).where(Project.channel_id == channel.id).order_by(Project.created_at)
        )
    )
    videos: list[dict[str, Any]] = []
    for p in projects:
        scenes = (
            list(
                await session.scalars(
                    select(Scene).where(Scene.plan_id == p.current_plan_id).order_by(Scene.index)
                )
            )
            if p.current_plan_id
            else []
        )
        renders = list(await session.scalars(select(Render).where(Render.project_id == p.id)))
        videos.append(
            {
                "id": str(p.id),
                "title": p.title,
                "task": p.recipe,
                "language": p.language,
                "spoken_in": p.source_language,
                "voice": p.voice_id,
                "created_at": _iso(p.created_at),
                "updated_at": _iso(p.updated_at),
                "lines": [
                    {
                        "said": s.script_line,
                        "on_screen": s.caption,
                        "translations": s.translations,
                        "picture": s.prompt,
                        "length_ms": s.duration_ms,
                    }
                    for s in scenes
                ],
                "exports": [
                    {"shape": r.aspect, "status": r.status, "made_at": _iso(r.created_at)}
                    for r in renders
                ],
            }
        )
    ledger = list(
        await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.user_id == user.id)
            .order_by(LedgerEntry.created_at)
        )
    )
    available, _, _ = await Ledger(session).balance(user.id)
    body = {
        "exported_at": datetime.now(UTC).isoformat(),
        "account": {
            "email": user.email,
            "name": user.display_name,
            "picture": str(user.avatar_asset_id) if user.avatar_asset_id else None,
            "created_at": _iso(user.created_at),
        },
        "channel": {
            "name": channel.name,
            "language": channel.language,
            "identity": channel.identity,
        },
        "credits": {
            "balance": int(available),
            "history": [
                {
                    "kind": e.kind,
                    "amount": int(e.amount),
                    "reason": e.reason,
                    "at": _iso(e.created_at),
                }
                for e in ledger
            ],
        },
        "videos": videos,
        "files": "Each video's files download from its Export page in the Studio.",
    }
    return Response(
        json.dumps(body, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="lumina-my-data.json"'},
    )


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(body: DeleteAccountIn, session: Session, user: CurrentUser) -> Response:
    """Delete the account and everything made in it. There is no undo.

    In order, so a failure part way leaves nothing half-gone that matters:
      1. the made voice is deleted at ElevenLabs — refused if it cannot be, rather than leaving
         a copy of someone's voice behind an account that no longer exists;
      2. the account's rows go in one statement: its channel, videos, lines, exports, jobs,
         credits and sign-in providers all follow by the database's own cascades;
      3. the files only this account used are deleted, row and bytes. Files are shared by
         content — the same upload behind two accounts is stored once — so a file another
         account still points at stays.
    """
    if body.email.strip().lower() != user.email.strip().lower():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Type your account's email exactly"
        )
    if user.password_hash and not auth.verify_password(user.password_hash, body.password or ""):
        raise HTTPException(status.HTTP_403_FORBIDDEN, _WRONG_PASSWORD)

    channels = list(await session.scalars(select(Channel).where(Channel.user_id == user.id)))
    for ch in channels:
        made = clone_of(ch)
        if made is None:
            continue
        try:
            await clone.remove(str(made["id"]))
        except clone.CloneError as exc:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"Your voice could not be deleted yet, so the account was kept: {exc}",
            ) from exc

    candidates = await _files_of(session, user.id, [c.id for c in channels])
    user_id = user.id
    await session.execute(delete(User).where(User.id == user_id))
    await session.commit()
    dropped = await _drop_unused(session, candidates)
    log.info("account.deleted", user=str(user_id), files=dropped)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- the team


admin = APIRouter(prefix="/admin", tags=["admin"])


@admin.post("/credits", response_model=GrantOut)
async def give_credits(body: GrantIn, session: Session, user: CurrentUser) -> GrantOut:
    """Give an account credits by its email — an admin only (`LUMINA_ADMIN_EMAILS`).

    One ordinary grant in the ledger, so it shows in the person's history like any other, with
    the reason given here.
    """
    if not get_settings().is_admin(user.email):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can give credits")
    who = await session.scalar(
        select(User).where(func.lower(User.email) == body.email.strip().lower())
    )
    if who is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No account has that email")
    ledger = Ledger(session)
    await ledger.grant(who.id, Cents(body.amount), reason=body.reason.strip())
    await session.commit()
    available, _, _ = await ledger.balance(who.id)
    log.info("admin.credits", by=str(user.id), to=str(who.id), amount=body.amount)
    return GrantOut(email=who.email, balance=int(available))


# --------------------------------------------------------------------------- files

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


async def _files_of(
    session: Session, user_id: uuid.UUID, channel_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    """Every file this account's rows point at: by column, and by id inside their JSON (a
    joined upload in the edit, a logo, a picture a line shows)."""
    found: set[uuid.UUID] = set()
    texts: list[str] = []
    avatar = await session.scalar(select(User.avatar_asset_id).where(User.id == user_id))
    if avatar:
        found.add(avatar)
    for ch in await session.scalars(select(Channel).where(Channel.id.in_(channel_ids))):
        found.update(x for x in (ch.voice_profile_asset_id, ch.logo_asset_id) if x)
        texts.append(json.dumps(ch.identity or {}))
    projects = list(
        await session.scalars(select(Project).where(Project.channel_id.in_(channel_ids)))
    )
    pids = [p.id for p in projects]
    for p in projects:
        found.update(x for x in (p.source_asset_id, p.transcript_asset_id) if x)
        texts.append(json.dumps([p.sequence, p.texts, p.blurs, p.framing, p.dub_audio]))
    plans = list(await session.scalars(select(Plan).where(Plan.project_id.in_(pids))))
    for pl in plans:
        texts.append(json.dumps(pl.content or {}))
    for s in await session.scalars(select(Scene).where(Scene.plan_id.in_([p.id for p in plans]))):
        found.update(
            x for x in (s.source_asset_id, s.preview_asset_id, s.final_asset_id, s.vo_asset_id) if x
        )
        texts.append(json.dumps(s.ref_asset_ids or []))
    for r in await session.scalars(select(Render).where(Render.project_id.in_(pids))):
        if r.asset_id:
            found.add(r.asset_id)
    mentioned = {uuid.UUID(m) for t in texts for m in _UUID.findall(t)}
    if mentioned:
        found.update(await session.scalars(select(Asset.id).where(Asset.id.in_(mentioned))))
    # Each file's light copy for the editor goes with it.
    for a in await session.scalars(select(Asset).where(Asset.id.in_(list(found)))):
        proxy = (a.provenance or {}).get("proxy")
        if proxy:
            with contextlib.suppress(ValueError):
                found.add(uuid.UUID(str(proxy)))
    return list(found)


async def _drop_unused(session: Session, candidates: list[uuid.UUID]) -> int:
    """Delete each candidate file nothing else points at; keep any that something does.

    Two checks, because references come two ways. A column reference is the database's to
    enforce: deleting the row inside a savepoint fails while anything still points at it. An
    id inside JSON is not enforced, so those are searched for first.
    """
    dropped = 0
    for aid in candidates:
        if await _mentioned_anywhere(session, aid):
            continue
        asset = await session.get(Asset, aid)
        if asset is None:
            continue
        key = asset.storage_key
        try:
            async with session.begin_nested():
                await session.delete(asset)
        except IntegrityError:
            continue
        await session.commit()
        await asyncio.to_thread(delete_bytes, key)
        dropped += 1
    return dropped


async def _mentioned_anywhere(session: Session, aid: uuid.UUID) -> bool:
    needle = f"%{aid}%"
    checks = [
        select(Project.id).where(
            or_(
                *(
                    cast(col, String).like(needle)
                    for col in (
                        Project.sequence,
                        Project.texts,
                        Project.blurs,
                        Project.framing,
                        Project.dub_audio,
                    )
                )
            )
        ),
        select(Plan.id).where(cast(Plan.content, String).like(needle)),
        select(Scene.id).where(cast(Scene.ref_asset_ids, String).like(needle)),
        select(Channel.id).where(cast(Channel.identity, String).like(needle)),
        #: A Series picture, clip, cast sheet or sample strip: ids inside their JSON.
        select(Episode.id).where(
            or_(
                *(
                    cast(col, String).like(needle)
                    for col in (Episode.files, Episode.film, Episode.versions, Episode.character)
                )
            )
        ),
        select(Show.id).where(
            or_(*(cast(col, String).like(needle) for col in (Show.character, Show.roles)))
        ),
        select(Sample.id).where(cast(Sample.strip, String).like(needle)),
        select(Asset.id).where(Asset.id != aid, cast(Asset.provenance, String).like(needle)),
    ]
    for q in checks:
        if await session.scalar(q.limit(1)) is not None:
            return True
    return False


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at else None
