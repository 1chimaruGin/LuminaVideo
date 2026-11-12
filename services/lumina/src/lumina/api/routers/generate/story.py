"""Stories, news and how-to videos, with their recurring cast."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select

from lumina.api.deps import (
    CurrentChannel,
    CurrentUser,
    Session,
    usable_voice,
)
from lumina.api.routers.generate._shared import (
    MAX_CAST_REFS,
    _draw_each,
    _members,
    _plan_cast,
    _script,
    _script_price,
    _script_project,
    log,
    router,
)
from lumina.api.schemas import (
    CreationOut,
    ScriptQuoteOut,
    StoryIn,
)
from lumina.db.models import LibraryItem, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.plan import Recipe
from lumina.execution.providers.enabled import enabled
from lumina.intelligence import makers
from lumina.intelligence.cast import cast_prompt
from lumina.intelligence.languages import detect, get_pack
from lumina.intelligence.pricing import (
    restyle_price,
    voice_at_draft,
)

#: About how long a written line is spoken — what a story of so many seconds is likely to
#: have as scenes, for the price shown before it is written.
LINE_MS = 5_000


def _story_price(seconds: int, voice: str | None) -> int:
    """About what a written video of `seconds` holds when drafted: a picture a line, and a
    voice for that long. An estimate until the story is written: the exact price is quoted
    again then, before anything is drawn."""
    lines = max(3, round(seconds * 1000 / LINE_MS))
    return lines * _draw_each() + int(voice_at_draft(Recipe.EXPLAINER.value, seconds * 1000, voice))


def _minutes(ms: int) -> int:
    return max(1, -(-ms // 60_000))


@router.get("/story/price", response_model=ScriptQuoteOut)
async def story_price(seconds: int = 60, voice: str | None = None) -> ScriptQuoteOut:
    if seconds not in (30, 60, 180):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "30 seconds, 1 minute or 3 minutes")
    return ScriptQuoteOut(lines=0, seconds=seconds, price=_story_price(seconds, voice))


@router.post("/story", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def story_video(
    body: StoryIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """A video of a kind — a horror story, today's news, a recipe — written from an idea, or
    made from the creator's own words. Either way it lands on the storyboard like a script.

    The balance is checked before anything is written, so a short one spends no model time.
    A written script is held inside the length that was priced: if the writer runs over into
    another minute of voice, lines are taken from before the ending until it fits.
    """
    if not (body.idea.strip() or body.script.strip()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "give an idea, or your own words")

    #: Nothing is held here: the story is written (free), then shown with its cast and its
    #: exact price, and "Draw it" is what spends — refused there if the balance is short, with
    #: the story kept and the way to credits beside it.
    if body.script.strip():
        language, _, timed = _script(body.script, channel.language)
        price = _script_price(timed, body.voice_id)
    else:
        language = body.language or detect(body.idea) or channel.language or "en"
        pack = get_pack(language)
        budget = int(pack.typography.cps * body.seconds * 0.85)
        written = await makers.write_script(body.idea, body.kind, language, budget)
        _, _, timed = _script("\n".join(written), language)
        allowed = _minutes(body.seconds * 1000)
        while len(timed) > 2 and _minutes(sum(ms for _, ms in timed)) > allowed:
            del timed[-2]
        price = _script_price(timed, body.voice_id)

    await usable_voice(session, channel, language, body.voice_id)
    members = await _members(session, channel.id, body.cast)
    project = await _script_project(
        session, channel.id, timed, language, body.look, body.aspect, body.voice_id, body.kind
    )
    #: Priced with the voice it will be spoken in — the one picked, or the one given it.
    price = _script_price(timed, project.voice_id)
    if members:
        price += await _cast_scenes(session, project, members)
    #: Whoever else recurs in the story is found now and drawn once at "Draw it", so the
    #: grandmother of scene two is the grandmother of scene ten without anyone being asked.
    #: Nothing is drawn until then: the story, its cast and its exact price are shown first.
    await _plan_cast(session, channel, project, [x for x, _ in timed], language, body.look, members)
    plan = await session.get(PlanRow, project.current_plan_id)
    if plan is not None:
        plan.content = {**(plan.content or {}), "await_draw": True}
        await session.commit()
    return CreationOut(project_id=project.id, price=price)


async def _cast_scenes(
    session: Session, project: Project, members: list[tuple[LibraryItem, uuid.UUID]]
) -> int:
    """Draw every scene a cast member is in from their picture: who is in which line is read
    from the script, and those scenes are redrawn from the person (or, with nobody, the place)
    — each priced as the restyle it is, in place of the drawing it would have been. Kept on
    the plan, so the editor can show who is where. Returns what that changes in the price."""
    plan = await session.get(PlanRow, project.current_plan_id)
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    presence = await makers.cast_in(
        [s.script_line for s in scenes],
        [(item.name, item.kind, item.description) for item, _ in members],
    )
    where: dict[str, list[str]] = {}
    drawn = 0
    for scene, present in zip(scenes, presence, strict=True):
        if not present:
            continue
        where[str(scene.id)] = [str(members[i][0].id) for i in present]
        #: Everyone in it, people before places, as many as a picture can be drawn from.
        order = sorted(present, key=lambda i: members[i][0].kind != "person")
        scene.ref_asset_ids = [str(members[i][1]) for i in order[:MAX_CAST_REFS]]
        scene.prompt = cast_prompt(scene.prompt)
        drawn += 1
    if plan is not None:
        plan.content = {
            **(plan.content or {}),
            "cast": [
                {"id": str(item.id), "name": item.name, "kind": item.kind, "face": str(face)}
                for item, face in members
            ],
            "cast_ids": [str(item.id) for item, _ in members],
            "cast_scenes": where,
        }
    await session.commit()
    log.info("generate.cast", project=str(project.id), members=len(members), scenes=drawn)
    return drawn * (int(restyle_price(enabled())) - _draw_each())
