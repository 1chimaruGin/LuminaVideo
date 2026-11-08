"""The director: whether a viewer will follow the story, and where the camera is.

A script can keep every rule of length and still be nonsense to someone hearing it once: two
things on sale, a farmer who paints, a lesson read out like a textbook, a twist nobody saw
coming (the first caveman episode, 6 Nov 2026). So before a picture is paid for, the director

  listens   Claude hears only the narration, once, as a viewer would, and retells it; then
            says every place where a viewer is lost (`listen`)
  compares  every line with the words of the sample's recipe: four words in a row that are
            the sample's own are a copied line (`copied`), checked by code, not trusted to a
            prompt
  frames    each shot has a size and a camera move, and the cut has a rhythm: never the same
            size three times running, the hook up close, a shot that moves keeps the camera
            calm so the characters carry the motion (`rhythm`, `settle`)

The writer (`recipe.write`) writes the outline first and the shots from it, then rewrites with
the director's notes until the director follows it, at most twice.
"""

from __future__ import annotations

import re
from typing import Literal, cast

import structlog
from pydantic import BaseModel, Field

from lumina.platform import ai

log = structlog.get_logger(__name__)

WRITER = ("claude",)
TIMEOUT_S = 120

Size = Literal["wide", "medium", "close"]
Move = Literal["still", "push_in", "pull_out", "pan_left", "pan_right", "tilt_up", "tilt_down"]

#: How a picture is framed, in the image model's words.
SIZES: dict[str, str] = {
    "wide": "Wide shot: the whole place and everyone in it, small in the frame",
    "medium": "Medium shot: the characters from the knees up",
    "close": "Close-up: one face or one object fills most of the frame",
}
#: How the camera moves through a shot, in the video model's words.
MOVES: dict[str, str] = {
    "still": "The camera does not move",
    "push_in": "The camera pushes in slowly and steadily",
    "pull_out": "The camera pulls back slowly and steadily",
    "pan_left": "The camera pans slowly to the left",
    "pan_right": "The camera pans slowly to the right",
    "tilt_up": "The camera tilts slowly up",
    "tilt_down": "The camera tilts slowly down",
}
#: A shot that moves: the characters carry the motion. A camera that also travels makes the
#: video model redraw the place as it goes, and the cast drifts with it.
CALM: frozenset[str] = frozenset({"still", "push_in"})


# ------------------------------------------------------------------------ the outline


class Person(BaseModel):
    id: str = Field(description="The id used in 'who' and 'cast'.")
    name: str = Field(description="A short name the narration calls them by, e.g. 'Grub'.")
    job: str = Field(
        description="Their ONE job in this story, e.g. 'the hunter who gets talked into it'."
    )


class Outline(BaseModel):
    """The story before its lines, written first so the lines follow it."""

    people: list[Person] = Field(description="Everyone who appears, each named, one job each.")
    thing: str = Field(
        description="The ONE thing the story is about, and who offers it to whom, e.g. 'Kog "
        "sells Grub a place in the Shell Club for his winter meat'."
    )
    chain: list[str] = Field(
        description="4 to 7 steps, in order, each 'who does what to whom, and so what', each "
        "caused by the one before."
    )
    ending: str = Field(description="How it ends, and which step of the chain sets it up.")
    retell: str = Field(description="The whole story in two plain sentences a child could repeat.")


# ---------------------------------------------------------------------- listening


class Note(BaseModel):
    shot: int = Field(default=0, description="The line's number, from 1; 0 for the whole story.")
    what: str = Field(description="What loses the viewer there, and how to fix it, briefly.")


class Review(BaseModel):
    retell: str = Field(description="The story as you understood it, in two plain sentences.")
    who: str = Field(
        description="Who does what to whom: each person you heard of and what they did."
    )
    lost: list[Note] = Field(
        default=[],
        description="Only where a viewer loses the thread or gets who-did-what wrong: these "
        "send the script back to the writer.",
    )
    better: list[Note] = Field(
        default=[], description="Smaller things that would make it better; shown, not sent back."
    )
    ok: bool = Field(
        description="True when 'lost' is empty and your retelling matches what the writer meant."
    )


