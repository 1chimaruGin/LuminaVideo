"""Projects, plans and scenes.

Thin: validate, delegate, return. Everything that decides anything lives in a stage or a
service — a route handler that contains business logic is a handler that cannot be run by a
worker, and every one of these operations is also reachable from the queue.
"""

from __future__ import annotations

import asyncio
import copy
import tempfile
import uuid
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import structlog
from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumina.api.deps import CurrentChannel, CurrentUser, Session, owned_project
from lumina.api.routers import voice as voice_router
from lumina.api.routers.assets import attachment
from lumina.api.schemas import (
    BlursIn,
    CaptionAlsoOut,
    CaptionCover,
    CaptionCoverIn,
    CaptionCoverOut,
    CaptionLayoutOut,
    CaptionLineOut,
    CaptionsShownIn,
    CastOut,
    CastPlanOut,
    ClipIn,
    DubAudio,
    FramingIn,
    LanguageOut,
    LinesIn,
    LinesOut,
    Moment,
    MomentsIn,
    MotionIn,
    NewClip,
    NewProject,
    PictureIn,
    PictureOut,
    PlanOut,
    ProjectOut,
    ProjectRename,
    RecipeOut,
    SceneOut,
    SequenceIn,
    SequenceOut,
    StyleDefaults,
    TextsIn,
    TextStyleOut,
    TracksIn,
    VideoOut,
    VoiceOut,
    VoicePriceOut,
)
from lumina.db.models import (
    Asset,
    Channel,
    Job,
    LedgerEntry,
    LibraryItem,
    Plan,
    Project,
    Render,
    Scene,
)
from lumina.db.models import Plan as PlanRowModel
from lumina.domain import sequence as edit
from lumina.domain import voice as voice_names
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage, stages_for
from lumina.domain.money import Cents
from lumina.domain.plan import (
    JOINS,
    KEEPS_WHOLE_SOURCE,
    NEEDS_SOURCE,
    PLAYS_EDIT,
    SWITCHABLE_LANES,
    TIMED_BY_NARRATION,
    VOICE_EDITABLE,
    VOICED_ON_REQUEST,
    WRITES_OVER_SOURCE,
    Recipe,
    SceneState,
)
from lumina.domain.voice import Quality, quality_of
from lumina.execution import dubtrack, speak, stages, subtitles, timing
from lumina.execution import transcribe as transcribe_mod
from lumina.execution.compose import captions as captions_mod
from lumina.execution.compose import ffmpeg, fonts
from lumina.execution.lines import Segment
from lumina.execution.providers.enabled import enabled
from lumina.execution.router import Router
from lumina.execution.transcribe import AUTO
from lumina.intelligence import footage, pricing, recap, translate
from lumina.intelligence.languages import (
    COMMON_SOURCES,
    COMMON_TARGETS,
    UnsupportedLanguageError,
    detect,
    detect_all,
    get_pack,
    packs,
    split_sentences,
    supported,
)
from lumina.intelligence.moments import said
from lumina.intelligence.pricing import (
    VOICE_PER_MINUTE,
    price_plan,
    voice_at_draft,
    voice_price,
)
from lumina.queue import Queue
from lumina.state import retention
from lumina.state.assets import AssetStore
from lumina.state.ledger import Ledger

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])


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
        select(Project, opening.c.poster, Asset.duration_ms, done.c.shapes, done.c.at, edited)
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
            }
        )
        for project, poster, seconds, shapes, at, edited_at in rows.all()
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
            stages=[s.value for s in stages_for(r.value)],
            needs_source=r in NEEDS_SOURCE,
        )
        for r in Recipe
    ]


