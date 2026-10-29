"""A recipe's phase run as a chain of jobs: one job per step, each starting the next.

Which steps a phase runs is `domain.recipes`; what each step does is that phase's module —
`stages.prepare` (making a project), `stages.speaking` (a voice asked for), `stages.join` (an
upload added). This module only runs them.

`start` holds the phase's credits and queues its first step, in the caller's transaction and
with the phase's record on the project (`Project.phases`, invariant 4). Each step reads what the
step before it handed over, does its work, keeps what it found as a DATA asset, and queues the
next step — moving the hold onto that job, as `captions` moves an export's hold onto `compose`.
The last step finishes the phase and books what it really cost.

A step that fails for good leaves the hold on its own job, so the worker's failure path refunds
it, and `failed` puts the creator's sentence on the phase. Retrying that job (`POST
/jobs/{id}/retry`) holds the money again and the chain carries on from that step; the steps
before it are not run again, because their outputs are kept.

At-least-once: a step that already recorded its output is not done again on a re-run — it only
makes sure the next step is queued, which is idempotent — and a phase is booked once. Starting
a phase again supersedes the run in flight: its steps let go of what they hold and change
nothing on the record.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumina.db.models import LedgerEntry, Project
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.ledger import EntryKind
from lumina.domain.money import Cents
from lumina.domain.recipes import Phase, spec
from lumina.execution.stages import join, prepare, speaking
from lumina.execution.stages._shared import Ctx
from lumina.intelligence import pricing
from lumina.queue import Queue
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)


class Status(StrEnum):
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


#: How the variable parts of a phase read in the credit history — as they did when each phase
#: ran inside its request.
WATCH = "watch video"
TRANSLATE = "translate"

Run = Callable[[Ctx, Stage, Project, prepare.Brief, prepare.Source], Awaitable[prepare.Source]]
Finish = Callable[[Ctx, Project, prepare.Brief, prepare.Source], Awaitable[None]]


async def _speak(
    ctx: Ctx, stage: Stage, project: Project, ask: prepare.Brief, source: prepare.Source
) -> prepare.Source:
    await speaking.speak(ctx, project)
    return source


async def _nothing(ctx: Ctx, project: Project, ask: prepare.Brief, source: prepare.Source) -> None:
    return None


#: What runs a step of each phase, and what follows its last.
PHASES: dict[Phase, tuple[Run, Finish]] = {
    Phase.PREPARE: (prepare.run, prepare.finish),
    Phase.VOICE: (_speak, _nothing),
    Phase.JOIN: (join.run, join.finish),
}


@dataclass(frozen=True, slots=True)
class Bill:
    """What a phase costs: held when it starts, booked when it has worked."""

    #: Booked in full once the phase has worked: listening, finding moments, writing, a voice.
    fixed: tuple[tuple[int, str], ...] = ()
    #: Recap's watching: held, and booked only if a model really watched — a watch that
    #: failed fell back to stills, and the creator did not get what it costs.
    watching: int = 0
    #: The most translation can cost. Booked on what was actually translated and never more
    #: than this: work that nothing was held for is not charged for.
    translating: int = 0

    def held(self) -> list[tuple[Cents, str]]:
        out = [*self.fixed, (self.watching, WATCH), (self.translating, TRANSLATE)]
        return [(Cents(amount), reason) for amount, reason in out if amount > 0]

    def owed(self, source: prepare.Source) -> list[tuple[Cents, str]]:
        out = [*self.fixed, (self.watching if source.watched else 0, WATCH)]
        translated = [(int(pricing.translate_price(source.translated_ms)), TRANSLATE)] + [
            (int(pricing.translate_price(ms)), f"{TRANSLATE} {code}")
            for code, ms in sorted(source.tracks.items())
        ]
        left = self.translating
        for price, reason in translated:
            out.append((min(price, left), reason))
            left -= min(price, left)
        return [(Cents(amount), reason) for amount, reason in out if amount > 0]

    def to_json(self) -> dict[str, Any]:
        return {
            "fixed": [list(item) for item in self.fixed],
            "watching": self.watching,
            "translating": self.translating,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Bill:
        return cls(
            fixed=tuple((int(a), str(r)) for a, r in data.get("fixed") or []),
            watching=int(data.get("watching") or 0),
            translating=int(data.get("translating") or 0),
        )


def record_of(project: Project | None, phase: Phase) -> dict[str, Any] | None:
    """A phase's record on the project, if it has run."""
    found = ((project.phases if project is not None else None) or {}).get(phase.value)
    return found if isinstance(found, dict) else None


