"""Fitting lines to their time on screen, and the reading pace remembered for it."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select

from lumina.api.deps import CurrentChannel, Session
from lumina.api.routers.projects._shared import (
    _plan,
    log,
    router,
)
from lumina.api.schemas import (
    PlanOut,
)
from lumina.db.models import (
    Plan,
    Project,
    Scene,
)
from lumina.domain.recipes import spec
from lumina.execution import dubtrack, stages, timing
from lumina.intelligence import translate
from lumina.state.assets import AssetStore
from lumina.transcript.lines import seen


@router.post("/{project_id}/timing", response_model=PlanOut)
async def fix_timing(
    project_id: uuid.UUID,
    session: Session,
    channel: CurrentChannel,
    condense: bool = True,
) -> PlanOut:
    """Give every caption enough time to actually be read.

    Two levers, in this order, because they cost different things.

    First the cues are widened into whatever silence sits around them. That is free, exact and
    reversible — it changes no words — but it can only spend time that exists, and a densely
    narrated video has almost none. Measured on a real 3:16 video: 35 of 36 Burmese lines were
    too fast, and widening recovered 3.

    So the second lever rewrites the lines that are still short, to a per-line character budget
    derived from the window they have and the reading speed of their script. That is the part
    a model does better than an algorithm — truncating to a budget is trivial and produces
    nonsense; choosing which words carry the meaning is the whole task. `condense=false` skips
    it for a creator who would rather keep their wording and accept the pace.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")

    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to time")

    tracks = list(project.caption_languages) or [project.language]
    #: Timed against the language that is actually burnt in first. A bilingual subtitle is
    #: read top line first, and it is the one that has to fit.
    shown = tracks[0]
    heard = project.source_language or project.language
    by_id = {str(scene.id): scene for scene in scenes}
    #: Where a rewrite of this language lands, and how every line stood before this fix —
    #: so "Reset pace" can put it back.
    text_field = _text_field(shown, heard)
    was = {str(scene.id): _pace_state(scene, text_field) for scene in scenes}

    #: Measured in the finished video, as the editor measures it. Where the creator has cut the
    #: video, a line is read only while its clip is on screen: one trimmed by a cut, or by the
    #: end, is shorter than its place in the upload says. Timing it by the upload passed lines
    #: the editor rightly called too fast, and "Fix the pace" left them as they were.
    bounds = await _shown_bounds(session, project, scenes)

    def cues_of() -> list[timing.Cue]:
        return [
            timing.Cue(
                id=str(scene.id),
                text=stages.line_for(scene, shown, heard),
                start_ms=scene.source_start_ms or 0,
                duration_ms=scene.duration_ms,
                **(bounds.get(str(scene.id)) or {}),
            )
            for scene in scenes
            #: A line cut out entirely is not on screen, so there is nothing to read in time.
            if not (str(scene.id) in bounds and bounds[str(scene.id)] is None)
        ]

    cues = cues_of()
    before = sum(1 for v in timing.check(cues, shown) if v.tight)

    #: Fitted per upload: two joined videos both start at 0:00 in their own time, and fitting
    #: them as one list would read their lines as overlapping and shove them apart.
    upload_of = {str(sc.id): sc.source_asset_id or project.source_asset_id for sc in scenes}
    fitted = [
        fit
        for upload in dict.fromkeys(upload_of.values())
        for fit in timing.fit([c for c in cues if upload_of[c.id] == upload], shown)
    ]
    for cue in fitted:
        scene = by_id[cue.id]
        #: Only the lanes that keep the source have a source timestamp to move; for the others
        #: the scenes are laid end to end and the duration is the whole of the position.
        if scene.source_start_ms is not None:
            scene.source_start_ms = cue.start_ms
        scene.duration_ms = cue.duration_ms

    rewritten = 0
    if condense:
        still = [v for v in timing.check(fitted, shown) if v.tight]
        if still:
            budgets = [v.budget for v in still]
            shorter = await translate.condense([v.cue.text for v in still], budgets, language=shown)
            for verdict, new in zip(still, shorter, strict=True):
                if new == verdict.cue.text:
                    continue
                scene = by_id[verdict.cue.id]
                #: Written where the line was read from, so the change survives a re-render
                #: and shows up in the editor rather than only in this response.
                if shown == heard:
                    scene.caption = new
                else:
                    scene.translations = {**scene.translations, shown: new}
                rewritten += 1
        #: A dub is heard as well as read. Its spoken lines that run past their room are
        #: shortened too, measured by the voice itself: the burnt-in line is the spoken one,
        #: so one rewrite fits both, and only those lines are spoken again.
        if spec(project.recipe).voice_editable and shown == project.language:
            rewritten += await _fit_voice(session, project, scenes, text_field)

    plan_row = await session.get(Plan, project.current_plan_id)
    if plan_row is not None:
        #: A deep copy: changed in place, the stored JSON would compare equal to itself and
        #: the update would be skipped.
        undo = _remember_pace(
            copy.deepcopy(plan_row.content.get("pace_undo") or {}),
            was,
            {str(scene.id): _pace_state(scene, text_field) for scene in scenes},
            text_field,
        )
        if undo:
            plan_row.content = {**plan_row.content, "pace_undo": undo}

    await session.commit()

    after = sum(1 for v in timing.check(cues_of(), shown) if v.tight)
    log.info(
        "timing.fix",
        project=str(project_id),
        language=shown,
        tight_before=before,
        tight_after=after,
        rewritten=rewritten,
    )
    return await _plan(session, project.current_plan_id)


