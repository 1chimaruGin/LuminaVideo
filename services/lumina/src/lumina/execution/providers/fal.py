"""fal.ai adapter. Implements `Provider`; nothing above this file knows the vendor exists.

fal runs every model behind one queue: POST the input to `queue.fal.run/<endpoint>`, poll the
`status_url` it hands back until the request is COMPLETED, then GET the `response_url`. Those
URLs are taken from the submit response rather than built here, because fal puts the status of
a nested endpoint (`fal-ai/kling-video/v2.5-turbo/standard/image-to-video`) under its app
(`fal-ai/kling-video`) — rebuilding them from the endpoint id is how polling 404s.

Outputs are public URLs that expire, so the generate stage downloads them into the asset store
straight away; nothing keeps a fal URL.

Prices are fal's own, read from `api.fal.ai/v1/models/pricing` when the table below was last
set. They are what fal charges *us*; what the creator is charged is the tariff in
`intelligence.pricing`, and the two are logged side by side so a vendor reprice shows up as a
shrinking margin rather than a surprise.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx

from lumina.config import get_settings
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
)

QUEUE = "https://queue.fal.run"


@dataclass(frozen=True, slots=True)
class Model:
    """One fal endpoint and what it costs us."""

    endpoint: str
    #: US dollars per `unit` — fal bills images by megapixel and video by second of output.
    usd: float
    unit: str


#: Which endpoint makes what, by modality and tier. Video is always made *from* the scene's
#: still (image-to-video): the storyboard the creator approved is the first frame, so a paid
#: upgrade moves the picture they chose instead of inventing a different one.
#:
#: Prices from fal's pricing API, Oct 2026.
MODELS: dict[tuple[Modality, Tier], Model] = {
    (Modality.TEXT_TO_IMAGE, Tier.STOCK): Model("fal-ai/flux/schnell", 0.003, "megapixels"),
    # FLUX 1.1 [pro]: the Studio's picture. Schnell at a third of a cent drew flat, generic
    # scenes; pro draws the ones a creator would post. Billed per image, 4¢.
    (Modality.TEXT_TO_IMAGE, Tier.IMAGE_MOTION): Model("fal-ai/flux-pro/v1.1", 0.04, "images"),
    # FLUX Kontext: redraws the creator's own picture — their product in a new setting, a
    # comic page recoloured — keeping what is in it. Billed per image, whatever its size.
    (Modality.IMAGE_TO_IMAGE, Tier.STOCK): Model("fal-ai/flux-pro/kontext", 0.04, "images"),
    (Modality.IMAGE_TO_IMAGE, Tier.IMAGE_MOTION): Model("fal-ai/flux-pro/kontext", 0.04, "images"),
    # LTX 13B distilled: the cheapest image-to-video that still moves well — about 10¢ for 5 s.
    # It is the Studio's standard finish, which keeps the published 15-credit scene in margin.
    (Modality.IMAGE_TO_VIDEO, Tier.BUDGET_VIDEO): Model(
        "fal-ai/ltxv-13b-098-distilled/image-to-video", 0.02, "seconds"
    ),
    (Modality.IMAGE_TO_VIDEO, Tier.MID_VIDEO): Model(
        "fal-ai/ltxv-13b-098-distilled/image-to-video", 0.02, "seconds"
    ),
    # MiniMax H3 Max: real moving footage from a photo — the cinematic look the creator picked
    # over Wan, in about fifteen seconds. Priced at its rate after the launch offer (8c a
    # second), so a price shown today still covers it in November.
    (Modality.IMAGE_TO_VIDEO, Tier.PREMIUM_VIDEO): Model(
        "minimax/h3-max/image-to-video", 0.08, "seconds"
    ),
    # Kling AI Avatar v2: a portrait speaks a recording, lips in sync — billed per second of
    # the recording, about 5.6¢, so a twelve-second talking head costs us some 68¢.
    (Modality.TALKING_HEAD, Tier.MID_VIDEO): Model(
        "fal-ai/kling-video/ai-avatar/v2/standard", 0.0562, "seconds"
    ),
}

#: H3 from words alone: an explainer's shots, at the Standard quality.
MODELS[(Modality.TEXT_TO_VIDEO, Tier.PREMIUM_VIDEO)] = Model(
    "minimax/h3-max/text-to-video", 0.08, "seconds"
)

#: What the creator gets by picking Premium (`GenJob.extra["quality"]`): Wan 3.0 at 720p —
#: brighter and finer than H3, about three minutes a shot, 10c a second.
PREMIUM: dict[tuple[Modality, Tier], Model] = {
    (Modality.IMAGE_TO_VIDEO, Tier.PREMIUM_VIDEO): Model(
        "alibaba/wan-3.0/image-to-video", 0.10, "seconds"
    ),
    (Modality.TEXT_TO_VIDEO, Tier.PREMIUM_VIDEO): Model(
        "alibaba/wan-3.0/text-to-video", 0.10, "seconds"
    ),
}

#: Premium, when a series made like a sample is moved with it (`GenJob.extra["quality"] ==
#: "turbo"`; Standard is HeyGen, Ultra is H3 Max): H3 Max Turbo, fal's faster H3, at the exact
#: length of each line. In the test it kept a clay cast steady across 20 shots.
#: At 768P, as we ask for it: $0.04 a second from 16 Nov 2026 ($0.028 in the offer before it;
#: the $0.0175 once quoted here is the 480P price).
TURBO: dict[tuple[Modality, Tier], Model] = {
    (Modality.IMAGE_TO_VIDEO, Tier.PREMIUM_VIDEO): Model(
        "minimax/h3-max-turbo/image-to-video", 0.04, "seconds"
    ),
}

#: Standard, the default a series moves its pictures with (`GenJob.extra["quality"] ==
#: "standard"`): HeyGen Video, built on MiniMax H3 and tuned by HeyGen, from the picture as
#: its first frame — $0.02 a second at 768p (fal, regular price from 1 Nov 2026), in whole
#: seconds from 5 to 15. It kept a cast right in the October tests at an eighth of H3's price.
STANDARD: dict[tuple[Modality, Tier], Model] = {
    (Modality.IMAGE_TO_VIDEO, Tier.PREMIUM_VIDEO): Model(
        "heygen/heygen-video/image-to-video", 0.02, "seconds"
    ),
}
HEYGEN_MIN_S, HEYGEN_MAX_S = 5, 15

#: The photo tools. A face swap is a fraction of a cent; motion transfer (Kling motion
#: control) is billed per second of the video copied, lip sync (LatentSync) per second spoken.
MODELS[(Modality.FACE_SWAP, Tier.IMAGE_MOTION)] = Model("fal-ai/face-swap", 0.001, "images")
MODELS[(Modality.MOTION_TRANSFER, Tier.MID_VIDEO)] = Model(
    "fal-ai/kling-video/v2.6/standard/motion-control", 0.07, "seconds"
)
MODELS[(Modality.LIP_SYNC, Tier.MID_VIDEO)] = Model("fal-ai/latentsync", 0.005, "seconds")

#: A talking head runs as long as its recording; the Studio keeps one to half a minute.
TALKING_MAX_MS = 60_000
#: The tools that take two inputs, and how long their videos may run.
PAIRED = {
    Modality.TALKING_HEAD: TALKING_MAX_MS,
    Modality.FACE_SWAP: 0,
    Modality.MOTION_TRANSFER: 30_000,
    Modality.LIP_SYNC: 60_000,
}

#: Still sizes per delivery shape. Under a megapixel each: FLUX bills by the megapixel, and
#: composition scales the still to the export size anyway.
IMAGE_SIZE: dict[Aspect, tuple[int, int]] = {
    Aspect.VERTICAL: (720, 1280),
    Aspect.SQUARE: (1024, 1024),
    Aspect.WIDE: (1280, 720),
}

#: LTX makes 24 frames a second and its distilled model is tuned for its default 121 frames
#: (five seconds); longer asks degrade, so a longer scene holds its last frame instead.
LTX_FPS = 24
LTX_MAX_FRAMES = 121

#: Words fal uses when a request is refused on content grounds. Refusals are REJECTED — never
#: retried (the same input refuses again, and every attempt is paid for) and always refunded.
_POLICY = ("content", "policy", "nsfw", "safety", "moderation")


@dataclass(frozen=True, slots=True)
class FalCapabilities(Capabilities):
    """fal serves a modality *at a tier* — stills at the still tiers, motion at the video
    tiers — so the pair is checked, not each half on its own. Without this the router would
    offer fal a still at a video tier and the estimate would have no model to price it."""

    def serves(self, job: GenJob) -> bool:
        if (job.modality, job.tier) not in MODELS:
            return False
        if job.modality not in PAIRED:
            return Capabilities.serves(self, job)
        # Two inputs — a picture and a face, a photo and the moves to copy, a video and its speech —
        # as long as the video in them runs.
        limit = PAIRED[job.modality]
        return (
            job.aspect in self.aspects
            and (limit == 0 or job.duration_ms <= limit)
            and len(job.ref_urls) <= 2
        )


def _seconds(job: GenJob, model: Model) -> int:
    """Seconds of video this job will be billed for at `model`."""
    asked = max(1, math.ceil(job.duration_ms / 1000))
    if "ai-avatar" in model.endpoint or model.endpoint in (
        "fal-ai/latentsync",
        "fal-ai/kling-video/v2.6/standard/motion-control",
    ):
        return asked  # as long as the recording, or the moves copied, to the second
    if "h3-max-turbo" in model.endpoint:
        return min(asked, 10)  # any length up to 10 s here, billed by the second
    if "heygen-video" in model.endpoint:
        return max(HEYGEN_MIN_S, min(HEYGEN_MAX_S, asked))  # whole seconds, 5 at the least
    if "wan-3.0" in model.endpoint or "h3-max" in model.endpoint:
        return 5 if asked <= 7 else 10
    return min(asked, LTX_MAX_FRAMES // LTX_FPS)


def _motion(model: Model, job: GenJob | None = None) -> dict[str, Any]:
    """What H3 and Wan each take besides the prompt and the length. Both silent: the
    narration and the music are the video's sound. H3 rewrites a short prompt into a fuller one
    first; a prompt already written out in full (`extra["expand"] = "off"`: who is where, what
    happens when, how it ends) is taken as it is, since a rewrite can undo exactly that."""
    if "wan-3.0" in model.endpoint:
        return {"resolution": "720p", "audio": False, "enable_safety_checker": True}
    expand = job is None or job.extra.get("expand") != "off"
    return {"resolution": "768P", "prompt_expansion_mode": "balanced" if expand else "disabled"}


@dataclass
class FalProvider:
    """Implements `Provider` against fal's queue API."""

    name: str = "fal"
    api_key: str = ""
    #: Swapped in tests so nothing ever reaches fal (or spends money) from the suite.
    transport: httpx.AsyncBaseTransport | None = None
    timeout_s: float = 60.0

    capabilities: Capabilities = field(
        default_factory=lambda: FalCapabilities(
            modalities=frozenset(
                {
                    Modality.TEXT_TO_IMAGE,
                    Modality.IMAGE_TO_IMAGE,
                    Modality.IMAGE_TO_VIDEO,
                    Modality.TEXT_TO_VIDEO,
                    Modality.TALKING_HEAD,
                    Modality.FACE_SWAP,
                    Modality.MOTION_TRANSFER,
                    Modality.LIP_SYNC,
                }
            ),
            tiers=frozenset(t for _, t in MODELS),
            aspects=frozenset(Aspect),
            languages=frozenset(),  # pictures and motion are language-agnostic
            max_duration_ms=10_000,
            max_refs=1,
            supports_webhook=False,
            #: H3 and Wan film better than anything else here — but draw a longyi as a Thai
            #: dress, so shots of Myanmar go to a model that `knows` it.
            preferred=frozenset({Modality.IMAGE_TO_VIDEO, Modality.TEXT_TO_VIDEO}),
        )
    )

    def __post_init__(self) -> None:
        if not self.api_key:
            self.api_key = get_settings().fal_api_key

    # -- pricing ---------------------------------------------------------------------------

    def model(self, job: GenJob) -> Model:
        key = (job.modality, job.tier)
        if job.extra.get("quality") == "premium" and key in PREMIUM:
            return PREMIUM[key]
        if job.extra.get("quality") == "turbo" and key in TURBO:
            return TURBO[key]
        if job.extra.get("quality") == "standard" and key in STANDARD:
            return STANDARD[key]
        found = MODELS.get(key)
        if found is None:
            raise ProviderError(self.name, f"no model for {job.modality.value} at {job.tier.value}")
        return found

    def estimate(self, job: GenJob) -> Cents:
        """What fal will charge us, in whole cents, rounded up. No I/O.

        Decimal, not float: 0.042 x 5 seconds is 21.000000000000004 cents in binary, which
        rounds *up* to 22 — a cent added to every clip for no reason but arithmetic."""
        model = self.model(job)
        rate = Decimal(str(model.usd)) * 100
        if model.unit == "megapixels":
            w, h = IMAGE_SIZE[job.aspect]
            cents = rate * Decimal(w * h) / 1_000_000
        elif model.unit == "images":
            cents = rate
        else:
            cents = rate * _seconds(job, model)
        return Cents(max(1, math.ceil(cents)))

    # -- requests --------------------------------------------------------------------------

    def body(self, job: GenJob) -> dict[str, Any]:
        """The vendor's input for this job. Kept separate so it can be asserted on."""
        model = self.model(job)
        if job.modality is Modality.TEXT_TO_IMAGE:
            w, h = IMAGE_SIZE[job.aspect]
            out: dict[str, Any] = {
                "prompt": job.prompt,
                "image_size": {"width": w, "height": h},
                "num_images": 1,
                "output_format": "jpeg",
                "enable_safety_checker": True,
            }
        elif job.modality is Modality.TALKING_HEAD:
            if len(job.ref_urls) < 2:
                raise ProviderError(
                    self.name, "a talking head needs the portrait and its speech", retryable=False
                )
            out = {
                "image_url": job.ref_urls[0],
                "audio_url": job.ref_urls[1],
                "prompt": job.prompt or ".",
                "enable_safety_checker": True,
            }
        elif job.modality in (Modality.FACE_SWAP, Modality.MOTION_TRANSFER, Modality.LIP_SYNC):
            if len(job.ref_urls) < 2:
                raise ProviderError(self.name, "this needs both of its inputs", retryable=False)
            first, second = job.ref_urls[0], job.ref_urls[1]
            if job.modality is Modality.FACE_SWAP:
                out = {"base_image_url": first, "swap_image_url": second}
            elif job.modality is Modality.MOTION_TRANSFER:
                out = {
                    "image_url": first,
                    "video_url": second,
                    "character_orientation": "video",
                    "keep_original_sound": True,
                }
            else:
                out = {"video_url": first, "audio_url": second, "loop_mode": "loop"}
            out["enable_safety_checker"] = True
            if job.prompt and job.modality is Modality.MOTION_TRANSFER:
                out["prompt"] = job.prompt
        elif job.modality is Modality.TEXT_TO_VIDEO:
            out = {
                "prompt": job.prompt,
                "aspect_ratio": job.aspect.value,
                "duration": _seconds(job, model),
            }
            out.update(_motion(model, job))
        elif job.modality is Modality.IMAGE_TO_IMAGE:
            if not job.ref_urls:
                raise ProviderError(self.name, "an edit needs the picture to edit", retryable=False)
            out = {
                "prompt": job.prompt,
                "image_url": job.ref_urls[0],
                "aspect_ratio": job.aspect.value,
                "num_images": 1,
                "output_format": "jpeg",
                "safety_tolerance": "2",
            }
        else:
            if not job.ref_urls:
                raise ProviderError(
                    self.name, "image-to-video needs the scene's still", retryable=False
                )
            out = {"prompt": job.prompt, "image_url": job.ref_urls[0]}
            if "heygen-video" in model.endpoint:
                #: Its own sound is made too; the video's is the narration, so it goes unused.
                #: A prompt written out in full is taken as it is (see `_motion`).
                expand = job.extra.get("expand") != "off"
                out.update(
                    duration=_seconds(job, model),
                    resolution="768p",
                    prompt_enhancement="turbo" if expand else "disabled",
                    enable_safety_checker=True,
                )
            elif "h3-max" in model.endpoint or "wan-3.0" in model.endpoint:
                out["duration"] = _seconds(job, model)
                if job.extra.get("end_image"):
                    #: The clip's last picture, when the job gives one: it ends exactly there.
                    out["end_image_url"] = job.extra["end_image"]
                if "h3-max-turbo" in model.endpoint:
                    #: The line's own length, to a tenth of a second (it may run ~0.7 s over).
                    out["duration"] = round(min(10.0, max(1.0, job.duration_ms / 1000)), 1)
                out.update(_motion(model, job))
                if "wan-3.0" in model.endpoint:
                    out["start_image_url"] = out.pop("image_url")
                    out["aspect_ratio"] = job.aspect.value
            else:
                out["enable_safety_checker"] = True
                out["aspect_ratio"] = job.aspect.value
                out["num_frames"] = min(LTX_MAX_FRAMES, _seconds(job, model) * LTX_FPS + 1)
        if job.seed is not None:
            out["seed"] = job.seed
        return out

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self.transport,
            timeout=self.timeout_s,
            headers={"Authorization": f"Key {self.api_key}"},
        )

    def _raise_for(self, resp: httpx.Response, doing: str) -> None:
        """Transport and auth failures become `ProviderError`; the router falls through on
        those. A bad key is not worth retrying: it will be bad on the next attempt too."""
        if resp.status_code < 400:
            return
        retryable = resp.status_code >= 500 or resp.status_code == 429
        raise ProviderError(
            self.name, f"{doing} {resp.status_code}: {resp.text[:300]}", retryable=retryable
        )

    async def submit(self, job: GenJob) -> Handle:
        if not self.api_key:
            raise ProviderError(self.name, "FAL_API_KEY is not set", retryable=False)
        model = self.model(job)
        async with self._client() as client:
            resp = await client.post(f"{QUEUE}/{model.endpoint}", json=self.body(job))
        self._raise_for(resp, "submit")
        data = resp.json()
        ref = {
            "request_id": data["request_id"],
            "status_url": data["status_url"],
            "response_url": data["response_url"],
            "cancel_url": data.get("cancel_url"),
            "modality": job.modality.value,
            "cents": int(self.estimate(job)),
        }
        return Handle(provider=self.name, provider_ref=json.dumps(ref))

    async def poll(self, handle: Handle) -> ProviderResult:
        ref = json.loads(handle.provider_ref)
        async with self._client() as client:
            resp = await client.get(ref["status_url"])
            self._raise_for(resp, "status")
            state = resp.json().get("status")
            if state == "IN_QUEUE":
                return ProviderResult(status=ProviderStatus.PENDING)
            if state != "COMPLETED":
                return ProviderResult(status=ProviderStatus.RUNNING)
            out = await client.get(ref["response_url"])
        return self._result(out, Modality(ref["modality"]), Cents(ref["cents"]))

    def _result(self, resp: httpx.Response, modality: Modality, cents: Cents) -> ProviderResult:
        """Read a finished request: the media URL, or why there is none."""
        if resp.status_code >= 400:
            detail = resp.text[:300]
            refused = resp.status_code == 422 and any(w in detail.lower() for w in _POLICY)
            if refused:
                return ProviderResult(status=ProviderStatus.REJECTED, error=detail)
            if resp.status_code in (401, 403):
                raise ProviderError(self.name, f"result {resp.status_code}", retryable=False)
            return ProviderResult(status=ProviderStatus.FAILED, error=detail)

        data: dict[str, Any] = resp.json()
        if modality in (Modality.TEXT_TO_IMAGE, Modality.IMAGE_TO_IMAGE, Modality.FACE_SWAP):
            if any(data.get("has_nsfw_concepts") or []):
                return ProviderResult(status=ProviderStatus.REJECTED, error="content policy")
            images = data.get("images") or ([data["image"]] if data.get("image") else [])
            url = images[0].get("url") if images else None
            kind = AssetKind.IMAGE
        else:
            url = (data.get("video") or {}).get("url")
            kind = AssetKind.CLIP
        if not url:
            return ProviderResult(status=ProviderStatus.FAILED, error="fal returned no media")
        return ProviderResult(
            status=ProviderStatus.SUCCEEDED, url=url, kind=kind, actual_cost=cents
        )

    async def cancel(self, handle: Handle) -> None:
        ref = json.loads(handle.provider_ref)
        if not ref.get("cancel_url"):
            return
        async with self._client() as client:
            await client.put(ref["cancel_url"])
