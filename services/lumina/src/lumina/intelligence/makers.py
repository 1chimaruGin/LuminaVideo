"""The writing the Generate tools need: a picture for each line, and an ad's lines.

The planner writes a whole video from a brief. These are narrower on purpose — the creator
has already decided what is said (a script) or what is sold (a product and an offer) — so the
model is asked only for the part they did not write, and the offline answers keep the tools
usable, and testable, with no model at all.
"""

from __future__ import annotations

import base64
import re
from typing import Any, Literal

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
    "dark": "dark cinematic horror film still, moonlight, fog, deep shadows, eerie",
    "watercolour": "soft watercolour painting, gentle washes of colour, paper texture",
    "manga": "black and white manga illustration, clean ink lines, screentone shading",
    "bright": "bright, friendly children's book illustration, soft rounded shapes, warm colours",
    "news": "clean realistic news photograph, well lit, neutral, documentary framing",
}


#: The languages a video can be written in, said to the model in full — a bare "my" reads as
#: the English word as easily as the code for Burmese.
LANGUAGE_NAMES: dict[str, str] = {
    "my": "Burmese (Myanmar script)",
    "en": "English",
    "th": "Thai",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese (Simplified)",
}


#: What each kind of video is, said to the writer. The creator picked a kind, not a prompt;
#: this is how the kind becomes one.
KINDS: dict[str, str] = {
    "horror": "a short horror story, told calmly so it frightens: a place, a strange sign, a turn, "
    "an ending that stays with you",
    "folk": "a retelling of a folk tale in the manner of Myanmar's old stories, warm and clear, "
    "with its lesson at the end",
    "true": "a true story, told plainly and respectfully: who, what happened, why it matters",
    "motivation": "a short motivational piece: a struggle, a turn, one line to carry today",
    "kids": "a gentle story for young children: simple words, a friendly character, a happy end",
    "dhamma": "a calm reflection drawn from the Buddha's teaching, with a quote and what it means "
    "for daily life; respectful, never preachy",
    "news": "a short news report: the facts first, then why it matters; neutral, no opinions, "
    "nothing invented beyond what the creator gave",
    "explainer": "an explainer: the question, the answer in plain words, one example",
    "top5": "a countdown of five items, one line each, the best saved for last",
    "tutorial": "a step-by-step tutorial: what you need, then each step in order",
    "tips": "a list of practical tips, one per line, each useful on its own",
    "recipe": "a recipe: the dish, the ingredients, then the cooking steps in order",
    "promo": "a promotion for a shop or product: the hook, why it is good, the offer, the call",
}


