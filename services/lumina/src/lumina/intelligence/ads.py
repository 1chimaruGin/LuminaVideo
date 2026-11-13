"""Ads (Create → Ads, 14 Nov 2026): a shop's product photo in, a short spoken ad out.

Made on the Series engine like every Create video (`execution.stages.like`), with three things
of its own:

- **The writer.** Five lines for 15 seconds, eight for 30, in the shape the creator picked (a
  showcase, a problem and its fix, a sale, three reasons), each with the shot it is said over.
  The creator's price, offer and way to order are used as given and nothing else is claimed:
  an ad that invents a discount or a medical promise is one the shop pays for, and TikTok and
  Meta refuse to promote it.
- **The pictures.** Every shot is the creator's own photo redrawn into a scene, the product kept
  exactly — its shape, colours and label (`shot_prompt`). The test that shaped this
  (`research/ads/sample`, gpt-image edits) kept a toner's label letter for letter in five scenes
  out of five. A picture is then checked against the photo (`check`) and drawn once more if the
  product changed.
- **The words on screen.** The price tag, the offer and the end card are drawn over the
  pictures by the composition, in the fonts the creator picked, never into them: a price drawn
  by an image model is a price it may get wrong.

Claude writes and checks; Gemini puts the lines into the ad's language (`recipe.localize`).
"""

from __future__ import annotations

import re
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field

from lumina.intelligence import director as dr
from lumina.intelligence import recipe as rc
from lumina.intelligence.languages import prompt_name
from lumina.platform import ai

log = structlog.get_logger(__name__)

Kind = Literal["showcase", "problem", "sale", "reasons"]
Scene = Literal["auto", "studio", "in_hand", "home", "outdoors", "table"]

#: How each kind of ad sells, as the writer is told it — one line per shot, in order.
KINDS: dict[str, str] = {
    "showcase": "A showcase: a hook that makes the product the star, then the product at its "
    "best from a few angles, what it is for, the price or offer, and how to order.",
    "problem": "A problem and its fix: open on an everyday problem the viewer knows (shown with "
    "people, never a medical condition), then the product as the easy answer, how it is used, "
    "the price or offer, and how to order.",
    "sale": "A sale: open on the offer itself (the price, the saving, the deadline the creator "
    "gave), then the product, why it is worth it now, the offer again, and how to order.",
    "reasons": "Three reasons to buy: a hook, then reason one, two and three each on its own "
    "shot (said as 'One…', 'Two…', 'Three…'), then the price or offer and how to order.",
}
#: Where the product is shown, in the image model's words. "auto" lets the writer choose a
#: different setting for each shot.
SCENES: dict[str, str] = {
    "auto": "",
    "studio": "on a clean studio backdrop with soft light and a gentle shadow, premium product "
    "photo",
    "in_hand": "held in someone's hand in natural daylight, lifestyle photo",
    "home": "in a bright, tidy home where it is used, morning light",
    "outdoors": "outdoors in soft natural light, lifestyle photo",
    "table": "on a table with a few fitting props, appetising and warm, close and inviting",
}
#: Lines, and so shots, by length: about one every three seconds — an ad that runs past its
#: length is cut off by the platform mid-offer.
LINES = {15: 5, 30: 8}
#: Words a line may have, at most, so five of them are said in fifteen seconds.
WORDS_PER_LINE = {15: 9, 30: 10}

#: The look every ad picture is drawn in (`recipe.look_prompt`).
LOOK = (
    "photoreal commercial product photography: true-to-life colours and materials, soft "
    "natural or studio light, crisp focus on the product, shallow depth of field, a clean "
    "modern setting; people, where they appear, natural and relaxed, never posed like a stock "
    "photo"
)

#: A recipe for the engine's checks and the director's vocabulary. The writer below is the
#: ad's own; nothing reads the recipe's beats.
RECIPE = rc.Recipe(
    format="A short spoken shop ad for TikTok, Reels and the Facebook feed.",
    summary="A product photo made into a 15 or 30 second spoken ad.",
    language="en",
    length_s=15,
    shots=5,
    seconds_per_shot=3,
    beats=[
        rc.Beat(name="The hook", share=20, does="stops the scroll"),
        rc.Beat(name="The product", share=50, does="shows it and why it is worth having"),
        rc.Beat(name="The offer", share=30, does="the price and how to order"),
    ],
    hook="The viewer's own moment, or the offer itself.",
    narration="One warm voice; short spoken sentences, never shouting.",
    on_screen_text="Captions, the price tag and an end card, drawn over the pictures.",
    motion="Stills with slow camera moves.",
    sound="Light music under the voice.",
    claims="Only the creator's own price, offer and way to order.",
    ending="How to order.",
    look=LOOK,
    roles=[],
    ideas=[],
    avoid=[],
)


