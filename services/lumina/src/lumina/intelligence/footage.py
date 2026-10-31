"""Which of the creator's pictures goes under which line of their narration.

Narrate takes a script and a handful of pictures or clips. Laying them in upload order put
the beach under the sentence about the city and the city under the one about the beach — a
mismatch every viewer notices and the creator then fixed by hand, line by line. Matching is a
judgement about what each picture *shows*, so the model is shown one still of each and asked.

One call for the whole script: the model sees every line and every picture together, so it
can spread the pictures across the video instead of putting the best one under every line.

Falls back to the order they were given when no key is configured or the call fails, which is
what this did before and is never worse than nothing.
"""

from __future__ import annotations

import structlog
from pydantic import BaseModel

from lumina.platform import ai

log = structlog.get_logger(__name__)

SYSTEM = """You place a creator's own pictures under the lines of their voice-over for a
short vertical video. You are shown the pictures, numbered from 0, and the script, one
numbered line per scene.

For every line, choose the picture that best shows what the line is about.
- Match meaning, not just objects: a line about feeling calm suits a quiet landscape.
- Use every picture at least once if there are fewer pictures than lines.
- Avoid the same picture on two lines in a row when another fits nearly as well.
- If the pictures clearly form a sequence (steps of a recipe, a journey), keep their order.

Return one picture number per line, in line order."""


class Placement(BaseModel):
    pictures: list[int]


def in_order(lines: int, pictures: int) -> list[int]:
    """The fallback: the pictures in the order given, cycling — a repeat reads as a motif,
    a blank fails the render."""
    return [i % pictures for i in range(lines)] if pictures else []


async def match(lines: list[str], stills: list[bytes]) -> list[int]:
    """A picture index for every line. `stills` are small JPEGs, one per picture."""
    if not lines or not stills:
        return in_order(len(lines), len(stills))
    model = ai.text(needs={"images"})
    if len(stills) == 1 or model is None:
        return in_order(len(lines), len(stills))
    try:
        placed = await _ask(model, lines, stills)
    except Exception as exc:  # matching is an improvement, never a reason to fail
        log.warning("footage.match_failed", error=str(exc)[:200])
        return in_order(len(lines), len(stills))
    picks = placed.pictures
    if len(picks) != len(lines) or any(not 0 <= p < len(stills) for p in picks):
        log.warning("footage.match_malformed", lines=len(lines), got=len(picks))
        return in_order(len(lines), len(stills))
    log.info("footage.matched", lines=len(lines), pictures=len(stills))
    return picks


async def _ask(model: ai.TextModel, lines: list[str], stills: list[bytes]) -> Placement:
    parts: list[ai.Part] = []
    for i, still in enumerate(stills):
        parts += [f"Picture {i}:", ai.Image(still)]
    script = "\n".join(f"{i}. {line}" for i, line in enumerate(lines))
    parts.append(f"Script ({len(lines)} lines):\n{script}")

    ask = ai.Ask(parts=parts, system=[SYSTEM], tier="fast", cached=1)
    out = (await model.structured(ask, Placement)).value
    if out is None:
        raise RuntimeError(f"no placement returned by {model.name}")
    return out
