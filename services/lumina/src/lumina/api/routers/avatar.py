"""Create → Talking avatar: a photo says the creator's words, in the voice they pick.

The same two calls as Generate's talking avatar (`api.routers.generate.talking`) — one scene,
the words spoken first and the photo lip-synced to them, one hold — under an address of their
own, open while the rest of Generate stays paused (`api.routers.generate._shared._open`).
"""

from __future__ import annotations

from fastapi import APIRouter, status

from lumina.api.routers.generate.talking import talking_avatar, talking_quote
from lumina.api.schemas import CreationOut, ScriptQuoteOut

router = APIRouter(prefix="/avatar", tags=["avatar"])
router.add_api_route(
    "/quote", talking_quote, methods=["POST"], response_model=ScriptQuoteOut, name="quote"
)
router.add_api_route(
    "",
    talking_avatar,
    methods=["POST"],
    response_model=CreationOut,
    status_code=status.HTTP_202_ACCEPTED,
    name="make",
)