class AdIn(BaseModel):
    """What the creator gives: their photos, what it is, the price, how to order, and how it
    sells. Everything shown on screen is their words as they typed them."""

    photo_asset_ids: list[str] = Field(min_length=1, max_length=4)
    product: str = Field(min_length=1, max_length=80)
    price: str = Field(default="", max_length=40)
    was: str = Field(default="", max_length=40)
    offer: str = Field(default="", max_length=80)
    order: str = Field(default="", max_length=80)
    kind: Kind = "showcase"
    scene: Scene = "auto"
    seconds: Literal[15, 30] = 15
    #: Typeface ids (`execution.compose.fonts.TYPEFACES`): the price tag and end card, and the
    #: captions. Empty for the language's own choice (`fonts_for`).
    title_font: str = Field(default="", max_length=32)
    caption_font: str = Field(default="", max_length=32)


#: The faces an ad is drawn in when the creator does not pick: Sagar for Burmese captions (the
#: face the user chose, 14 Nov 2026), and a warm serif for the price tag and end card.
DEFAULT_TITLE = "fraunces"
DEFAULT_CAPTION = {"my": "sagar"}
DEFAULT_CAPTION_ANY = "instrument_sans"


def fonts_for(ad: dict[str, Any], language: str) -> dict[str, str]:
    """The ad's two typefaces: the creator's picks, else the language's own."""
    from lumina.execution.compose import fonts

    title = ad.get("title_font") or DEFAULT_TITLE
    caption = ad.get("caption_font") or DEFAULT_CAPTION.get(language, DEFAULT_CAPTION_ANY)
    return {
        "title": title if title in fonts.TYPEFACES else DEFAULT_TITLE,
        "caption": caption if caption in fonts.TYPEFACES else "sans",
    }


def plan(ad: AdIn, language: str) -> dict[str, Any]:
    """The episode's plan: the product as its one role, drawn from the creator's own photos,
    every shot a still, one voice."""
    roles = [
        {
            "id": "product" if k == 0 else f"product{k + 1}",
            "title": "Your product" if k == 0 else f"Your product, photo {k + 1}",
            "line": "The product being sold.",
            "when": "every",
            "description": ad.product,
            #: The creator's photo is the reference itself: nothing is drawn before the shots.
            "sheet": asset,
        }
        for k, asset in enumerate(ad.photo_asset_ids)
    ]
    return {
        "kind": "recipe",
        "ad": ad.model_dump(),
        "recipe": RECIPE.model_dump(),
        "roles": roles,
        "look": "product",
        "motion": "stills",
        "seconds": ad.seconds,
        "one_voice": True,
        "fonts": fonts_for(ad.model_dump(), language),
    }


# ----------------------------------------------------------------------------- writing


class AdShot(BaseModel):
    role: Literal["hook", "product", "why", "reason", "offer", "order"] = Field(
        description="What this line does in the ad."
    )
    say: str = Field(description="The line said over this shot, in English, one short sentence.")
    picture: str = Field(
        description="What the picture shows: where the product is and what is around it, who "
        "(if anyone) is in it and what they do, the light. The product is always in it."
    )
    size: dr.Size = Field(default="medium", description="How close the camera is.")
    move: dr.Move = Field(default="push_in", description="How the camera moves.")


class AdScript(BaseModel):
    title: str = Field(description="A short title for the creator's list, e.g. the product.")
    point: str = Field(description="Why someone should buy it, in one sentence.")
    shots: list[AdShot]


_WRITE = """You write short spoken video ads for small shops, for TikTok, Reels and the Facebook
feed. You write the lines in English; they are put into the ad's language afterwards and spoken
by one warm, natural voice.

The ad: {kind}

Rules:
- Exactly {n} lines, one per shot, each one short spoken sentence of at most {words} words, so
  the whole ad is said in {seconds} seconds. Plain, warm, everyday words; never shouting, never
  ALL CAPS, no hashtags or emoji.
- The price, the old price, the offer and the way to order are ONLY what the creator gave, word
  for word where you use them. Never invent a price, a discount, a deadline, a gift, an
  ingredient, a size, a result or a number. If they gave no price, do not mention one.
- Never a medical or health claim (heals, cures, treats, prevents, doctor-approved), never a
  before-and-after of a body or face, never "guaranteed", "best in the world" or "number one".
  Say how it is used and how it feels, not what it does to the body.
- The last line says how to order, with the creator's own words for it. The line before it (or
  the offer shot of a sale) carries the price or the offer: say only the price itself, never the
  old price as well (the price tag on screen shows both), and keep that line short.
- Every picture shows the product, the same product each time; people only where the line
  needs them, from the place of the ad's audience ({audience}). Vary the framing: no two shots
  in a row the same size. Never text, signs or price tags in a picture: those are added later.
{scene}"""


