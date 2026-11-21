"""What a project can be made with: the projects list, recipes, voices, text styles and
languages."""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException, Response, status
from sqlalchemy import func, select

from lumina.api.deps import CurrentChannel, Session
from lumina.api.routers.projects._shared import (
    router,
)
from lumina.api.schemas import (
    LanguageOut,
    ProjectOut,
    RecipeOut,
    StyleDefaults,
    TextStyleOut,
    VoiceOut,
)
from lumina.db.models import (
    Asset,
    LibraryItem,
    Project,
    Render,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain.plan import (
    Recipe,
)
from lumina.domain.recipes import spec
from lumina.domain.voice import Quality
from lumina.execution import speak
from lumina.execution import transcribe as transcribe_mod
from lumina.execution.compose import captions as captions_mod
from lumina.execution.compose import fonts
from lumina.intelligence.languages import (
    COMMON_SOURCES,
    COMMON_TARGETS,
    packs,
)
from lumina.intelligence.pricing import (
    VOICE_PER_MINUTE,
)
from lumina.platform.ai.vendors import house
from lumina.state import channels

#: The tools whose video is one clip, finished when its one scene is: the talking avatar.
ONE_CLIP: dict[str, Literal["avatar"]] = {
    "talking_avatar": "avatar",
}


@router.get("", response_model=list[ProjectOut])
async def list_projects(session: Session, channel: CurrentChannel) -> list[ProjectOut]:
    """Every project on the channel, newest first, each with a frame to recognise it by.

    The poster comes from the opening scene of the current plan — final if it has been
    upgraded, else the preview. Joined here rather than fetched per project by the browser:
    the sequel picker shows four of these at once, and four round trips to draw four
    thumbnails is four more than it needs.
    """
    opening = (
        select(
            Scene.plan_id.label("plan_id"),
            func.coalesce(Scene.final_asset_id, Scene.preview_asset_id).label("poster"),
            Scene.final_asset_id.label("final"),
        )
        .where(Scene.index == 0)
        .subquery()
    )
    #: What has been exported: every shape with a finished file, and when the last one landed.
    done = (
        select(
            Render.project_id.label("project_id"),
            func.array_agg(func.distinct(Render.aspect)).label("shapes"),
            func.max(Render.updated_at).label("at"),
        )
        .where(Render.status == "ready")
        .group_by(Render.project_id)
        .subquery()
    )
    #: When it was last worked on: the newest change to its current plan's lines, and to any
    #: export, started or finished. With the project's and the plan's own rows, below.
    lines_at = (
        select(Scene.plan_id.label("plan_id"), func.max(Scene.updated_at).label("at"))
        .group_by(Scene.plan_id)
        .subquery()
    )
    renders_at = (
        select(Render.project_id.label("project_id"), func.max(Render.updated_at).label("at"))
        .group_by(Render.project_id)
        .subquery()
    )
    #: `greatest` passes over a null, so a project with no plan or no render yet still has one.
    edited = func.greatest(
        Project.updated_at, PlanRowModel.updated_at, lines_at.c.at, renders_at.c.at
    )
    # The source's length comes along too, so the "start from a video you already uploaded"
    # picker can label each one without a request per row.
    rows = await session.execute(
        select(
            Project,
            opening.c.poster,
            Asset.duration_ms,
            done.c.shapes,
            done.c.at,
            edited,
            PlanRowModel.content["tool"].astext,
            opening.c.final,
        )
        .outerjoin(opening, opening.c.plan_id == Project.current_plan_id)
        .outerjoin(Asset, Asset.id == Project.source_asset_id)
        .outerjoin(done, done.c.project_id == Project.id)
        .outerjoin(PlanRowModel, PlanRowModel.id == Project.current_plan_id)
        .outerjoin(lines_at, lines_at.c.plan_id == Project.current_plan_id)
        .outerjoin(renders_at, renders_at.c.project_id == Project.id)
        .where(Project.channel_id == channel.id)
        #: A library item's pictures are drawn on a project of its own; it is not a video.
        .where(Project.id.not_in(select(LibraryItem.project_id)))
        .order_by(Project.created_at.desc())
    )
    return [
        ProjectOut.model_validate(project).model_copy(
            update={
                "poster_asset_id": poster,
                "source_duration_ms": seconds,
                "exported": sorted(shapes or []),
                "exported_at": at,
                "edited_at": edited_at,
                "tool": tool,
                "clip_asset_id": final if tool in ONE_CLIP else None,
                "clip": ONE_CLIP.get(tool or ""),
            }
        )
        for project, poster, seconds, shapes, at, edited_at, tool, final in rows.all()
    ]


@router.get("/recipes", response_model=list[RecipeOut])
async def recipes() -> list[RecipeOut]:
    """The lanes, and which stages each one runs.

    Served rather than duplicated in the client. The storyboard draws its pipeline from
    `stages`, so a recipe that skips generation shows four steps and not a greyed-out fifth —
    and adding a sixth lane does not require a frontend release to become visible.
    """
    return [
        RecipeOut(
            id=r.value,
            stages=[s.value for s in spec(r.value).progress],
            needs_source=spec(r.value).needs_source,
        )
        for r in Recipe
    ]


@router.get("/voices", response_model=list[VoiceOut])
async def voices(language: str, session: Session, channel: CurrentChannel) -> list[VoiceOut]:
    """The voices a dub can be spoken in, for one target language.

    The creator's own recorded voice is listed alongside the engine's, and listed even when
    it cannot be used — with the reason attached. Hiding it would be the wrong kindness:
    someone who has recorded sixty seconds of themselves for this product will go looking for
    it, and "not offered" reads as a bug where "needs a voice-cloning engine" reads as a
    fact.
    """
    basic = int(VOICE_PER_MINUTE[Quality.BASIC])
    #: Free: spoken as named (`edge:my-MM-NilarNeural`), at no charge, beside Basic's voices.
    out = [
        VoiceOut(
            id=name,
            character=v.character,
            gender=v.gender,
            name=v.name,
            quality=quality.value,
            per_minute=int(VOICE_PER_MINUTE[quality]),
        )
        for quality, name, v in speak.free_voices_for(language)
    ]
    out += [
        VoiceOut(id=v.id, character=v.character, gender=v.gender, name=v.name, per_minute=basic)
        for v in speak.voices_for(language)
    ]
    #: Standard and Premium: the same ElevenLabs voices, once per quality, so the picker can
    #: switch quality and keep who is speaking. Offered greyed out, with the reason, once the
    #: month's allowance is nearly gone — a dub of a few minutes would not finish.
    natural = speak.natural_voices_for(language)
    if natural:
        left = await speak.eleven_left()
        spent = speak.ELEVEN_SPENT if left is not None and left < ELEVEN_FLOOR else None
        out += [
            VoiceOut(
                id=name,
                character=v.character,
                gender=v.gender,
                name=v.name,
                quality=quality.value,
                per_minute=int(VOICE_PER_MINUTE[quality]),
                unavailable=spent,
            )
            for quality, name, v in natural
        ]

    #: The creator's own voice, first in its own group: made in Lumina, it speaks every
    #: language the engine does, at Premium quality and price.
    made = channels.clone_of(channel)
    if made is not None:
        out.insert(
            0,
            VoiceOut(
                id=channels.clone_name(channel) or "",
                character="Your voice",
                name=str(made.get("name") or "My voice"),
                mine=True,
                quality=Quality.PREMIUM.value,
                per_minute=int(VOICE_PER_MINUTE[Quality.PREMIUM]),
            ),
        )
    elif channel.voice_profile_asset_id is not None:
        out.append(
            VoiceOut(
                id="mine",
                character="Your voice",
                mine=True,
                unavailable="Recorded, not made yet — finish it in Your voice",
            )
        )

    #: The voice trained from the creator's own recordings (#65), first among their own.
    chosen = channels.trained_name(channel) if language == channels.TRAINED_IN else None
    if chosen:
        out.insert(
            0,
            VoiceOut(
                id=chosen,
                character="Trained on your recordings",
                name="My Burmese voice",
                mine=True,
                quality=Quality.PREMIUM.value,
                per_minute=int(VOICE_PER_MINUTE[Quality.PREMIUM]),
                unavailable=None
                if house.HouseVoice().ready()
                else "Lumina's voices are not set up here",
            ),
        )
        made_first = 1
    else:
        made_first = 0
    #: Our trained voices, after the creator's own: in a group of their own, Lumina's voices.
    #: Listed while their server is down, with the reason, as above.
    trained = await channels.house_speakers(session, channel, language)
    running = house.HouseVoice().ready()
    at = (1 if made is not None else 0) + made_first
    out[at:at] = [
        VoiceOut(
            id=house.name_of(v),
            character=v.note or "Native speaker",
            gender=v.gender,
            name=v.name,
            house=True,
            quality=Quality.PREMIUM.value,
            per_minute=int(VOICE_PER_MINUTE[Quality.PREMIUM]),
            unavailable=None if running else "Lumina's voices are not set up here",
        )
        for v in trained
    ]
    return out


@router.get("/voices/{voice_id}/sample")
async def voice_sample(voice_id: str, language: str) -> Response:
    """A few seconds of this voice reading this language, as playable audio.

    Cached in memory and keyed by both, because a creator auditioning six voices clicks
    through them repeatedly and comparing two means playing each more than once. The
    generated bytes are identical every time for a given pair, so re-synthesizing is money
    spent to produce a file we already had.

    The sentence comes from the language pack, not from here — a preview that reads English
    to someone choosing a Burmese voice previews nothing they are about to hear.

    Unauthenticated, like `/assets`, so it can be a plain `<audio src>` — a fetch with an
    Authorization header cannot be one, and playing six voices through blob URLs to protect a
    fixed sentence read by a stock voice protects nothing. It is not an open tap on a paid
    API either: the only inputs are a voice from the pack's list and a language that has a
    pack, so the whole space is a few dozen files and every one of them is cached after the
    first request.
    """
    offered = {v.id for v in speak.voices_for(language)} | {
        name for _quality, name, _voice in speak.natural_voices_for(language)
    }
    if voice_id not in offered:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no voice {voice_id!r} for {language}")

    key = (voice_id, language)
    cached = _SAMPLES.get(key)
    if cached is None:
        try:
            pcm = await speak.say(speak.sample_text(language), language=language, voice=voice_id)
        except speak.NoVoiceError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
        cached = _SAMPLES[key] = speak.wav(pcm)

    #: Long and immutable: a voice reading a fixed sentence does not change, so the browser
    #: should never ask twice.
    return Response(
        cached,
        media_type="audio/wav",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )


#: Credits below which the natural voices are shown as unavailable: about three minutes of
#: Burmese speech, measured at roughly 310 credits a minute.
ELEVEN_FLOOR = 1_000

#: Rendered previews, keyed by (voice, language). Bounded by the pack list times the voice
#: list — a few dozen short WAVs — so it needs no eviction.
_SAMPLES: dict[tuple[str, str], bytes] = {}


@router.get("/text-styles", response_model=list[TextStyleOut])
async def text_styles() -> list[TextStyleOut]:
    """The looks a text layer can take, with the CSS the renderer uses — so the editor's preview
    is drawn with the same rules as the export rather than a copy that drifts."""
    return [
        TextStyleOut(
            id=key,
            name=name,
            css=css,
            defaults=StyleDefaults(
                **captions_mod.style_defaults(css),
                highlight=captions_mod.highlight_colour(key),
            ),
        )
        for key, (name, css) in captions_mod.LAYER_STYLES.items()
    ]


@router.get("/languages", response_model=list[LanguageOut])
async def languages() -> list[LanguageOut]:
    """What Lumina can hear, and what it can write.

    Two different answers, and conflating them is what made Subtitle look broken: the server
    can *render* English captions perfectly while being unable to *listen* to anything at all,
    because no speech engine is configured. A picker that shows one list cannot say that, so
    both flags are sent and the screen tells the creator to attach their subtitle file.

    Ordered with the common answers first — what creators shoot in, what they subtitle into —
    rather than alphabetically, so the usual choice is near the top of a list that is going to
    keep growing. Every language is offered on both sides regardless: the ordering is a guess
    about the audience, not a restriction on it.
    """
    return [
        LanguageOut(
            code=pack.code,
            name=pack.endonym,
            english=pack.english_name,
            # Asked per language, because it differs per language on the same server: a box
            # with a Groq key reads English and cannot read Burmese.
            can_listen=transcribe_mod.can_hear(pack.code),
            can_render=fonts.installed(pack.code),
            line_height=pack.typography.line_height,
            cps=pack.typography.cps,
            ink_shift=pack.typography.ink_shift,
            serif_ink_shift=pack.typography.serif_ink_shift,
            common_source=pack.code in COMMON_SOURCES,
            common_target=pack.code in COMMON_TARGETS,
            can_speak=speak.can_speak(pack.code),
        )
        for pack in packs()
    ]