#: The AI image tool's styles, said the way the picture model reads them.
IMAGE_STYLES: dict[str, str] = {
    "photo": "realistic photograph, natural light, detailed, sharp focus",
    "anime": LOOKS["anime"],
    "watercolour": LOOKS["watercolour"],
    "old_film": LOOKS["old_film"],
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
                "content": f"Language: {LANGUAGE_NAMES.get(language, language)}\n"
                f"Product: {product}\nOffer: {offer or 'none'}",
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


# ------------------------------------------------------------------------------ comics

#: How each comic style redraws a page. One picture per page — its main moment — because a
#: whole page of panels moving at once reads as a slideshow of a slideshow. Speech bubbles go:
#: the narration says them, and the captions show them, in the creator's language.
COMIC_STYLES: dict[str, str] = {
    "anime": "a vivid full-colour anime illustration — every part coloured, nothing left grey "
    "— with clean line art and soft cel shading",
    "ghibli": "a warm, hand-painted illustration in the style of Studio Ghibli",
    "watercolour": "a soft watercolour painting with gentle washes of colour",
}


def comic_redraw(style: str) -> str:
    """The edit asked of one page in `style`."""
    look = COMIC_STYLES.get(style, COMIC_STYLES["anime"])
    return (
        f"Redraw the main moment of this comic page as one single picture: {look}, vertical "
        "framing. Keep the same characters, their faces, clothes and poses. No panels, no "
        "speech bubbles, no text."
    )


class _Pages(BaseModel):
    lines: list[str]


def offline_comic(count: int, language: str) -> list[str]:
    word = "အပိုင်း" if language == "my" else "Part"
    return [f"{word} {i + 1}" for i in range(count)]


async def comic_lines(pages: list[bytes], language: str, max_chars: int = 60) -> list[str]:
    """One narration line per page, in order: what happens on it, with its key words.

    `pages` are small JPEGs, big enough to read the speech bubbles. Without a model each page
    is only numbered — the storyboard is where the creator writes their own words then.
    """
    settings = get_settings()
    if not settings.anthropic_api_key or not pages:
        return offline_comic(len(pages), language)

    from anthropic import AsyncAnthropic

    content: list[dict[str, object]] = []
    for i, page in enumerate(pages):
        content.append({"type": "text", "text": f"Page {i + 1}:"})
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.b64encode(page).decode(),
                },
            }
        )
    content.append(
        {
            "type": "text",
            "text": f"Narrate these {len(pages)} pages in "
            f"{LANGUAGE_NAMES.get(language, language)}.",
        }
    )
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.parse(
        model=settings.fast_model,
        max_tokens=4_000,
        system=(
            "You narrate comic and manga pages for a short vertical video. For each page, in "
            "order, write exactly one line a narrator says while that page is on screen: what "
            "happens, carrying the key words from its speech bubbles. Read the panels in the "
            "page's own order (right to left for manga). Keep names consistent. Write in the "
            f"language given, natural and spoken. Each line at most {max_chars} characters."
        ),
        messages=[{"role": "user", "content": content}],  # type: ignore[typeddict-item]
        output_format=_Pages,
    )
    out = response.parsed_output
    lines = [line.strip() for line in (out.lines if out else [])]
    if len(lines) != len(pages) or not all(lines):
        log.warning("makers.comic.mismatch", pages=len(pages), got=len(lines))
        return offline_comic(len(pages), language)
    return lines


# ------------------------------------------------------------------------------- Ask Lumina

Tool = Literal["photo", "script", "ad", "talk", "comic", "image", "explainer", "trend"]


class ToolAsked(BaseModel):
    """Which tool a request is for, and what of it can be filled in from the words alone.

    Only what the creator actually said is filled — a script they wrote, a product they
    named. Anything that needs a file (a photo, comic pages) is left for them to add."""

    tool: Tool
    #: Video from a script: the script, when they gave one or asked for one to be written.
    script: str = ""
    #: Shop ad: the product, and the offer if they named one.
    product: str = ""
    offer: str = ""
    #: Talking avatar: what the presenter says.
    words: str = ""
    #: AI image, what should move in Photo to video, or an explainer's topic.
    prompt: str = ""
    #: Explainer: its kind (`explainers.PACKS`). Trend: which one (`trends.TRENDS`).
    kind: str = ""
    #: One short sentence to the creator, in their language: what was set up and what to add.
    note: str = ""


_GUESS: tuple[tuple[str, Tool], ...] = (
    (r"\b(explain|explainer|how does|how do|why does|why do)\b|ရှင်းပြ", "explainer"),
    (r"\blongyi\b|လုံချည်", "trend"),
    (r"\b(ad|advert|sale|shop|product)\b|ကြော်ငြာ|ဆိုင်", "ad"),
    (r"\b(script|story|tiktok|youtube)\b|ဇာတ်လမ်း", "script"),
    (r"\b(talk|say|speak|presenter|avatar)\b|ပြော", "talk"),
    (r"\b(comic|manga|drawing)s?\b|ကာတွန်း", "comic"),
    (r"\b(image|picture|poster|thumbnail)s?\b|ပုံ", "image"),
)


def guess(text: str) -> ToolAsked:
    """The tool the words most plainly mean, with nothing filled in — Ask without a model."""
    lowered = text.lower()
    for pattern, tool in _GUESS:
        if re.search(pattern, lowered):
            if tool == "explainer":
                return ToolAsked(tool=tool, kind="how_made", prompt=text)
            if tool == "trend":
                return ToolAsked(tool=tool, kind="glam")
            return ToolAsked(tool=tool, prompt=text if tool == "image" else "")
    return ToolAsked(tool="photo")