@router.get("/voices", response_model=list[VoiceOut])
async def voices(language: str, channel: CurrentChannel) -> list[VoiceOut]:
    """The voices a dub can be spoken in, for one target language.

    The creator's own recorded voice is listed alongside the engine's, and listed even when
    it cannot be used — with the reason attached. Hiding it would be the wrong kindness:
    someone who has recorded sixty seconds of themselves for this product will go looking for
    it, and "not offered" reads as a bug where "needs a voice-cloning engine" reads as a
    fact.
    """
    basic = int(VOICE_PER_MINUTE[Quality.BASIC])
    out = [
        VoiceOut(id=v.id, character=v.character, gender=v.gender, per_minute=basic)
        for v in speak.voices_for(language)
    ]
    #: Standard and Premium: the same ElevenLabs voices, once per quality, so the picker can
    #: switch quality and keep who is speaking. Offered greyed out, with the reason, once the
    #: month's allowance is nearly gone — a dub of a few minutes would not finish.
    natural = speak.eleven_voices_for(language)
    if natural:
        left = await speak.eleven_left()
        spent = speak.ELEVEN_SPENT if left is not None and left < ELEVEN_FLOOR else None
        for quality in (Quality.STANDARD, Quality.PREMIUM):
            out += [
                VoiceOut(
                    id=voice_names.named(v.id, quality),
                    character=v.character,
                    gender=v.gender,
                    name=v.name,
                    quality=quality.value,
                    per_minute=int(VOICE_PER_MINUTE[quality]),
                    unavailable=spent,
                )
                for v in natural
            ]

    #: The creator's own voice, first in its own group: made in Lumina, it speaks every
    #: language the engine does, at Premium quality and price.
    made = voice_router.clone_of(channel)
    if made is not None:
        out.insert(
            0,
            VoiceOut(
                id=voice_router.clone_name(channel) or "",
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
        voice_names.named(v.id, q)
        for v in speak.eleven_voices_for(language)
        for q in (Quality.STANDARD, Quality.PREMIUM)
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


async def _next_name(session: AsyncSession, channel_id: uuid.UUID) -> str:
    """The day and minute it was made — "1016-0056" — numbered "1016-0056(1)" when taken.

    The day alone ("1016") was the name once, but every video added that day shared it
    and was told apart only by "(1)", "(2)"; the minute makes the name say which one it is.
    """
    base = datetime.now().astimezone().strftime("%m%d-%H%M")
    taken = set(
        await session.scalars(
            select(Project.title).where(
                Project.channel_id == channel_id, Project.title.startswith(base)
            )
        )
    )
    if base not in taken:
        return base
    n = 1
    while f"{base}({n})" in taken:
        n += 1
    return f"{base}({n})"


@router.post("", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: NewProject, session: Session, user: CurrentUser, channel: CurrentChannel
) -> PlanOut:
    """Start a project and plan it in one step.

    Planning runs inline rather than through the queue because the user is waiting on this
    specific answer — it is the Recipe screen's whole content. Generation, which takes
    minutes, is what goes on the queue.

    The lanes that start from a file plan from its transcript rather than from the brief.
    Without that, "subtitle this video" would be planned as though the brief were the script,
    and the captions would be a summary of the video instead of what was said in it.
    """
    try:
        recipe = Recipe(body.recipe)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"unknown recipe {body.recipe}") from None

    #: Narrate takes a *list* of pictures, so either field satisfies it. Checking only the
    #: singular one refused a project that had supplied thirty images and no `source_asset_id`.
    #: Narrate is the exception: with no footage its lines go on a styled background, so a
    #: creator with a script and nothing filmed still gets a video.
    if (
        recipe in NEEDS_SOURCE
        and recipe is not Recipe.NARRATE
        and body.source_asset_id is None
        and not body.source_asset_ids
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{recipe.value} works on a file you upload; POST it to /uploads first",
        )

    # Both languages must have a pack before anything is stored: the target picks the
    # typography and the font, and a project planned into a language nothing can render is a
    # project that fails at the last stage, after the creator has paid for it.
    #: "Work it out from the audio" is a legal answer for what was *spoken* and for nothing
    #: else: there is no pack for it by design, because a file may be in two languages and the
    #: answer comes back in the transcript rather than being chosen here. What comes *out* is
    #: always a decision, so the target is still required to name a real language.
    for code in (body.language, None if body.source_language == AUTO else body.source_language):
        if code is None:
            continue
        try:
            get_pack(code)
        except UnsupportedLanguageError:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"no language pack for {code!r} yet — Lumina speaks {', '.join(supported())}",
            ) from None

    #: A video that was added rather than written is named by when it was made — the day and
    #: minute, "1016-0056", then "1016-0056(1)" — not after its first line of speech. A transcript's
    #: opening words are rarely what anyone calls their video, and on a translation they are
    #: in a language the creator may not read. The creator renames it from the header.
    numbered = recipe in NEEDS_SOURCE and not body.title
    project = Project(
        channel_id=channel.id,
        title=(body.title or (await _next_name(session, channel.id) if numbered else body.brief))[
            :80
        ],
        recipe=recipe.value,
        language=body.language,
        # Stored only when it says something: "the same as the target" and "not answered" are
        # the same fact, and keeping one representation of it means nothing downstream has to
        # compare two strings to find out whether this is a translation.
        source_language=(body.source_language if body.source_language != body.language else None),
        source_asset_id=body.source_asset_id,
        transcript_asset_id=body.transcript_asset_id,
        #: Only meaningful on a lane that speaks. Kept as given rather than validated against
        #: the voice list here: the list is per language, the language is on this same row,
        #: and a voice that has gone away is caught where it is used rather than at creation.
        voice_id=body.voice_id,
        #: A clip is cut out of a long video to be posted as a short, so it starts vertical.
        #: Every other lane starts in the shape it was filmed in.
        edit_shape="9:16" if recipe is Recipe.CLIP_LONG_VIDEO else None,
    )
    session.add(project)
    await session.flush()

    ctx = stages.Ctx(
        session=session,
        router=Router(providers=enabled()),
        assets=AssetStore(session),
        ledger=Ledger(session),
    )

    #: Narrate's brief *is* the script, so it is split here rather than written by a model.
    #:
    #: Deliberately not sent to the planner. Asked to break a script into beats, a model also
    #: improves it — reorders a clause, tightens a phrase, corrects what it takes for a
    #: mistake — and on this lane the words belong to the creator. Splitting is arithmetic;
    #: rewriting is a decision nobody asked for.
    written: list[str] = []
    grown: list[int] = []
    if recipe is Recipe.NARRATE:
        #: The language is read off the script rather than asked for. Burmese is Burmese by
        #: codepoint, and the creator answered the question by typing.
        project.language = detect(body.brief) or body.language

        pack = get_pack(project.language)
        written = split_sentences(body.brief, pack)
        if not written:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "there is no script to narrate")

        #: Fill the script out if it will not reach the length that was asked for.
        #:
        #: Length targets are a real constraint — they decide whether a video is a Short or
        #: carries a mid-roll — and a script a minute short of one is a video that misses it.
        #: The model is asked for another example or the next turn in the story, never for the
        #: same thing at greater length, and it reports which lines it added so they can be
        #: cut. Below eight seconds short, leave it alone: nobody notices, and a model asked
        #: for one more sentence writes filler.
        #:
        #: Only for a length the creator asked for. The Narrate form asks for none — it says
        #: "read word for word" — and the schema's one-minute default turned a four-line
        #: script into fifteen, eleven of them written by a model.
        spoken_ms = sum(pack.caption_duration_ms(line) for line in written)
        short_by = body.target_ms - spoken_ms
        if "target_ms" in body.model_fields_set and short_by > 8_000:
            written, added = await translate.expand(
                written, language=project.language, needed_seconds=round(short_by / 1000)
            )
            grown = sorted(added)

    source = Source(brief=body.brief, target_ms=body.target_ms, lines=written)
    picture: uuid.UUID | None = None
    #: What this creation costs, taken only once it has worked — see `pricing`. Checked against
    #: the balance before any of the work starts, so a short balance is refused, not half-used.
    bill: list[tuple[Cents, str]] = []
    #: Recap's watching, held out of the bill until it is known to have happened.
    watching: Cents | None = None
    if recipe is Recipe.NARRATE:
        bill.append((pricing.WRITE_SCRIPT, "write script"))

    if recipe is Recipe.NARRATE:
        await _afford(session, user.id, pricing.WRITE_SCRIPT)

    transcript: Asset | None = None
    if body.transcript_asset_id is not None:
        transcript = await session.get(Asset, body.transcript_asset_id)
        if transcript is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such subtitle file")
        if transcript.kind != AssetKind.TEXT.value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "that is not a subtitle file. Attach an .srt, a .vtt, or a plain text script.",
            )
        if recipe not in NEEDS_SOURCE:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"{recipe.value} writes its own script, so there is nothing to read a "
                "subtitle file against. Subtitle and Clip take one.",
            )

    #: The picture pool for a narrated video, in the order it was given.
    #:
    #: `source_asset_id` stays the single-file field every other lane uses; this is the list
    #: that makes a *sequence* possible. A lane that changes visual every few seconds cannot
    #: express itself through one foreign key.
    pool: list[Asset] = []
    if recipe is Recipe.NARRATE and body.source_asset_ids:
        for asset_id in body.source_asset_ids:
            found = await session.get(Asset, asset_id)
            if found is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"no such upload {asset_id}")
            if found.kind not in (AssetKind.IMAGE.value, AssetKind.VIDEO.value):
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    "Narrate shows pictures and clips. That file is neither.",
                )
            pool.append(found)
        project.source_asset_id = pool[0].id

    if body.source_asset_id is not None:
        asset = await session.get(Asset, body.source_asset_id)
        if asset is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such upload")

        if recipe is Recipe.NARRATE:
            #: A bed, not a subject. Narrate needs a file and must never listen to it.
            #:
            #: Putting it in NEEDS_SOURCE alone sent it down the transcribing path with every
            #: other source lane, so uploading footage to narrate over *replaced the creator's
            #: script with the footage's own transcript* — 58 lines of someone else's video,
            #: under a heading saying "the script so far". There is nothing to hear here: the
            #: speech is the output, and the words are already in the box.
            source = _as_bed(body, project, asset, source)
        elif recipe in NEEDS_SOURCE:
            length = asset.duration_ms or 0
            #: A subtitle file is read, not listened to.
            if transcript is None:
                bill.append((pricing.listen_price(length), "listen"))
            if recipe is Recipe.CLIP_LONG_VIDEO:
                bill.append((pricing.FIND_MOMENTS, "find moments"))
            if recipe in WRITES_OVER_SOURCE:
                bill.append((pricing.recap_price(length), "write recap"))
                if body.look == "watch":
                    #: Refused rather than quietly looked at in stills: the creator chose,
                    #: and would be charged for, something this server cannot do.
                    if not recap.can_watch():
                        raise HTTPException(
                            status.HTTP_400_BAD_REQUEST,
                            "Watching the video needs Gemini, and it is not set up on this "
                            "server. Choose stills instead.",
                        )
                    #: Afforded now, charged after — only if the video was really watched.
                    watching = pricing.recap_watch_price(length)
            #: Translation is charged after, on what was actually translated; the estimate
            #: here is its most, so the check is never short. A recap is written in its own
            #: language rather than translated into it.
            translating = (
                bool(body.source_language)
                and body.source_language != body.language
                and recipe not in WRITES_OVER_SOURCE
            )
            await _afford(
                session,
                user.id,
                Cents(
                    sum(int(c) for c, _ in bill)
                    + (int(pricing.translate_price(length)) if translating else 0)
                    + (int(watching) if watching else 0)
                ),
            )
            source = await _from_source(ctx, body, project, asset, transcript)
            if watching and source.watched:
                bill.append((watching, "watch video"))
            if recipe in WRITES_OVER_SOURCE:
                #: Not a translation, though the video may be in another language: the recap
                #: is *written* in the project's language, so its `script_line` is what is
                #: spoken and burnt on, and the editor edits it as it edits an untranslated
                #: dub. Left set, the lines were translated again from what they already were.
                project.source_language = None
                #: Every line is ours, and the editor marks them so.
                grown = list(range(len(source.lines)))
                #: The original sound is off until the creator asks for it under the voice:
                #: a recap talks over nearly all of the video, and dialogue under commentary
                #: is two people speaking at once.
                project.dub_audio = {"original": "off"}
        elif asset.kind == AssetKind.IMAGE.value:
            # A picture to build the video out of. The script still comes from what was typed
            # — the image is the *subject*, not the words — and composition already knows how
            # to animate a still, so this needs nothing new downstream.
            picture = asset.id
        else:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"{recipe.value} builds a video from words and pictures, not from footage. "
                "Try Clip or Subtitle for a video you already have.",
            )

    out = await stages.plan(
        ctx,
        {
            "project_id": str(project.id),
            "brief": source.brief,
            "recipe": recipe.value,
            "language": body.language,
            #: A name the creator typed is theirs. The plan writes one for projects that have
            #: none, and it must not overrule one that does.
            "keep_title": bool(body.title) or numbered,
            "target_ms": source.target_ms,
            #: Subtitling's lines come from the file or the speech engine and are
            #: authoritative — see planner.plan. Every other lane writes its own.
            "lines": source.lines or None,
            #: Which of those lines the model wrote, so the editor can mark them. An
            #: expansion the creator cannot tell apart from their own writing is a tool
            #: quietly changing what they meant to say.
            "written_by_us": grown,
        },
    )
    #: Pictures onto beats, now that both exist. After planning because the beats are what
    #: they attach to; before returning because the Recipe screen shows the storyboard.
    if recipe is Recipe.NARRATE:
        await _lay_pictures(session, ctx.assets, uuid.UUID(out["plan_id"]), pool)

    translated_ms = await _translate_plan(session, project, channel, uuid.UUID(out["plan_id"]))
    if translated_ms:
        bill.append((pricing.translate_price(translated_ms), "translate"))

    if picture is not None:
        # Every scene shows it. One picture with motion, narration and captions over it is
        # what "make a video from this image" means in every tool that offers it — and it
        # means the draft has nothing to generate, so it costs nothing.
        planned = list(
            await session.scalars(
                select(Scene)
                .where(Scene.plan_id == uuid.UUID(out["plan_id"]))
                .order_by(Scene.index)
            )
        )
        for scene in planned:
            scene.preview_asset_id = picture
            scene.state = SceneState.PREVIEW_READY.value

    await _place_windows(session, uuid.UUID(out["plan_id"]), source)

    if source.moments and project.source_asset_id is not None:
        #: Clip, as first cut: the chosen moments are the project's edit — the same sequence
        #: Subtitle and Dub are trimmed with, so the clip is edited the same way and rendered
        #: through the same path, every line captioned where it lands in it.
        project.sequence = _moment_edit(source.moments, project.source_asset_id)

    ledger = Ledger(session)
    for amount, reason in bill:
        await ledger.charge(user.id, amount, reason)

    await session.commit()
    return await _plan(session, uuid.UUID(out["plan_id"]))


async def _afford(session: Any, user_id: uuid.UUID, amount: Cents) -> None:
    """Refuse, with the numbers, before work the balance cannot pay for."""
    if int(amount) <= 0:
        return
    available, _, _ = await Ledger(session).balance(user_id)
    if amount > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits for this video",
                "needed": int(amount),
                "available": int(available),
                "short_by": int(amount) - int(available),
            },
        )


async def _translate_plan(
    session: Session, project: Project, channel: Channel, plan_id: uuid.UUID
) -> int:
    """Write the target-language track onto a fresh plan's scenes, when it is a translation.

    Returns how much was translated, in milliseconds of lines — what translation is charged on.
    """
    translated = 0
    # The target track, once the scenes exist to hang it on. After planning rather than before
    # so the transcript survives in `script_line`, and written into `translations` — the same
    # place `POST /projects/{id}/tracks/{lang}` writes, so a track added later and one made
    # here are indistinguishable to everything downstream.
    if project.source_language and project.source_language != project.language:
        planned = list(
            await session.scalars(
                select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index)
            )
        )
        # What each line is actually in. Asked per line rather than once for the file because
        # `auto` exists precisely for the file that changes language part way through — a
        # Japanese video with an English song over it is two languages, and translating the
        # song as though it were Japanese is how it comes out as nonsense.
        #: Lines that already carry the target track — carried over from the cut before a
        #: re-cut — are not translated again.
        planned = [s for s in planned if not s.translations.get(project.language)]
        told = project.source_language
        spoken_in = (
            [code or told for code in detect_all(s.script_line for s in planned)]
            if told == AUTO
            else [told] * len(planned)
        )
        if planned and told == AUTO:
            # Record what was heard, so everything downstream has a real language to work
            # with. The commonest wins: it drives the font and the "Original" label, both of
            # which need one answer even when the audio had several.
            heard = [code for code in spoken_in if code]
            project.source_language = max(set(heard), key=heard.count) if heard else None

        # One call per source language, so a mixed file is several small translations rather
        # than one that has been lied to about what it is reading.
        for code in sorted({c for c in spoken_in if c and c != project.language}):
            batch = [s for s, c in zip(planned, spoken_in, strict=True) if c == code]
            try:
                done = await translate.translate_segments(
                    [
                        Segment(text=s.script_line, start_ms=0, duration_ms=s.duration_ms)
                        for s in batch
                    ],
                    source=code,
                    target=project.language,
                    keep=_glossary_of(channel),
                    names=_names_of(channel, project.language),
                )
            except translate.TranslationUnavailableError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
            for scene, line in zip(batch, done, strict=True):
                # Reassignment, not mutation: SQLAlchemy does not track in-place edits to a
                # JSONB dict, so updating the mapping in place would write nothing.
                scene.translations = {**scene.translations, project.language: line.text}
                translated += scene.duration_ms
    return translated


