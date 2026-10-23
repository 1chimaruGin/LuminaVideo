"""Gemini's image model, for pictures drawn from other pictures.

Kontext takes one reference, so a scene with the grandfather *and* the bird kept only one of
them, and it followed the scene's words over its picture — glasses the picture never had.
Gemini takes several references and keeps to them, and it knows a longyi from a skirt. It
costs what Kontext costs, so it is preferred for this work (`Capabilities.preferred`) and
fal stays behind it for when Gemini is busy or refuses.

Gemini answers in one call, with the picture inline: `submit` makes it and keeps it, and
`poll` hands it over as a `data:` URL, which the generate stage stores like any download.
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass, field

import httpx
import structlog

from lumina.domain.assets import AssetKind
from lumina.domain.money import Cents
from lumina.domain.plan import Aspect, Tier
from lumina.execution.providers.base import (
    Capabilities,
    GenJob,
    Handle,
    Modality,
    ProviderError,
    ProviderResult,
    ProviderStatus,
    data_uri,
)

log = structlog.get_logger(__name__)

#: What one picture costs us: Gemini 2.5 Flash Image is about 1,300 output tokens at $30 a
#: million — $0.039, rounded up.
PICTURE_CENTS = 4

#: More references than this and the model starts to blend them; a scene names its first
#: three (a person before a place, as its cast is listed).
MAX_REFS = 3


@dataclass
class GeminiImageProvider:
    """Implements `Provider` for `IMAGE_TO_IMAGE`, with up to three references."""

    api_key: str
    model: str = "gemini-2.5-flash-image"
    name: str = "gemini"
    _done: dict[str, ProviderResult] = field(default_factory=dict, init=False)
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            modalities=frozenset({Modality.IMAGE_TO_IMAGE}),
            tiers=frozenset({Tier.STOCK, Tier.IMAGE_MOTION}),
            aspects=frozenset(Aspect),
            languages=frozenset(),
            max_duration_ms=60_000,
            max_refs=MAX_REFS,
            preferred=frozenset({Modality.IMAGE_TO_IMAGE}),
            knows=frozenset({"my"}),
        )
    )

    def estimate(self, job: GenJob) -> Cents:
        return Cents(PICTURE_CENTS)

    async def submit(self, job: GenJob) -> Handle:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
            parts = [await _inline(client, url) for url in job.ref_urls]
            response = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}"
                ":generateContent",
                headers={"x-goog-api-key": self.api_key},
                json={
                    "contents": [{"parts": [*parts, {"text": job.prompt}]}],
                    "generationConfig": {
                        "responseModalities": ["IMAGE"],
                        "imageConfig": {"aspectRatio": job.aspect.value},
                    },
                },
            )
        if response.status_code != 200:
            #: Busy, down or refused: let the router try fal instead.
            raise ProviderError(self.name, f"{response.status_code} {response.text[:200]}")
        body = response.json()
        for candidate in body.get("candidates") or []:
            for part in (candidate.get("content") or {}).get("parts") or []:
                inline = part.get("inlineData") or {}
                if inline.get("data"):
                    ref = uuid.uuid4().hex
                    self._done[ref] = ProviderResult(
                        status=ProviderStatus.SUCCEEDED,
                        url=data_uri(base64.b64decode(inline["data"]), inline["mimeType"]),
                        kind=AssetKind.IMAGE,
                        actual_cost=Cents(PICTURE_CENTS),
                    )
                    return Handle(provider=self.name, provider_ref=ref)
        reason = (body.get("promptFeedback") or {}).get("blockReason") or next(
            (c.get("finishReason") for c in body.get("candidates") or []), "no picture"
        )
        #: A refusal here is not necessarily one at fal: let it try.
        raise ProviderError(self.name, f"no picture ({reason})")

    async def poll(self, handle: Handle) -> ProviderResult:
        return self._done.pop(
            handle.provider_ref,
            ProviderResult(status=ProviderStatus.FAILED, error="the picture was lost; try again"),
        )

    async def cancel(self, handle: Handle) -> None:
        self._done.pop(handle.provider_ref, None)


async def _inline(client: httpx.AsyncClient, url: str) -> dict[str, dict[str, str]]:
    """A reference as Gemini takes it: the bytes inline, from a `data:` URI or a download."""
    if url.startswith("data:"):
        head, _, data = url.partition(",")
        mime = head[5:].split(";")[0] or "image/png"
        return {"inlineData": {"mimeType": mime, "data": data}}
    got = await client.get(url, follow_redirects=True)
    got.raise_for_status()
    mime = got.headers.get("content-type", "image/png").split(";")[0]
    return {"inlineData": {"mimeType": mime, "data": base64.b64encode(got.content).decode()}}