#: A link's tail the model sometimes leaves on its note — "press the button.](#)".
_LINK_TAIL = re.compile(r"\]\(.*$")


def _settled(asked: ToolAsked, text: str) -> ToolAsked:
    """What Ask set up, made usable: an explainer or a trend the studio has — a kind the model
    made up opens the nearest thing that exists rather than nothing — an explainer with a
    topic, the creator's own words when the model gave none, and a note with no stray markup."""
    from lumina.intelligence import explainers
    from lumina.intelligence.trends import TRENDS

    out = asked.model_copy(update={"note": _LINK_TAIL.sub("", asked.note).strip()})
    if out.tool == "explainer":
        if out.kind not in explainers.PACKS:
            out = out.model_copy(update={"kind": "how_made"})
        if not out.prompt.strip():
            out = out.model_copy(update={"prompt": text})
    if out.tool == "trend" and out.kind not in TRENDS:
        out = out.model_copy(update={"tool": "photo", "kind": ""})
    return out


async def ask(text: str, language: str) -> ToolAsked:
    """Read a request and set up the one tool that makes it."""
    settings = get_settings()
    if not settings.anthropic_api_key:
        return guess(text)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    try:
        response = await _ask_claude(client, settings.fast_model, text, language)
    except Exception:
        # Asking is a shortcut, never a wall: if the model is down, the words still open
        # the tool they most plainly mean.
        log.warning("makers.ask.failed", exc_info=True)
        return guess(text)
    return _settled(response.parsed_output or guess(text), text)


async def _ask_claude(client: Any, model: str, text: str, language: str) -> Any:
    return await client.messages.parse(
        model=model,
        max_tokens=3_000,
        system=(
            "You set up Lumina, a video studio for creators in Myanmar. Pick the ONE tool that "
            "makes what the creator asks for, and fill in only what their words give you:\n"
            "- photo: Photo to video — one photo of theirs comes to life with a camera move. "
            "`prompt`: what should move, if they said.\n"
            "- script: Video from a script — a script becomes a narrated video. `script`: the "
            "script, word for word if they gave one; if they asked for a video about a topic, "
            "write a short script (5 to 8 sentences) in their language.\n"
            "- ad: Shop ad — product photos become an ad. `product`, and `offer` if named.\n"
            "- talk: Talking avatar — a presenter says words on camera. `words`: what is said, "
            "written in their language if they described it.\n"
            "- comic: Comic to video — comic or manga pages become narrated scenes.\n"
            "- image: AI image — a picture from a description. `prompt`: the picture, in "
            "English, detailed.\n"
            "- explainer: a 15-second explainer of real facts, looked up first — space, how "
            "something is made or works, chemistry, history before 1950, generals and kings, "
            "dark facts. Pick it, not script, whenever they want something explained. `kind`: "
            "space, how_made, chemistry, history, generals or dark_facts. `prompt`: the topic "
            "as one short question, in their language.\n"
            "- trend: a trend clip from one photo of theirs. `kind`: glam (they spin into a "
            "shimmering gold Burmese longyi), earth_zoom (the camera flies up from them to "
            "space), old_photo (an old black-and-white photo comes alive in colour) or heart "
            "(a couple makes a heart with their hands).\n"
            "`note`: one short, warm sentence in the creator's language saying what you set up "
            "and the one thing left to do: add a photo (photo, trend), product photos (ad), or "
            "the pages (comic); for script, talk, image and explainer nothing needs adding, so "
            "say they can check it and press the button. Never promise a result."
        ),
        messages=[
            {
                "role": "user",
                "content": f"Language: {LANGUAGE_NAMES.get(language, language)}\nRequest: {text}",
            }
        ],
        output_format=ToolAsked,
    )


# ------------------------------------------------------------------------------ write it


