"""Explainers: fifteen seconds of looked-up facts, narrated."""

from __future__ import annotations

from fastapi import HTTPException, status

from lumina.api.deps import (
    CurrentChannel,
    CurrentUser,
    Session,
    usable_voice,
)
from lumina.api.routers.generate._shared import (
    _shot_price,
    log,
    router,
)
from lumina.api.schemas import (
    AdPriceOut,
    CreationOut,
    ExplainerIn,
    ExplainerPackOut,
    VideoQuality,
)
from lumina.config import get_settings
from lumina.db.models import Scene
from lumina.domain.plan import Recipe, SceneState, Tier
from lumina.execution import speak
from lumina.intelligence import explainers
from lumina.intelligence.pricing import (
    MUSIC,
    voice_at_draft,
)
from lumina.state.projects import new_project

#: How many shots an explainer is priced at before it is written: three or four lines.
EXPLAINER_SHOTS = 4
#: How long each explainer shot is made: one line's worth, and what its price assumes.
SHOT_MS = 5_000


def _narrator(language: str) -> str | None:
    """An explainer's voice when none is picked: the informative one, where the language has
    it, else the first."""
    voices = [v.id for v in speak.voices_for(language)]
    return "Charon" if "Charon" in voices else next(iter(voices), None)


@router.get("/explainer/packs", response_model=list[ExplainerPackOut])
async def explainer_packs(user: CurrentUser) -> list[ExplainerPackOut]:
    """The kinds of explainer, each with ideas to tap."""
    return [
        ExplainerPackOut(id=p.id, name=p.name, ideas=list(p.ideas))
        for p in explainers.PACKS.values()
    ]


@router.get("/explainer/price", response_model=AdPriceOut)
async def explainer_price(
    channel: CurrentChannel,
    language: str | None = None,
    voice: str | None = None,
    quality: VideoQuality = "standard",
) -> AdPriceOut:
    """About what an explainer costs before it is written — four shots, the voice, music. The
    exact sum is shown with the lines, before anything is made."""
    lang = language or channel.language or "my"
    voice_cost = int(voice_at_draft(Recipe.EXPLAINER.value, 20_000, voice or _narrator(lang)))
    tune = int(MUSIC) if get_settings().gemini_api_key else 0
    return AdPriceOut(
        shots=EXPLAINER_SHOTS,
        price=EXPLAINER_SHOTS * _shot_price(quality) + voice_cost + tune,
    )


@router.post("/explainer", response_model=CreationOut, status_code=status.HTTP_201_CREATED)
async def explainer(
    body: ExplainerIn, session: Session, user: CurrentUser, channel: CurrentChannel
) -> CreationOut:
    """Research a topic, write it into three or four lines with a shot under each, and set it
    up to be made: nothing is spent until "Make it" on the screen that shows the lines, the
    sources and the exact price."""
    language = body.language or channel.language or "my"
    try:
        written = await explainers.write(body.topic.strip(), body.pack, language)
    except explainers.ExplainerError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    if written.refused or not written.lines:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{written.refused or 'That topic is not one Lumina explains.'} Try science, nature, "
            f"or history before {explainers.BEFORE_YEAR}.",
        )
    await usable_voice(session, channel, language, body.voice_id)
    project, plan = await new_project(
        session, channel.id, written.title, language, body.aspect, "explainer"
    )
    project.voice_id = body.voice_id or _narrator(language)
    plan.content = {
        **plan.content,
        "look": "cinematic",
        "pack": body.pack,
        "topic": body.topic.strip(),
        "sources": written.sources,
        "await_draw": True,
    }
    scenes: list[Scene] = []
    for i, line in enumerate(written.lines):
        scenes.append(
            Scene(
                plan_id=plan.id,
                index=i,
                prompt=line.shot,
                script_line=line.say,
                caption=line.say,
                #: One five-second shot. The voice then times the scene to its line, and the
                #: shot is slowed a little to fit (`ffmpeg.shot`). Not the reading estimate:
                #: past seven seconds the shot would be made at ten, and cost twice the price.
                duration_ms=SHOT_MS,
                tier=Tier.PREMIUM_VIDEO.value,
                state=SceneState.DRAFT.value,
                ref_asset_ids=[],
            )
        )
    session.add_all(scenes)
    await session.flush()
    #: Shots of Myanmar go to a model that dresses people as Burmese — see `stages._extra`.
    plan.content = {
        **plan.content,
        "local_scenes": [
            str(sc.id) for sc, line in zip(scenes, written.lines, strict=True) if line.local
        ],
    }
    await session.commit()
    log.info(
        "generate.explainer", project=str(project.id), pack=body.pack, lines=len(written.lines)
    )
    return CreationOut(
        project_id=project.id,
        price=sum(_shot_price(local=line.local) for line in written.lines),
    )
