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

from dataclasses import dataclass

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
                "What is inside Jupiter?",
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
    "names — and list them plainly in English, one per line. Leave out anything you cannot "
    "confirm. History and military topics cover only people and events before "
    f"{BEFORE_YEAR}: for a living person, present-day politics, a current war or today's armed "
    "forces, answer only: REFUSED: and one short reason."
)

_WRITE = (
    "You write a 15 to 20 second explainer for TikTok viewers in Myanmar, using ONLY the facts "
    "given — add nothing that is not in them. Write 3 or 4 lines in the language given. Line one "
    "is the hook: the most surprising fact, or a question, that stops the scroll. Each line is "
    f"one natural spoken sentence of at most {MAX_LINE_CHARS} characters. For each line write "
    "`shot`: one 5-second video shot in English for an AI video model — photoreal, cinematic, "
    "accurate to the facts (period costumes and places, real machines, real science), a clear "
    "camera move; no text or captions, no one talking to camera. `title` is a short title in "
    "the language given."
)


class Line(BaseModel):
    say: str
    shot: str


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


#: Every shot's ending: what the model is told whatever the topic.
SHOT_TAIL = (
    " Photoreal, cinematic documentary footage, natural light, real textures, 24 fps. "
    "No text, no captions, no one speaking. No dialogue, no music."
)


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
        Line(say=x.say.strip(), shot=x.shot.strip() + SHOT_TAIL)
        for x in out.lines[:4]
        if x.say.strip() and x.shot.strip()
    ]
    log.info("explainer.written", topic=topic, pack=pack, lines=len(lines), sources=len(sources))
    return Explainer(title=out.title.strip() or topic, lines=lines, sources=sources)


def _sources(response: object) -> list[str]:
    """The sites the research drew on, by name, each once — "wikipedia.org", "nasa.gov"."""
    out: list[str] = []
    for candidate in getattr(response, "candidates", None) or []:
        meta = getattr(candidate, "grounding_metadata", None)
        for chunk in getattr(meta, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            title = (getattr(web, "title", "") or "").strip()
            if title and title not in out:
                out.append(title)
    return out[:6]