def progress(record: dict[str, Any]) -> dict[str, Any]:
    """A phase's record as the Studio shows it: each step done, running now, still to do, or
    failed — never a step shown done before the job that ran it said so."""
    status = record.get("status", Status.RUNNING.value)
    steps = []
    current = status == Status.RUNNING.value
    for step in record.get("steps", []):
        if step.get("error"):
            state = "failed"
        elif step.get("output"):
            state = "done"
        elif current:
            state, current = "now", False
        else:
            state = "todo"
        steps.append(
            {
                "stage": step["stage"],
                "state": state,
                "job_id": step.get("job_id"),
                "error": step.get("error"),
            }
        )
    return {"status": status, "error": record.get("error"), "steps": steps}


def is_step(payload: dict[str, Any]) -> bool:
    """Whether a job is one step of a chain, rather than work queued on its own."""
    return bool(payload.get("run")) and bool(payload.get("project_id"))


async def start(
    session: AsyncSession,
    project: Project,
    ask: prepare.Brief,
    *,
    user_id: uuid.UUID,
    phase: Phase = Phase.PREPARE,
    bill: Bill | None = None,
) -> uuid.UUID:
    """Hold a phase's credits and queue its first step. Does NOT commit.

    The caller checks the balance first (`api.holds.afford`), so a short one is answered with
    the numbers; holding here then raises only if the balance moved in between.
    """
    bill = bill or Bill()
    steps = spec(project.recipe).phases[phase]
    run = uuid.uuid4().hex
    first = await Queue(session).enqueue(
        steps[0], _payload(project.id, phase, run, 0, steps[0]), project=project.id
    )
    ledger = Ledger(session)
    for amount, reason in bill.held():
        entry = await ledger.reserve(user_id, amount, job_id=first)
        entry.reason = reason
    _write(
        project,
        phase,
        {
            "phase": phase.value,
            "run": run,
            "status": Status.RUNNING.value,
            "error": None,
            "user_id": str(user_id),
            "ask": ask.to_json(),
            "bill": bill.to_json(),
            "steps": [
                {"stage": stage.value, "job_id": str(first) if i == 0 else None, "output": None}
                for i, stage in enumerate(steps)
            ],
        },
    )
    await session.flush()
    log.info(
        "pipeline.start", project=str(project.id), phase=phase.value, steps=[s.value for s in steps]
    )
    return first