_LISTEN = """You are a viewer. You hear this narration once, with no pictures, and nothing else.
First retell the story in two plain sentences, and say who did what to whom, from the words
alone. Then list, under "lost", only the places where a viewer loses the thread or gets who did what
wrong, with the line number:
- someone who appears without being introduced, is never named, or whose job changes (a
  farmer who paints; "the traders above" when we only met one trader)
- two things confused: two products, two clubs, two different prices
- a step that does not follow from the one before, or a "why?" the story never answers
- a line that lectures or defines a term like a textbook ("A pyramid scheme is…", "Studies
  show…"); a plain reason tied to the character ("his body clock dips after midday") is not
  this — it is what a viewer needs
- the real reason never said, or a cause that sounds made up
- an ending or twist that nothing earlier set up
- a line that says what a line of the sample video says, even in other words or with other
  nouns ("why hunt, when others can hunt for you?" copies "why work, when others can work for
  you?"): the sample's own telling is given after the narration
Anything smaller (a word that could be clearer, a beat that could be stronger) goes under
"better", not "lost". Say ok when nothing is lost and your retelling matches what the writer
meant (given last). Be strict about "lost": a confused viewer scrolls away."""


#: Heard as a joke: its surprise is the point (8 Nov 2026: asked to "show the trick", the writer
#: drew cash dropping from the genie's hands, which gave the con away).
_JOKE_EAR = """

This is the creator's own joke, told as they wrote it. Its punchline is meant to surprise and
is never explained: never ask to explain or show the trick, to plant the twist, or to add
anything the joke does not have. Under "lost", list only a line where a viewer cannot tell who
is speaking or what just happened."""


async def listen(
    lines: list[str], point: str, sample: str = "", *, joke: bool = False
) -> Review | None:
    """The director hears the narration as a viewer would. None when Claude cannot be asked:
    the script is then shown without the director's notes rather than not at all."""
    model = ai.text(only=WRITER)
    if model is None:
        return None
    heard = "\n".join(f"{k + 1}. {x}" for k, x in enumerate(lines))
    try:
        answer = await model.structured(
            ai.Ask(
                parts=[
                    f"The narration:\n{heard}\n\nThe sample video, as its recipe tells it "
                    f"(never to be copied):\n{sample or '(none)'}\n\nWhat the writer meant: {point}"
                ],
                system=[_LISTEN + (_JOKE_EAR if joke else "")],
                max_tokens=3_000,
                timeout_s=TIMEOUT_S,
            ),
            Review,
        )
    except Exception:
        log.warning("director.listen_failed", exc_info=True)
        return None
    return answer.value


def notes(review: Review) -> list[str]:
    """The director's notes as the writer is given them."""
    out = [f"Shot {n.shot}: {n.what}" if n.shot else n.what for n in review.lost]
    return [*out, f'A viewer retold it as: "{review.retell}" Make it match what you meant.']


# ----------------------------------------------------------------------- a joke kept


class Lost(BaseModel):
    step: str = Field(description="The joke's step, detail or time word, as the joke says it.")
    shot: int = Field(default=0, description="The line where it belongs, from 1; 0 if none.")
    how: Literal["missing", "moved", "softened", "changed", "added"]


class Kept(BaseModel):
    lost: list[Lost] = Field(
        default=[], description="Every step, detail or time word of the joke the script loses."
    )


_KEEP = """You check that a script tells the creator's joke faithfully. Go through the joke step by
step. For each step, each detail the punchline needs and each word that says WHEN something
happens ("when they finally finished", "afterwards", "then"), find it in the script's lines.
List under "lost" each one that is missing, moved out of the joke's order, softened (a cheeky
or adult line made vaguer) or changed in meaning; give the line where it belongs. Also list,
as "added", anything the script or its pictures add that the joke does not have and that
changes it — above all something shown happening that the joke never says happened (a wish
seen coming true gives a con away). A step said in other words with the same meaning is kept.
The punchline must be the last line, in the joke's words. List nothing that is kept."""