async def _fit_voice(
    session: Session, project: Project, scenes: list[Scene], text_field: str
) -> int:
    """Shorten the spoken lines too long to be said in their room at the project's pace, to
    the share of their letters that fits (`translate.SPOKEN_EASE`); say how many changed.

    Measured on the voice's own speech rather than a rate: a line is exactly as long as this
    voice says it. One a little over is left (`translate.SPOKEN_SLACK`) — placing it starts
    it early or holds the next line back a moment (`speak.layout`)."""
    measured = await dubtrack.said(session, AssetStore(session), project, scenes)
    over = [
        m
        for m in measured
        if m.room_ms > 0 and m.said_ms > m.room_ms * translate.SPOKEN_EASE * translate.SPOKEN_SLACK
    ]
    if not over:
        return 0
    budgets = [
        max(1, int(seen(m.text) * m.room_ms * translate.SPOKEN_EASE / m.said_ms)) for m in over
    ]
    shorter = await translate.condense([m.text for m in over], budgets, language=project.language)
    changed = 0
    #: `condense` leaves a line as it was when its answer cannot be used, so an unchanged
    #: line here is one the engine could not shorten, not one that fits.
    for m, new in zip(over, shorter, strict=True):
        if new != m.text:
            _write_text(m.scene, text_field, new)
            changed += 1
    log.info("timing.voice", project=str(project.id), over=len(over), shortened=changed)
    return changed


async def _shown_bounds(
    session: Session, project: Project, scenes: list[Scene]
) -> dict[str, dict[str, int] | None]:
    """Each line's bounds in its upload — the clip it is shown in — for a cut video.

    Empty when nothing is cut, so every line keeps the whole video. `None` for a line whose
    stretch was cut out entirely. A line in two clips — the creator used its stretch twice, or
    kept both sides of a cut through it — is bounded by the clip that shows most of it.
    """
    if not spec(project.recipe).plays_edit or project.source_asset_id is None:
        return {}
    cut = await stages.sequence_of(session, project)
    out: dict[str, dict[str, int] | None] = {}
    for scene in scenes:
        if scene.source_start_ms is None:
            continue
        upload = scene.source_asset_id or project.source_asset_id
        start, end = scene.source_start_ms, scene.source_start_ms + scene.duration_ms
        shown = [
            (min(end, p.clip.out_ms) - max(start, p.clip.in_ms), p.clip)
            for p in cut.placed
            if p.clip.asset_id == upload and min(end, p.clip.out_ms) > max(start, p.clip.in_ms)
        ]
        if not shown:
            out[str(scene.id)] = None
            continue
        clip = max(shown, key=lambda x: x[0])[1]
        out[str(scene.id)] = {"lo_ms": clip.in_ms, "hi_ms": clip.out_ms}
    return out


