"""The writing the Generate tools need: a picture for each line, and an ad's lines.

The planner writes a whole video from a brief. These are narrower on purpose — the creator
has already decided what is said (a script) or what is sold (a product and an offer) — so the
model is asked only for the part they did not write, and the offline answers keep the tools
usable, and testable, with no model at all.
"""

from __future__ import annotations

import structlog
from pydantic import BaseModel

from lumina.config import get_settings

log = structlog.get_logger(__name__)

#: How each look reads as an image prompt. English: the picture models follow English best,
#: whatever language the words on screen are in.
LOOKS: dict[str, str] = {
    "cinematic": "cinematic film still, natural light, shallow depth of field",
    "anime": "anime illustration, soft colours, detailed background, Studio Ghibli style",
    "documentary": "documentary photograph, realistic, candid, Myanmar",
    "old_film": "vintage 1980s film photograph, warm faded colours, grain",
}


class _Prompts(BaseModel):
    prompts: list[str]


class _Ad(BaseModel):
    lines: list[str]


def offline_prompt(line: str, look: str) -> str:
    return f"{LOOKS.get(look, LOOKS['cinematic'])}. {line}"


async def picture_prompts(lines: list[str], look: str, language: str) -> list[str]:
    """One image prompt per given line, in order, never more or fewer.

    The lines are the creator's and are not touched; only the picture under each is written.
    Without a model, the line itself becomes the picture's subject — rough, but it draws the
    right thing, and nothing is charged for writing that was not done.
    """
    settings = get_settings()
    if not settings.anthropic_api_key or not lines:
        return [offline_prompt(line, look) for line in lines]

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    numbered = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
    response = await client.messages.parse(
        model=settings.fast_model,
        max_tokens=4_000,
        system=(
            "You write image prompts for a vertical short video. For each numbered line of "
            "the script, write one English prompt describing the single picture shown while "
            "that line is spoken: subject, setting, light, framing. Keep people, places and "
            "objects consistent from line to line. No text or captions in the picture. "
            f"Style for every prompt: {LOOKS.get(look, LOOKS['cinematic'])}."
        ),
        messages=[{"role": "user", "content": f"Script ({language}):\n{numbered}"}],
        output_format=_Prompts,
    )
    out = response.parsed_output
    if out is None or len(out.prompts) != len(lines):
        log.warning("makers.prompts.mismatch", lines=len(lines))
        return [offline_prompt(line, look) for line in lines]
    return [
        p.strip() or offline_prompt(line, look) for p, line in zip(out.prompts, lines, strict=True)
    ]


def offline_ad(product: str, offer: str) -> list[str]:
    lines = [f"{product}.", "ယနေ့ပဲ စမ်းကြည့်လိုက်ပါ။"]
    if offer.strip():
        lines.insert(1, f"{offer.strip()}။")
    return lines


async def ad_lines(product: str, offer: str, language: str, seconds: int) -> list[str]:
    """A short ad's spoken lines: a hook, why it is good, the offer, the ask.

    Short on purpose — about one line per three seconds — because an ad that runs past its
    length is cut by the platform mid-offer.
    """
    settings = get_settings()
    if not settings.anthropic_api_key:
        return offline_ad(product, offer)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    count = max(3, min(6, seconds // 3))
    response = await client.messages.parse(
        model=settings.fast_model,
        max_tokens=2_000,
        system=(
            "You write short spoken ads for small shops in Myanmar, for TikTok and Facebook. "
            f"Write {count} short lines in the language given: a hook, why it is good, the "
            "offer if there is one, and a call to buy. Warm and natural, never shouting. Each "
            "line is one sentence someone can say in about three seconds."
        ),
        messages=[
            {
                "role": "user",
                "content": f"Language: {language}\nProduct: {product}\nOffer: {offer or 'none'}",
            }
        ],
        output_format=_Ad,
    )
    out = response.parsed_output
    lines = [line.strip() for line in (out.lines if out else []) if line.strip()]
    return lines or offline_ad(product, offer)