async def _place_windows(session: Session, plan_id: uuid.UUID, source: Source) -> None:
    """Point each scene at its place in the source footage, and keep a clip's moments."""
    if source.moments:
        row = await session.get(PlanRowModel, plan_id)
        if row is not None:
            # Reassignment, not mutation: SQLAlchemy does not track in-place edits to a JSONB
            # dict, so appending to it would update the object and write nothing.
            row.content = {**row.content, "moments": source.moments}

    if source.windows:
        # Point each scene at its place in the source, and take its length from there too.
        # Zipped rather than indexed by position: the planner may return fewer scenes than
        # there were lines, and a mismatch would cut the wrong part of the video rather than
        # fail loudly.
        planned = list(
            await session.scalars(
                select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index)
            )
        )
        # `strict` on purpose. These pair a line with the moment it was said, and a length
        # mismatch means they have come apart — which is exactly what happened when the
        # planner re-derived the cue boundaries: eleven scenes for twelve cues, and every
        # caption after the merge drawn at the wrong moment. Truncating silently is the one
        # behaviour that cannot be allowed here.
        if len(planned) != len(source.windows):
            log.error("plan.lines_mismatch", planned=len(planned), lines=len(source.windows))
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                "The lines came back out of step with the video. Try again.",
            )
        heard = source.words if len(source.words) == len(planned) else [[] for _ in planned]
        for scene, (at, length), words in zip(planned, source.windows, heard, strict=True):
            scene.source_start_ms = at
            scene.duration_ms = max(1, length)
            scene.words = words


@dataclass(frozen=True, slots=True)
class Source:
    """What an uploaded file turned out to be worth planning from."""

    brief: str
    target_ms: int
    #: Only the Clip lane finds these; every other recipe writes its scenes rather than
    #: ranking them, so there is nothing to carry.
    moments: list[dict[str, Any]] = field(default_factory=list)
    #: The lines exactly as they were transcribed or read, for the lanes where the line
    #: boundaries are given rather than authored. Empty when the planner is free to write.
    lines: list[str] = field(default_factory=list)
    #: Where each planned scene sits inside the source video: (start, duration), in order.
    #: Empty for the lanes that generate their frames — those have no source to point into.
    #:
    #: The duration travels with it because for a transcribed lane it is measured, not chosen.
    #: Letting the planner set it from reading speed produced a two-second subtitle track for
    #: an eight-second video: correct arithmetic, wrong question.
    windows: list[tuple[int, int]] = field(default_factory=list)
    #: Each window's words as they were heard — `[text, start_ms, end_ms]` — parallel to
    #: `windows`, or empty when the lines were not heard word by word. See `Scene.words`.
    words: list[list[list[Any]]] = field(default_factory=list)
    #: Recap: whether a model actually watched the video. Charged on this, not on the choice:
    #: a watch that failed fell back to stills, and the creator did not get what it costs.
    watched: bool = False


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


def _as_bed(body: NewProject, project: Project, asset: Asset, source: Source) -> Source:
    """Accept footage to run underneath a narration, without listening to a second of it.

    The only questions worth asking of a bed are whether it has a picture at all — an audio
    file loops into a video with no image — and how long it is, which decides nothing here
    because the script sets the length.
    """
    if asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
        what = "an image" if asset.kind == AssetKind.IMAGE.value else "a sound file"
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"That is {what}. Narrate plays footage under your script, so it needs a video.",
        )
    return source


#: The backgrounds a narration without footage is set on. Shipped with the code, stored as
#: ordinary image assets on first use — content-addressed, so every project shares four rows.
BACKGROUNDS = ("night", "dusk", "aurora", "ember")
_BACKGROUND_DIR = Path(ffmpeg.__file__).parent / "backgrounds"


async def _backgrounds(store: AssetStore) -> list[Asset]:
    out = []
    for name in BACKGROUNDS:
        data = await asyncio.to_thread((_BACKGROUND_DIR / f"{name}.jpg").read_bytes)
        out.append(
            await store.put_bytes(
                data, kind=AssetKind.IMAGE, mime="image/jpeg", width=1080, height=1920
            )
        )
    return out


async def _stills(store: AssetStore, pool: list[Asset]) -> list[bytes]:
    """One small JPEG per picture or clip, for the matcher to look at."""

    async def one(asset: Asset) -> bytes:
        with tempfile.TemporaryDirectory(prefix="lumina-still-") as tmp:
            src = Path(tmp) / "source"
            await store.save_to(asset.id, src)
            at = min(1_000, (asset.duration_ms or 0) // 2) if asset.kind == "video" else 0
            out = await ffmpeg.thumbnail(src, Path(tmp) / "still.jpg", at_ms=at)
            return await asyncio.to_thread(out.read_bytes)

    return list(await asyncio.gather(*(one(a) for a in pool)))


async def _lay_pictures(
    session: Session, store: AssetStore, plan_id: uuid.UUID, pool: list[Asset]
) -> int:
    """Give every line of a narration a picture.

    Matched, not dealt in order: the model is shown a still of each picture and the script,
    and says which suits which line (`intelligence/footage.py`). Laid in upload order, the
    beach landed under the line about the city. Without footage, every line goes on one
    background and the other three are offered in the picker.

    The pool is kept on the plan, so the editor can offer exactly these pictures when the
    creator wants a different one under a line.
    """
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == plan_id).order_by(Scene.index))
    )
    if not scenes:
        return 0
    if pool:
        try:
            stills = await _stills(store, pool)
            picks = await footage.match([s.script_line for s in scenes], stills)
        except Exception as exc:  # a still that will not decode must not lose the project
            log.warning("narrate.match_skipped", error=str(exc)[:200])
            picks = footage.in_order(len(scenes), len(pool))
    else:
        pool = await _backgrounds(store)
        picks = [0] * len(scenes)
    for scene, i in zip(scenes, picks, strict=True):
        scene.preview_asset_id = pool[i].id
        scene.state = SceneState.PREVIEW_READY.value
    row = await session.get(PlanRowModel, plan_id)
    if row is not None:
        row.content = {**row.content, "pictures": [str(a.id) for a in pool]}
    await session.flush()
    return len(scenes)


async def _from_source(
    ctx: stages.Ctx,
    body: NewProject,
    project: Project,
    asset: Asset,
    transcript: Asset | None = None,
) -> Source:
    """Turn an uploaded file into the brief its recipe should be planned from.

    Runs inline for the same reason planning does: the Recipe screen cannot say "18 subtitle
    lines from your 47-second clip" until the file has actually been listened to. It is one
    transcription, not a render, so the wait is seconds rather than minutes.

    Returns the text to plan from and the target length, which for these lanes is measured
    rather than chosen — a subtitle track is exactly as long as the video is.
    """
    # Both of these lanes cut and caption *frames*, so the source has to have some.
    #
    # Checked here rather than left to fail later, because it does not fail later: cutting an
    # audio-only file succeeds and produces a 0x0 MP4 — a video with no picture, delivered to
    # someone who cannot post it. A still is refused for the same reason from the other
    # direction: nothing to transcribe, no moments to rank.
    if asset.kind != AssetKind.VIDEO.value or not (asset.width and asset.height):
        what = "an image" if asset.kind == AssetKind.IMAGE.value else "a sound file"
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"That is {what}. Subtitles and Clip need a video — something with a picture in it.",
        )

    duration = asset.duration_ms or 0
    #: What was said, in the language it was said in. Distinct from `project.language`, which
    #: is what the captions come out as — the same for most projects, different for a
    #: translation, and they drive different halves of the pipeline.
    spoken = project.source_language or project.language
    project.heard_in = spoken

    try:
        heard = await stages.transcribe(
            ctx,
            {
                "asset_id": str(asset.id),
                "duration_ms": duration,
                "language": spoken,
                "transcript_asset_id": str(transcript.id) if transcript else None,
            },
        )
    except subtitles.UnreadableSubtitlesError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    lines = heard["lines"]
    if Recipe(project.recipe) in WRITES_OVER_SOURCE:
        #: Before the "no speech" refusal: a recap is about what happens, and a video with no
        #: one talking in it — a match, a nature film — still has a story to tell.
        return await _recap_of(
            ctx, project, asset, lines, duration, spoken, body.narrator, body.look
        )
    if not any(str(line["text"]).strip() for line in lines):
        # Refused, not worked around. Both of these lanes are *about* what was said, so a plan
        # made without it is not a worse plan — it is a different, meaningless one. The three
        # reasons need different answers, so they get different messages.
        if transcript:
            detail = "that subtitle file has no lines in it."
        elif heard.get("engine") != "even-split":
            detail = "I could not hear any speech in that video, so there is nothing to caption."
        else:
            detail = (
                "Reading speech from a video needs a speech-to-text engine, and none is set "
                "up on this server. Attach the video's subtitle file (.srt or .vtt) or its "
                "script instead, and I will use that."
            )
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)

    # Deliberately *not* translated here. A scene's own `script_line` is the source language
    # — `stages.line_for` says so and every renderer relies on it — so translating before
    # planning stored Burmese where English belonged and threw the English away.
    #
    # Keeping it has a second, larger benefit: the creator sees what was actually heard before
    # anything is translated from it. A mishearing caught at that point costs one edit; the
    # same mishearing translated first is a fluent Burmese sentence about the wrong thing,
    # which nobody reviewing the Burmese can detect.

    if Recipe(project.recipe) is not Recipe.CLIP_LONG_VIDEO:
        # Subtitles: every line, in order, for exactly as long as the video runs.
        return Source(
            brief=" ".join(str(line["text"]) for line in lines),
            target_ms=duration or body.target_ms,
            lines=[str(line["text"]) for line in lines],
            windows=[(int(x["start_ms"]), int(x["duration_ms"])) for x in lines],
            words=[list(x.get("words") or []) for x in lines],
        )

    # Clip: the whole point is that most of the video is not worth posting. Ranking happens
    # before planning so the plan covers the moments that survived, not the transcript.
    target_ms = min(body.target_ms, duration or body.target_ms)
    found = await stages.analyze(
        ctx,
        {"lines": lines, "target_ms": target_ms, "language": spoken, "duration_ms": duration},
    )
    moments = found["moments"]
    if not moments:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "nothing in that video looked worth cutting out",
        )
    #: The clip as first cut: the best moments that fit the length asked for. The rest stay as
    #: candidates the creator can tick in on the Moments screen.
    chosen = _choose(moments, target_ms)
    for m in moments:
        m["chosen"] = int(m["start_ms"]) in chosen

    #: Every line said in or near a moment, with its own timing — as Subtitle plans every line.
    #: A moment is several lines, and each is captioned when it is said rather than its first
    #: line held over the whole moment. "Near": a moment trimmed outwards a little in the editor
    #: still has its captions. The rest of a long video is not planned, or translated.
    near = [
        (int(m["start_ms"]) - MOMENT_MARGIN_MS, int(m["end_ms"]) + MOMENT_MARGIN_MS)
        for m in moments
    ]
    kept = [
        x
        for x in lines
        if str(x["text"]).strip()
        and any(
            int(x["start_ms"]) < b and int(x["start_ms"]) + int(x["duration_ms"]) > a
            for a, b in near
        )
    ]
    # Kept on the project so the plan can carry them: the Moments screen shows the ranking,
    # and recomputing it later would give a different answer than the one the plan was cut on.
    return Source(
        brief=" ".join(str(m["line"]) for m in moments if m["chosen"]),
        target_ms=target_ms,
        moments=moments,
        #: Given, not written, as Subtitle's lines are: one scene per line. Handed over as a
        #: brief, the planner split it again — on full stops when offline, so Burmese moments
        #: (which end in "။") came back as one scene and the plan failed.
        lines=[str(x["text"]) for x in kept],
        windows=[(int(x["start_ms"]), int(x["duration_ms"])) for x in kept],
        words=[list(x.get("words") or []) for x in kept],
    )


