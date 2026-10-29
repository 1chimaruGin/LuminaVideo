"""Anthropic: Claude, for text."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from lumina.config import get_settings
from lumina.platform.ai.kinds import Answer, Ask, Image, Need

if TYPE_CHECKING:
    from anthropic import AsyncAnthropic


def has_key() -> bool:
    return bool(get_settings().anthropic_api_key)


class Claude:
    name = "claude"
    needs: frozenset[Need] = frozenset({"images"})

    def _client(self) -> AsyncAnthropic:
        from anthropic import AsyncAnthropic

        return AsyncAnthropic(api_key=get_settings().anthropic_api_key)

    def _model(self, ask: Ask) -> str:
        settings = get_settings()
        return settings.fast_model if ask.tier == "fast" else settings.planner_model

    def _request(self, ask: Ask) -> dict[str, Any]:
        """The arguments both calls share."""
        request: dict[str, Any] = {
            "model": self._model(ask),
            "max_tokens": ask.max_tokens,
            "messages": [{"role": "user", "content": _content(ask)}],
        }
        #: As blocks, because `parse()` takes no top-level `cache_control`: the breakpoint has
        #: to sit on a block.
        system: list[dict[str, Any]] = [
            {"type": "text", "text": text} for text in ask.system if text
        ]
        for block in system[: ask.cached]:
            block["cache_control"] = {"type": "ephemeral"}
        if system:
            request["system"] = system
        if ask.think:
            request["thinking"] = {"type": "adaptive"}
        return request

    async def structured[T: BaseModel](self, ask: Ask, schema: type[T]) -> Answer[T]:
        request = self._request(ask)
        response = await self._client().messages.parse(**request, output_format=schema)
        return Answer(response.parsed_output, request["model"])

    async def text(self, ask: Ask) -> Answer[str]:
        request = self._request(ask)
        response = await self._client().messages.create(**request)
        said = "".join(b.text for b in response.content if b.type == "text")
        return Answer(said, request["model"])


def _content(ask: Ask) -> str | list[dict[str, Any]]:
    """The user turn. A lone text part goes as a plain string, as every text-only call here
    always sent it; anything with a picture goes as blocks."""
    if len(ask.parts) == 1 and isinstance(ask.parts[0], str):
        return ask.parts[0]
    return [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": p.mime_type,
                "data": base64.b64encode(p.data).decode(),
            },
        }
        if isinstance(p, Image)
        else {"type": "text", "text": p}
        for p in ask.parts
    ]
