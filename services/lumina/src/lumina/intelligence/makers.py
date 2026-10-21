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


#: How each ad style redraws the product photo. Told to keep the product as it is: a shop
#: selling one tin of tea must see *that* tin, not a model's idea of one.
AD_STYLES: dict[str, str] = {
    "studio": "on a clean studio backdrop with soft light and a gentle shadow, premium product "
    "photo",
    "in_hand": "held in the hand of a smiling young Myanmar woman, natural daylight, lifestyle "
    "photo",
    "cinematic": "in a cinematic scene with warm golden light and shallow depth of field",
    "food": "on a wooden table in a bright Myanmar tea shop, appetising food photography, "
    "fresh and steaming",
}

#: A different framing per shot, so five scenes of one product are not five copies of it.
AD_SHOTS = (
    "close-up",
    "three-quarter view",
    "wider shot showing the setting",
    "detail shot",
    "seen from slightly above",
    "front view, centred",
    "angled view with depth",
    "close-up from a low angle",
)

#: Lines per ad length — about one line, and one shot, every three to four seconds.
AD_LINES = {15: 5, 30: 8}


def ad_shot(style: str, index: int) -> str:
    """The edit asked of the product photo for shot `index`."""
    shot = AD_SHOTS[index % len(AD_SHOTS)]
    setting = AD_STYLES.get(style, AD_STYLES["studio"])
    return (
        f"Show this product {setting}, {shot}, vertical framing. Keep the product, its shape, "
        "colours, label and text exactly as they are. No added text."
    )


_OFFLINE_AD = {
    "my": (
        "{product} ကို မြင်ဖူးပြီလား။",
        "{product}။",
        "{offer}။",
        "အရည်အသွေး ကောင်းပြီး စျေးနှုန်း သင့်တင့်ပါတယ်။",
        "မိသားစုအတွက် အကောင်းဆုံး ရွေးချယ်မှုပါ။",
        "ဆိုင်ကို လာခဲ့ပါ၊ ဒါမှမဟုတ် မက်ဆေ့ပို့ပြီး မှာယူလိုက်ပါ။",
        "ယနေ့ပဲ စမ်းကြည့်လိုက်ပါ။",
        "ကျေးဇူးတင်ပါတယ်။",
    ),
    "en": (
        "Have you tried {product}?",
        "{product}.",
        "{offer}.",
        "Great quality at a fair price.",
        "The best choice for your family.",
        "Visit the shop, or message us to order.",
        "Try it today.",
        "Thank you for choosing us.",
    ),
}


def offline_ad(product: str, offer: str, language: str = "my", count: int = 5) -> list[str]:
    """An ad without a model: a fixed shape filled with the product and the offer."""
    shape = _OFFLINE_AD.get(language, _OFFLINE_AD["en"])
    product, offer = product.strip().rstrip(".။!"), offer.strip().rstrip(".။!")
    lines = [
        line.format(product=product, offer=offer)
        for line in shape
        if offer or "{offer}" not in line
    ]
    return lines[:count] if len(lines) >= count else (lines * count)[:count]


async def ad_lines(
    product: str, offer: str, language: str, seconds: int, max_chars: int = 40
) -> list[str]:
    """A short ad's spoken lines: a hook, why it is good, the offer, the ask.

    Exactly `AD_LINES[seconds]` of them — one per shot — so the price the Studio shows before
    the click, which is per shot, is the price held. Short on purpose: an ad that runs past
    its length is cut by the platform mid-offer.
    """
    count = AD_LINES.get(seconds, 5)
    settings = get_settings()
    if not settings.anthropic_api_key:
        return offline_ad(product, offer, language, count)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.parse(
        model=settings.fast_model,
        max_tokens=2_000,
        system=(
            "You write short spoken ads for small shops in Myanmar, for TikTok and Facebook. "
            f"Write exactly {count} short lines in the language given: a hook, why it is good, "
            "the offer if there is one, and a call to buy. Warm and natural, never shouting. "
            f"Each line is one short sentence of at most {max_chars} characters, so the "
            f"whole ad is said in {seconds} seconds — count them; a longer line runs the ad "
            "past its length and is cut off."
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
    lines = [line.strip() for line in (out.lines if out else []) if line.strip()][:count]
    if len(lines) < count:
        log.warning("makers.ad.short", got=len(lines), wanted=count)
        lines += offline_ad(product, offer, language, count)[len(lines) :]
    return lines
