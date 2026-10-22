"""Gemini Omni Flash: a picture made into real moving footage.

Kept for what only it does right: Burmese people in Burmese dress — a longyi, not the Thai
dress H3 and Wan draw — and as a fallback when fal is down. Billed by the second of video it
makes (5,792 tokens a second at $17.50 a million, about 10c), so a clip is asked for at five
seconds, or ten when the scene runs longer.

A clip from two photos is drawn as one picture first — Gemini's image model,
both photos as references — and that picture is what moves. One job, one hold.

Omni answers in one call with the video inline: `submit` makes it and keeps it, and `poll`
hands it over as a `data:` URL, as the Gemini image provider does.
"""

from __future__ import annotations

import base64
import math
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

API = "https://generativelanguage.googleapis.com/v1beta"
#: What a second of 720p costs us, in dollars.
PER_SECOND = 5_792 * 17.50 / 1_000_000
#: Drawing the first picture from two photos.
FRAME_CENTS = 4


def seconds_for(ms: int) -> int:
    """The clip length asked for: five seconds, or ten for a scene that runs longer."""
    return 5 if ms <= 7_000 else 10


@dataclass
class OmniVideoProvider:
    """Implements `Provider` for premium `IMAGE_TO_VIDEO`."""

    api_key: str
    model: str = "gemini-omni-1.1-flash"
    image_model: str = "gemini-2.5-flash-image"
    name: str = "omni"
    _done: dict[str, ProviderResult] = field(default_factory=dict, init=False)
    capabilities: Capabilities = field(
        default_factory=lambda: Capabilities(
            modalities=frozenset({Modality.IMAGE_TO_VIDEO, Modality.TEXT_TO_VIDEO}),
            tiers=frozenset({Tier.PREMIUM_VIDEO}),
            aspects=frozenset({Aspect.VERTICAL, Aspect.WIDE}),
            languages=frozenset(),
            max_duration_ms=12_000,
            max_refs=2,
            #: Not preferred for anything: fal's H3 and Wan film better and cost less. Omni is
            #: what a shot of Myanmar people goes to — the one model that dresses them right.
            knows=frozenset({"my"}),
        )
    )

    def estimate(self, job: GenJob) -> Cents:
        video = math.ceil(PER_SECOND * seconds_for(job.duration_ms) * 100)
        return Cents(video + (FRAME_CENTS if len(job.ref_urls) > 1 else 0))

    async def submit(self, job: GenJob) -> Handle:
        if job.modality is Modality.IMAGE_TO_VIDEO and not job.ref_urls:
            raise ProviderError(self.name, "no picture to move", retryable=False)
        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0)) as client:
            seconds = seconds_for(job.duration_ms)
            said = {"type": "text", "text": f"A {seconds}-second clip. {job.prompt}"}
            #: From words alone — an explainer's shot of a black hole, a steel mill — or moving
            #: the picture given.
            given: list[dict[str, str]] = [said]
            if job.ref_urls:
                first = job.ref_urls[0]
                if len(job.ref_urls) > 1:
                    first = await self._frame(client, job)
                mime, data = _split(first)
                given = [{"type": "image", "data": data, "mime_type": mime}, said]
            response = await client.post(
                f"{API}/interactions",
                params={"key": self.api_key},
                json={
                    "model": self.model,
                    "input": given,
                    "response_format": {
                        "type": "video",
                        "aspect_ratio": job.aspect.value,
                        "resolution": "720p",
                    },
                },
            )
        if response.status_code != 200:
            raise ProviderError(self.name, f"{response.status_code} {response.text[:200]}")
        body = response.json()
        for step in body.get("steps") or []:
            for part in step.get("content") or []:
                if part.get("type") == "video" and part.get("data"):
                    ref = uuid.uuid4().hex
                    self._done[ref] = ProviderResult(
                        status=ProviderStatus.SUCCEEDED,
                        url=data_uri(base64.b64decode(part["data"]), "video/mp4"),
                        kind=AssetKind.CLIP,
                        actual_cost=self.estimate(job),
                    )
                    return Handle(provider=self.name, provider_ref=ref)
        raise ProviderError(self.name, f"no video ({body.get('status') or 'unknown'})")

    async def _frame(self, client: httpx.AsyncClient, job: GenJob) -> str:
        """The clip's first picture, drawn from every photo given: two people, together."""
        parts = []
        for url in job.ref_urls:
            mime, data = _split(url)
            parts.append({"inlineData": {"mimeType": mime, "data": data}})
        response = await client.post(
            f"{API}/models/{self.image_model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            json={
                "contents": [{"parts": [*parts, {"text": job.extra.get("frame", "")}]}],
                "generationConfig": {
                    "responseModalities": ["IMAGE"],
                    "imageConfig": {"aspectRatio": job.aspect.value},
                },
            },
        )
        if response.status_code == 200:
            for candidate in response.json().get("candidates") or []:
                for part in (candidate.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or {}
                    if inline.get("data"):
                        return f"data:{inline['mimeType']};base64,{inline['data']}"
        raise ProviderError(self.name, f"could not draw the first picture ({response.status_code})")

    async def poll(self, handle: Handle) -> ProviderResult:
        return self._done.pop(
            handle.provider_ref,
            ProviderResult(status=ProviderStatus.FAILED, error="the clip was lost; try again"),
        )

    async def cancel(self, handle: Handle) -> None:
        self._done.pop(handle.provider_ref, None)


def _split(url: str) -> tuple[str, str]:
    """A `data:` URI as its media type and its base64 — what both Gemini APIs take inline."""
    if not url.startswith("data:"):
        raise ProviderError("omni", "pictures are sent inline", retryable=False)
    head, _, data = url.partition(",")
    return head[5:].split(";")[0] or "image/png", data