async def _recap_of(
    ctx: stages.Ctx,
    project: Project,
    asset: Asset,
    lines: list[dict[str, Any]],
    duration: int,
    heard: str,
    narrator: recap.Narrator = "third",
    look: recap.Look = "frames",
) -> Source:
    """A recap told across the whole video, planned as a dub's lines are: one per window.

    The scenes tile the video end to end (`intelligence.recap.slots`), so the recap runs
    from its first second to its last; each sentence is a line with its own window, written in
    the project's language. The video is fetched only when a model will look at it.

    The channel's "Keep as-is" list goes in as it goes into a translation: a recap is written
    rather than translated, so without it the names saved in earlier episodes were spelled
    however the model guessed.
    """
    channel = await ctx.session.get(Channel, project.channel_id)
    keep = _glossary_of(channel) if channel else []
    names = _names_of(channel, project.language) if channel else {}
    looked: list[recap.Look | None] = []
    with tempfile.TemporaryDirectory(prefix="lumina-recap-") as tmp:
        source: Path | None = None
        if recap.writes():
            source = Path(tmp) / "source"
            await ctx.assets.save_to(asset.id, source)
        written = await recap.write(
            source,
            said(lines),
            duration_ms=duration,
            language=project.language,
            heard=heard,
            narrator=narrator,
            look=look,
            keep=keep,
            names=names,
            on_look=looked.append,
        )
    if not written:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "I could not find anything to say about that video. Try one that is longer, or "
            "that has speech in it.",
        )
    return Source(
        brief=" ".join(w.text for w in written),
        target_ms=duration,
        lines=[w.text for w in written],
        windows=[(w.start_ms, w.duration_ms) for w in written],
        watched="watch" in looked,
    )


#: How far around a moment its lines are planned, so trimming it outwards keeps its captions.
MOMENT_MARGIN_MS = 10_000


def _choose(moments: list[dict[str, Any]], target_ms: int) -> set[int]:
    """The best moments, by score, while they fit in the clip's length — at least one. By their
    starts, which no two moments share: they never overlap."""
    out: set[int] = set()
    total = 0
    for m in sorted(moments, key=lambda m: -int(m["score"])):
        length = int(m["end_ms"]) - int(m["start_ms"])
        if out and total + length > target_ms:
            continue
        out.add(int(m["start_ms"]))
        total += length
    return out


def _moment_edit(moments: list[dict[str, Any]], asset_id: uuid.UUID) -> dict[str, Any]:
    """The chosen moments as the project's edit: one clip each, in the order they were said."""
    picked = sorted((m for m in moments if m.get("chosen")), key=lambda m: int(m["start_ms"]))
    return {
        "clips": [
            {
                "id": f"m{i}",
                "asset_id": str(asset_id),
                "in_ms": int(m["start_ms"]),
                "out_ms": int(m["end_ms"]),
            }
            for i, m in enumerate(picked)
        ]
    }


async def _pictures(session: AsyncSession, ids: list[str]) -> list[PictureOut]:
    """A narration's pool, in order, each said to be a still or a clip."""
    if not ids:
        return []
    wanted = [uuid.UUID(x) for x in ids]
    kinds = {a.id: a.kind for a in await session.scalars(select(Asset).where(Asset.id.in_(wanted)))}
    return [
        PictureOut(id=i, is_clip=kinds[i] == AssetKind.VIDEO.value) for i in wanted if i in kinds
    ]


@router.put("/{project_id}/scenes/{scene_id}/picture", response_model=PlanOut)
async def choose_picture(
    project_id: uuid.UUID,
    scene_id: uuid.UUID,
    body: PictureIn,
    session: Session,
    channel: CurrentChannel,
) -> PlanOut:
    """Put a different one of the narration's pictures under one line.

    Only a picture from this plan's own pool: the creator's uploads, or the backgrounds a
    footage-free narration was given. Anything else would be someone else's asset by id.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id or project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    row = await session.get(PlanRowModel, project.current_plan_id)
    pool = {str(x) for x in ((row.content if row else {}).get("pictures") or [])}
    if str(body.asset_id) not in pool:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that picture is not one of this video's")
    scene = await session.get(Scene, scene_id)
    if scene is None or scene.plan_id != project.current_plan_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such line")
    scene.preview_asset_id = body.asset_id
    scene.state = SceneState.PREVIEW_READY.value
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.get("/{project_id}/plan", response_model=PlanOut)
async def get_plan(project_id: uuid.UUID, session: Session, user: CurrentUser) -> PlanOut:
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    return await _plan(session, project.current_plan_id)


@router.post("/{project_id}/draft", status_code=status.HTTP_202_ACCEPTED)
async def draft(project_id: uuid.UUID, session: Session, user: CurrentUser) -> dict[str, object]:
    """Queue the whole preview tier: a picture per scene, then narration.

    **Credits are reserved here, not in the worker.** That is invariant 4, and the reason it
    says "at plan approval, not at submit" is this exact endpoint: reserving inside `generate`
    let a user queue a hundred scenes against a balance covering ten, and discover it only
    when the jobs failed one by one with nothing on screen to explain why.

    Reserved per scene rather than as one lump, so a scene that fails refunds its own hold and
    leaves the others alone — the same principle as per-scene regeneration.

    The reservations, the scene transitions and the enqueues all commit together. That
    co-commit is the entire reason the queue lives in Postgres: a reserve without its job is
    money held against work that will never run.
    """
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    #: A story is drawn by "Draw it", which draws its cast first and its scenes from them.
    #: Drafted before that — or its waiting scenes drafted after — they were drawn from their
    #: words, and the cast never reached them.
    content = (await _plan_content(session, project.current_plan_id)) or {}
    if content.get("await_draw"):
        raise HTTPException(status.HTTP_409_CONFLICT, "press Draw it to draw this story")
    waiting = set((content.get("waiting") or {}).keys())

    scenes = [
        sc
        for sc in await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
        if str(sc.id) not in waiting
    ]
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "the plan has no scenes")

    # Only what this recipe actually runs. Subtitles never draws a frame and never narrates —
    # queueing those anyway would charge for work whose output is thrown away, and would
    # leave the storyboard waiting on jobs that have nothing to do.
    runs = stages_for(project.recipe)
    queue = Queue(session)
    ledger = Ledger(session)
    ids: list[uuid.UUID] = []

    if Stage.GENERATE in runs:
        # Only the scenes that still need a picture.
        #
        # Enqueuing is idempotent, so re-drafting returns the jobs that already ran — but the
        # reservation is not, and holding credits against a finished job leaks them: nothing
        # will ever discharge that hold, because the work is not going to run again. Drafting
        # twice used to cost the user the whole quote a second time, permanently.
        todo = [s for s in scenes if not (s.preview_asset_id or s.final_asset_id)]
        if not todo:
            await session.commit()
            return {
                "queued": 0,
                "job_ids": [],
                "stages": [s.value for s in runs],
                "note": "every scene already has a picture",
            }

        quote = await price_plan(
            session,
            enabled(),
            project.current_plan_id,
            project.language,
            project.recipe,
        )
        # Enqueued first, held second. Enqueuing is idempotent, so drafting a storyboard that
        # is still being drawn — the Studio opening on it, a second tab, a double tap — hands
        # back the jobs already running; holding again against those charged the same
        # storyboard twice. Only a job with no hold yet is priced and held.
        jobs = {
            scene.id: await queue.enqueue(
                Stage.GENERATE,
                {"scene_id": str(scene.id), "user_id": str(user.id)},
                project=project.id,
            )
            for scene in todo
        }
        held = await _held(session, list(jobs.values()))
        fresh = [s for s in todo if jobs[s.id] not in held]
        voice_job = await _voice_job(queue, project, runs)
        voice_due = voice_job is not None and voice_job not in await _held(session, [voice_job])
        # Priced for the whole plan, charged for what is actually being made — the scenes
        # still needing a picture, and the narration the draft will speak.
        priced = dict(quote.lines)
        wanted = Cents(
            sum(int(priced[s.id]) for s in fresh) + (int(quote.voice) if voice_due else 0)
        )
        available, _, _ = await ledger.balance(user.id)
        if wanted > available:
            # Refused before anything is queued, and the client is told the shortfall so it
            # can say "you need 12 more" rather than "something went wrong".
            raise HTTPException(
                status.HTTP_402_PAYMENT_REQUIRED,
                {
                    "message": "not enough credits to draft this",
                    "needed": int(wanted),
                    "available": int(available),
                    "short_by": int(wanted) - int(available),
                },
            )

        for scene in fresh:
            # Tied to the job, so `generate` finds this hold instead of taking a second one.
            await ledger.reserve(user.id, priced[scene.id], job_id=jobs[scene.id])
        ids.extend(jobs.values())

    #: Not a dub: its voice is generated when the creator asks, once the subtitles are final
    #: and a voice is picked. Here, at the start, it had neither and kept the original audio.
    if Stage.VOICE in runs and Recipe(project.recipe) not in VOICED_ON_REQUEST:
        #: Narration is priced by the minute of speech, held against the job that speaks it.
        spoken = voice_price(sum(s.duration_ms for s in scenes), project.voice_id)
        available, _, _ = await ledger.balance(user.id)
        if spoken > available:
            raise HTTPException(
                status.HTTP_402_PAYMENT_REQUIRED,
                {
                    "message": "not enough credits to narrate this",
                    "needed": int(spoken),
                    "available": int(available),
                    "short_by": int(spoken) - int(available),
                },
            )
        voice_job = await _voice_job(queue, project, runs)
        assert voice_job is not None
        if voice_job not in await _held(session, [voice_job]):
            await ledger.reserve(user.id, spoken, job_id=voice_job)
        ids.append(voice_job)

    await session.commit()
    return {
        "queued": len(ids),
        "job_ids": [str(i) for i in ids],
        "stages": [s.value for s in runs],
    }


async def _held(session: AsyncSession, job_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these jobs already have credits held (or spent) against them."""
    if not job_ids:
        return set()
    rows = await session.scalars(
        select(LedgerEntry.job_id).where(
            LedgerEntry.kind == "reserve", LedgerEntry.job_id.in_(job_ids)
        )
    )
    return {r for r in rows if r is not None}