class _Script(BaseModel):
    lines: list[str]


#: Burmese as a narrator says it, not as a textbook reads: the written register — သည်၊ ၏၊
#: ဤ၊ ထို — came out of the writer for stories and news, and read stiff out loud.
SPOKEN_BURMESE = (
    " In Burmese, write the SPOKEN register a TikTok narrator uses: endings like တယ်၊ ခဲ့တယ်၊ "
    "နိုင်တယ်၊ ပါတယ်၊ ဘူး; ရဲ့ not ၏; နဲ့ not နှင့် or ဖြင့်; မှာ not တွင် or ၌; ဒီ not ဤ; "
    "အဲဒီ not ထို; တဲ့ not သော; မယ် not မည်; ပြီး not ၍. Never သည်."
)


async def write_script(idea: str, kind: str, language: str, max_chars: int) -> list[str]:
    """A script written from the creator's idea, in their language, one sentence per line.

    Sized to the length they chose — `max_chars` is what can be read aloud in it — because a
    script that runs long costs a second minute of voice the price never showed. Without a
    model the idea itself is the script: rough, but every word is theirs.
    """
    settings = get_settings()
    if not settings.anthropic_api_key:
        return [idea.strip()]

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    try:
        response = await client.messages.parse(
            model=settings.fast_model,
            max_tokens=4_000,
            system=(
                "You write scripts for short vertical videos by creators in Myanmar. Write "
                f"{KINDS.get(kind, KINDS['explainer'])}. Write in the language given, even "
                "when the idea is in another — natural and spoken, one sentence per line, each "
                "line one scene. Keep the whole script "
                f"under {max_chars} characters — count them. Do not invent facts, names or "
                "numbers the creator did not give unless the kind is fiction."
                + (SPOKEN_BURMESE if language == "my" else "")
            ),
            messages=[
                {
                    "role": "user",
                    "content": f"Language: {LANGUAGE_NAMES.get(language, language)}\nIdea: {idea}",
                }
            ],
            output_format=_Script,
        )
    except Exception:
        log.warning("makers.write.failed", exc_info=True)
        return [idea.strip()]
    out = response.parsed_output
    lines = [line.strip() for line in (out.lines if out else []) if line.strip()]
    return lines or [idea.strip()]


# ------------------------------------------------------------------------------ ideas


class Idea(BaseModel):
    """A change to one scene worth making: which scene (its place in the list given), what
    to do to it, and a few words saying so."""

    scene: int
    effect: Literal["restyle", "talk", "move"]
    #: For a restyle, the look it is redrawn in.
    look: Literal["anime", "manga", "old_film", "watercolour"] | None = None
    title: str


class _Ideas(BaseModel):
    ideas: list[Idea]


#: What says a picture has someone in it who could speak — for the ideas offered without a model.
_PERSON = re.compile(
    r"\b(man|woman|girl|boy|person|people|presenter|host|monk|teacher|chef|child|face|portrait|"
    r"seller|vendor|grandmother|grandfather|mother|father|friend)s?\b",
    re.IGNORECASE,
)


def offline_ideas(scenes: list[tuple[str, str]]) -> list[Idea]:
    """Three ideas from the picture descriptions alone: move the opening, let someone speak,
    and restyle a scene from the middle."""
    if not scenes:
        return []
    ideas = [Idea(scene=0, effect="move", title="Make the opening move")]
    talker = next((i for i, (_, p) in enumerate(scenes) if i and _PERSON.search(p)), None)
    if talker is not None:
        ideas.append(Idea(scene=talker, effect="talk", title=f"Scene {talker + 1} says its line"))
    middle = len(scenes) // 2
    if middle not in (0, talker):
        ideas.append(
            Idea(scene=middle, effect="restyle", look="anime", title=f"Scene {middle + 1} in anime")
        )
    return ideas


