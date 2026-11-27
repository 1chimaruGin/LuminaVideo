"""What the submodules of this package share: the router, and the helpers more than one of
them uses."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumina.api.deps import Session
from lumina.api.schemas import (
    CaptionCover,
    CastOut,
    CastPlanOut,
    DubAudio,
    Moment,
    MotionIn,
    PictureOut,
    PlanOut,
    SceneOut,
    Spot,
    TextLayerIn,
)
from lumina.config import get_settings
from lumina.db.models import (
    Asset,
    LibraryItem,
    Plan,
    Project,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain import sequence as edit
from lumina.domain.assets import BACKGROUND, AssetKind
from lumina.domain.plan import (
    SceneState,
)
from lumina.domain.recipes import spec
from lumina.execution import dubtrack
from lumina.execution.compose import ffmpeg
from lumina.intelligence import pricing
from lumina.intelligence.languages import (
    detect_all,
)
from lumina.state import projects, retention

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


#: What a creator is told when a project's own work costs more than their balance.
FOR_THIS_VIDEO = "not enough credits for this video"

#: How far the sound the browser took out of a video may differ in length from the video and
#: still be its sound. A browser's decoder and the server's measure the same file a few frames
#: apart; a different file, or one cut short, is seconds or minutes apart.
SOUND_SLACK_MS = 2_000


async def _with_languages(session: Session, scenes: Sequence[Scene]) -> list[SceneOut]:
    """The scenes, each told which language its own line is in and what kind of picture it has.

    Language is resolved across the whole plan rather than line by line: a line of kanji with
    no kana is Chinese on its own and Japanese in a Japanese file, and only the file can
    settle it.

    The picture's *kind* is sent for a duller reason — the asset URL carries no extension, so
    the browser cannot tell a still from a clip, and it must, because one is drawn and the
    other is played.
    """
    out = [SceneOut.model_validate(s) for s in scenes]
    for row, code in zip(out, detect_all(s.script_line for s in scenes), strict=True):
        row.spoken_language = code

    wanted = {s.final_asset_id or s.preview_asset_id for s in scenes} - {None}
    if wanted:
        clips = {
            row.id
            for row in await session.scalars(
                select(Asset).where(
                    Asset.id.in_(wanted),
                    #: An upload is a video; a clip a provider made is a clip. Both play.
                    Asset.kind.in_((AssetKind.VIDEO.value, AssetKind.CLIP.value)),
                )
            )
        }
        for row, scene in zip(out, scenes, strict=True):
            row.picture_is_clip = (scene.final_asset_id or scene.preview_asset_id) in clips
    return out


async def _pictures(session: AsyncSession, ids: list[str]) -> list[PictureOut]:
    """A narration's pool, in order, each said to be a still or a clip."""
    if not ids:
        return []
    wanted = [uuid.UUID(x) for x in ids]
    kinds = {a.id: a.kind for a in await session.scalars(select(Asset).where(Asset.id.in_(wanted)))}
    return [
        PictureOut(id=i, is_clip=kinds[i] == AssetKind.VIDEO.value) for i in wanted if i in kinds
    ]


async def _plan_content(session: Session, plan_id: uuid.UUID) -> dict[str, Any] | None:
    plan = await session.get(PlanRowModel, plan_id)
    return plan.content if plan else None


async def _cast_plan_of(session: Session, content: dict[str, Any]) -> list[CastPlanOut]:
    """The cast found in the story and not yet drawn into it — see `generate.draw`."""
    out: list[CastPlanOut] = []
    for m in content.get("cast_plan") or []:
        item = await session.get(LibraryItem, uuid.UUID(str(m["item_id"])))
        if item is None:
            continue
        face = await session.scalar(
            select(Scene.preview_asset_id)
            .join(PlanRowModel, PlanRowModel.id == Scene.plan_id)
            .where(
                PlanRowModel.project_id == item.project_id,
                Scene.index == 0,
                Scene.state == SceneState.PREVIEW_READY.value,
            )
        )
        out.append(
            CastPlanOut(
                item_id=item.id,
                name=item.name,
                kind=item.kind,
                description=item.description,
                face_asset_id=face,
                scene_ids=[uuid.UUID(str(x)) for x in m.get("scene_ids") or []],
            )
        )
    return out