@router.post("/{project_id}/timing/reset", response_model=PlanOut)
async def reset_timing(project_id: uuid.UUID, session: Session, channel: CurrentChannel) -> PlanOut:
    """Put back the timings and words "Fix the pace" changed, as they were before it ran.

    Line by line and value by value, and only where the value is still what the fix set: a
    line retimed or retyped by hand since has been decided by the creator, and resetting the
    pace is not a reason to throw that away.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    plan_row = await session.get(Plan, project.current_plan_id)
    undo = (plan_row.content.get("pace_undo") or {}) if plan_row is not None else {}
    if plan_row is None or not undo:
        raise HTTPException(status.HTTP_409_CONFLICT, "the pace has not been fixed")

    scenes = await session.scalars(select(Scene).where(Scene.plan_id == plan_row.id))
    for scene in scenes:
        entry = undo.get(str(scene.id))
        if entry is None:
            continue
        before, after = entry["before"], entry["after"]
        if scene.source_start_ms == after["start"]:
            scene.source_start_ms = before["start"]
        if scene.duration_ms == after["duration"]:
            scene.duration_ms = before["duration"]
        for text_field, value in before["text"].items():
            if _read_text(scene, text_field) == after["text"].get(text_field):
                _write_text(scene, text_field, value)

    plan_row.content = {k: v for k, v in plan_row.content.items() if k != "pace_undo"}
    await session.commit()
    log.info("timing.reset", project=str(project_id), lines=len(undo))
    return await _plan(session, project.current_plan_id)


def _text_field(shown: str, heard: str) -> str:
    """Where a line in `shown` is stored: the caption itself, or that language's translation."""
    return "caption" if shown == heard else f"translations.{shown}"


def _read_text(scene: Scene, text_field: str) -> str | None:
    if text_field == "caption":
        return scene.caption
    return scene.translations.get(text_field.removeprefix("translations."))


def _write_text(scene: Scene, text_field: str, value: str | None) -> None:
    if text_field == "caption":
        scene.caption = value
        return
    language = text_field.removeprefix("translations.")
    rest = {k: v for k, v in scene.translations.items() if k != language}
    scene.translations = rest if value is None else {**rest, language: value}


def _pace_state(scene: Scene, text_field: str) -> dict[str, Any]:
    return {
        "start": scene.source_start_ms,
        "duration": scene.duration_ms,
        "text": {text_field: _read_text(scene, text_field)},
    }


def _remember_pace(
    undo: dict[str, Any],
    was: dict[str, dict[str, Any]],
    now: dict[str, dict[str, Any]],
    text_field: str,
) -> dict[str, Any]:
    """Fold one fix into the record "Reset pace" reads: per line, before and after.

    "Before" is the line as it was ahead of the *first* fix, so a second press of Fix the pace
    does not make the first one permanent. The exception is a value changed by hand between
    fixes — that edit, not the original, is what the creator would expect to get back.
    """
    for sid, before in was.items():
        after = now[sid]
        entry = undo.get(sid)
        if entry is None:
            if before != after:
                undo[sid] = {"before": before, "after": after}
            continue
        for key in ("start", "duration"):
            if entry["after"][key] != before[key]:
                entry["before"][key] = before[key]
            entry["after"][key] = after[key]
        current = before["text"][text_field]
        if (
            text_field not in entry["before"]["text"]
            or entry["after"]["text"].get(text_field) != current
        ):
            entry["before"]["text"][text_field] = current
        entry["after"]["text"][text_field] = after["text"][text_field]
    return undo