async def _voice_job(queue: Queue, project: Project, runs: tuple[Stage, ...]) -> uuid.UUID | None:
    """The draft's narration job, for the lanes that speak at draft time — the same job on
    every call, since enqueuing is idempotent."""
    if Stage.VOICE not in runs or Recipe(project.recipe) in VOICED_ON_REQUEST:
        return None
    return await queue.enqueue(
        Stage.VOICE,
        {"plan_id": str(project.current_plan_id), "language": project.language},
        project=project.id,
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: uuid.UUID, session: Session, channel: CurrentChannel) -> None:
    """Throw a project away.

    The plans, scenes, renders and jobs go with it — they are cascades, and none of them mean
    anything without the project. The **ledger does not**: it is the record of what was
    charged, and a spend does not stop having happened because the thing it paid for was
    deleted. Those rows keep their entries and lose only their `job_id`.

    Which leaves one thing that has to be done by hand. A reservation is a hold that is
    released by a later `commit` or `refund` against the job that made it — and once the job
    is cascaded away nothing can ever discharge it, so the credits would be held against the
    creator for good, on a project that no longer exists. Every outstanding hold is refunded
    first, and recorded as such.

    Assets are deliberately left alone: they are content-addressed and shared, so the upload
    behind a deleted project may well be behind two others.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")

    discharged = select(LedgerEntry.reserve_entry_id).where(
        LedgerEntry.kind.in_(("commit", "refund")),
        LedgerEntry.reserve_entry_id.is_not(None),
    )
    mine = select(Job.id).where(Job.project_id == project_id)
    held = list(
        await session.scalars(
            select(LedgerEntry).where(
                LedgerEntry.job_id.in_(mine),
                LedgerEntry.kind == "reserve",
                LedgerEntry.id.not_in(discharged),
            )
        )
    )
    for entry in held:
        await Ledger(session).refund(entry, "project_deleted")

    await session.delete(project)
    await session.commit()
    log.info("project.delete", project=str(project_id), refunded=len(held))


@router.put("/{project_id}/voice/{voice_id}", response_model=ProjectOut)
async def choose_voice(
    project_id: uuid.UUID,
    voice_id: str,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Which voice this dub is spoken in.

    Its own endpoint rather than a general project PATCH because it is the only field a
    creator changes after the project exists, and because changing it means something: the
    dub they are auditioning is now a different dub. A `PATCH {…}` that could also rename the
    project would make that indistinguishable from a typo fix in the request log.

    `-` clears it, which is how the picker deselects.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")

    if voice_id != "-" and not speak.is_voice(
        project.language, voice_id, own=voice_router.clone_name(channel)
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no voice {voice_id!r} for {project.language}",
        )
    project.voice_id = None if voice_id == "-" else voice_id
    #: Committed, not merely flushed. `get_session` hands out a session the endpoint owns and
    #: does not commit for it, so a flush alone made this endpoint *return* the new voice and
    #: then roll it back: the picker showed the choice, the next read showed the old one, and
    #: the render would have used the old one too.
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/lane/{recipe}", response_model=PlanOut)
async def switch_lane(
    project_id: uuid.UUID, recipe: str, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Make a subtitled video a dub, or a dub a subtitled video again.

    Only between those two (`SWITCHABLE_LANES`): a dub is the subtitle with a voice speaking
    its lines, so everything the creator did — the words, their timing, the edit, the look —
    carries over untouched. Becoming a dub adds the voice tools; the voice is chosen and
    generated there, as on any dub. Going back keeps the voice on the lines, unused — the
    export is the original sound (`stages.compose` speaks only on a lane that speaks) — so
    adding it again does not pay for it twice.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    try:
        wanted = Recipe(recipe)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no lane {recipe!r}") from None
    if Recipe(project.recipe) not in SWITCHABLE_LANES or wanted not in SWITCHABLE_LANES:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "only a subtitled video and a dub can become each other"
        )
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    #: Back to subtitles, the original sound is the whole soundtrack again, so it goes back to
    #: full: a level set to sit under the voice (30%, say) made the subtitled video near
    #: silent. The music and everything else stay as they were.
    if wanted is Recipe.SUBTITLE_ONLY and Recipe(project.recipe) is not Recipe.SUBTITLE_ONLY:
        project.dub_audio = {**(project.dub_audio or {}), "volume": 1.0}
    project.recipe = wanted.value
    await session.commit()
    log.info("project.lane", project=str(project_id), recipe=wanted.value)
    return await _plan(session, project.current_plan_id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def rename_project(
    project_id: uuid.UUID, body: ProjectRename, session: Session, channel: CurrentChannel
) -> ProjectOut:
    """Call the video something else. Its name only: nothing is re-planned or re-rendered."""
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    project.title = body.title
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/framing/{aspect}", response_model=ProjectOut)
async def set_framing(
    project_id: uuid.UUID,
    aspect: str,
    body: FramingIn,
    session: Session,
    channel: CurrentChannel,
) -> ProjectOut:
    """Move or magnify the picture inside one export shape.

    Per shape, because the crop is a different crop in each: putting a face in the middle of
    a 9:16 export says nothing about where it belongs in a 16:9 one. Sending the default
    (centred, zoom 1) is how the editor resets it.

    Takes effect on the next render; one already requested keeps the framing it was asked for.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if aspect not in ffmpeg.SHAPES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no export shape {aspect!r} — try one of {', '.join(ffmpeg.SHAPES)}",
        )

    # A new dict rather than an in-place edit: SQLAlchemy does not see a mutation inside a
    # JSONB value, so changing a key of the loaded dict would never be written.
    project.framing = {**(project.framing or {}), aspect: body.model_dump()}
    # Committed, for the same reason `choose_voice` commits: the session is not committed for
    # the endpoint, and a flush alone returns the new value and then rolls it back.
    await session.commit()
    return ProjectOut.model_validate(project)


