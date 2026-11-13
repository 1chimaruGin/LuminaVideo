"""Video from a script: the creator's script becomes a narrated video."""

from __future__ import annotations

from fastapi import status

from lumina.api import holds
from lumina.api.deps import (
    CurrentChannel,
    CurrentUser,
    Session,
    usable_voice,
)
from lumina.api.routers.generate._shared import (
    _script,
    _script_price,
    _script_project,
    router,
)
from lumina.api.schemas import (
    CreationOut,
    ScriptQuoteIn,
    ScriptQuoteOut,
    ScriptVideoIn,
)
from lumina.state.ledger import Ledger


@router.post("/script/quote", response_model=ScriptQuoteOut)
async def script_quote(body: ScriptQuoteIn, channel: CurrentChannel) -> ScriptQuoteOut:
    """What a script will cost and how long it runs, before anything is made. Free, and no
    model is asked anything: it is the sentence split and the reading pace."""
    _, _, timed = _script(body.script, channel.language)
    return ScriptQuoteOut(
        lines=len(timed),
        seconds=round(sum(ms for _, ms in timed) / 1000),
        price=_script_price(timed, body.voice_id),
    )


@router.post("/script", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def script_video(
    body: ScriptVideoIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Video from a script: one scene per sentence, the creator's words untouched.

    Nothing is charged here and nothing is drawn yet: the creator lands on the storyboard,
    sees the scenes their script became, and drafts them there. `price` is what that draft
    will hold — the storyboard and its narration — so the Studio can say it before the click.
    Only the pictures are written for them — one per line, in the look they chose.
    """
    language, _, timed = _script(body.script, channel.language)
    await usable_voice(session, channel, language, body.voice_id)
    price = _script_price(timed, body.voice_id)
    available, _, _ = await Ledger(session).balance(user.id)
    if price > available:
        # Refused before the project exists, so a short balance leaves nothing behind to
        # clutter Your videos — the creator tops up and makes it from the same page.
        raise holds.short_of_credits("not enough credits to make this", price, available)
    project = await _script_project(
        session, channel.id, timed, language, body.look, body.aspect, body.voice_id, "script_video"
    )
    return CreationOut(project_id=project.id, price=price)