def _cast_of(content: dict[str, Any]) -> list[CastOut]:
    """Who and where from the library this plan was drawn with, and in which scenes. A member
    whose picture is still being drawn has no face to show yet, and waits."""
    where: dict[str, list[str]] = content.get("cast_scenes") or {}
    return [
        CastOut(
            id=m["id"],
            name=m["name"],
            kind=m["kind"],
            face_asset_id=m["face"],
            scene_ids=[sid for sid, ids in where.items() if m["id"] in ids],
        )
        for m in content.get("cast") or []
        if m.get("face")
    ]


def _cover(value: object) -> CaptionCover:
    """A stored cover as one the API knows: anything else is none."""
    for known in ("soft", "medium", "hard"):
        if value == known:
            return known
    return "off"


#: How long before a frozen voice-over's moment its words come up. The picture holds on the
#: frame just before that moment (`ffmpeg.with_holds`), so the words have to be on it — and
#: on the frame the editor steps back to when it pauses there.
FROZEN_WORDS_LEAD_MS = 120
#: Where a voice-over's words go until the creator moves them: near the top, clear of the
#: subtitles at the bottom.
VOICEOVER_WORDS_Y = 0.18


def voiceover_layers(
    texts: dict[str, Any] | None, dub_audio: dict[str, Any] | None
) -> dict[str, Any]:
    """The project's text layers, with each voice-over that shows its words having a layer of
    its own and no other.

    The words and the timing are the piece's: rewritten here on every save, so a layer always
    says what its piece says while it is heard. A piece that freezes the picture is heard in
    its hold, which takes no time of the video's own; its words are timed to end at its
    moment, so they are on the frame that is held. The look and the place are the creator's:
    kept from the layer as it was. Called after anything that changes either list — the mix,
    the layers, a piece spoken — so the editor and both exports draw them as text layers and
    need know nothing of voice-overs.
    """
    pieces = {
        str(p.get("id")): p
        for p in (dub_audio or {}).get("voiceovers") or []
        if p.get("show_text")
        and str(p.get("text") or "").strip()
        and int(p.get("duration_ms") or 0) > 0
    }

    def timed(piece: dict[str, Any]) -> dict[str, Any]:
        at = max(0, int(piece.get("at_ms") or 0))
        if piece.get("freeze"):
            #: Where the export puts the hold (`ffmpeg.holds_placed`), never at 0.
            at = max(at, ffmpeg.HOLD_EDGE_MS)
            start, end = max(0, at - FROZEN_WORDS_LEAD_MS), at
        else:
            start, end = at, at + int(piece["duration_ms"])
        return {"text": str(piece["text"]).strip(), "start_ms": start, "end_ms": end}

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for layer in (texts or {}).get("layers") or []:
        of = layer.get("voiceover")
        if of is None:
            out.append(layer)
        elif str(of) in pieces and str(of) not in seen:
            seen.add(str(of))
            out.append({**layer, **timed(pieces[str(of)])})
    for of, piece in pieces.items():
        if of not in seen:
            fresh = TextLayerIn(
                id=f"vo-{of}"[:40],
                style="line",
                size=0.85,
                voiceover=of,
                at={shape: Spot(x=0.5, y=VOICEOVER_WORDS_Y) for shape in ffmpeg.SHAPES},
            )
            out.append({**fresh.model_dump(), **timed(piece)})
    return {**(texts or {}), "layers": out}


async def _backgrounds(
    session: Session, project: Project | None, scenes: Sequence[Scene]
) -> dict[str, uuid.UUID]:
    """The project's uploads that have had their voices taken out, and that track."""
    if project is None:
        return {}
    uploads = {s.source_asset_id or project.source_asset_id for s in scenes}
    ids = [u for u in uploads if u is not None]
    if not ids:
        return {}
    rows = await session.scalars(select(Asset).where(Asset.id.in_(ids)))
    return {
        str(row.id): uuid.UUID(str(kept))
        for row in rows
        if (kept := (row.provenance or {}).get(BACKGROUND))
    }


