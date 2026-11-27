"""Captions and what else sits over the video: layout, blurs, lines, texts and stickers."""

from __future__ import annotations

import uuid
from dataclasses import replace

from fastapi import HTTPException, Query, status
from sqlalchemy import select

from lumina.api.deps import CurrentChannel, Session
from lumina.api.routers.projects._shared import (
    _cover,
    router,
    voiceover_layers,
)
from lumina.api.schemas import (
    BlursIn,
    CaptionAlsoOut,
    CaptionCoverOut,
    CaptionLayoutOut,
    CaptionLineOut,
    CaptionPieceOut,
    LinesIn,
    LinesOut,
    ProjectOut,
    StickersIn,
    TextsIn,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.db.models import (
    Project,
    Scene,
)
from lumina.execution import stages
from lumina.execution.compose import captions as captions_mod
from lumina.execution.compose import ffmpeg, fonts, stickers
from lumina.intelligence.languages import (
    UnsupportedLanguageError,
    get_pack,
)


@router.get("/{project_id}/caption-layout", response_model=CaptionLayoutOut)
async def caption_layout(
    project_id: uuid.UUID,
    session: Session,
    channel: CurrentChannel,
    aspect: str = "9:16",
    style: str = "outline",
    bottom: float = Query(default=0.16, ge=0.02, le=0.85),
    scale: float = Query(default=1.0, ge=0.4, le=3.0),
    width: float = Query(default=0.84, ge=0.3, le=0.96),
    x: float = Query(default=0.5, ge=0.0, le=1.0),
    typeface: str = "sans",
    color: str | None = Query(default=None, pattern=r"^#[0-9a-fA-F]{6}$"),
    bold: bool = False,
    italic: bool = False,
    background: str | None = Query(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$"),
    background_opacity: float | None = Query(default=None, ge=0, le=1),
    shadow: str | None = Query(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$"),
    shadow_blur: float | None = Query(default=None, ge=0, le=1),
    stroke: str | None = Query(default=None, pattern=r"^(#[0-9a-fA-F]{6}|none)$"),
    stroke_width: float | None = Query(default=None, ge=0.02, le=0.4),
    ring: str | None = Query(default=None, pattern=r"^#[0-9a-fA-F]{6}$"),
    ring_width: float | None = Query(default=None, ge=0.02, le=0.3),
    highlight: str | None = Query(default=None, pattern=r"^#[0-9a-fA-F]{6}$"),
    tracks: str | None = Query(default=None, pattern=r"^[a-z]{2,3}(,[a-z]{2,3}){0,2}$"),
    rows: int = Query(default=2, ge=1, le=2),
) -> CaptionLayoutOut:
    """The captions as the renderer will draw them, for the editor to draw the same way.

    `tracks` — the burnt-in languages in order, comma-separated — draws that stack instead of
    the saved one. The editor sends it so a reorder shows the moment it is made: read from the
    project, the layout could be fetched before the reorder was saved and draw the old order.

    The page rules are the renderer's own (`captions.caption_page`), and each line is split
    by the language pack exactly as the caption stage splits it — so the preview wraps where
    the export wraps, and lights the same unit at the same moment.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id or project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    #: The size an export is drawn at, so the preview wraps where the export does.
    size = await stages.export_size(session, project, aspect)
    if size is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no export shape {aspect!r}")

    stack = tracks.split(",") if tracks else list(project.caption_languages) or [project.language]
    for code in stack:
        try:
            get_pack(code)
        except UnsupportedLanguageError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no language {code!r}") from None
    primary, secondary = stack[0], stack[1:]
    #: The project's language when nothing else was spoken — not the main track's. Those were
    #: the same until the main track could be reordered: with Thai moved first on an English
    #: video, Thai counted as "what was said" and the preview drew the English untranslated.
    spoken = project.source_language or project.language
    if typeface not in fonts.TYPEFACES:
        typeface = "sans"
    page = captions_mod.caption_page(
        size.w,
        size.h,
        style=style,
        language=primary,
        bottom=bottom,
        scale=scale,
        box=width,
        x=x,
        typeface=typeface,
        color=color,
        bold=bold,
        italic=italic,
        background=background,
        background_opacity=background_opacity,
        shadow=shadow,
        shadow_blur=shadow_blur,
        stroke=stroke,
        stroke_width=stroke_width,
        ring=ring,
        ring_width=ring_width,
        highlight=highlight,
    )
    pack = get_pack(primary)
    scenes = (
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    ).all()
    #: Fractions of the line rather than milliseconds: the editor shows a line clipped by a
    #: cut over its kept stretch, and the caption stage times it over that same stretch.
    span = 100_000
    lines: dict[str, CaptionLineOut] = {}
    #: What fits on one row of this caption box, at this size — as the caption stage finds it.
    row = captions_mod.row_chars(size.w, size.h, language=primary, scale=scale, box=width)

    def also_of(texts: list[tuple[str, str]]) -> list[CaptionAlsoOut]:
        return [
            CaptionAlsoOut(
                code=code,
                text=text,
                family=captions_mod.family_css(code, typeface),
                line_height=get_pack(code).typography.line_height,
            )
            for code, text in texts
        ]

    for scene in scenes:
        texts = [(code, stages.line_for(scene, code, spoken)) for code in secondary]
        line = replace(
            captions_mod.word_timings(stages.line_for(scene, primary, spoken), 0, span, pack),
            also=texts,
        )
        #: One row: the pieces the caption stage draws in turn, as shares of the line, each
        #: with its own units and its own share of every secondary track.
        pieces = [
            CaptionPieceOut(
                start=p.start_ms / span,
                end=p.end_ms / span,
                units=[u for u, _ in p.words],
                at=[offset / max(1, p.end_ms - p.start_ms) for _, offset in p.words],
                spaces=sorted(p.spaces),
                also=also_of(p.also),
            )
            for p in (captions_mod.one_row(line, pack, row=row) if rows == 1 else [])
        ]
        lines[str(scene.id)] = CaptionLineOut(
            units=[u for u, _ in line.words],
            at=[offset / span for _, offset in line.words],
            breaks=line.breaks,
            spaces=sorted(line.spaces),
            also=also_of(texts),
            pieces=pieces,
        )
    plan = await session.get(PlanRowModel, project.current_plan_id)
    cover = _cover(((plan.content if plan else None) or {}).get("caption_cover"))
    covered = None
    if cover != "off":
        tall, below = captions_mod.cover_size(size.w, size.h, language=primary, scale=scale)
        covered = CaptionCoverOut(
            height=tall,
            below=below,
            #: As the renderer blurs it (`ffmpeg.blur_chain`), in CSS terms.
            blur=captions_mod.COVER_STRENGTH[cover] / 100 * ffmpeg.BLUR_REACH * min(size.w, size.h),
        )
    return CaptionLayoutOut(
        width=size.w, height=size.h, css=page.css, joiner=page.joiner, lines=lines, cover=covered
    )


@router.put("/{project_id}/blurs", response_model=ProjectOut)
async def set_blurs(
    project_id: uuid.UUID,
    body: BlursIn,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Every blur region on the project, replaced as a whole — the editor holds the list."""
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    for region in body.regions:
        if region.x + region.w > 1.0001 or region.y + region.h > 1.0001:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "a blur runs off the picture")
        if region.end_ms is not None and region.end_ms <= region.start_ms:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "a blur has to end after it starts")
    project.blurs = body.model_dump(mode="json")
    await session.commit()
    return ProjectOut.model_validate(project)


@router.post("/{project_id}/lines", response_model=LinesOut)
async def edit_lines(
    project_id: uuid.UUID,
    body: LinesIn,
    session: Session,
    channel: CurrentChannel,
) -> LinesOut:
    """Rewrite many captions in one go — replace-all, and its undo.

    One request and one transaction rather than a PATCH per line: a name corrected across
    seventy lines either lands everywhere or nowhere, never in the first forty before a
    dropped connection.

    The words go where the editor's own line edits put them. On a translation that is the
    target language's entry in `translations`; otherwise both `script_line` and `caption`,
    because the renderer burns in `caption` and on these lanes the two are the same words.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id or project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")

    wanted = {line.scene_id: line.text for line in body.lines}
    scenes = (
        await session.scalars(
            select(Scene).where(
                Scene.plan_id == project.current_plan_id, Scene.id.in_(list(wanted))
            )
        )
    ).all()
    if len(scenes) != len(wanted):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "some of those lines are not in this project's plan"
        )

    translated = bool(project.source_language and project.source_language != project.language)
    for scene in scenes:
        text = wanted[scene.id]
        if translated:
            # Reassigned rather than mutated: SQLAlchemy does not see an in-place JSONB edit.
            scene.translations = {**scene.translations, project.language: text}
        else:
            scene.script_line = text
            scene.caption = text
    await session.commit()
    return LinesOut(changed=len(scenes))


@router.put("/{project_id}/texts", response_model=ProjectOut)
async def set_texts(
    project_id: uuid.UUID,
    body: TextsIn,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Every text layer on the project, replaced as a whole.

    Sent whole rather than per layer because the editor holds the list and reorders it; one
    write is one consistent list, where per-layer writes racing each other would not be.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    for layer in body.layers:
        if layer.end_ms is not None and layer.end_ms <= layer.start_ms:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "a text layer has to end after it starts"
            )
        if any(aspect not in ffmpeg.SHAPES for aspect in layer.at):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown export shape")
    #: A voice-over's layer says its piece's words at its piece's time whatever was sent, and
    #: is there while the piece shows its words: a list read before a piece was spoken must
    #: not take its layer away. Hiding the words is the piece's (`VoiceOver.show_text`).
    project.texts = voiceover_layers(body.model_dump(), project.dub_audio)
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/stickers", response_model=ProjectOut)
async def set_stickers(
    project_id: uuid.UUID,
    body: StickersIn,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Every sticker on the project, replaced as a whole — for the reason `set_texts` is."""
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    known = stickers.catalogue()
    for layer in body.layers:
        if layer.sticker not in known:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "no such sticker")
        if layer.end_ms is not None and layer.end_ms <= layer.start_ms:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "a sticker has to end after it starts")
        if any(aspect not in ffmpeg.SHAPES for aspect in layer.at):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "unknown export shape")
    project.stickers = body.model_dump()
    await session.commit()
    return ProjectOut.model_validate(project)
