"""Ask Lumina: a request in words, set up as the one tool that makes it."""

from __future__ import annotations

from lumina.api.deps import (
    CurrentChannel,
)
from lumina.api.routers.generate._shared import (
    log,
    router,
)
from lumina.api.schemas import (
    AskIn,
)
from lumina.intelligence import makers
from lumina.intelligence.languages import detect


@router.post("/ask", response_model=makers.ToolAsked)
async def ask(body: AskIn, channel: CurrentChannel) -> makers.ToolAsked:
    """What the creator asked for, as one tool set up to make it. Free and changes nothing:
    the tool opens filled in, and they see its price and press Generate themselves."""
    language = detect(body.text) or channel.language or "en"
    asked = await makers.ask(body.text.strip(), language)
    log.info("generate.ask", tool=asked.tool)
    return asked
