"""Deliver: one storyboard out to 9:16, 1:1 and 16:9.

This is where `captions` and `compose` finally get enqueued. Until now nothing in the API
reached them, so the pipeline stopped after narration and the storyboard was as far as a
project could get.

One render row per aspect rather than one row with three files. They finish at different
times, any one of them can fail on its own, and the user downloads them individually — a
single row would have to invent a status that means "two of three".
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from lumina.api import holds
from lumina.api.deps import CurrentUser, Session, owned_project
from lumina.api.schemas import BrowserFinished, DubAudio, ExportPlanOut, NewRender, RenderOut
from lumina.db.models import Asset, Channel, Project, Render, Scene, User
from lumina.db.models import Plan as PlanModel
from lumina.domain import sequence as edit
from lumina.domain.jobs import Stage
from lumina.domain.money import Cents
from lumina.domain.recipes import spec
from lumina.execution import dubtrack
from lumina.execution.compose import ffmpeg
from lumina.execution.compose.captions import CAPTION_WIDTH, CAPTION_X, DEFAULT_STYLE
from lumina.intelligence.pricing import export_price, finished_ms
from lumina.queue import Queue
from lumina.state import projects, retention
from lumina.state.ledger import Ledger

router = APIRouter(prefix="/renders", tags=["renders"])

#: Why a narration or a generated video is not exported in a browser, in the creator's words.
BROWSER_FOOTAGE_ONLY = "This video is made from pictures, so it is exported on our server."


def _number(value: Any, default: float) -> float:
    """A number from the identity kit, which is free-form: one bad value there made every
    export list of that channel a 500."""
    try:
        return float(value) if value else default
    except (TypeError, ValueError):
        return default


def _look_of(channel: Channel | None) -> dict[str, Any]:
    """The caption look the editor is showing: the channel's identity kit, defaults filled in
    exactly as the editor fills them."""
    identity = (channel.identity if channel is not None else None) or {}
    return {
        "style": str(identity.get("caption_style") or DEFAULT_STYLE),
        "bottom": round(_number(identity.get("caption_bottom"), 0.16), 3),
        "scale": round(_number(identity.get("caption_scale"), 1.0), 2),
        #: Held still unless asked to light up word by word.
        "karaoke": identity.get("caption_karaoke") is True,
        "typeface": str(identity.get("caption_typeface") or "sans"),
        "color": identity.get("caption_color") or None,
        "bold": identity.get("caption_bold") is True,
        "italic": identity.get("caption_italic") is True,
        #: Two unless the kit says one — the norm, and what every earlier export was.
        "rows": 1 if identity.get("caption_rows") == 1 else 2,
        "background": identity.get("caption_background"),
        "background_opacity": identity.get("caption_background_opacity"),
        "shadow": identity.get("caption_shadow"),
        "shadow_blur": identity.get("caption_shadow_blur"),
        "stroke": identity.get("caption_stroke") or None,
        "stroke_width": identity.get("caption_stroke_width") or None,
        "ring": identity.get("caption_ring") or None,
        "ring_width": identity.get("caption_ring_width") or None,
        "highlight": identity.get("caption_highlight") or None,
        **_box(
            _number(identity.get("caption_width"), CAPTION_WIDTH),
            _number(identity.get("caption_x"), CAPTION_X),
        ),
        **_pin(identity.get("caption_pic_x"), identity.get("caption_pic_bottom")),
    }


def _box(width: float, x: float) -> dict[str, float]:
    """The caption box, for the look — only when it is not the one captions always had.

    Left out at the default so every export made before the box could be resized keeps the
    fingerprint it was made with, rather than all reading as out of date at once.
    """
    width, x = round(width, 3), round(x, 3)
    if width == CAPTION_WIDTH and x == CAPTION_X:
        return {}
    return {"width": width, "x": x}


def _pin(pic_x: object, pic_bottom: object) -> dict[str, float]:
    """Where the caption is pinned on the picture, for the look — only once it has been, so
    exports made before it keep their fingerprints, as `_box` does."""
    if pic_x is None or pic_bottom is None:
        return {}
    return {"pic_x": round(_number(pic_x, 0.5), 3), "pic_bottom": round(_number(pic_bottom, 0), 3)}


def _framing_state(framing: ffmpeg.Framing) -> dict[str, Any]:
    """A shape's framing, for the fingerprint — `flip` only when on, so exports made before it
    existed keep their fingerprints, as `_box` does."""
    state = dataclasses.asdict(framing)
    if not framing.flip:
        del state["flip"]
    #: Likewise the backdrop's darkness left where it always was, no card frame and no panels.
    plain = ffmpeg.Framing()
    keys = ("dim", "glow", "border", "border_color", "panels", "panel_size")
    sides = ("top_x", "top_y", "top_zoom", "bottom_x", "bottom_y", "bottom_zoom")
    pictures = (
        *("top_image", "bottom_image", "top_none", "bottom_none", "background_image"),
        "image_stretch",
        *("top_file", "bottom_file", "background_file"),
    )
    for key in (*keys, *sides, *pictures):
        if getattr(framing, key) == getattr(plain, key):
            del state[key]
    return state


async def fingerprint(session: Any, project: Project, aspect: str, look: dict[str, Any]) -> str:
    """Everything that decides what a render of this shape looks like, hashed.

    The project's framing for this shape, its text layers, stickers, blurs and edit; every
    line's words, timing and source; the caption languages; the caption look; the mark. Two
    renders with the same fingerprint are the same video — and a render whose fingerprint
    differs from the project's now was made before an edit.
    """
    channel = await session.get(Channel, project.channel_id)
    identity = (channel.identity if channel is not None else None) or {}
    source = await session.get(Asset, project.source_asset_id) if project.source_asset_id else None
    scenes = (
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    ).all()
    plan_row = (
        await session.get(PlanModel, project.current_plan_id) if project.current_plan_id else None
    )
    state = {
        "aspect": aspect,
        "plan": str(project.current_plan_id),
        #: Subtitles on or off: the same video with and without them is two exports.
        "captions": ((plan_row.content if plan_row else None) or {}).get("captions") is not False,
        #: The blur hiding the footage's own subtitles: another video with it, or harder.
        "cover": ((plan_row.content if plan_row else None) or {}).get("caption_cover") or "off",
        #: Normalised to what each one *means*, not how it is stored: framing never touched and
        #: framing reset to the defaults are the same video, and must not read as an edit.
        "framing": _framing_state(ffmpeg.Framing.of((project.framing or {}).get(aspect))),
        "texts": (project.texts or {}).get("layers") or [],
        #: Only once there are some, so every export made before stickers existed keeps its
        #: fingerprint instead of showing as made before an edit — the look's rule below.
        **(
            {"stickers": project.stickers["layers"]}
            if (project.stickers or {}).get("layers")
            else {}
        ),
        "blurs": (project.blurs or {}).get("regions") or [],
        "sequence": [
            [str(c.asset_id), c.in_ms, c.out_ms]
            for c in edit.Sequence.of(
                project.sequence, project.source_asset_id, source.duration_ms if source else None
            ).clips
        ],
        "languages": [project.language, project.source_language, *project.caption_languages],
        "voice": project.voice_id,
        #: Normalised, like the framing: never set and set to the defaults are one video.
        "dub_audio": DubAudio.of(project.dub_audio).model_dump(mode="json"),
        "look": {
            "style": str(look.get("style") or DEFAULT_STYLE),
            "bottom": round(float(look.get("bottom") or 0.16), 3),
            "scale": round(float(look.get("scale") or 1.0), 2),
            "karaoke": bool(look.get("karaoke", False)),
            "typeface": str(look.get("typeface") or "sans"),
            "color": str(look.get("color") or "") or None,
            "bold": bool(look.get("bold", False)),
            #: Only when on, so earlier renders keep their fingerprint — see "stroke".
            **({"italic": True} if look.get("italic") else {}),
            #: Only when one row, so every export made before the choice keeps its fingerprint.
            **({"rows": 1} if look.get("rows") == 1 else {}),
            #: Only when set, so adding the field did not make every earlier render's
            #: fingerprint differ and show it as made before an edit.
            **({"stroke": str(look["stroke"])} if look.get("stroke") else {}),
            **(
                {"stroke_width": round(float(look["stroke_width"]), 3)}
                if look.get("stroke_width")
                else {}
            ),
            #: The same rule: background and shadow count only once they are set, and so do
            #: the second outline and the spoken word's colour.
            **{
                k: look[k]
                for k in (
                    "background",
                    "background_opacity",
                    "shadow",
                    "shadow_blur",
                    "ring",
                    "ring_width",
                    "highlight",
                )
                if look.get(k) is not None
            },
        },
        "mark": [
            identity.get("watermark") or "lumina",
            str(channel.logo_asset_id) if channel else None,
        ],
        "lines": [
            [
                str(s.id),
                s.script_line,
                s.caption,
                s.translations,
                s.source_start_ms,
                s.duration_ms,
                str(s.source_asset_id) if s.source_asset_id else None,
                str(s.vo_asset_id) if s.vo_asset_id else None,
                str(s.final_asset_id or s.preview_asset_id or ""),
            ]
            for s in scenes
        ],
    }
    #: A dub turned back into a subtitled video keeps its voice on the lines but exports
    #: without it (`stages.compose` speaks only on a lane that speaks), so the same lines are
    #: a different video. Marked only then, so every other fingerprint — and every export
    #: already made — is unchanged.
    if not spec(project.recipe).speaks and any(s.vo_asset_id for s in scenes):
        state["unspoken"] = True
    blob = json.dumps(state, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


@router.get("/project/{project_id}", response_model=list[RenderOut])
async def list_renders(
    project_id: uuid.UUID, session: Session, user: CurrentUser
) -> list[RenderOut]:
    """Every render, newest first, each marked `stale` when it was made before the project's
    latest edits — so the delivery screen offers to make it again instead of presenting an
    older video as the one in the editor."""
    project = await owned_project(session, project_id, user)
    rows = (
        await session.scalars(
            select(Render).where(Render.project_id == project_id).order_by(Render.created_at.desc())
        )
    ).all()
    channel = await session.get(Channel, project.channel_id)
    look = _look_of(channel)
    now: dict[str, str] = {}
    out: list[RenderOut] = []
    for r in rows:
        if r.aspect not in now:
            now[r.aspect] = await fingerprint(session, project, r.aspect, look)
        item = RenderOut.model_validate(r)
        #: A render with no fingerprint predates them, so nothing vouches for it.
        item.stale = r.status == "ready" and r.fingerprint != now[r.aspect]
        out.append(item)
    return out


@router.post("/project/{project_id}", response_model=list[RenderOut])
async def start_render(
    project_id: uuid.UUID, body: NewRender, session: Session, user: CurrentUser
) -> list[Render]:
    """Render the current plan to every requested aspect.

    Captions are rasterized once per aspect, not once per project: a caption laid out for a
    1080-wide vertical frame line-breaks differently at 1920 wide, and reusing the vertical
    states on the wide cut is how text ends up overhanging the frame.

    Both stages go on the render pool. Neither belongs near the light pool's event loop —
    one runs Chromium and the other runs ffmpeg, and either will stall thousands of in-flight
    provider polls if it lands there.
    """
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    #: Started from its sound, and the picture not here yet: nothing to render it onto.
    if projects.awaiting_video(project):
        raise HTTPException(status.HTTP_409_CONFLICT, projects.AWAITING_VIDEO)
    #: Refused before any credit is held: nothing can be made from footage that is gone.
    if await retention.footage_gone(session, project):
        raise HTTPException(status.HTTP_409_CONFLICT, retention.ORIGINAL_GONE)

    #: Footage only: a browser cuts and frames the creator's video, but a narration's or a
    #: generated video's pictures are drawn and moved on the server, and stay there.
    if body.target == "browser" and not projects.exports_in_browser(project):
        raise HTTPException(status.HTTP_409_CONFLICT, BROWSER_FOOTAGE_ONLY)

    unknown = [a for a in body.aspects if a not in ffmpeg.SHAPES]
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown aspect(s): {', '.join(unknown)}")

    #: A clip is its moments. With no edit stored, the edit reads as the whole upload — right
    #: for Subtitle, and for a Clip the entire long video it exists to cut down. Refused rather
    #: than rendered.
    if spec(project.recipe).finds_moments and not (project.sequence or {}).get("clips"):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "choose the moments for this clip before exporting it"
        )

    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "the plan has no scenes")

    # A scene that points into the project's source video has its picture already — it is
    # the footage. Only the lanes that generate frames can have a hole.
    missing = [
        s.index
        for s in scenes
        if not (s.final_asset_id or s.preview_asset_id)
        and not (project.source_asset_id is not None and s.source_start_ms is not None)
    ]
    if missing:
        # Refuse rather than render a video with holes in it. The user is told which scenes
        # are not ready, because "generate the draft first" is actionable and "compose
        # failed" is not.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"scene(s) {', '.join(str(i + 1) for i in sorted(missing))} have nothing to show yet",
        )

    #: A dub ships the voice the creator generated and played — so there has to be one, and it
    #: has to say what the subtitles say now. Without this the render quietly used the
    #: original audio, or a voice speaking lines that had since been corrected.
    if spec(project.recipe).voice_editable:
        voiced = await dubtrack.state(session, project, scenes)
        if voiced != "ready":
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "generate the voice first"
                if voiced == "none"
                else "the subtitles changed since the voice was made — generate it again",
            )

    plan_id = project.current_plan_id
    queue = Queue(session)
    out: list[Render] = []
    #: Refused before anything is queued, with the shortfall, so the screen can say "you need
    #: 2 more" rather than "something went wrong". Held per shape against the job that starts
    #: it; the captions stage hands the hold on to compose, and a failed render refunds.
    ledger = Ledger(session)
    #: Per shape, by how long the finished video is: the first two minutes are in the minimum,
    #: each minute past them is charged — see `pricing.export_price`.
    #: Free in a browser: the picture is made on the creator's own machine, and what the
    #: server does for it — the captions drawn, the sound mixed — is a small part of an export.
    browser = body.target == "browser"
    each = Cents(0) if browser else export_price(await finished_ms(session, project, scenes))
    wanted = Cents(int(each) * len(body.aspects))
    available, _, _ = await ledger.balance(user.id)
    if wanted > available:
        raise holds.short_of_credits("not enough credits to export", wanted, available)

    #: A video can be made without subtitles; the export follows, and says so in its
    #: fingerprint, so turning them off or on again is a new export rather than the old file.
    plan_row = await session.get(PlanModel, plan_id) if plan_id else None
    shown = ((plan_row.content if plan_row else None) or {}).get("captions") is not False
    cover = ((plan_row.content if plan_row else None) or {}).get("caption_cover") or "off"
    look = {
        "style": body.caption_style,
        "bottom": body.caption_bottom,
        "scale": body.caption_scale,
        "karaoke": body.caption_karaoke,
        "typeface": body.caption_typeface,
        "color": body.caption_color,
        "bold": body.caption_bold,
        "italic": body.caption_italic,
        "rows": body.caption_rows,
        "background": body.caption_background,
        "background_opacity": body.caption_background_opacity,
        "shadow": body.caption_shadow,
        "shadow_blur": body.caption_shadow_blur,
        "stroke": body.caption_stroke,
        "stroke_width": body.caption_stroke_width,
        "ring": body.caption_ring,
        "ring_width": body.caption_ring_width,
        "highlight": body.caption_highlight,
        **_box(body.caption_width, body.caption_x),
        **_pin(body.caption_pic_x, body.caption_pic_bottom),
    }
    for aspect in body.aspects:
        render = Render(
            project_id=project_id,
            plan_id=plan_id,
            aspect=aspect,
            status="queued",
            target=body.target,
            fingerprint=await fingerprint(session, project, aspect, look),
        )
        session.add(render)
        await session.flush()

        # Only captions is enqueued. It chains to compose once the states exist — enqueuing
        # both here would race, and compose would claim its job and find nothing to burn in.
        job_id = await queue.enqueue(
            Stage.CAPTIONS,
            {
                "plan_id": str(plan_id),
                "aspect": aspect,
                "language": project.language,
                "style": body.caption_style,
                "caption_bottom": body.caption_bottom,
                "caption_scale": body.caption_scale,
                "caption_width": body.caption_width,
                "caption_x": body.caption_x,
                "caption_pic_x": body.caption_pic_x,
                "caption_pic_bottom": body.caption_pic_bottom,
                "caption_karaoke": body.caption_karaoke,
                "caption_rows": body.caption_rows,
                "caption_typeface": body.caption_typeface,
                "caption_color": body.caption_color,
                "caption_bold": body.caption_bold,
                "caption_italic": body.caption_italic,
                "caption_background": body.caption_background,
                "caption_background_opacity": body.caption_background_opacity,
                "caption_shadow": body.caption_shadow,
                "caption_shadow_blur": body.caption_shadow_blur,
                "caption_stroke": body.caption_stroke,
                "caption_stroke_width": body.caption_stroke_width,
                "caption_ring": body.caption_ring,
                "caption_ring_width": body.caption_ring_width,
                "caption_highlight": body.caption_highlight,
                "captions": shown,
                "caption_cover": cover,
                "render_id": str(render.id),
                #: This shape's framing as it stands now. Snapshotted into the job rather than
                #: read at compose time, so the render is the one that was asked for.
                "framing": (project.framing or {}).get(aspect),
                #: Snapshotted for the same reason: editing the title while this waits in the
                #: queue must not change a render that was already asked for.
                "texts": project.texts or {},
                "stickers": project.stickers or {},
                "blurs": project.blurs or {},
                #: The edit, as it is now — the same reason as the framing.
                "sequence": project.sequence or {},
                #: How the dub sits over the original sound, as it is now.
                "dub_audio": DubAudio.of(project.dub_audio).model_dump(mode="json"),
                #: The file's size and quality, as asked. Not part of the fingerprint: the
                #: same video at another size is not one made before an edit.
                "resolution": body.resolution,
                "quality": body.quality,
                "target": body.target,
            },
            project=project.id,
        )
        if not browser:
            await ledger.reserve(user.id, each, job_id=job_id)
        out.append(render)

    # One commit for the rows and both enqueues. The co-commit is why the queue is in
    # Postgres: a render row without its job is a spinner that never resolves.
    await session.commit()
    return out


async def _is_mine(session: Session, project_id: uuid.UUID, user: User) -> bool:
    try:
        await owned_project(session, project_id, user)
    except HTTPException:
        return False
    return True


@router.get("/{render_id}", response_model=RenderOut)
async def get_render(render_id: uuid.UUID, session: Session, user: CurrentUser) -> Render:
    render = await session.get(Render, render_id)
    if render is None or not await _is_mine(session, render.project_id, user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such render")
    return render


@router.post("/{render_id}/finished", response_model=RenderOut)
async def finish_render(
    render_id: uuid.UUID, body: BrowserFinished, session: Session, user: CurrentUser
) -> Render:
    """A browser export's end, as the browser that made it says: saved to the creator's disk,
    or failed with the reason. Its record otherwise stays "described" for ever.

    Only from "described": the browser can only be making one the server has described, and
    a second answer for the same one — a retry after a lost response — changes nothing.
    """
    render = await session.get(Render, render_id)
    if render is None or not await _is_mine(session, render.project_id, user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such render")
    if render.target != "browser":
        raise HTTPException(status.HTTP_409_CONFLICT, "this export is made on the server")
    if render.status == "described":
        render.status = "saved" if body.saved else "failed"
        render.error = None if body.saved else (body.error or "Making it here did not work.")
        render.progress = 100 if body.saved else None
        await session.commit()
    return render


@router.get("/{render_id}/plan", response_model=ExportPlanOut)
async def get_render_plan(
    render_id: uuid.UUID, session: Session, user: CurrentUser
) -> ExportPlanOut:
    """A browser export's description, for the browser to make its picture from — once the
    server has drawn its captions and mixed its sound (`status` "described").

    409 until then, so a client that asks early is told to wait rather than handed half of
    one; 404 for a server export, which has no description.
    """
    render = await session.get(Render, render_id)
    if render is None or not await _is_mine(session, render.project_id, user):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such render")
    if render.target != "browser":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "this export is made on the server")
    if render.plan is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "not described yet")
    return ExportPlanOut.model_validate(render.plan)