async def ideas(scenes: list[tuple[str, str]], language: str) -> list[Idea]:
    """Up to three changes that would lift this video, each to one scene: `scenes` is each
    scene's line and what its picture shows, in order. Ideas only — nothing is made until the
    creator presses "Do it" and sees the price."""
    settings = get_settings()
    if not settings.anthropic_api_key or not scenes:
        return offline_ideas(scenes)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    listing = "\n".join(
        f"{i}. says: {line}\n   shows: {shows}" for i, (line, shows) in enumerate(scenes)
    )
    try:
        response = await client.messages.parse(
            model=settings.fast_model,
            max_tokens=2_000,
            system=(
                "You are an editor helping a creator in Myanmar improve a short vertical video. "
                "Suggest up to three changes, each to one scene (by its number), each a "
                "different scene:\n"
                "- move: the still picture becomes a moving video clip. Best for the opening "
                "hook or the most dramatic moment.\n"
                "- talk: the person in the picture says the scene's line, lips in sync. Only "
                "for a picture that clearly shows one person's face.\n"
                "- restyle: the picture is redrawn as anime, manga, old_film or watercolour. "
                "Only when that look suits the story.\n"
                "`title`: at most seven plain English words naming the scene by what it shows, "
                "for example 'Turn the market shot into anime' or 'Let the monk say his line'."
            ),
            messages=[{"role": "user", "content": f"Language of the video: {language}\n{listing}"}],
            output_format=_Ideas,
        )
    except Exception:
        log.warning("makers.ideas.failed", exc_info=True)
        return offline_ideas(scenes)
    out = response.parsed_output
    picked = [
        i
        for i in (out.ideas if out else [])
        if 0 <= i.scene < len(scenes) and (i.effect != "restyle" or i.look)
    ]
    return picked[:3] or offline_ideas(scenes)


# ------------------------------------------------------------------------------ the library

#: How each look reads for a reference picture.
REFERENCE_LOOKS: dict[str, str] = {
    "photo": "photorealistic, natural soft light, sharp focus",
    "anime": LOOKS["anime"],
    "manga": LOOKS["manga"],
    "watercolour": LOOKS["watercolour"],
}


class _Reference(BaseModel):
    prompt: str


def reference_style(look: str) -> str:
    """How a reference is drawn: in one of the library's looks, or in a video's own look, so
    a character made for a children's story is drawn as one and not as a photograph."""
    return REFERENCE_LOOKS.get(look) or LOOKS.get(look) or REFERENCE_LOOKS["photo"]


def offline_reference(description: str, kind: str, look: str) -> str:
    style = reference_style(look)
    if kind == "place":
        return f"{description.strip()}, wide establishing shot, no people, {style}"
    return (
        f"Portrait of {description.strip()}, looking at the camera, head and shoulders, "
        f"plain softly lit background, {style}, character reference"
    )


async def reference_prompt(description: str, kind: str, look: str) -> str:
    """The picture prompt for a library item, in English, from the creator's own words in any
    language: a clear head-and-shoulders portrait for a person, a wide empty view for a place."""
    settings = get_settings()
    if not settings.anthropic_api_key or not description.strip():
        return offline_reference(description, kind, look)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    what = (
        "a reference portrait of this person: head and shoulders, facing the camera, plain "
        "softly lit background, every detail of face, hair and clothes the creator gave"
        if kind == "person"
        else "a reference picture of this place: a wide establishing view, no people"
    )
    try:
        response = await client.messages.parse(
            model=settings.fast_model,
            max_tokens=800,
            system=(
                "You write one English image prompt for a video creator in Myanmar. Describe "
                f"{what}. Keep what they said; add nothing that changes who or what it is. "
                f"Style: {reference_style(look)}. One paragraph."
            ),
            messages=[{"role": "user", "content": description}],
            output_format=_Reference,
        )
    except Exception:
        log.warning("makers.reference.failed", exc_info=True)
        return offline_reference(description, kind, look)
    out = response.parsed_output
    return (
        out.prompt.strip()
        if out and out.prompt.strip()
        else offline_reference(description, kind, look)
    )


# ------------------------------------------------------------------------------ who is where


class _Presence(BaseModel):
    #: For each line, in order: the numbers of the cast members it shows.
    lines: list[list[int]]


