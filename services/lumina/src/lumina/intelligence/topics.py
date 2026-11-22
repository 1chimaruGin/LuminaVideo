"""Topic ideas for a show: new ones that suit it, and none it has already made.

A format comes with a short fixed list of ideas; a show soon uses them up. Here Claude suggests
more, from what the show is (its format, its question, the kind of topic its examples are) and
the topics its episodes have already had, so nothing is offered twice. Ideas are written in
English, like the fixed ones: the script is written in the show's language later, from the
topic, whatever language the topic is in.
"""

from __future__ import annotations

import re

import structlog
from pydantic import BaseModel, Field

from lumina.platform import ai

log = structlog.get_logger(__name__)

#: Topics are Claude's (the facts, the story, the script and the prompts are), never another
#: model's in its place.
WRITER = ("claude",)
#: How many a show is offered at a time: two rows of the page's grid, and three of them.
HOW_MANY = 6
TIMEOUT_S = 90


class TopicsError(Exception):
    """No ideas could be had just now; said to the creator as it is."""


class _Ideas(BaseModel):
    ideas: list[str] = Field(description="New topics, each a few words, none of them made before.")


_SYSTEM = """You suggest topics for the next episodes of a creator's short-video series.
Every topic must suit the series exactly as its examples do: the same kind of subject, the same
size, the same promise to the viewer, so each could be its next episode. Each is a few plain
words (at most twelve), in English, like the examples, and a viewer anywhere in the world
would want to watch it. Never a topic the series has already made, nor the same topic said
another way, nor one of the examples; and no two alike. Plain and safe: nothing about real
people who died, wars, self-harm, or medicine and cures, and no country's government or
officials."""


def same(a: str, b: str) -> bool:
    """Two topics that are the same one, written a little differently."""
    return _key(a) == _key(b)


def _key(topic: str) -> str:
    return re.sub(r"[^\w]+", " ", topic.casefold()).strip()


def fresh(ideas: list[str], made: list[str]) -> list[str]:
    """The ideas, each once, without any the show has made."""
    seen = {_key(x) for x in made if x.strip()}
    out: list[str] = []
    for idea in ideas:
        text = " ".join(idea.split())[:200]
        if len(text) < 3 or _key(text) in seen:
            continue
        seen.add(_key(text))
        out.append(text)
    return out


async def ideas(*, show: str, what: str, examples: list[str], made: list[str]) -> list[str]:
    """`HOW_MANY` new topics for the show: `what` is its format and its question, `examples`
    the kind of topic it takes, `made` the topics its episodes have had."""
    model = ai.text(only=WRITER)
    if model is None:
        raise TopicsError("Ideas are written with Claude, which this server does not have.")
    said = (
        f"The series: {show}\nWhat it is: {what}\n\n"
        "Examples of its topics:\n" + "\n".join(f"- {x}" for x in examples) + "\n\n"
        "Already made (never again):\n"
        + ("\n".join(f"- {x}" for x in made[-60:]) if made else "- nothing yet")
        + f"\n\nSuggest {HOW_MANY + 2} new topics."
    )
    try:
        answer = await model.structured(
            ai.Ask(
                parts=[said], system=[_SYSTEM], tier="fast", max_tokens=1_500, timeout_s=TIMEOUT_S
            ),
            _Ideas,
        )
    except Exception as exc:
        log.warning("topics.failed", exc_info=True)
        raise TopicsError("Lumina could not think of ideas just now. Try again.") from exc
    got = fresh(answer.value.ideas if answer.value else [], [*made, *examples])
    if not got:
        raise TopicsError("Lumina could not think of ideas just now. Try again.")
    return got[:HOW_MANY]


__all__ = ["HOW_MANY", "TopicsError", "fresh", "ideas", "same"]