@router.put("/{project_id}/shape/{aspect}", response_model=ProjectOut)
async def set_edit_shape(
    project_id: uuid.UUID, aspect: str, session: Session, channel: CurrentChannel
) -> ProjectOut:
    """Keep the export shape the editor is on, so the project reopens in it.

    Picked once, kept: "original" is where a new upload starts, not where every visit does.
    Nothing is rendered; the shape is only what the editor previews and offers to export.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if aspect not in ffmpeg.SHAPES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no export shape {aspect!r} — try one of {', '.join(ffmpeg.SHAPES)}",
        )
    project.edit_shape = aspect
    await session.commit()
    return ProjectOut.model_validate(project)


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


async def _sequence_out(session: AsyncSession, project: Project) -> SequenceOut:
    """The edit as the editor sees it: the clips, and every upload they can draw from."""
    cut = await stages.sequence_of(session, project)
    wanted = {c.asset_id for c in cut.clips}
    if project.source_asset_id is not None:
        wanted.add(project.source_asset_id)
    rows = (await session.scalars(select(Asset).where(Asset.id.in_(list(wanted))))).all()
    return SequenceOut(
        clips=[
            ClipIn(id=c.id, asset_id=c.asset_id, in_ms=c.in_ms, out_ms=c.out_ms) for c in cut.clips
        ],
        videos=[
            VideoOut(
                asset_id=a.id,
                duration_ms=a.duration_ms or 0,
                width=a.width,
                height=a.height,
                proxy_asset_id=(a.provenance or {}).get("proxy"),
            )
            for a in rows
        ],
        total_ms=cut.total_ms,
    )


async def _owned(session: AsyncSession, project_id: uuid.UUID, channel: Channel) -> Project:
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if Recipe(project.recipe) not in PLAYS_EDIT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "editing the video is for projects made from your own footage — Subtitle, Dub and Clip",
        )
    return project


@router.get("/{project_id}/sequence", response_model=SequenceOut)
async def get_sequence(
    project_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> SequenceOut:
    """The edit: which stretches of which uploads make the video, in order."""
    return await _sequence_out(session, await _owned(session, project_id, channel))


@router.put("/{project_id}/sequence", response_model=SequenceOut)
async def set_sequence(
    project_id: uuid.UUID, body: SequenceIn, session: Session, channel: CurrentChannel
) -> SequenceOut:
    """Save the edit — trims, cuts, joins and order, as one list.

    Only uploads this project already draws from may appear: the project's own, and any joined
    with `POST /clips`, which is what gives a video its lines. Nothing a clip leaves out is
    deleted — its lines come back if the clip is widened again.
    """
    project = await _owned(session, project_id, channel)
    cut = await stages.sequence_of(session, project)
    allowed = {c.asset_id for c in cut.clips} | (
        {project.source_asset_id} if project.source_asset_id else set()
    )
    joined = {
        sc.source_asset_id
        for sc in await session.scalars(
            select(Scene).where(
                Scene.plan_id == project.current_plan_id, Scene.source_asset_id.is_not(None)
            )
        )
        if sc.source_asset_id is not None
    }
    allowed |= joined
    rows = (await session.scalars(select(Asset).where(Asset.id.in_(list(allowed))))).all()
    lengths = {a.id: a.duration_ms or 0 for a in rows}
    clips = [edit.Clip(c.id, c.asset_id, c.in_ms, c.out_ms) for c in body.clips]
    problem = edit.validate(clips, lengths)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)
    project.sequence = {"clips": [c.model_dump(mode="json") for c in body.clips]}
    await session.commit()
    return await _sequence_out(session, project)


@router.put("/{project_id}/moments", response_model=PlanOut)
async def choose_moments(
    project_id: uuid.UUID, body: MomentsIn, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Make the clip of these moments, each named by where it starts.

    The edit is rebuilt from them — one clip a moment, in the order they were said — so any
    trimming done in the editor since is replaced; the Moments screen says so before it asks.
    The ranking was a suggestion, and this is the creator's answer to it.
    """
    project = await _owned(session, project_id, channel)
    if (
        Recipe(project.recipe) is not Recipe.CLIP_LONG_VIDEO
        or project.current_plan_id is None
        or project.source_asset_id is None
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "only a clip is cut from its moments")
    row = await session.get(PlanRowModel, project.current_plan_id)
    moments = list((row.content.get("moments") if row is not None else None) or [])
    wanted = set(body.chosen)
    unknown = wanted - {int(m["start_ms"]) for m in moments}
    if row is None or unknown:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no moment starts at {', '.join(str(x) for x in sorted(unknown))} ms",
        )
    moments = [{**m, "chosen": int(m["start_ms"]) in wanted} for m in moments]
    #: Reassignment, not mutation: SQLAlchemy does not see in-place edits to a JSONB dict.
    row.content = {**row.content, "moments": moments}
    project.sequence = _moment_edit(moments, project.source_asset_id)
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.post("/{project_id}/clips", response_model=SequenceOut)
async def join_clip(
    project_id: uuid.UUID,
    body: NewClip,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
) -> SequenceOut:
    """Join another upload onto the end of the video, and give it its lines.

    Its speech is heard (or its subtitle file read) the same way the first upload's was, and the
    lines are added to the plan in its own time, marked as belonging to it — so the captions,
    the dub and the edit all treat each upload on its own clock.
    """
    project = await _owned(session, project_id, channel)
    #: Joined, a whole video went into a Clip, and its dialogue was read out as a Recap.
    if Recipe(project.recipe) not in JOINS:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Another video can be added to subtitles and dubs only."
        )
    asset = await session.get(Asset, body.asset_id)
    if asset is None or asset.kind != AssetKind.VIDEO.value or not asset.duration_ms:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "that is not a video")
    transcript = (
        await session.get(Asset, body.transcript_asset_id) if body.transcript_asset_id else None
    )
    ctx = stages.Ctx(
        session=session,
        router=Router(providers=enabled()),
        assets=AssetStore(session),
        ledger=Ledger(session),
    )
    #: Listened to as the first upload was — see `Project.heard_in`. Projects from before it
    #: was kept fall back to the language that was heard.
    heard_in = project.heard_in or project.source_language or project.language
    #: Listening to the joined video, unless its subtitle file was given — see `pricing`.
    listen = pricing.listen_price(asset.duration_ms or 0) if transcript is None else Cents(0)
    await _afford(session, user.id, listen)
    try:
        heard = await stages.transcribe(
            ctx,
            {
                "asset_id": str(asset.id),
                "duration_ms": asset.duration_ms,
                "language": heard_in,
                "transcript_asset_id": str(transcript.id) if transcript else None,
            },
        )
    except subtitles.UnreadableSubtitlesError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    lines = [x for x in heard["lines"] if str(x["text"]).strip()]

    existing = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    template = existing[0] if existing else None
    start_index = max((s.index for s in existing), default=-1) + 1
    added: list[Scene] = []
    for i, line in enumerate(lines):
        text = str(line["text"]).strip()
        scene = Scene(
            plan_id=project.current_plan_id,
            index=start_index + i,
            prompt="",
            script_line=text,
            caption=text,
            duration_ms=int(line["duration_ms"]),
            source_start_ms=int(line["start_ms"]),
            source_asset_id=asset.id,
            #: As the first upload's lines keep theirs, for cutting by word in the editor.
            words=list(line.get("words") or []),
            tier=template.tier if template else "stock",
            state=template.state if template else SceneState.DRAFT.value,
            ref_asset_ids=[],
            #: Set here, not left to the column default: that only applies on insert, so until
            #: then this is None and the translations below cannot be merged into it.
            translations={},
        )
        session.add(scene)
        added.append(scene)

    #: A translated project shows its lines translated; the new ones too, in every caption
    #: language the video has, not just the main one — and each line from the language it is
    #: actually in, since the joined video need not be in the first one's.
    if added:
        #: Written first: the app's sessions do not autoflush, and `_translate_into` finds the
        #: lines by querying for them, so unwritten ones would be skipped without a word.
        await session.flush()
        for code in list(project.caption_languages) or [project.language]:
            await _translate_into(session, project, channel, code, user.id)

    cut = await stages.sequence_of(session, project)
    clips = [
        {"id": c.id, "asset_id": str(c.asset_id), "in_ms": c.in_ms, "out_ms": c.out_ms}
        for c in cut.clips
    ]
    clips.append(
        {
            "id": uuid.uuid4().hex[:10],
            "asset_id": str(asset.id),
            "in_ms": 0,
            "out_ms": asset.duration_ms,
        }
    )
    project.sequence = {"clips": clips}
    await Ledger(session).charge(user.id, listen, "listen")
    await session.commit()
    return await _sequence_out(session, project)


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
    size = ffmpeg.size_for(aspect, await stages.source_size(session, project))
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
    for scene in scenes:
        line = captions_mod.word_timings(stages.line_for(scene, primary, spoken), 0, span, pack)
        lines[str(scene.id)] = CaptionLineOut(
            units=[u for u, _ in line.words],
            at=[offset / span for _, offset in line.words],
            breaks=line.breaks,
            spaces=sorted(line.spaces),
            also=[
                CaptionAlsoOut(
                    code=code,
                    text=stages.line_for(scene, code, spoken),
                    family=captions_mod.family_css(code, typeface),
                    line_height=get_pack(code).typography.line_height,
                )
                for code in secondary
            ],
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
    project.texts = body.model_dump()
    await session.commit()
    return ProjectOut.model_validate(project)


@router.get("/{project_id}/dub-preview")
async def dub_preview(
    project_id: uuid.UUID,
    session: Session,
    channel: CurrentChannel,
    voice: str | None = None,
    upload: uuid.UUID | None = None,
) -> Response:
    """The opening of this dub, spoken, so it can be heard before it is paid for.

    The whole video, not an excerpt. It was capped at forty-five seconds to keep the cost of
    auditioning a voice small, and that was the wrong trade: the thing a creator needs to
    know is whether the dub holds up over the *whole* video — whether it drifts, whether a
    long line runs into the next one — and none of that is visible in the opening seconds.

    Which does mean a long video takes a while the first time each voice is heard. It is
    cached per voice and per line, so it is paid once, and switching back to a voice already
    heard is instant.

    Aligned to zero, so the browser can play it against the source video with no offset
    arithmetic: line four sits at line four's timestamp, and playing both from 0:00 keeps
    them together.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")

    picked = voice or project.voice_id
    if not picked:
        raise HTTPException(status.HTTP_409_CONFLICT, "no voice chosen")
    if not speak.is_voice(project.language, picked, own=voice_router.clone_name(channel)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"no voice {picked!r}")

    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    #: One upload's dub, in that upload's own time — the editor plays one upload at a time, and
    #: the render cuts each clip's slice of its own upload's track. Default: the project's own.
    if Recipe(project.recipe) in KEEPS_WHOLE_SOURCE:
        wanted = upload or project.source_asset_id
        scenes = [s for s in scenes if (s.source_asset_id or project.source_asset_id) == wanted]
    cues, total = await dubtrack.lines_of(session, project, scenes, upload)
    if not cues:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")

    #: Stored as an asset rather than held in memory, so the render can reuse the very track
    #: the creator auditioned instead of paying a second full allowance to synthesize the same
    #: words in the same voice. See `execution/dubtrack.py`.
    store = AssetStore(session)
    track = await _speak_dub(session, store, cues, voice=picked, project=project, total=total)

    await session.commit()
    audio = await store.read(track.id)

    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


async def _speak_dub(
    session: AsyncSession,
    store: AssetStore,
    cues: list[speak.Cue],
    *,
    voice: str,
    project: Project,
    total: int,
) -> Asset:
    """One upload's dub, made or reused, with its failures said in words a creator can act on."""
    track, _made = await _spoken(
        dubtrack.build(
            session,
            store,
            cues,
            voice=voice,
            language=project.language,
            total_ms=total,
            speed=dubtrack.speed_of(project),
            volume=dubtrack.volume_of(project),
        ),
        lines=len(cues),
    )
    return track


async def _spoken[T](call: Awaitable[T], *, lines: int) -> T:
    """Speech, with its failures said in words a creator can act on."""
    try:
        return await call
    except speak.NoVoiceError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except Exception as exc:
        #: A dub is one request per line against a per-minute allowance, so the usual failure
        #: here is not a bad voice — it is more lines than the key is permitted in a minute,
        #: and "try another voice" is advice that cannot possibly work.
        if speak.is_quota(exc):
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"This key's speech quota ran out part way through {lines} lines. "
                f"It refills every minute — try again shortly, or raise the limit on the key.",
            ) from exc
        raise


async def _hold_voice(
    session: Session, user_id: uuid.UUID, total_ms: int, voice: str | None
) -> LedgerEntry | None:
    """Hold the price of speaking `total_ms` in this voice, or refuse with the shortfall;
    nothing at all when there is nothing to speak.

    A voice is spoken in the request that asks for it, so it is charged in that request: held
    here, booked when the track exists, let go if it does not. `total_ms` is the speech that
    will actually be made (`dubtrack.unspoken_ms`), so placing lines already spoken is free.
    """
    if total_ms <= 0:
        return None
    price = voice_price(total_ms, voice)
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user_id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits to voice this",
                "needed": int(price),
                "available": int(available),
                "short_by": int(price) - int(available),
            },
        )
    return await ledger.reserve(user_id, price)


