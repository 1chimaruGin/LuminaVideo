"""Explainers: fifteen to twenty seconds of real facts over real moving footage.

The topics that stop a scroll — how big a black hole is, how steel is made, a king's most
daring battle, a dark fact from history. Three or four lines, each spoken over one five-second
shot made by the premium video model, a Burmese voice and music in the topic's mood.

Facts are checked before a word is written. Gemini researches the topic with Google Search
first and returns what reliable sources confirm, with where it found them; the lines are then
written from those facts alone, so the writer has nothing to invent from. The sources are
kept on the plan and shown before anything is paid for.

History and the military stop at 1950: no living people, no present-day politics, no current
wars or armed forces — those get takedowns, and they are not what the creator asked for.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import structlog
from pydantic import BaseModel

from lumina.config import get_settings
from lumina.intelligence.makers import LANGUAGE_NAMES

log = structlog.get_logger()

#: About five seconds spoken, in Burmese or English: one shot's worth.
MAX_LINE_CHARS = 75
#: The history and military cut-off: nothing after it, nobody alive.
BEFORE_YEAR = 1950


@dataclass(frozen=True)
class Pack:
    """A kind of explainer: what the writer is told, the music under it, and ideas to tap."""

    id: str
    name: str
    guide: str
    mood: str
    ideas: tuple[str, ...]


PACKS: dict[str, Pack] = {
    p.id: p
    for p in (
        Pack(
            "space",
            "Space",
            "astronomy and space: scale, black holes, planets, stars — exact numbers, made "
            "graspable with comparisons people know",
            "Deep, awe-inspiring cosmic ambient: low synth drones, slow swelling pads, a soft "
            "pulse, like a space documentary.",
            (
                "How big is a black hole?",
                "What if the Moon disappeared?",
                "How hot is the Sun's core?",
                "Why is Venus hotter than Mercury?",
                "How far is the nearest star?",
                "How was the speed of light first measured?",
            ),
        ),
        Pack(
            "how_made",
            "How it's made",
            "engineering and manufacturing processes: how something is made or works, step by "
            "step in the right order, with the real machines and temperatures",
            "Modern, precise documentary pulse: clean electronic beat, rising synths, steady and "
            "curious.",
            (
                "How is steel made?",
                "How does a jet engine work?",
                "How are bridges built over rivers?",
                "How is glass made from sand?",
                "How does a nuclear reactor make power?",
                "How is a smartphone screen made?",
            ),
        ),
        Pack(
            "chemistry",
            "Chemistry",
            "chemical processes and reactions: what happens to the atoms and molecules, shown "
            "up close, accurate and safe — never instructions for anything dangerous",
            "Curious, sparkling science underscore: plucked synths, glassy textures, light pulse.",
            (
                "How is gold refined?",
                "Why does iron rust?",
                "What makes fireworks colourful?",
                "How does soap kill germs?",
                "Why does ice float?",
                "How are diamonds made?",
            ),
        ),
        Pack(
            "history",
            "History",
            f"world and Myanmar history before {BEFORE_YEAR}: empires, discoveries, turning "
            "points — dates and names exactly as historians record them",
            "Epic, cinematic historical score: low strings, war drums far off, a solemn horn.",
            (
                "How was Bagan built?",
                "Why did the Roman Empire fall?",
                "How were the pyramids built?",
                "What was the Silk Road?",
                "Who built Angkor Wat?",
                "How did the Titanic sink?",
            ),
        ),
        Pack(
            "generals",
            "Generals & kings",
            f"great generals, kings and their battles before {BEFORE_YEAR}: one daring decision "
            "or battle, told with the strategy that won it",
            "Heroic, epic battle score: thundering drums, brass, building tension.",
            (
                "King Bayinnaung's greatest battle",
                "Maha Bandula",
                "King Anawrahta",
                "Genghis Khan",
                "Alexander the Great",
                "Napoleon at Austerlitz",
            ),
        ),
        Pack(
            "dark_facts",
            "Dark facts",
            "true, unsettling facts from history and nature — eerie and gripping, never gory, "
            "never about living people",
            "Dark, tense mystery underscore: low drones, distant creaks, a slow heartbeat pulse.",
            (
                "The deepest hole ever dug",
                "The lost colony of Roanoke",
                "The Dancing Plague of 1518",
                "Pompeii's last day",
                "The deadliest creature on Earth",
                "The Mary Celeste ghost ship",
            ),
        ),
    )
}

_RESEARCH = (
    "You research facts for a short educational video. Use Google Search. Find the 5 to 8 most "
    "striking facts about the topic that reliable sources agree on — exact numbers, dates, "
    "names — and list them plainly in English, one per line. Rely on encyclopedias, "
    "universities, museums, science agencies and newspapers, never forums, blogs or videos. "
    "Leave out anything you cannot confirm. History and military topics cover only people "
    "and events before "
    f"{BEFORE_YEAR}: for a living person, present-day politics, a current war or today's armed "
    "forces, answer only: REFUSED: and one short reason."
)

_WRITE = (
    "You write a 15 to 20 second explainer for TikTok viewers in Myanmar, using ONLY the facts "
    "given — add nothing that is not in them. Write 3 or 4 lines in the language given. Line "
    "one is the hook: the most surprising fact, or a question, that stops the scroll. Each line "
    f"is one sentence of at most {MAX_LINE_CHARS} characters, said the way a friend tells it — "
    "never the way a textbook reads.\n"
    "When the language is Burmese, write SPOKEN Burmese, as a TikTok narrator talks: endings "
    "like တယ်၊ တာ၊ ခဲ့တယ်၊ လိုက်တယ်၊ နိုင်တယ်၊ ပေါ့၊ ဘူး; joins like ပြီး၊ ပြီးတော့၊ ဆိုတော့၊ "
    "ပေမဲ့၊ လို့. Never the written forms: not သည် (say တယ်), not ၏ (ရဲ့), not ၍ or ကာ (ပြီး), "
    "not ၌ (မှာ), not နှင့် (နဲ့), not သော (တဲ့), not မည် (မယ်), not ဖြစ်ပါသည် (ဖြစ်တယ်). Foreign "
    "names in Burmese letters, as they are said.\n"
    "For each line write `shot`: ONE five-second shot in English for an AI video model, at "
    "most 40 words, written like a cinematographer's note: the shot size, the subject doing "
    "one clear action, the place and period exactly as the facts have them, one camera move, "
    "and where the light comes from. Plain and specific — no piles of adjectives, no "
    "'cinematic', 'epic' or 'stunning'. Real-looking people in clothes true to their time and "
    "place. Nobody talks to the camera, no text on screen.\n"
    "Set `local` true only when the shot shows people of Myanmar — in Burmese dress or "
    "traditional costume; a place alone, a pagoda or a river, is not enough. Dress them as "
    "Burmese, said exactly: women in an ankle-length htamein wrap skirt and a fitted eingyi "
    "blouse; men in a paso longyi tied at the waist with an eingyi shirt, and a gaung baung "
    "for formal or historical scenes — never Thai dress, no bare shoulders.\n"
    "`title` is a short title in the language given."
)

#: The written forms of Burmese that sound read-out rather than said — in a line, a sign the
#: writer slipped into the textbook register. `ကာ` only as a word of its own, since it is
#: also the start of ordinary words (ကာလ).
_WRITTEN = re.compile(r"သည်|၏|၍|၌|နှင့်|သော\s|မည်|ကာ(?=[\s။၊])")

_SPOKEN = (
    "Rewrite each Burmese line in natural SPOKEN Burmese, the way a TikTok narrator says it, "
    "keeping its meaning, its facts and roughly its length. Use တယ်၊ ရဲ့၊ ပြီး၊ မှာ၊ နဲ့၊ တဲ့၊ "
    "မယ် — never သည်၊ ၏၊ ၍၊ ကာ၊ ၌၊ နှင့်၊ သော၊ မည်. Answer with the lines in the same order."
)


class Line(BaseModel):
    say: str
    shot: str
    #: The shot shows people of Myanmar in their dress: it goes to the model that draws it right.
    local: bool = False


class Explainer(BaseModel):
    title: str
    lines: list[Line]
    #: Where the facts were found — the sites, as the search named them.
    sources: list[str] = []
    #: Set instead of lines when the topic is not one Lumina explains.
    refused: str | None = None


class _Written(BaseModel):
    title: str
    lines: list[Line]


class ExplainerError(RuntimeError):
    """No explainer could be written. Worded for the creator."""


#: Every shot's ending, short: real footage, nothing written on it, no sound of its own.
SHOT_TAIL = " Real footage, natural motion. No text, no captions, no dialogue, no music."


async def write(topic: str, pack: str, language: str) -> Explainer:
    """Research the topic, then write it from what was found."""
    if not get_settings().gemini_api_key:
        raise ExplainerError("Explainers need Gemini on the server.")
    from google.genai import types

    from lumina.platform import gemini

    guide = PACKS[pack].guide if pack in PACKS else "a fascinating topic"
    client = gemini.client(120)
    model = get_settings().gemini_model
    #: Searching is the model's choice on each call, and once in a while it answers from
    #: memory. Asked plainly to search, and asked again if it still found no sources: facts
    #: without anywhere they came from are not what the creator was promised.
    facts, sources = "", []
    for _ in range(2):
        try:
            found = await client.aio.models.generate_content(
                model=model,
                contents=f"Search the web, then list the verified facts. Topic ({guide}): {topic}",
                config=types.GenerateContentConfig(
                    system_instruction=_RESEARCH,
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.2,
                ),
            )
        except Exception as exc:
            log.warning("explainer.research_failed", exc_info=True)
            raise ExplainerError("Could not look the topic up just now. Try again.") from exc
        facts = (found.text or "").strip()
        if facts.upper().startswith("REFUSED"):
            reason = facts.split(":", 1)[-1].strip() or "That topic is not covered."
            return Explainer(title=topic, lines=[], refused=reason)
        sources = _sources(found)
        if facts and sources:
            break
    if not facts or not sources:
        raise ExplainerError("Nothing reliable was found on that topic. Try another.")
    try:
        written = await client.aio.models.generate_content(
            model=model,
            contents=(
                f"Language: {LANGUAGE_NAMES.get(language, language)}\n"
                f"Topic: {topic}\nFacts:\n{facts}"
            ),
            config=types.GenerateContentConfig(
                system_instruction=_WRITE,
                response_mime_type="application/json",
                response_schema=_Written,
                temperature=0.5,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception as exc:
        log.warning("explainer.write_failed", exc_info=True)
        raise ExplainerError("Could not write it just now. Try again.") from exc
    out = written.parsed
    if not isinstance(out, _Written) or not out.lines:
        raise ExplainerError("Could not write it just now. Try again.")
    lines = [
        Line(say=x.say.strip(), shot=x.shot.strip() + SHOT_TAIL, local=x.local)
        for x in out.lines[:4]
        if x.say.strip() and x.shot.strip()
    ]
    if language == "my" and any(_WRITTEN.search(x.say) for x in lines):
        lines = await _spoken(client, model, lines)
    log.info("explainer.written", topic=topic, pack=pack, lines=len(lines), sources=len(sources))
    return Explainer(title=out.title.strip() or topic, lines=lines, sources=sources)


#: "2. ..." — the numbering the lines were sent with, if the rewrite kept it.
_NUMBERED = re.compile(r"^\s*\d+\.\s*")


class _Said(BaseModel):
    lines: list[str]


async def _spoken(client: Any, model: str, lines: list[Line]) -> list[Line]:
    """The lines again in spoken Burmese, when the writer slipped into the written register.
    Kept as they were if the rewrite is unusable: a stiff line beats a lost one."""
    from google.genai import types

    try:
        said = await client.aio.models.generate_content(
            model=model,
            contents="\n".join(f"{i + 1}. {x.say}" for i, x in enumerate(lines)),
            config=types.GenerateContentConfig(
                system_instruction=_SPOKEN,
                response_mime_type="application/json",
                response_schema=_Said,
                temperature=0.3,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )
    except Exception:
        log.warning("explainer.spoken_failed", exc_info=True)
        return lines
    out = said.parsed
    if not isinstance(out, _Said) or len(out.lines) != len(lines):
        return lines
    log.info("explainer.spoken", rewritten=len(lines))
    return [
        x.model_copy(update={"say": _NUMBERED.sub("", new).strip()}) if new.strip() else x
        for x, new in zip(lines, out.lines, strict=True)
    ]


#: Forums, blogs and video sites: what anyone posted, not what anyone checked. Never shown as
#: a source, and research that found only these counts as research that found nothing.
_HEARSAY = re.compile(
    r"(^|\.)(reddit|quora|wordpress|blogspot|medium|substack|youtube|facebook|tiktok|"
    r"pinterest|x|twitter|instagram)\.com$",
    re.IGNORECASE,
)


def _sources(response: object) -> list[str]:
    """The sites the research drew on, by name, each once — "wikipedia.org", "nasa.gov"."""
    out: list[str] = []
    for candidate in getattr(response, "candidates", None) or []:
        meta = getattr(candidate, "grounding_metadata", None)
        for chunk in getattr(meta, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            title = (getattr(web, "title", "") or "").strip()
            if title and title not in out and not _HEARSAY.search(title):
                out.append(title)
    return out[:6]
