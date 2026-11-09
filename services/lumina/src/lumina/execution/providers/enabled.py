"""The providers this environment may use — the one list every caller shares.

The worker that makes things and the routes that price them must agree on who can make what;
when they used separate lists, the price came from the fake provider while fal did the work.

The fake provider stays the default, so running the app or the tests never spends money.
Real adapters are opted into per environment through PROVIDERS_ENABLED, and a real adapter
whose key is missing is left out rather than offered and then failed.
"""

from __future__ import annotations

from lumina.config import get_settings
from lumina.execution.providers.base import Provider
from lumina.execution.providers.fake import FakeProvider
from lumina.execution.providers.fal import FalProvider
from lumina.execution.providers.gemini import GeminiImageProvider
from lumina.execution.providers.omni import OmniVideoProvider
from lumina.execution.providers.openai_image import OpenAIImageProvider


def enabled() -> list[Provider]:
    settings = get_settings()
    names = settings.providers
    out: list[Provider] = []
    if "fal" in names and settings.fal_api_key:
        out.append(FalProvider(api_key=settings.fal_api_key))
    if "gemini" in names and settings.gemini_api_key:
        out.append(
            GeminiImageProvider(api_key=settings.gemini_api_key, model=settings.gemini_image_model)
        )
        out.append(
            OmniVideoProvider(
                api_key=settings.gemini_api_key, image_model=settings.gemini_image_model
            )
        )
    if "openai" in names and settings.openai_api_key:
        out.append(OpenAIImageProvider(api_key=settings.openai_api_key))
    if "fake" in names:
        out.append(FakeProvider())
    return out
