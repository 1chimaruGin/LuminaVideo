"""Who "you" are in a Series episode, the looks they are drawn in, and the facts an episode is
written from.

What is here was Could You Survive?'s own pipeline until 6 Nov 2026; the format is a built-in
recipe now (`intelligence.formats`), made like every other episode (`execution.stages.like`).
What stays is shared by every episode: the "Who is 'you'?" characters (`Character`, `CASTS`)
and the looks they set (`LOOKS`), the fact sheet (`Facts`), the sources kept with it
(`_sources_of`), and the error a step reports in the creator's words (`SurviveError`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

import structlog
from pydantic import BaseModel

log = structlog.get_logger(__name__)

TIMEOUT_S = 120

#: How the pictures of an episode are drawn, one look for all of them. The cartoon looks and
#: their characters are adapted from kaomei/stickman-video-director (MIT, styles 2B, 3, 4 and
#: 5), which tested them on video models; Stick's sketchbook is the show's own.
LOOKS = {
    "sketch": (
        "Hand-drawn illustration in black ink on warm off-white paper: loose, confident pen lines, "
        "a little pale grey wash, a single pale watercolour accent. Calm and clean, like a page "
        "from an illustrator's sketchbook. No text or letters, no border or frame; the picture "
        "fills the whole frame edge to edge."
    ),
    "pop": (
        "Full-colour 2D cartoon story scene, like a frame from a modern animated short: rich "
        "cinematic environment, warm volumetric light, soft depth of field, smooth clean vector "
        "shapes."
    ),
    "cozy": (
        "Full-colour 2D cartoon story environment with clear cartoon contours, gentle atmospheric "
        "light and depth, cinematic framing; warm, calm colours."
    ),
    "history": (
        "Polished 2D cel-shaded historical cartoon: clean thick black outlines, softly shaded "
        "period clothing and props, sunlit full-colour painterly landscapes and architecture of "
        "the time and place."
    ),
    "cave": (
        "Bold hand-drawn 2D cartoon with earthy prehistoric surroundings — rock, grass, fire, "
        "animal hides — warm fire accents, expressive comic staging."
    ),
}
Look = Literal["sketch", "pop", "cozy", "history", "cave"]


@dataclass(frozen=True, slots=True)
class Cast:
    """A ready-made "you": the design repeated in every picture of them, and their look."""

    name: str
    look: Look
    design: str
    #: Whether the writer dresses them for the story's time and place.
    dressed: bool = False


CASTS: dict[str, Cast] = {
    "beanie": Cast(
        "Red Beanie",
        "pop",
        "a minimalist 2D cartoon stick figure with a white round head and two small black dot "
        "eyes, wearing a bright red beanie (smooth rounded knit, no pom-pom) and a yellow "
        "T-shirt, dark shorts, simple black stick arms and legs — exactly two of each",
    ),
    "cozy": Cast(
        "Cozy",
        "cozy",
        "a minimalist 2D cartoon character with a white filled round head, two small dark oval "
        "eyes, simple eyebrow strokes and a short curved mouth; a slim white tapered torso with "
        "a dark outline; dark single-line arms and legs, exactly two of each, small dark rounded "
        "hands and feet; no hair or clothing accessories",
    ),
    "historic": Cast(
        "Historical",
        "history",
        "a 2D cartoon man with a round white head joined to his clothed shoulders by a short "
        "white neck, about four head-heights tall; two solid black vertical oval eyes, simple "
        "eyebrows and mouth, subtle cheek shading; thin black arms and legs, exactly two of "
        "each, each ending in a small solid black mitten-shaped palm with no fingers",
        dressed=True,
    ),
    "caveman": Cast(
        "Caveman",
        "cave",
        "a 2D cartoon caveman with a white filled round head, an expressive cartoon face, "
        "bold hand-drawn outlines, black stick arms and legs — exactly two of each",
        dressed=True,
    ),
}


class Character(BaseModel):
    """Who "you" is in an episode: Stick, drawn by code, or someone drawn in the pictures."""

    kind: Literal["stick", "beanie", "cozy", "historic", "caveman", "custom", "library"] = "stick"
    #: Who they are, for one the creator describes: "a girl with a ponytail and a green coat".
    description: str = ""
    #: A character of the creator's Library, drawn already.
    library_item_id: str | None = None
    #: What one described or from the Library is drawn in: the Cozy cartoon (the default), a
    #: watercolour storybook or clay.
    style: Literal["", "cozy", "water", "clay"] = ""

    @property
    def drawn(self) -> bool:
        """Whether they appear in the pictures — everyone but Stick, who is drawn on top."""
        return self.kind != "stick"

    @property
    def look(self) -> Look:
        if self.kind == "stick":
            return "sketch"
        return CASTS[self.kind].look if self.kind in CASTS else "cozy"

    def design(self, costume: str = "") -> str:
        """Who they are, as every picture of them says it — and dressed for the story."""
        if self.kind in CASTS:
            cast = CASTS[self.kind]
            dress = f", dressed as {costume.strip()}" if cast.dressed and costume.strip() else ""
            return cast.design + dress
        #: Described by the creator, drawn in the cozy cartoon's grammar so it never turns
        #: into an uncanny realistic person — or in the storybook or clay look they picked,
        #: which says how they are drawn.
        who = self.description.strip() or "an ordinary person"
        if self.style in ("water", "clay"):
            return who
        return (
            f"a minimalist 2D cartoon character — {who} — with a white filled round head, two "
            "small dark oval eyes and a simple expressive face, dark single-line arms and legs, "
            "exactly two of each"
        )


class SurviveError(Exception):
    """Why an episode could not be written, in words for the creator."""


# --------------------------------------------------------------------------- facts


@dataclass(frozen=True, slots=True)
class Facts:
    sheet: str
    sources: list[str]
    refused: str | None = None


_URL = re.compile(r"https?://[^\s)>\]]+")


def _sources_of(sheet: str, searched: list[str]) -> tuple[str, list[str]]:
    """The sheet without its closing 'Sources:' list, and the pages that list names — only
    those the searches really returned, so an address the writer made up never shows."""
    head, _, tail = sheet.partition("\nSources:")
    named = [u.rstrip(".,;") for u in _URL.findall(tail)]
    seen = set(searched)
    used = [u for u in dict.fromkeys(named) if u in seen or u.rstrip("/") in seen]
    return head.strip(), used


# -------------------------------------------------------------------------- script
