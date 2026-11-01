"""Which engines a task tries, in which order.

One rule for every kind of work, from most to least specific:

1. `AI_ORDER_<TASK>` — this task's order, set for this server. A task split out of another
   (`INHERITS`) takes the task it came from's `AI_ORDER_<TASK>` next, so a server that set one
   keeps the engine it chose.
2. The language pack's list, for speech and transcription — measured per language: Burmese
   transcribes best with Scribe and has no Whisper model at all, so one global order would be
   wrong for some language whatever it said.
3. `AI_ORDER` — this server's order for everything else.
4. The built-in order below, which is what each task was tuned and measured with.

Engines named that this server has no key for are skipped by the registry, so an order can
list engines a deployment does not have.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from lumina.config import get_settings

Task = Literal["write", "translate", "rank", "recap", "speech", "transcribe"]

#: The orders each task was built and measured with. Writing: Claude first, the engine the
#: prompts were tuned on. OpenAI last everywhere until it has been measured.
#:
#: Translation and ranking: Gemini first, for the language this product is hardest on. On
#: BURMESE-SAN — built by Burmese native speakers, scored with MetricX-24 — Gemini Flash reaches
#: 89.5 on Burmese translation against 87.5 for both Claude Opus 4.1 and GPT-5, and Gemini Pro
#: 90.2. That ordering does not match the general-purpose leaderboards, which is the point: for
#: a low-resource language you have to look at that language. It also bills per token rather
#: than per character, about a fourteenth of Cloud Translation's price on subtitle-sized text.
#:
#: Recap: Gemini first, for the same language. One Chinese drama recapped into Burmese five ways
#: (1 Nov 2026): Claude told it as reported dialogue — thirteen "X says…" in 27 lines, in plain
#: written Burmese; Gemini, given the same scenes, notes and prompts, told it as Burmese recap
#: channels do — the viewer spoken to, the spoken endings, a cliffhanger — with two. One video,
#: read by one reader: a direction, not a benchmark. A task of its own so a server can choose
#: the engine that tells recaps without changing the one that plans and writes scripts.
BUILT_IN: dict[Task, tuple[str, ...]] = {
    "write": ("claude", "gemini", "openai"),
    "translate": ("gemini", "claude", "openai"),
    "rank": ("gemini", "claude", "openai"),
    "recap": ("gemini", "claude", "openai"),
    "speech": (),
    "transcribe": (),
}

#: A task split out of another, and the task it came from. Recaps were written in the "write"
#: order until they had one of their own, so a server that set `AI_ORDER_WRITE` to choose its
#: recap engine keeps that engine until it sets `AI_ORDER_RECAP`. A server that set neither
#: gets recap's own built-in order, Gemini first.
INHERITS: dict[Task, Task] = {"recap": "write"}


def parse(value: str) -> tuple[str, ...]:
    """'claude, gemini' → ('claude', 'gemini'); blank → ()."""
    return tuple(name.strip().lower() for name in value.split(",") if name.strip())


def order(task: Task, pack: Sequence[str] | None = None) -> tuple[str, ...]:
    """The engine names `task` tries, in order. `pack` is the language pack's own list, for
    the tasks that have one."""
    settings = get_settings()
    own = parse(getattr(settings, f"ai_order_{task}", ""))
    if own:
        return own
    if (parent := INHERITS.get(task)) is not None:
        inherited = parse(getattr(settings, f"ai_order_{parent}", ""))
        if inherited:
            return inherited
    if pack is not None:
        return tuple(pack)
    return parse(settings.ai_order) or BUILT_IN[task]