async def write(ad: dict[str, Any], language: str) -> tuple[rc.Script, list[str]]:
    """The ad's lines and shots, as the engine's script, and what each line does ("offer" is
    where the price tag shows): each line said over the creator's product, redrawn. Without a
    model (the screen tests, a server with no keys), a fixed shape filled with the creator's
    own words."""
    seconds = int(ad.get("seconds") or 15)
    n = LINES.get(seconds, 5)
    model = ai.text(only=rc.WRITER)
    script: AdScript | None = None
    if model is not None:
        scene = SCENES.get(str(ad.get("scene") or "auto"), "")
        system = _WRITE.format(
            kind=KINDS.get(str(ad.get("kind")), KINDS["showcase"]),
            n=n,
            words=WORDS_PER_LINE.get(seconds, 9),
            seconds=seconds,
            audience=prompt_name(language) + " speakers",
            scene=(f"- Every picture shows the product {scene}." if scene else
                   "- Choose a fitting, different setting for each shot."),
        )  # fmt: skip
        said = (
            f"Product: {ad.get('product')}\nPrice: {ad.get('price') or 'none given'}\n"
            f"Old price: {ad.get('was') or 'none given'}\n"
            f"Offer: {ad.get('offer') or 'none given'}\n"
            f"How to order: {ad.get('order') or 'none given — say: message us to order'}"
        )
        for attempt in range(2):
            try:
                answer = await model.structured(
                    ai.Ask(parts=[said], system=[system], max_tokens=4_000, timeout_s=rc.TIMEOUT_S),
                    AdScript,
                )
                got = answer.value
            except Exception:
                log.warning("ads.write_failed", attempt=attempt, exc_info=True)
                continue
            if got is not None and len(got.shots) == n:
                script = got
                break
            log.info("ads.write_again", got=len(got.shots) if got else 0, wanted=n)
    if script is None:
        script = offline(ad, n)
    return _as_script(script, ad), [s.role for s in script.shots]


def offline(ad: dict[str, Any], n: int) -> AdScript:
    """An ad with no model: a hook, the product, why, the offer, the ask — the creator's words."""
    product = str(ad.get("product") or "this").strip().rstrip(".")
    price = str(ad.get("price") or "").strip()
    offer = str(ad.get("offer") or "").strip().rstrip(".")
    order = str(ad.get("order") or "").strip().rstrip(".")
    lines: list[tuple[str, str, str]] = [
        ("hook", f"Have you seen {product}?", "close"),
        ("product", f"This is {product}.", "medium"),
        ("why", "Made to make your day a little easier.", "close"),
        ("why", "Easy to use, every single day.", "medium"),
        ("why", "Good quality at a fair price.", "wide"),
        ("why", "People keep coming back for it.", "close"),
        ("offer", (f"Now only {price}." if price else "") + (f" {offer}." if offer else "")
         or f"Get {product} today.", "medium"),
        ("order", f"Order now: {order}." if order else "Message us to order.", "close"),
    ]  # fmt: skip
    keep = [lines[0], lines[1], *lines[2 : 2 + max(0, n - 4)], lines[6], lines[7]]
    return AdScript(
        title=product,
        point=f"Why {product} is worth having.",
        shots=[
            AdShot(
                role=role,  # type: ignore[arg-type]
                say=say.strip(),
                picture=f"The product, {size} view.",
                size=size,  # type: ignore[arg-type]
            )
            for role, say, size in keep[:n]
        ],
    )


def _as_script(ad_script: AdScript, ad: dict[str, Any]) -> rc.Script:
    """The ad as the engine's script: every shot shows the product, from every photo given."""
    who = ["product", *[f"product{k + 2}" for k in range(len(ad.get("photo_asset_ids") or []) - 1)]]
    return rc.Script(
        title=ad_script.title or str(ad.get("product") or "Ad"),
        point=ad_script.point,
        shots=[
            rc.Shot(
                say=s.say,
                picture=s.picture,
                size=s.size,
                move=s.move,
                motion="",
                who=who[:4],
                moves=False,
            )
            for s in ad_script.shots
        ],
    )


#: Seconds of speech a shot can hold: the ad's length shared out, less the breath between lines.
def seconds_per_line(seconds: int) -> float:
    return round(seconds / LINES.get(seconds, 5) - 0.4, 1)