async def _plan(session: Session, plan_id: uuid.UUID) -> PlanOut:
    """Assemble the wire shape.

    Title and summary live inside the plan's JSONB content rather than as columns, because
    they are authored parts of the plan document, not database facts. The wire type is built
    explicitly here instead of by attribute mapping, so that stays true on both sides.
    """
    plan = await session.scalar(
        select(Plan).where(Plan.id == plan_id).options(selectinload(Plan.scenes))
    )
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such plan")

    raw = plan.content.get("moments") or []
    project = await session.get(Project, plan.project_id)

    # How long the result will actually be. Summing the scenes is right for every lane that
    # lays them end to end, and wrong for the ones that play the footage through an edit: their
    # scenes only cover the captioned lines, and the video is as long as the edit — the whole
    # upload until Subtitle or Dub is cut, the chosen moments for Clip. It was the whole
    # upload's length even after a cut, and on a Clip that would be the entire long video.
    whole = project is not None and spec(project.recipe).keeps_whole_source
    duration = sum(scene.duration_ms for scene in plan.scenes)
    edited = project is not None and spec(project.recipe).plays_edit
    if edited and project is not None and project.source_asset_id is not None:
        source = await session.get(Asset, project.source_asset_id)
        cut = edit.Sequence.of(
            project.sequence, project.source_asset_id, source.duration_ms if source else None
        )
        duration = cut.total_ms or duration

    voice_state = (
        await dubtrack.state(session, project, plan.scenes)
        if project is not None and spec(project.recipe).voice_editable
        else None
    )
    unsaid = (
        await dubtrack.cut_lines(session, project, plan.scenes)
        if project is not None and voice_state
        else []
    )
    unspoken = (
        await dubtrack.unspoken_lines(session, project, plan.scenes)
        if project is not None and voice_state == "stale"
        else dubtrack.Unspoken(0, [])
    )
    return PlanOut(
        id=plan.id,
        project_id=plan.project_id,
        source_asset_id=project.source_asset_id if project else None,
        duration_ms=duration,
        keeps_whole_source=whole,
        exports_in_browser=project is not None and projects.exports_in_browser(project),
        recipe=project.recipe if project else "explainer",
        written_by_us=[int(i) for i in plan.content.get("written_by_us", [])],
        caption_languages=(
            list(project.caption_languages) or [project.language] if project else []
        ),
        language=project.language if project else "en",
        source_language=project.source_language if project else None,
        version=plan.version,
        #: The project's name, not the plan's: they are the same until someone renames it,
        #: and after that the rename is the answer on every screen.
        title=project.title if project else str(plan.content.get("title", "")),
        summary=str(plan.content.get("summary", "")),
        scenes=await _with_languages(session, plan.scenes),
        moments=[Moment.model_validate(m) for m in raw],
        pictures=await _pictures(session, plan.content.get("pictures") or []),
        aspect=str((plan.content.get("aspects") or ["9:16"])[0]),
        cast=_cast_of(plan.content or {}),
        tool=str((plan.content or {}).get("tool") or "") or None,
        cast_plan=await _cast_plan_of(session, plan.content or {}),
        await_draw=bool((plan.content or {}).get("await_draw")),
        captions_shown=(plan.content or {}).get("captions") is not False,
        caption_cover=_cover((plan.content or {}).get("caption_cover")),
        sources=[str(x) for x in (plan.content or {}).get("sources") or []],
        motion=MotionIn.model_validate((plan.content or {}).get("motion") or {}),
        footage_gone=project is not None and await retention.footage_gone(session, project),
        export_credits=int(
            pricing.export_price(await pricing.finished_ms(session, project, list(plan.scenes)))
        )
        if project is not None
        else int(pricing.EXPORT),
        pace_fixed=bool(plan.content.get("pace_undo")),
        edit_shape=project.edit_shape if project else None,
        dub_audio=DubAudio.of(project.dub_audio if project else None),
        backgrounds=await _backgrounds(session, project, plan.scenes) if voice_state else {},
        separates=project is not None
        and spec(project.recipe).keeps_background
        and bool(get_settings().spleeter_model_dir),
        voice_state=voice_state,
        shifted_ms=int(((plan.content or {}).get("shift") or {}).get("by") or 0),
        voice_unspoken=unspoken.count,
        voice_unspoken_lines=unspoken.scenes,
        voice_cut_lines=[scene for scene, _needs in unsaid],
        voice_cut_needs=dict(unsaid),
    )
