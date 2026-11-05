"""OpenAI's image model, for a series whose characters must look the same in every picture.

A series made like a creator's sample (`intelligence.recipe`) draws every shot from its cast
sheets: two or three characters at once, in the series' look. gpt-image takes all of their
sheets in one request and keeps each of them — the visitor's hat, the monkey's tuft, the
sweeper's sarong — where one reference at a time lost the others. In the test that settled it
(`research/recipe/story1`), 20 shots kept three characters the same throughout.

It declares that as a strength (`Capabilities.strengths`): a job that asks for `cast` is
routed here first; other picture work keeps going where it went before.

The API answers in one call with the picture inline: `submit` makes it and keeps it, and
`poll` hands it over as a `data:` URL, which the stage stores like any download.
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

#: What one 1024x1536 picture at medium quality costs us: measured at about 1.3 cents across
#: 68 pictures in the tests, rounded up with room for a slower one.
PICTURE_CENTS = 2
#: More sheets than this in one picture and the characters start to blend.
MAX_REFS = 4
#: The picture's shape, as the API names its sizes.
SIZES = {Aspect.VERTICAL: "1024x1536", Aspect.WIDE: "1536x1024", Aspect.SQUARE: "1024x1024"}


@dataclass
class OpenAIImageProvider:
    """Implements `Provider` for pictures that keep a cast: `TEXT_TO_IMAGE` and
    `IMAGE_TO_IMAGE` with up to four references."""

    api_key: str
    model: str = "gpt-image-2.5-flare"
    name: str = "openai"
    #: Swapped in tests so nothing ever reaches OpenAI (or spends money) from the suite.
    transport: httpx.AsyncBaseTransport | None = None
    _done: dict[str, ProviderResult] = field(default_factory=dict, init=False)
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            modalities=frozenset({Modality.TEXT_TO_IMAGE, Modality.IMAGE_TO_IMAGE}),
            tiers=frozenset({Tier.STOCK, Tier.IMAGE_MOTION}),
            aspects=frozenset(SIZES),
            languages=frozenset(),
            max_duration_ms=60_000,
            max_refs=MAX_REFS,
            strengths=frozenset({"cast"}),
        )
    )

    def estimate(self, job: GenJob) -> Cents:
        return Cents(PICTURE_CENTS)

    async def submit(self, job: GenJob) -> Handle:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        body = {
            "model": self.model,
            "prompt": job.prompt,
            "size": SIZES[job.aspect],
            "quality": "medium",
            "n": 1,
            "moderation": "low",
        }
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(300.0, connect=10.0), transport=self.transport
        ) as client:
            if job.ref_urls:
                files = [
                    ("image[]", (f"ref{k}.png", *_bytes(url))) for k, url in enumerate(job.ref_urls)
                ]
                response = await client.post(
                    "https://api.openai.com/v1/images/edits",
                    headers=headers,
                    data={k: str(v) for k, v in body.items()},
                    files=files,
                )
            else:
                response = await client.post(
                    "https://api.openai.com/v1/images/generations", headers=headers, json=body
                )
        if response.status_code != 200:
            text = response.text[:300]
            if response.status_code == 400 and "safety" in text.lower():
                raise ProviderError(self.name, f"refused: {text}", retryable=False)
            #: Busy, down or out of credit: the router tries the next provider.
            raise ProviderError(self.name, f"{response.status_code} {text}")
        data = (response.json().get("data") or [{}])[0].get("b64_json")
        if not data:
            raise ProviderError(self.name, "no picture in the answer")
        ref = uuid.uuid4().hex
        self._done[ref] = ProviderResult(
            status=ProviderStatus.SUCCEEDED,
            url=data_uri(base64.b64decode(data), "image/png"),
            kind=AssetKind.IMAGE,
            actual_cost=Cents(PICTURE_CENTS),
        )
        return Handle(provider=self.name, provider_ref=ref)

    async def poll(self, handle: Handle) -> ProviderResult:
        return self._done.pop(
            handle.provider_ref,
            ProviderResult(status=ProviderStatus.FAILED, error="the picture was lost; try again"),
        )

    async def cancel(self, handle: Handle) -> None:
        self._done.pop(handle.provider_ref, None)


def _bytes(url: str) -> tuple[bytes, str]:
    """A reference as the edits endpoint takes it: bytes and their type. References are always
    `data:` URIs here — sheets read from the asset store — never links to fetch."""
    if not url.startswith("data:"):
        raise ProviderError("openai", "a reference must be inline", retryable=False)
    head, _, data = url.partition(",")
    return base64.b64decode(data), head[5:].split(";")[0] or "image/png"