async def localize(lines: list[str], language: str, seconds: int) -> list[str]:
    """The ad's lines as a shop ad says them in `language`: by Gemini, pinned, like every
    translation — but short and lively, not a documentary narrator's. The first real ad
    (14 Nov 2026) ran 27 seconds for a 15-second plan: the narrator's style said each line in
    full, and the offer read both prices out in words."""
    if language == "en":
        return lines
    model = ai.text("translate", only=rc.TRANSLATOR)
    if model is None:
        raise rc.RecipeError("This needs Gemini to put it into another language.")
    each = seconds_per_line(seconds)
    system = (
        f"Put each line of this short shop ad into natural, everyday spoken "
        f"{prompt_name(language)}, the way a friendly seller talks in a TikTok ad: short, warm "
        f"and lively, never formal. Each line must be said in about {each:g} seconds: use the "
        "fewest words that keep its meaning, and drop anything that is not needed. Write numbers "
        "as words, as they are said; say a price once, simply. Keep product names, brand names "
        "and links (m.me/…, @shop, phone numbers) exactly as written. Same number of lines, in "
        "order."
    )

    class Lines(BaseModel):
        lines: list[str]

    try:
        answer = await model.structured(
            ai.Ask(
                parts=["\n".join(f"{k + 1}. {x}" for k, x in enumerate(lines))],
                system=[system],
                max_tokens=4_000,
                timeout_s=rc.TIMEOUT_S,
            ),
            Lines,
        )
    except Exception as exc:
        log.warning("ads.localize_failed", exc_info=True)
        raise rc.RecipeError("Could not put it into that language just now. Try again.") from exc
    out = answer.value.lines if answer.value else []
    if len(out) != len(lines):
        raise rc.RecipeError("Could not put it into that language just now. Try again.")
    return [re.sub(r"^\s*\d+[.)]\s*", "", x).strip() for x in out]


# ----------------------------------------------------------------------------- pictures


def shot_prompt(shot: dict[str, Any], ad: dict[str, Any], refs: int) -> str:
    """What the image model is told for one shot: the creator's product exactly as in their
    photo, in this shot's scene, vertical, with room for the captions and no added words."""
    scene = SCENES.get(str(ad.get("scene") or "auto"), "")
    size = dr.SIZES.get(str(shot.get("size") or "medium"), dr.SIZES["medium"])
    lead = (
        "Use the product in the reference image(s) exactly as it is: the same shape, colours, "
        "materials, label and the text printed on it, letter for letter. "
        if refs
        else ""
    )
    return (
        f"{lead}{size}. {shot['picture']} "
        + (f"The product is shown {scene}. " if scene else "")
        + f"Style: {LOOK}. Vertical 9:16 frame filled to every edge, the product in the upper "
        "two thirds; the bottom fifth shows the scene going on, never a blank strip (captions go "
        "there). No added text, words, prices, logos or watermarks anywhere — only the product's "
        "own label, exactly as in the reference."
    )


class ProductVerdict(BaseModel):
    same: bool = Field(
        description="True when the product is the same as in the reference photo: its shape, "
        "colours, brand name and main label words. Angle, light and the tiny print (a dot for "
        "a dash, a size line) are fine."
    )
    why: str = Field(default="", description="One sentence, only when it is not the same.")
    extra_text: bool = Field(
        default=False,
        description="True when the picture has added words, prices or logos that are not part "
        "of the product's own label.",
    )


async def check(image: bytes, reference: bytes) -> ProductVerdict:
    """Claude compares a drawn shot with the creator's photo: is it still their product? A
    check that cannot run passes the picture — a missing check never stops an ad."""
    model = ai.text(only=rc.WRITER, needs=rc.IMAGES)
    shot_mime, ref_mime = rc.image_type(image), rc.image_type(reference)
    if model is None or shot_mime is None or ref_mime is None:
        return ProductVerdict(same=True)
    question = (
        "The first image is a shop's own photo of its product. The second is a new picture "
        "drawn from it for an ad. Is the product in the new picture the same product — the same "
        "shape, colours, brand name and main label words? Ignore the angle, the light, the "
        "background, the people, and the tiny print a viewer cannot read on a phone (a dot for a "
        "dash, the size line): the first real ad drew two shots again for one of those, which "
        "nobody would see. Also say whether the new picture has added words, prices or logos "
        "that are not on the product's own label."
    )
    for attempt in range(2):
        try:
            answer = await model.structured(
                ai.Ask(
                    parts=[ai.Image(reference, ref_mime), ai.Image(image, shot_mime), question],
                    tier="fast",
                    max_tokens=rc.CHECK_TOKENS,
                    timeout_s=120,
                ),
                ProductVerdict,
            )
            return answer.value or ProductVerdict(same=True)
        except Exception:
            log.warning("ads.check_failed", attempt=attempt, exc_info=True)
    return ProductVerdict(same=True)


__all__ = [
    "KINDS",
    "LINES",
    "LOOK",
    "SCENES",
    "AdIn",
    "check",
    "fonts_for",
    "offline",
    "plan",
    "shot_prompt",
    "write",
]