async def faithful(lines: list[str], joke: str) -> list[str]:
    """What the script loses of the creator's joke, as notes for the writer; none when every
    step is kept, or when Claude cannot be asked (8 Nov 2026: the genie joke lost "when they
    finally finished", and the genie seemed to ask their ages before anything happened)."""
    model = ai.text(only=WRITER)
    if model is None or not joke.strip():
        return []
    said = "\n".join(f"{k + 1}. {x}" for k, x in enumerate(lines))
    try:
        answer = await model.structured(
            ai.Ask(parts=[f"The joke:\n{joke}\n\nThe script, each line with its picture:\n{said}"],
                   system=[_KEEP],
                   max_tokens=3_000, timeout_s=TIMEOUT_S),
            Kept,
        )  # fmt: skip
    except Exception:
        log.warning("director.faithful_failed", exc_info=True)
        return []
    kept = answer.value
    if kept is None:
        return []
    return [
        f'{"Shot " + str(x.shot) + ": " if x.shot else ""}the joke\'s "{x.step}" is {x.how}; '
        "tell it as the joke does."
        for x in kept.lost
    ]


# ------------------------------------------------------------------------- copying

_WORD = re.compile(r"[a-z0-9']+")
#: Runs made only of these say nothing of their own ("and then he was in the").
_SMALL = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "so",
        "to",
        "of",
        "in",
        "on",
        "at",
        "for",
        "with",
        "from",
        "by",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "it",
        "its",
        "he",
        "she",
        "they",
        "them",
        "his",
        "her",
        "their",
        "you",
        "your",
        "we",
        "our",
        "i",
        "me",
        "my",
        "this",
        "that",
        "these",
        "those",
        "as",
        "if",
        "then",
        "than",
        "not",
        "no",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "will",
        "would",
        "can",
        "could",
        "just",
        "very",
        "all",
        "one",
    ]
)
RUN = 4


def _runs(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.lower().replace("\u2019", "'"))
    return {
        tuple(words[k : k + RUN])
        for k in range(len(words) - RUN + 1)
        if sum(w not in _SMALL for w in words[k : k + RUN]) >= 2
    }


def copied(lines: list[str], sample: str) -> list[str]:
    """Each line that shares four words in a row with the sample's own words (its recipe, which
    quotes it): the writer is told to write its own, and here it is held to that."""
    theirs = _runs(sample)
    out = []
    for k, line in enumerate(lines):
        shared = _runs(line) & theirs
        if shared:
            words = " ".join(sorted(shared)[0])
            out.append(f'Shot {k + 1} copies the sample ("…{words}…"): write a line of your own.')
    return out


# -------------------------------------------------------------------------- framing


def rhythm(sizes: list[str]) -> list[str]:
    """Where the cut goes flat: the same size three times running, or a hook seen from afar."""
    out = []
    if sizes and sizes[0] == "wide":
        out.append("Shot 1 is the hook: make it close or medium, not wide.")
    for k in range(2, len(sizes)):
        if sizes[k] == sizes[k - 1] == sizes[k - 2]:
            out.append(f"Shots {k - 1}-{k + 1} are all {sizes[k]}: change the size of one of them.")
    return out


def settle(move: str, moves: bool) -> Move:
    """The camera move a shot is made with: a shot that moves keeps the camera calm."""
    if move not in MOVES or (moves and move not in CALM):
        return "push_in"
    return cast(Move, move)


__all__ = [
    "MOVES",
    "SIZES",
    "Move",
    "Outline",
    "Person",
    "Review",
    "Size",
    "copied",
    "listen",
    "notes",
    "rhythm",
    "settle",
]