def offline_cast(lines: list[str], cast: list[tuple[str, str, str]]) -> list[list[int]]:
    """Who is in each line, from their names alone: a member is in a line that names them."""
    out: list[list[int]] = []
    for line in lines:
        low = line.lower()
        out.append(
            [
                i
                for i, (name, _, _) in enumerate(cast)
                if any(w in low for w in re.findall(r"\w{3,}", name.lower()))
            ]
        )
    return out


async def cast_in(lines: list[str], cast: list[tuple[str, str, str]]) -> list[list[int]]:
    """Which of the creator's characters and places each line shows. `cast` is each one's
    name, kind (`person` or `place`) and description. A line can show several, or none — a
    scene of the sky shows nobody, and is drawn without anyone forced into it."""
    if not cast or not lines:
        return [[] for _ in lines]
    settings = get_settings()
    if not settings.anthropic_api_key:
        return offline_cast(lines, cast)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    members = "\n".join(f"{i}. {n} ({k}): {d}" for i, (n, k, d) in enumerate(cast))
    numbered = "\n".join(f"{i}. {line}" for i, line in enumerate(lines))
    try:
        response = await client.messages.parse(
            model=settings.fast_model,
            max_tokens=2_000,
            system=(
                "A short video is made of scenes, one per line of its script. For each line, "
                "say which of the creator's characters and places its picture should show — by "
                "their numbers — so they are drawn the same in every scene. Include someone "
                "only when the line is about them or plainly happens where they are; the "
                "narrator ('I', 'me') is the character named 'Me' if there is one. Return one "
                "list per line, in order, the same number of lists as lines."
            ),
            messages=[
                {
                    "role": "user",
                    "content": f"Characters and places:\n{members}\n\nLines:\n{numbered}",
                }
            ],
            output_format=_Presence,
        )
    except Exception:
        log.warning("makers.cast.failed", exc_info=True)
        return offline_cast(lines, cast)
    out = response.parsed_output
    if not out or len(out.lines) != len(lines):
        return offline_cast(lines, cast)
    return [[i for i in row if 0 <= i < len(cast)] for row in out.lines]


# ------------------------------------------------------------------------------ the cast


class CastMember(BaseModel):
    """Someone, or somewhere, that recurs in a story and should look the same every time."""

    #: As the creator would say it, in the story's language: "ဦးဘိုးသာ", "the little bird".
    name: str
    kind: Literal["person", "place"]
    #: How to draw them, in English: age, face, hair, clothes; or what the place is like.
    description: str


class _Cast(BaseModel):
    members: list[CastMember]


async def find_cast(lines: list[str], language: str) -> list[CastMember]:
    """The people and places that appear in more than one line of a story — at most four —
    so each can be drawn once and kept the same. Nothing without a model: a story is still
    made, each scene drawn on its own."""
    settings = get_settings()
    if not settings.anthropic_api_key or len(lines) < 2:
        return []

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    numbered = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
    try:
        response = await client.messages.parse(
            model=settings.fast_model,
            max_tokens=1_500,
            system=(
                "A short video is made of scenes, one per line of its script. List the "
                "characters and places that appear in two or more lines — the ones a viewer "
                "would notice changing if each scene drew them differently. At most four, the "
                "most important first; none is a fine answer. `name`: as the script calls them, "
                "in the script's own language, short. `description`: how to draw them, in "
                "English — for a person their age, build, face, hair and clothes; for a place "
                "what it is and looks like — specific enough that two drawings from it match. "
                "The narrator ('I') counts as a character only if the story shows them."
            ),
            messages=[
                {
                    "role": "user",
                    "content": f"Language: {LANGUAGE_NAMES.get(language, language)}\n{numbered}",
                }
            ],
            output_format=_Cast,
        )
    except Exception:
        log.warning("makers.cast.find_failed", exc_info=True)
        return []
    out = response.parsed_output
    members = [m for m in (out.members if out else []) if m.name.strip() and m.description.strip()]
    return members[:4]
