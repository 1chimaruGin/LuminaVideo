"""Anthropic: Claude, for text."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from pydantic import BaseModel, ValidationError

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
        try:
            if ask.stream:
                #: Streamed, so a long answer is not held to what one HTTP response may take
                #: (the SDK refuses a large `max_tokens` unstreamed): a translation batch big
                #: enough to need 30,000 tokens is a minute or more of writing.
                async with self._client().messages.stream(
                    **request, output_format=schema
                ) as stream:
                    response = await stream.get_final_message()
            else:
                response = await self._client().messages.parse(**request, output_format=schema)
        except ValidationError:
            #: Structured output always fits the schema once it is finished, so JSON that does
            #: not parse was cut off mid-answer: 80 Burmese lines, thought about, ran past
            #: 16,000 tokens and stopped inside a string (15 November).
            return Answer(None, request["model"], cut_off=True)
        #: Or it thought until the limit and wrote no answer at all — read as a refusal
        #: ("returned nothing… sensitive") until the stop reason was looked at.
        cut_off = response.stop_reason == "max_tokens"
        return Answer(response.parsed_output, request["model"], cut_off=cut_off)

    async def text(self, ask: Ask) -> Answer[str]:
        request = self._request(ask)
        response = await self._client().messages.create(**request)
        said = "".join(b.text for b in response.content if b.type == "text")
        return Answer(said, request["model"], cut_off=response.stop_reason == "max_tokens")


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


#: A searching turn the server paused (its own loop has a cap) is sent back to go on; this many
#: times at most.
CONTINUATIONS = 5


class RefusedError(Exception):
    """Claude declined the request; the reason, when the API gave one."""


async def research(system: str, question: str, *, timeout_s: int = 300) -> tuple[str, list[str]]:
    """An answer looked up on the web with Claude's own search, and the pages it cites.

    The sources are the addresses of the pages its text cites; when it cites none, those its
    searches returned. A paused turn is continued, never re-asked: the answer so far is sent
    back and the server resumes where it was.
    """
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=get_settings().anthropic_api_key, timeout=timeout_s)
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    text, cited, found = "", [], []
    so_far: list[Any] = []
    for _ in range(CONTINUATIONS + 1):
        #: The SDK's overloads type `messages` and `tools` as its own TypedDicts; plain dicts
        #: are what it sends.
        response = await client.beta.messages.create(  # type: ignore[call-overload]
            model=get_settings().research_model,
            max_tokens=16_000,
            system=system,
            messages=messages,
            tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 8}],
            output_config={"effort": "high"},
            #: A request declined by a safeguard is answered by the next model instead.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        so_far.extend(response.content)
        for block in response.content:
            if block.type == "text":
                text += block.text
                for c in getattr(block, "citations", None) or []:
                    url = getattr(c, "url", None)
                    if url and url not in cited:
                        cited.append(url)
            elif block.type == "web_search_tool_result":
                #: A list of results on success; an error object otherwise, which is skipped.
                results = block.content if isinstance(block.content, list) else []
                for r in results:
                    url = getattr(r, "url", None)
                    if url and url not in found:
                        found.append(url)
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise RefusedError(getattr(details, "explanation", None) or "declined")
        if response.stop_reason != "pause_turn":
            break
        #: Everything said so far goes back, and the server resumes the turn.
        messages = [
            {"role": "user", "content": question},
            {"role": "assistant", "content": so_far},
        ]
    return text.strip(), cited or found


def site(url: str) -> str:
    """ "nih.gov" from a page's address."""
    host = urlparse(url).hostname or url
    return host.removeprefix("www.")