async def _voice_failed(session: Session, hold: LedgerEntry | None, exc: Exception) -> None:
    """Let the hold go, then say why — as a limit when it was one."""
    if hold is not None:
        await Ledger(session).refund(hold, "voice_failed")
        await session.commit()
    #: Busy is not spent: "the allowance is used up" sent creators to wait a day for what a
    #: minute fixes. The busy case is worded by the API's failure handling; this is Gemini's.
    if speak.is_quota(exc) and not speak.is_busy(exc):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, stages.VOICE_ALLOWANCE) from exc
    raise exc


@router.post("/{project_id}/voice", response_model=PlanOut)
async def generate_voice(
    project_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Speak the subtitles as they are now, in the voice picked, and put it on the timeline.

    The dub's own step, taken when the creator says so: the captions come first and are
    corrected, then this, then the voice is played against the picture, then the export —
    which carries exactly this track. Generating again after an edit re-speaks only what
    changed the audio; an unchanged upload's track is reused, not paid for twice.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if Recipe(project.recipe) not in VOICE_EDITABLE:
        if project.current_plan_id is not None and Stage.VOICE in stages_for(project.recipe):
            return await _revoice(session, project, channel.user_id)
        raise HTTPException(
            status.HTTP_409_CONFLICT, "only a dub or a narration has a voice to generate"
        )
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    if not project.voice_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "choose a voice first")

    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")

    store = AssetStore(session)
    if Recipe(project.recipe) in TIMED_BY_NARRATION:
        #: The voice is the clock: speaking it again re-times every line to how long it now
        #: takes — a faster pace, a reworded line — and the pictures and captions follow.
        owed = await dubtrack.unspoken_ms(session, project, scenes, None)
        hold = await _hold_voice(session, channel.user_id, owed, project.voice_id)
        try:
            track, spans = await _spoken(
                dubtrack.narration(session, store, project, scenes), lines=len(scenes)
            )
        except Exception as exc:
            await _voice_failed(session, hold, exc)
        if hold is not None:
            await Ledger(session).commit(hold, Cents(hold.amount))
        for scene, span in zip(sorted(scenes, key=lambda s: s.index), spans, strict=True):
            scene.duration_ms = span
            scene.source_start_ms = None
            scene.vo_asset_id = track.id
        await session.commit()
        log.info("voice.narrated", project=str(project_id), voice=project.voice_id)
        return await _plan(session, project.current_plan_id)

    for upload, group in dubtrack.uploads_of(project, scenes).items():
        cues, total = await dubtrack.lines_of(session, project, group, upload)
        #: Charged on the speech made, not the track's length: a re-placing — a subtitle
        #: dragged, which the editor follows by itself — speaks nothing and costs nothing.
        owed = await dubtrack.unspoken_ms(session, project, group, upload)
        hold = await _hold_voice(session, channel.user_id, owed, project.voice_id)
        try:
            track = await _speak_dub(
                session, store, cues, voice=project.voice_id, project=project, total=total
            )
        except Exception as exc:
            await _voice_failed(session, hold, exc)
        if hold is not None:
            await Ledger(session).commit(hold, Cents(hold.amount))
        for scene in group:
            scene.vo_asset_id = track.id

    await session.commit()
    log.info("voice.generated", project=str(project_id), voice=project.voice_id)
    return await _plan(session, project.current_plan_id)


async def _revoice(session: Session, project: Project, user_id: uuid.UUID) -> PlanOut:
    """Speak a generated video again, in the voice now picked or at the pace now set.

    Its narration is the `voice` stage's, made beside the pictures when it was drawn; this
    queues that stage again — a new job, not the draft's, which has finished — and holds
    what the draft's narration held. Lines already spoken in this voice come from the cache.
    """
    plan_id = project.current_plan_id
    if not project.voice_id or plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "choose a voice first")
    scenes = list(await session.scalars(select(Scene).where(Scene.plan_id == plan_id)))
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to say")
    price = int(
        voice_at_draft(project.recipe, sum(s.duration_ms for s in scenes), project.voice_id)
    )
    ledger = Ledger(session)
    available, _, _ = await ledger.balance(user_id)
    if price > available:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {
                "message": "not enough credits for the voice",
                "needed": price,
                "available": int(available),
                "short_by": price - int(available),
            },
        )
    job = await Queue(session).enqueue(
        Stage.VOICE,
        {
            "plan_id": str(project.current_plan_id),
            "language": project.language,
            "token": uuid.uuid4().hex,
        },
        project=project.id,
    )
    if price:
        await ledger.reserve(user_id, Cents(price), job_id=job)
    await session.commit()
    log.info("voice.requeued", project=str(project.id), voice=project.voice_id, price=price)
    return await _plan(session, plan_id)


@router.put("/{project_id}/captions", response_model=PlanOut)
async def show_captions(
    project_id: uuid.UUID, body: CaptionsShownIn, session: Session, user: CurrentUser
) -> PlanOut:
    """Subtitles on or off for this video. Off keeps every line and its timing — the voice and
    the scenes are made from them — and only stops them being drawn on the picture, so
    turning them on again brings them back as they were."""
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan = await session.get(PlanRowModel, project.current_plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan.content = {**(plan.content or {}), "captions": body.shown}
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.put("/{project_id}/caption-cover", response_model=PlanOut)
async def cover_captions(
    project_id: uuid.UUID, body: CaptionCoverIn, session: Session, user: CurrentUser
) -> PlanOut:
    """Hide the subtitles the footage came with: the picture behind the caption box blurred,
    soft, medium or hard, for the whole video — or not at all. The creator moves the captions
    onto the old ones; the blur goes where they go."""
    project = await owned_project(session, project_id, user)
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan = await session.get(PlanRowModel, project.current_plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no plan yet")
    plan.content = {**(plan.content or {}), "caption_cover": body.cover}
    await session.commit()
    return await _plan(session, project.current_plan_id)


def _cover(value: object) -> CaptionCover:
    """A stored cover as one the API knows: anything else is none."""
    for known in ("soft", "medium", "hard"):
        if value == known:
            return known
    return "off"


@router.get("/{project_id}/voice-price", response_model=VoicePriceOut)
async def voice_price_of(
    project_id: uuid.UUID, session: Session, channel: CurrentChannel
) -> VoicePriceOut:
    """What generating this video's voice costs at each quality, before anything is spoken.

    Worked out the way the charge is taken — on the speech still to be made — so the price
    beside the button is the price paid, and "Generate again" after one reworded line quotes
    one line.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if Recipe(project.recipe) not in VOICE_EDITABLE or project.current_plan_id is None:
        return VoicePriceOut(basic=0, standard=0, premium=0)
    scenes = list(
        await session.scalars(select(Scene).where(Scene.plan_id == project.current_plan_id))
    )
    narrated = Recipe(project.recipe) in TIMED_BY_NARRATION
    groups = [(None, scenes)] if narrated else list(dubtrack.uploads_of(project, scenes).items())

    async def at(quality: Quality) -> int:
        """The speech this quality would make, charged as `generate_voice` charges it: the
        project's own voice where it is this quality — lines it already spoke are free — and
        otherwise all of it, since a voice of another quality has spoken nothing yet."""
        current = (
            project.voice_id
            if project.voice_id and quality_of(project.voice_id) is quality
            else None
        )
        asked = current or (
            "quote:basic" if quality is Quality.BASIC else voice_names.named("quote", quality)
        )
        total = 0
        for upload, group in groups:
            owed = await dubtrack.unspoken_ms(session, project, group, upload, voice=asked)
            if owed > 0:
                total += int(voice_price(owed, asked))
        return total

    return VoicePriceOut(
        basic=await at(Quality.BASIC),
        standard=await at(Quality.STANDARD),
        premium=await at(Quality.PREMIUM),
    )


@router.put("/{project_id}/dub-audio", response_model=PlanOut)
async def set_dub_audio(
    project_id: uuid.UUID, body: DubAudio, session: Session, channel: CurrentChannel
) -> PlanOut:
    """How the dub sits over the original sound: kept between lines or muted, faded or not.

    Nothing is re-spoken — the voice is the same; only how it is mixed changes, in the
    preview at once and in the next export.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")
    if body.music is not None:
        #: Music is an uploaded sound file and nothing else: a video or a picture here would
        #: reach the render as an input ffmpeg cannot make music of.
        track = await session.get(Asset, body.music.asset_id)
        if track is None or track.kind != AssetKind.AUDIO.value:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "music has to be an uploaded audio file"
            )
        #: Its length as measured, not as claimed — the timeline draws it.
        body.music.duration_ms = track.duration_ms or body.music.duration_ms
    project.dub_audio = body.model_dump(mode="json")
    await session.commit()
    return await _plan(session, project.current_plan_id)


#: How each subtitle format goes out: its type, and the extension it is saved with.
_SUBTITLE_FORMATS: dict[str, tuple[str, str]] = {
    "srt": ("application/x-subrip; charset=utf-8", ".srt"),
    "vtt": ("text/vtt; charset=utf-8", ".vtt"),
    "txt": ("text/plain; charset=utf-8", ".txt"),
}


@router.get("/{project_id}/subtitles")
async def download_subtitles(
    project_id: uuid.UUID,
    session: Session,
    channel: CurrentChannel,
    format: Literal["srt", "vtt", "txt"] = "srt",
    language: str | None = None,
) -> Response:
    """The words as a file — SRT, VTT, or plain text — in one language, timed to the video.

    Timed to the *finished* video, not the upload: trimmed, cut and joined, a line lands
    where it plays in the export, and a line in a part cut away is not in the file. So the
    file goes next to the exported video on any platform and lines up with it. One language
    per file, because that is what platforms take; any burnt-in language, or the one spoken.
    """
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing transcribed yet")

    tracks = list(project.caption_languages) or [project.language]
    heard = project.source_language or project.language
    offered = list(dict.fromkeys([*tracks, heard]))
    wanted = language or tracks[0]
    if wanted not in offered:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no subtitles in {wanted!r} — this video has {', '.join(offered)}",
        )

    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    lines: list[subtitles.Line] = []
    if Recipe(project.recipe) in PLAYS_EDIT and project.source_asset_id is not None:
        #: The footage, edited as the creator edited it — or, for Clip, as the moments cut it:
        #: each line goes where its stretch of its upload lands — clipped at a cut, gone if cut
        #: away, twice if used twice.
        source = await session.get(Asset, project.source_asset_id)
        cut = edit.Sequence.of(
            project.sequence, project.source_asset_id, source.duration_ms if source else None
        )
        for scene in scenes:
            if scene.source_start_ms is None:
                continue
            text = stages.line_for(scene, wanted, heard)
            upload = scene.source_asset_id or project.source_asset_id
            end = scene.source_start_ms + scene.duration_ms
            for start_ms, end_ms in cut.place(upload, scene.source_start_ms, end):
                lines.append(subtitles.Line(text, start_ms, end_ms))
    else:
        #: The video is made of its lines, one after another — Narrate, Explainer.
        at = 0
        for scene in scenes:
            lines.append(
                subtitles.Line(stages.line_for(scene, wanted, heard), at, at + scene.duration_ms)
            )
            at += scene.duration_ms

    written = {"srt": subtitles.to_srt, "vtt": subtitles.to_vtt, "txt": subtitles.to_txt}[format]
    media, suffix = _SUBTITLE_FORMATS[format]
    return Response(
        written(lines).encode("utf-8"),
        media_type=media,
        headers={
            "content-disposition": attachment(f"{project.title} {wanted}", suffix, "subtitles"),
            "cache-control": "no-store",
        },
    )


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


