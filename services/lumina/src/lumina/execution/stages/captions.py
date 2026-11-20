"""The captions stage: cues laid out, translated where asked, and drawn."""

from __future__ import annotations

import tempfile
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from sqlalchemy import select, update

from lumina.db.models import LedgerEntry, Project, Scene
from lumina.db.models import Plan as PlanRow
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.domain.ledger import EntryKind
from lumina.domain.recipes import spec
from lumina.execution.compose import captions as captions_mod
from lumina.execution.compose import ffmpeg
from lumina.execution.compose import fonts as fonts_mod
from lumina.execution.stages._shared import (
    Ctx,
    _plan_project,
    _progress,
    export_size,
    log,
    source_size,
)
from lumina.execution.stages.sequence import (
    line_for,
    placements,
    sequence_of,
)
from lumina.intelligence.languages import get_pack
from lumina.queue import Queue

#: Where each stage's work falls in a render's 0-100. Captions are a few seconds of a render
#: that takes a minute or more; the final encode is nearly all of the rest, so it gets nearly
#: all of the range. Getting to it — downloads, cuts, the caption overlay — is the gap between.
CAPTIONS_PROGRESS = (0, 10)


async def captions(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Rasterize the caption track for a plan.

    Every recipe ends here, which is why it is the stage all five have in common. States are
    stored as assets so a re-render reuses them: changing the caption style re-runs this and
    `compose`, and nothing else.
    """
    scenes = (
        await ctx.session.scalars(
            select(Scene)
            .where(Scene.plan_id == uuid.UUID(payload["plan_id"]))
            .order_by(Scene.index)
        )
    ).all()
    if not scenes:
        raise ValueError("nothing to caption")

    style = payload.get("style") or captions_mod.DEFAULT_STYLE
    # Where the creator dragged the caption to, as a share of the frame from the bottom.
    bottom = float(payload.get("caption_bottom", 0.16))
    scale = float(payload.get("caption_scale", 1.0))
    #: The caption box's width and where its middle sits, as shares of the frame's width.
    box = float(payload.get("caption_width", captions_mod.CAPTION_WIDTH))
    box_x = float(payload.get("caption_x", captions_mod.CAPTION_X))
    #: Word-by-word highlighting, or the whole line held still. The first is the short-form
    #: convention; the second is what a documentary or anything read rather than skimmed
    #: wants — and it is the cheaper of the two by a factor of the words in a line.
    karaoke = bool(payload.get("caption_karaoke", False))
    #: One row shows a longer line in pieces, one after another (`captions.one_row`).
    one_row = payload.get("caption_rows") == 1
    #: Off for a video made without subtitles: nothing is drawn, and compose burns nothing in.
    shown = payload.get("captions", True) is not False
    #: The face the captions are set in; the language pack says what it means for the script.
    #: An unknown one is the default rather than a failed render.
    typeface = str(payload.get("caption_typeface") or "sans")
    if typeface not in fonts_mod.TYPEFACES:
        typeface = "sans"
    #: The creator's own colour and weight for the words, over the style's.
    color = payload.get("caption_color") or None
    bold = bool(payload.get("caption_bold", False))
    italic = bool(payload.get("caption_italic", False))
    #: Plate and shadow over the style's, each a colour and a number or nothing.
    background = payload.get("caption_background") or None
    background_opacity = payload.get("caption_background_opacity")
    shadow = payload.get("caption_shadow") or None
    shadow_blur = payload.get("caption_shadow_blur")
    stroke = payload.get("caption_stroke") or None
    stroke_width = payload.get("caption_stroke_width") or None
    #: A second outline outside the first, and the spoken word's colour; None for neither.
    ring = payload.get("caption_ring") or None
    ring_width = payload.get("caption_ring_width") or None
    highlight = payload.get("caption_highlight") or None

    # Where each caption sits in the finished video, and the two lanes disagree about it.
    #
    # Normally scenes are laid end to end, so a caption starts where everything before it
    # ended. Subtitling does not re-cut anything — the video comes out whole — so a cue belongs
    # at the timestamp it has *in the source*. Accumulating there would drift every caption
    # later than the speech it belongs to, by the length of every gap before it.
    project = await ctx.session.get(Project, await _plan_project(ctx, scenes[0].plan_id))
    #: Every lane that plays the creator's footage through its edit — Clip's moments too.
    whole = project is not None and spec(project.recipe).plays_edit
    source = await source_size(ctx.session, project)
    #: The video's size, so the captions are drawn at it: the same answer compose gets.
    size = (
        await export_size(
            ctx.session, project, payload.get("aspect", "9:16"), payload.get("resolution")
        )
        or ffmpeg.ASPECTS["9:16"]
    )
    #: Pinned to the picture where the creator put it, so it lands on the same spot of the
    #: footage in every shape — see `captions.on_frame`. Footage only: narrated pictures are
    #: many, each framed for itself, and there is no one picture to pin to.
    pic_x, pic_bottom = payload.get("caption_pic_x"), payload.get("caption_pic_bottom")
    if whole and source is not None and pic_x is not None and pic_bottom is not None:
        rect = ffmpeg.picture_rect(size, source, ffmpeg.Framing.of(payload.get("framing")))
        box_x, bottom = captions_mod.on_frame(float(pic_x), float(pic_bottom), rect)

    # Which languages are burnt in, primary first. Empty means just the project's own, which
    # is every ordinary video; more than one is a bilingual subtitle.
    tracks = list(project.caption_languages) if project is not None else []
    primary = tracks[0] if tracks else payload.get("language", "en")
    secondary = tracks[1:]
    pack = get_pack(primary)
    #: What fits on one row of this export's caption box, at its size.
    row = captions_mod.row_chars(size.w, size.h, language=primary, scale=scale, box=box)

    #: What was *spoken*, which is what tells a translation apart from the scene's own words.
    #:
    #: This used to be `payload["language"]` — the language the captions come out as. Passing
    #: the target where `line_for` expects the source made the two equal on every project, so
    #: `line_for` took its "this is not a translation" path and burnt in `script_line`: the
    #: creator asked for Burmese captions, paid for them, and got the English transcript
    #: rendered onto the video.
    #:
    #: And the project's language when no other was spoken, not `primary`: once the main track
    #: can be reordered, a translation can be first, and taking it as the spoken language burnt
    #: the untranslated line in under its name — the same bug from the other side.
    spoken = (project.source_language or project.language) if project is not None else primary

    #: On a lane that keeps the footage, a line is where it was said — run through the edit,
    #: so a trimmed-off line is not drawn and a line after a cut moves up with its picture.
    cut = (
        await sequence_of(ctx.session, project, payload.get("sequence"))
        if whole and project is not None
        else None
    )

    at = 0
    lines: list[captions_mod.Line] = []
    for scene in scenes:
        if cut is not None and project is not None and scene.source_start_ms is not None:
            spans = placements(cut, project, scene)
        else:
            spans = [(at, at + scene.duration_ms)]
        also = [(code, line_for(scene, code, spoken)) for code in secondary]
        for a, b in spans:
            line = captions_mod.word_timings(line_for(scene, primary, spoken), a, b - a, pack)
            line = replace(line, also=also)
            lines.extend(captions_mod.one_row(line, pack, row=row) if one_row else [line])
        at += scene.duration_ms
    lines.sort(key=lambda x: x.start_ms)

    if not shown:
        lines = []
    with tempfile.TemporaryDirectory(prefix="lumina-caps-") as tmp:
        states = await captions_mod.rasterize(
            lines,
            Path(tmp),
            width=size.w,
            height=size.h,
            style=style,
            language=primary,
            bottom=bottom,
            scale=scale,
            box=box,
            x=box_x,
            karaoke=karaoke,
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
            on_progress=_progress(payload.get("render_id"), *CAPTIONS_PROGRESS),
        )
        stored = [
            {
                "asset_id": str(
                    (await ctx.assets.put_path(s.png, kind=AssetKind.IMAGE, mime="image/png")).id
                ),
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
            }
            for s in states
        ]

    # Hand off. Compose needs these states, and enqueuing both from the API would race —
    # compose would claim its job and find no captions to burn in. Chaining here means the
    # dependency is expressed once, by the stage that satisfies it.
    if payload.get("render_id"):
        #: Tied to its project like every other job, so deleting the project finds the export
        #: hold that moves onto it below, and the project's job list shows it.
        project_id = await ctx.session.scalar(
            select(PlanRow.project_id).where(PlanRow.id == uuid.UUID(str(payload["plan_id"])))
        )
        compose_job = await Queue(ctx.session).enqueue(
            Stage.COMPOSE,
            {
                "plan_id": payload["plan_id"],
                "aspect": payload.get("aspect", "9:16"),
                "render_id": payload["render_id"],
                "caption_asset_ids": [s["asset_id"] for s in stored],
                "caption_windows": [[s["start_ms"], s["end_ms"]] for s in stored],
                #: The blur hiding the footage's own subtitles, where the captions were drawn.
                "cover": captions_mod.cover_box(
                    size.w,
                    size.h,
                    cover=str(payload.get("caption_cover") or "off"),
                    language=primary,
                    bottom=bottom,
                    scale=scale,
                    box=box,
                    x=box_x,
                    drawn=max((st.tall for st in states), default=0.0),
                )
                if lines
                else None,
                #: Passed through: compose places the picture by it. The captions were
                #: already placed on it above.
                "framing": payload.get("framing"),
                "texts": payload.get("texts"),
                "stickers": payload.get("stickers"),
                "blurs": payload.get("blurs"),
                "sequence": payload.get("sequence"),
                "dub_audio": payload.get("dub_audio"),
                #: The creator's size and quality: compose sizes the video as the captions
                #: were drawn here, and encodes it at the quality asked for.
                "resolution": payload.get("resolution"),
                "quality": payload.get("quality"),
                #: Where the picture is made: a browser's is described, not encoded.
                "target": payload.get("target"),
            },
            project=project_id,
        )
        #: The export's credits were held against *this* job, because it is the one the API
        #: could name. The work that can fail expensively is compose, so the hold moves with
        #: it: compose succeeding settles it, compose failing refunds it.
        if payload.get("job_id"):
            await ctx.session.execute(
                update(LedgerEntry)
                .where(
                    LedgerEntry.job_id == uuid.UUID(str(payload["job_id"])),
                    LedgerEntry.kind == EntryKind.RESERVE.value,
                )
                .values(job_id=compose_job)
            )

    log.info("stage.captions", scenes=len(scenes), states=len(stored), style=style)
    return {"states": stored, "count": len(stored)}
