"""Moving on from a spent engine to the next one in the order — deliberately, and only when on.

The order (`order`) says which engine a task tries first; without this, that is the only engine
it ever tries, and a free tier's daily allowance running out failed every translation until the
next day although Claude was configured and working (30 Oct 2026).

`AI_FALLBACK` turns it on (`config`). Off is the default and is unchanged behaviour: the next
engine may be a paid one, and CLAUDE.md's rule is never to fall back to a paid tier silently —
so it is an operator's choice, and every move is logged (`ai.engine_spent`).

Only a spent quota or spend cap moves on (`limits.spent`). A rate limit is not spent — it passes
in seconds, and the job is retried on the same engine — and any other error is the caller's, as
it always was. A spent engine is skipped until the time its provider named (`limits.rest`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

import structlog
from pydantic import BaseModel

from lumina.platform.ai import limits
from lumina.platform.ai.kinds import Answer, Ask, Need, TextModel

log = structlog.get_logger(__name__)


class Fallback:
    """A text engine that is the task's engines in order, each tried while the ones before it
    are spent."""

    def __init__(self, task: str, engines: Sequence[TextModel]) -> None:
        self.task = task
        self.engines = list(engines)
        #: What every engine here can do — the caller asked for these, and each one has them.
        self.needs: frozenset[Need] = frozenset.intersection(*(e.needs for e in self.engines))

    @property
    def name(self) -> str:
        """The engine that will be asked first now: the first one not spent."""
        return self._live()[0].name

    async def structured[T: BaseModel](self, ask: Ask, schema: type[T]) -> Answer[T]:
        return await self._first(lambda engine: engine.structured(ask, schema))

    async def text(self, ask: Ask) -> Answer[str]:
        return await self._first(lambda engine: engine.text(ask))

    def _live(self) -> list[TextModel]:
        """The engines not known to be spent — or all of them, in order, when every one is: a
        limit may have been raised early, and asking costs one refusal."""
        live = [e for e in self.engines if not limits.resting(e.name)]
        return live or self.engines

    async def _first[R](self, call: Callable[[TextModel], Awaitable[R]]) -> R:
        engines = self._live()
        for i, engine in enumerate(engines):
            try:
                return await call(engine)
            except Exception as exc:
                if not limits.spent(exc) or i == len(engines) - 1:
                    raise
                seconds = limits.rest(engine.name, exc)
                log.warning(
                    "ai.engine_spent",
                    task=self.task,
                    engine=engine.name,
                    next=engines[i + 1].name,
                    rest_s=round(seconds),
                )
        raise AssertionError("unreachable: the last engine's error is raised above")