async def _shown_bounds(
    session: Session, project: Project, scenes: list[Scene]
) -> dict[str, dict[str, int] | None]:
    """Each line's bounds in its upload — the clip it is shown in — for a cut video.

    Empty when nothing is cut, so every line keeps the whole video. `None` for a line whose
    stretch was cut out entirely. A line in two clips — the creator used its stretch twice, or
    kept both sides of a cut through it — is bounded by the clip that shows most of it.
    """
    if Recipe(project.recipe) not in PLAYS_EDIT or project.source_asset_id is None:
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


async def _translate_into(
    session: Any, project: Project, channel: Channel, language: str, user_id: uuid.UUID
) -> None:
    """Translate every line of the project that is not yet in `language` into it.

    Shared by adding one track and setting them all, so both translate the same way: each line
    from the language it is actually in, with the channel's kept terms and saved names, and
    never paying twice for a line that already has this language.
    """
    scenes = list(
        await session.scalars(
            select(Scene).where(Scene.plan_id == project.current_plan_id).order_by(Scene.index)
        )
    )
    if not scenes:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing to translate")

    spoken = project.source_language or project.language

    # Already translated, or it is the language the lines are already in.
    # Which language each line is actually in, not which language the project mostly is.
    #
    # A file can change language part way through — Japanese speech under an English song —
    # and asking "is the project's source language the same as the target" then answers for
    # the whole track at once. On that file, requesting an English track did nothing at all:
    # the project's source *was* English, so every line looked like it needed no translation,
    # including the six Japanese ones the creator asked for English precisely to read.
    said = detect_all(s.script_line for s in scenes)

    #: The lines that still need this language, grouped by what each one is written in, so
    #: nothing is translated from the wrong source.
    todo: dict[str, list[Scene]] = {}
    for scene, code in zip(scenes, said, strict=True):
        from_code = code or spoken
        if from_code == language or scene.translations.get(language):
            continue
        todo.setdefault(from_code, []).append(scene)

    #: Charged on the lines actually translated: a language added twice, or lines already in it,
    #: cost nothing. Checked first, taken once the translation has worked.
    price = pricing.translate_price(sum(sc.duration_ms for batch in todo.values() for sc in batch))
    await _afford(session, user_id, price)

    for from_code, batch in sorted(todo.items()):
        try:
            done = await translate.translate_segments(
                [
                    Segment(text=scene.script_line, start_ms=0, duration_ms=scene.duration_ms)
                    for scene in batch
                ],
                source=from_code,
                target=language,
                # The channel's do-not-translate list. On the identity kit because a creator's
                # technical vocabulary is stable across every video they make — re-typing
                # "Computer" for each one is not a thing anyone will do.
                keep=_glossary_of(channel),
                names=_names_of(channel, language),
            )
        except translate.TranslationUnavailableError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        for scene, line in zip(batch, done, strict=True):
            # Reassigned rather than mutated: SQLAlchemy does not see an in-place change to a
            # JSONB dict, so the write would be silently dropped on commit.
            scene.translations = {**scene.translations, language: line.text}
    await Ledger(session).charge(user_id, price, f"translate {language}")


@router.post("/{project_id}/tracks/{language}", response_model=PlanOut)
async def add_track(
    project_id: uuid.UUID,
    language: str,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
    burn: bool = True,
) -> PlanOut:
    """Caption this video in one more language.

    A bilingual subtitle is one video, not two: the cue appears at the same moment and lasts
    the same time, only the words differ. So a track is N translations hung off the scenes
    that already exist, and the timings are shared by construction — there is no second track
    that can drift out of sync with the first, because there is no second set of timings.

    Idempotent per language. Asking twice for a track that is already there returns the plan
    unchanged rather than paying to translate it again.

    `burn=false` translates without putting the language on screen. That is for reading rather
    than publishing: a creator subtitling Chinese into Burmese cannot check the Burmese
    against a source they do not read, so the editor offers English beside it — a language
    they can check *against*, which is not a language they want burnt into the video.
    """
    try:
        get_pack(language)
    except UnsupportedLanguageError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"no language pack for {language!r} yet — Lumina speaks {', '.join(supported())}",
        ) from None

    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")

    await _translate_into(session, project, channel, language, user.id)

    tracks = list(project.caption_languages) or [project.language]
    if burn and language not in tracks:
        tracks.append(language)
    project.caption_languages = tracks
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.put("/{project_id}/tracks", response_model=PlanOut)
async def set_tracks(
    project_id: uuid.UUID,
    body: TracksIn,
    session: Session,
    channel: CurrentChannel,
    user: CurrentUser,
) -> PlanOut:
    """Set every burnt-in language at once, in order, translating any that are new.

    One request for what the editor used to do as a remove and an add. Those raced: the remove
    was refused while it was the only track, and two removes in flight each wrote the list the
    other had not seen — so switching the subtitle language twice left three languages on the
    video. Here the whole list is written once, under a lock on the project.

    The main language — the first — cannot be dropped, only moved: another language can be put
    first, and then the old main is an ordinary track that can go.
    """
    languages = list(dict.fromkeys(code.strip() for code in body.languages if code.strip()))
    if not languages:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "a video needs at least one language")
    for code in languages:
        try:
            get_pack(code)
        except UnsupportedLanguageError:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"no language pack for {code!r} yet — Lumina speaks {', '.join(supported())}",
            ) from None

    project = await session.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    )
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")

    main = (list(project.caption_languages) or [project.language])[0]
    if main not in languages:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"the main subtitle language ({main}) can't be removed — move another language "
            "first, then remove it",
        )

    for code in languages:
        await _translate_into(session, project, channel, code, user.id)
    project.caption_languages = languages
    await session.commit()
    return await _plan(session, project.current_plan_id)


@router.delete("/{project_id}/tracks/{language}", response_model=PlanOut)
async def drop_track(
    project_id: uuid.UUID, language: str, session: Session, channel: CurrentChannel
) -> PlanOut:
    """Stop burning in one language. The translations are kept — turning a track back on
    should not cost a second translation of the same lines."""
    project = await session.get(Project, project_id)
    if project is None or project.channel_id != channel.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such project")
    if project.current_plan_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing planned yet")

    tracks = [c for c in (project.caption_languages or [project.language]) if c != language]
    if not tracks:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "a video needs at least one caption track; add another before removing this one",
        )
    project.caption_languages = tracks
    await session.commit()
    return await _plan(session, project.current_plan_id)


def _glossary_of(channel: Channel) -> list[str]:
    """Terms this channel keeps untranslated, cleaned of anything unusable.

    Deduplicated case-insensitively and capped: the list goes into every translation prompt,
    and a thousand terms would cost more than the translation and dilute the instruction.
    """
    raw = channel.identity.get("glossary") if isinstance(channel.identity, dict) else None
    if not isinstance(raw, list):
        return []
    seen: dict[str, str] = {}
    for item in raw:
        # A plain string is a term kept as written. An object is a name with saved spellings
        # — see `_names_of` — and is not kept as-is in a language it has no spelling for.
        if not isinstance(item, str):
            continue
        term = item.strip()
        if term and term.lower() not in seen:
            seen[term.lower()] = term
    return list(seen.values())[:200]


def _names_of(channel: Channel, target: str) -> dict[str, str]:
    """Names this channel has a fixed spelling for in `target`: source term to spelling.

    Saved by the creator while editing an earlier episode — `{"term": "Kyaw Kyaw", "as":
    {"ja": "チョーチョー"}}` — so the next episode spells the same person the same way. A name
    with no spelling for this language is left to the translator rather than forced into
    its original script, which for a name in another alphabet is the worse of the two.
    """
    raw = channel.identity.get("glossary") if isinstance(channel.identity, dict) else None
    if not isinstance(raw, list):
        return {}
    out: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("as"), dict):
            continue
        term, spelled = str(item.get("term") or "").strip(), item["as"].get(target)
        if term and isinstance(spelled, str) and spelled.strip():
            out.setdefault(term, spelled.strip())
    return dict(list(out.items())[:200])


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
    whole = project is not None and Recipe(project.recipe) in KEEPS_WHOLE_SOURCE
    duration = sum(scene.duration_ms for scene in plan.scenes)
    edited = project is not None and Recipe(project.recipe) in PLAYS_EDIT
    if edited and project is not None and project.source_asset_id is not None:
        source = await session.get(Asset, project.source_asset_id)
        cut = edit.Sequence.of(
            project.sequence, project.source_asset_id, source.duration_ms if source else None
        )
        duration = cut.total_ms or duration

    voice_state = (
        await dubtrack.state(session, project, plan.scenes)
        if project is not None and Recipe(project.recipe) in VOICE_EDITABLE
        else None
    )
    return PlanOut(
        id=plan.id,
        project_id=plan.project_id,
        source_asset_id=project.source_asset_id if project else None,
        duration_ms=duration,
        keeps_whole_source=whole,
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
        voice_state=voice_state,
        shifted_ms=int(((plan.content or {}).get("shift") or {}).get("by") or 0),
        voice_unspoken=(
            await dubtrack.unspoken(session, project, plan.scenes)
            if project is not None and voice_state == "stale"
            else 0
        ),
    )