async def step(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Run one step of a chain, and start the next — or, after the last, finish the phase."""
    session = ctx.session
    job_id = uuid.UUID(str(payload["job_id"]))
    phase = Phase(payload.get("phase", Phase.PREPARE.value))
    project, prep = await _current(session, payload)
    if project is None or prep is None:
        #: Deleted, or started again since: this chain is over, and what it held goes back
        #: rather than being booked by the worker as finished work.
        await _let_go(session, job_id, "superseded")
        log.info("pipeline.superseded", job_id=str(job_id), phase=phase.value)
        return {"skipped": True}

    index = int(payload["step"])
    steps: list[dict[str, Any]] = [dict(s) for s in prep["steps"]]
    stage = Stage(steps[index]["stage"])
    ask = prepare.Brief.from_json(prep["ask"])
    last = index == len(steps) - 1
    run, finish = PHASES[phase]

    if steps[index].get("output") is None:
        source = await _handed(ctx, steps, index, ask)
        source = await run(ctx, stage, project, ask, source)
        if last:
            await finish(ctx, project, ask, source)
        kept = await ctx.assets.put_bytes(
            json.dumps(source.to_json(), sort_keys=True, ensure_ascii=False).encode(),
            kind=AssetKind.DATA,
            mime="application/json",
        )
        steps[index] = {**steps[index], "output": str(kept.id)}
    else:
        source = await _load(ctx, steps[index]["output"])
    steps[index] = {**steps[index], "job_id": str(job_id), "error": None}

    #: Read again, locked, before writing: the step took minutes, and the phase may have been
    #: started again meanwhile. That run's record is not this one's to overwrite.
    await session.refresh(project, ["phases"], with_for_update=True)
    now = record_of(project, phase)
    if now is None or now.get("run") != prep["run"]:
        await _let_go(session, job_id, "superseded")
        log.info("pipeline.superseded", job_id=str(job_id), phase=phase.value)
        return {"skipped": True}

    status = Status.RUNNING
    if not last:
        following = Stage(steps[index + 1]["stage"])
        queued = await Queue(session).enqueue(
            following,
            _payload(project.id, phase, prep["run"], index + 1, following),
            project=project.id,
        )
        steps[index + 1] = {**steps[index + 1], "job_id": str(queued)}
        #: The hold follows the work, so whichever step fails for good is the one holding it.
        await session.execute(
            update(LedgerEntry)
            .where(LedgerEntry.id.in_([e.id for e in await _holding(session, job_id)]))
            .values(job_id=queued)
        )
    else:
        if now.get("status") != Status.READY.value:
            await _book(session, job_id, Bill.from_json(prep["bill"]), source, prep["user_id"])
        status = Status.READY

    _write(project, phase, {**now, "steps": steps, "status": status.value, "error": None})
    await session.flush()
    log.info(
        "pipeline.step", project=str(project.id), phase=phase.value, stage=stage.value, last=last
    )
    return {"stage": stage.value, "output": steps[index]["output"]}


def handler_or(
    other: Callable[[Ctx, dict[str, Any]], Awaitable[dict[str, Any]]],
) -> Callable[[Ctx, dict[str, Any]], Awaitable[dict[str, Any]]]:
    """A stage that is both a chain's step and work queued on its own — the voice is spoken
    on request as a phase, and for a drawn video as the draft's own job: each job goes to the
    one that queued it."""

    async def either(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
        return await (step if is_step(payload) else other)(ctx, payload)

    return either


async def failed(session: AsyncSession, payload: dict[str, Any], error: str) -> None:
    """Put a step's final failure on its phase. Its hold is refunded by the worker."""
    project, prep = await _current(session, payload)
    if project is None or prep is None:
        return
    index = int(payload["step"])
    steps = [dict(s) for s in prep["steps"]]
    steps[index] = {**steps[index], "error": error}
    _write(
        project,
        Phase(prep["phase"]),
        {**prep, "steps": steps, "status": Status.FAILED.value, "error": error},
    )


async def resumed(session: AsyncSession, payload: dict[str, Any]) -> None:
    """A failed step is being tried again: the phase is running, and the error is gone."""
    project, prep = await _current(session, payload)
    if project is None or prep is None:
        return
    index = int(payload["step"])
    steps = [dict(s) for s in prep["steps"]]
    steps[index] = {**steps[index], "error": None}
    _write(
        project,
        Phase(prep["phase"]),
        {**prep, "steps": steps, "status": Status.RUNNING.value, "error": None},
    )


def _write(project: Project, phase: Phase, record: dict[str, Any]) -> None:
    # Reassigned, not mutated: SQLAlchemy does not see an in-place change to a JSONB dict.
    project.phases = {**(project.phases or {}), phase.value: record}


async def _current(
    session: AsyncSession, payload: dict[str, Any]
) -> tuple[Project | None, dict[str, Any] | None]:
    """The project and its phase's record, if this job belongs to the run in progress."""
    project = await session.get(Project, uuid.UUID(str(payload["project_id"])))
    prep = record_of(project, Phase(payload.get("phase", Phase.PREPARE.value)))
    if prep is None or prep.get("run") != payload.get("run"):
        return project, None
    return project, prep


def _payload(
    project_id: uuid.UUID, phase: Phase, run: str, index: int, stage: Stage
) -> dict[str, Any]:
    #: The run is part of the payload, so starting a phase again queues new jobs rather than
    #: finding the last run's under the same idempotency key.
    return {
        "project_id": str(project_id),
        "phase": phase.value,
        "run": run,
        "step": index,
        "stage": stage.value,
    }


async def _handed(
    ctx: Ctx, steps: list[dict[str, Any]], index: int, ask: prepare.Brief
) -> prepare.Source:
    """What the step before this one found, or the brief for the first."""
    if index == 0:
        return prepare.Source(brief=ask.brief, target_ms=ask.target_ms)
    return await _load(ctx, steps[index - 1]["output"])


async def _load(ctx: Ctx, asset_id: str) -> prepare.Source:
    data = json.loads(await ctx.assets.read(uuid.UUID(asset_id)))
    return prepare.Source.from_json(data)


async def _holding(session: AsyncSession, job_id: uuid.UUID) -> list[LedgerEntry]:
    """The holds on this job not yet booked or handed back."""
    discharged = select(LedgerEntry.reserve_entry_id).where(
        LedgerEntry.kind.in_((EntryKind.COMMIT.value, EntryKind.REFUND.value)),
        LedgerEntry.reserve_entry_id.is_not(None),
    )
    return list(
        await session.scalars(
            select(LedgerEntry).where(
                LedgerEntry.job_id == job_id,
                LedgerEntry.kind == EntryKind.RESERVE.value,
                LedgerEntry.id.not_in(discharged),
            )
        )
    )


async def _let_go(session: AsyncSession, job_id: uuid.UUID, reason: str) -> None:
    ledger = Ledger(session)
    for entry in await _holding(session, job_id):
        await ledger.refund(entry, reason)


async def _book(
    session: AsyncSession,
    job_id: uuid.UUID,
    bill: Bill,
    source: prepare.Source,
    user_id: str,
) -> None:
    """Book what the phase cost, line by line, in place of what was held for it.

    The holds are let go and the cost charged item by item, rather than each hold committed:
    a retry holds the whole refund again as one amount, so by the end the holds no longer line
    up with the items — and the history should read "listen", "translate", as it always has.
    What is charged is never more than was held (`Bill.owed`), so the balance always covers it.
    """
    await _let_go(session, job_id, "booked")
    ledger = Ledger(session)
    for amount, reason in bill.owed(source):
        await ledger.charge(uuid.UUID(user_id), amount, reason)
