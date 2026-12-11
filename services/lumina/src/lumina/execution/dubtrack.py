"""The synthesized dub for a project, stored once and reused.

Speech is quota'd per request and a dub is one request per line, so the same track must never
be synthesized twice. It was: the preview built the whole dub so the creator could hear it,
and then the render built it again from the same lines in the same voice — one video, two full
allowances. On a key permitting a hundred requests a day and a video of thirty-six lines, that
is the difference between dubbing two videos a day and dubbing one.

Keyed by what actually determines the audio: the voice, and every line with its timing. Edit a
caption or move a cue and the fingerprint changes, so the stale track is not served for words
that are no longer on screen — which is the failure the naive version of this has, and it is
worse than re-synthesizing, because the video ships saying something the captions do not.

Making a voice is two jobs on two machines. `say` and `say_narration` speak the lines that have
no speech stored yet and store each one — requests to an engine, so the light pool. `build` and
`narration` put the track together from those stored lines — retimed, fitted, levelled by
ffmpeg, so the render pool — and never speak: a line missing there means the words changed
between the two jobs, and is `UnspokenError` rather than a speech request from the wrong pool.
Each pair is called by the same stage code with the same lines (`stages.speaking`,
`stages.voice`), so the two halves cannot disagree on what is said.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import array

from lumina.db.models import Asset, Plan, Project, Scene
from lumina.domain.assets import AssetKind
from lumina.domain.errors import StepFailedError
from lumina.domain.recipes import spec
from lumina.execution import respell, speak

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

log = structlog.get_logger(__name__)


class Part(StrEnum):
    """Which half of making a voice a job does — see the module docstring."""

    #: The lines spoken and stored (`say`, `say_narration`).
    SPEAK = "speak"
    #: The track put together from them (`build`, `narration`).
    BUILD = "build"


class UnspokenError(StepFailedError):
    """A line the track needs has no speech stored: its words changed after it was spoken."""

    def __init__(self) -> None:
        super().__init__(
            "The lines changed while their voice was being made. Make the voice again.",
            status=409,
        )


def fingerprint(
    cues: list[speak.Cue],
    *,
    voice: str,
    language: str,
    speed: float = 1.0,
    volume: float = 1.0,
    fill: bool = False,
) -> str:
    """What makes this dub this dub.

    The words, where each one sits, how long it has, the voice saying it and the language it
    is in. Anything that changes the audio has to be in here; anything that does not must stay
    out, or the cache misses on edits that do not matter.
    """
    #: Length-prefixed rather than joined with a separator, so no separator can appear inside
    #: a line and make two different scripts hash the same. Subtitles are user text; assuming
    #: a character will not appear in them is how that assumption gets violated.
    #: The voice that will speak, engine included — see `speak.speaker`.
    voice = speak.speaker(language, voice)
    digest = hashlib.sha256()
    #: `dub2`: tracks built before engine headers were unwrapped click at every line.
    #: `dub3`: placed before a squeezed line could start early, and with the pace and the fit
    #: multiplying (`speak.place`) — placed again, for free: the lines are already spoken.
    #: `dub4`: one steady pace, lines moved rather than squeezed, and the spans kept for the
    #: captions to follow (`spans_of`). `dub5`: no line later than `speak.MOST_LATE_MS`.
    #: `dub6`: placed in the order the lines are said, not listed — a line added later was
    #: put past the end of the video and never heard. `dub9`: the lines cut short are kept on
    #: the track as they were (`cut_lines`) — placed again, for free, to have them. `dub10`:
    #: and how long each takes to say.
    digest.update(f"dub10|{len(voice)}:{voice}{len(language)}:{language}".encode())
    #: Only when it is not the natural pace, so every track made before speed existed keeps
    #: the fingerprint it was stored under.
    if speed != 1.0:
        digest.update(f"speed:{speed:.2f}".encode())
    if volume != 1.0:
        digest.update(f"volume:{volume:.2f}".encode())
    #: The same lines filled to their windows are a different track — and a recap made before
    #: filling must not be handed back with its gaps.
    if fill:
        digest.update(b"fill")
    for cue in cues:
        text = respell.said(cue.text, language)
        digest.update(f"{cue.start_ms}:{cue.duration_ms}:{len(text)}:{text}".encode())
    return digest.hexdigest()


async def find(session: AsyncSession, key: str) -> Asset | None:
    """A dub already synthesized for this exact fingerprint, if there is one."""
    found: Asset | None = await session.scalar(
        select(Asset).where(
            Asset.kind == AssetKind.AUDIO.value,
            _matching("dub", [key]),
        )
    )
    return found


async def build(
    session: AsyncSession,
    assets: Any,
    cues: list[speak.Cue],
    *,
    voice: str,
    language: str,
    total_ms: int,
    speed: float = 1.0,
    volume: float = 1.0,
    fill: bool = False,
) -> tuple[Asset, bool]:
    """The dub for these lines, put together from their stored speech unless it has been
    already. Speaks nothing: `say` first, in the light pool. `fill` slows a line that comes in
    short toward its window (`speak.place`) — see `fills`.

    Returns the asset and whether it had to be made. The caller wants to know: making one
    takes minutes, and a screen that cannot tell the difference will show a progress message
    for work that finished instantly.
    """
    key = fingerprint(cues, voice=voice, language=language, speed=speed, volume=volume, fill=fill)

    found = await find(session, key)
    if found is not None:
        log.info("dubtrack.reused", voice=voice, language=language, lines=len(cues))
        return found, False

    clips = await _lines(session, assets, cues, voice=voice, language=language)
    audio, spans = await speak.place(
        cues,
        clips,
        total_ms=total_ms,
        language=language,
        voice=voice,
        speed=speed,
        volume=volume,
        fill=fill,
    )
    asset = await assets.put_bytes(
        audio, kind=AssetKind.AUDIO, mime="audio/wav", duration_ms=total_ms
    )
    #: Written after storing rather than passed in, because `put_bytes` deduplicates on the
    #: bytes. Never overwritten: if some other fingerprint already claimed this exact audio,
    #: reassigning the key would make *that* one miss forever. Two different line sets
    #: producing byte-identical speech is not a real scenario, and the cost of the collision
    #: is one re-synthesis rather than a wrong answer.
    _claim(asset, "dub", key)
    #: Where each line was said, so the captions can be shown while it is (`spans_of`).
    #: Set once, like the key: the same audio is the same placement.
    if not (asset.provenance or {}).get("spans"):
        asset.provenance = {**(asset.provenance or {}), "spans": [list(s) for s in spans]}
    #: The lines it could not say to the end, as they were then — words and moment — so one
    #: changed since reads as dealt with (`cut_lines`). Written every time, unlike the spans:
    #: the same audio placed again for these lines is stored as the file it already was, and
    #: that file's note may be in an older shape.
    #: With how long each takes to say, so the editor can say how much time to give it.
    cut = [] if fill else _cut(clips, spans, speed)
    asset.provenance = {
        **(asset.provenance or {}),
        "cut": [[cues[i].text, cues[i].start_ms, cues[i].duration_ms, needs] for i, needs in cut],
    }
    await session.flush()
    log.info("dubtrack.built", voice=voice, language=language, lines=len(cues))
    return asset, True


#: How much shorter than its speech a line's place may be and still count as said whole: the
#: pace is applied by `atempo`, whose output runs a few milliseconds off the exact ratio.
CUT_SLACK_MS = 60


def _cut(clips: list[bytes], spans: list[tuple[int, int]], speed: float) -> list[tuple[int, int]]:
    """Which lines were placed in less time than they take to say at `speed` — ended early
    (`speak.MOST_LATE_MS`, or the end of the video) — by their place in the list, each with
    how long it takes to say, in milliseconds."""
    out: list[tuple[int, int]] = []
    for i, (clip, (start, end)) in enumerate(zip(clips, spans, strict=True)):
        said = round(len(clip) // speak.WIDTH * 1000 // speak.RATE / speed)
        if said > 0 and end - start < said - CUT_SLACK_MS:
            out.append((i, said))
    return out


async def cut_lines(
    session: AsyncSession, project: Project, scenes: Sequence[Scene]
) -> list[tuple[uuid.UUID, int]]:
    """The lines the voice on them could not say to the end and that are still as they were,
    in order, each with how long its voice takes to say it — for the editor to mark, and to
    say how much time to give each.

    A line reworded or retimed since is taken as dealt with and no longer listed, while the
    rest still are: the voice going out of date with the first fix must not hide the other
    lines still to fix. Read off each upload's track; one placed before this was kept says
    none.
    """
    out: list[tuple[uuid.UUID, int]] = []
    for upload, group in uploads_of(project, scenes).items():
        tracks = [s.vo_asset_id for s in group if s.vo_asset_id is not None]
        if not tracks:
            continue
        #: The track most of its lines are on: a line added since has none, or another.
        track = await session.get(Asset, max(set(tracks), key=tracks.count))
        cut = (track.provenance or {}).get("cut") if track is not None else None
        if not isinstance(cut, list) or not cut:
            continue
        still = {(c[0], c[1], c[2]): int(c[3]) for c in cut if isinstance(c, list) and len(c) == 4}
        cues, _total = await lines_of(session, project, group, upload)
        ordered = sorted(group, key=lambda s: s.index)
        for scene, cue in zip(ordered, cues, strict=True):
            needs = still.get((cue.text, cue.start_ms, cue.duration_ms))
            if needs is not None:
                out.append((scene.id, needs))
    return out


def spans_of(track: Asset, lines: int) -> list[tuple[int, int]] | None:
    """Where each of a dub's lines is said in it, start and end in milliseconds — or None for
    a track placed before this was kept, or not for this many lines."""
    spans = (track.provenance or {}).get("spans")
    if not isinstance(spans, list) or len(spans) != lines:
        return None
    return [(int(a), int(b)) for a, b in spans]


async def say(
    session: AsyncSession,
    assets: Any,
    cues: list[speak.Cue],
    *,
    voice: str,
    language: str,
    speed: float = 1.0,
    volume: float = 1.0,
    fill: bool = False,
    on_said: speak.Said | None = None,
) -> int:
    """Speak and store whichever of these lines `build` will need and has no speech for —
    none, when the very track is stored already. Returns how many were spoken; `on_said`
    hears how many so far, of those."""
    key = fingerprint(cues, voice=voice, language=language, speed=speed, volume=volume, fill=fill)
    if await find(session, key) is not None:
        return 0
    return await _say(
        session, assets, [c.text for c in cues], voice=voice, language=language, on_said=on_said
    )


def line_key(text: str, *, voice: str, language: str) -> str:
    """What one spoken line is: its words, the voice and the language — not where it sits.

    Timing is left out on purpose. Moving or retiming a subtitle changes where its speech is
    placed, never what is said, so it must not cost the line being spoken again.
    """
    voice = speak.speaker(language, voice)
    #: As said, so a word the creator respelled (`respell`) is a different line to speak.
    text = respell.said(text, language)
    digest = hashlib.sha256()
    digest.update(f"line|{len(voice)}:{voice}{len(language)}:{language}{len(text)}:{text}".encode())
    return digest.hexdigest()


#: The bytes `speak.wav` puts in front of the samples. Cached lines are stored as WAV so they
#: can be listened to; the track is assembled from the samples underneath.
_WAV_HEADER = 44


async def _lines(
    session: AsyncSession, assets: Any, cues: list[speak.Cue], *, voice: str, language: str
) -> list[bytes]:
    """Every cue's stored speech as raw PCM, in cue order — `_say` having stored it.

    Raises `UnspokenError` for a line with none rather than speaking it: this runs in the
    render pool, which has no business waiting on a speech engine.
    """
    keys = [line_key(c.text, voice=voice, language=language) for c in cues]
    pcm = await _stored_pcm(session, assets, set(keys))
    if missing := {k for k in keys if k not in pcm}:
        log.warning("dubtrack.unspoken", lines=len(cues), missing=len(missing))
        raise UnspokenError
    return [pcm[k] for k in keys]


async def _say(
    session: AsyncSession,
    assets: Any,
    texts: list[str],
    *,
    voice: str,
    language: str,
    on_said: speak.Said | None = None,
) -> int:
    """Speak and store the lines with no stored speech that can be read. Returns how many.

    The whole-track fingerprint misses on any edit, and this is what keeps that miss cheap:
    each line's speech is stored under its own key, so correcting one subtitle out of
    thirty-six speaks one line, not thirty-six — one request against a per-minute quota,
    instead of minutes of waiting to re-say thirty-five lines that did not change.

    Read rather than only looked up, so a line whose stored speech has gone is spoken again
    here — where speaking belongs — and not found missing by the job putting the track together.
    """
    keys = [line_key(t, voice=voice, language=language) for t in texts]
    pcm = await _stored_pcm(session, assets, set(keys))
    #: Each missing line once, however many times it is said.
    wanted: dict[str, str] = {}
    for key, text in zip(keys, texts, strict=True):
        if key not in pcm:
            wanted.setdefault(key, text)
    if wanted:
        spoken = await speak.lines(
            list(wanted.values()), language=language, voice=voice, on_said=on_said
        )
        for key, clip in zip(wanted, spoken, strict=True):
            asset = await assets.put_bytes(
                speak.wav(clip),
                kind=AssetKind.AUDIO,
                mime="audio/wav",
                duration_ms=len(clip) // speak.WIDTH * 1000 // speak.RATE,
            )
            _claim(asset, "dub_line", key)
        await session.flush()
    log.info("dubtrack.said", lines=len(texts), reused=len(texts) - len(wanted), spoken=len(wanted))
    return len(wanted)


async def _stored_pcm(session: AsyncSession, assets: Any, keys: set[str]) -> dict[str, bytes]:
    """The stored speech of whichever of these lines has some that can be read, as raw PCM."""
    stored: dict[str, Asset] = {}
    for found in await session.scalars(
        select(Asset).where(Asset.kind == AssetKind.AUDIO.value, _matching("dub_line", list(keys)))
    ):
        for key in _keys(found, "dub_line") & keys:
            stored[key] = found
    pcm: dict[str, bytes] = {}
    for key, asset in stored.items():
        #: A cache, not a dependency: a line whose stored speech cannot be read is spoken
        #: again rather than failing the dub.
        try:
            clip = (await assets.read(asset.id))[_WAV_HEADER:]
            #: A line stored while the engine's own WAV header was taken for samples still
            #: carries it: unwrapped here, so the line is not spoken again to be rid of a click.
            pcm[key] = speak.strip_wav(clip) or clip
        except Exception:
            #: Not only a missing file: on object storage a missing key is a `ClientError`,
            #: which is neither, and it failed every dub that had one stale line.
            log.warning("dubtrack.line_unreadable", asset=str(asset.id), exc_info=True)
    return pcm


def uploads_of(project: Project, scenes: Sequence[Scene]) -> dict[uuid.UUID | None, list[Scene]]:
    """The lines of each upload, in order. A joined video has one dub per upload, each in that
    upload's own time — the render cuts every clip's slice from its own upload's track."""
    out: dict[uuid.UUID | None, list[Scene]] = {}
    for scene in sorted(scenes, key=lambda s: s.index):
        out.setdefault(scene.source_asset_id or project.source_asset_id, []).append(scene)
    return out


async def lines_of(
    session: AsyncSession, project: Project, scenes: Sequence[Scene], upload: uuid.UUID | None
) -> tuple[list[speak.Cue], int]:
    """What one upload's dub says and where, and how long its track runs.

    Spoken in the project's language — what it is dubbed *into* — which is not always the
    language burnt on: a Burmese dub can carry English subtitles for viewers watching muted.

    Where each line goes, and the two kinds of lane disagree. A lane that keeps the creator's
    footage has a timestamp per scene — the moment it was said — and the speech belongs there.
    A lane that writes its own video has none; its scenes are laid end to end, so a line starts
    where the one before it ended. `source_start_ms or 0` was right for the first and silently
    wrong for the second: a narration preview came back as a dozen sentences stacked into the
    first few seconds.
    """
    from lumina.execution.stages import line_for  # stages imports this module

    heard = project.source_language or project.language
    moments = await _moments(session, scenes)
    cues: list[speak.Cue] = []
    at = 0
    for scene in sorted(scenes, key=lambda s: s.index):
        source_start, duration = moment(scene, moments)
        start = source_start if source_start is not None else at
        cues.append(
            speak.Cue(
                text=line_for(scene, project.language, heard),
                start_ms=start,
                duration_ms=duration,
            )
        )
        at = start + duration

    #: As long as the video, not as long as the last line: audio shorter than the picture is a
    #: preview that stops before the video does.
    total = max((c.start_ms + c.duration_ms for c in cues), default=0)
    footage_id = upload or project.source_asset_id
    if footage_id is not None:
        footage = await session.get(Asset, footage_id)
        if footage is not None and footage.duration_ms:
            total = max(total, footage.duration_ms)
    return cues, total


#: Where a plan keeps, for each dubbed line, the moment it was said in the video and where its
#: voice was placed: `{scene id: {"said": [start, duration], "placed": [start, duration]}}`.
MOMENTS = "dub_moments"


async def _moments(session: AsyncSession, scenes: Sequence[Scene]) -> dict[str, Any]:
    if not scenes:
        return {}
    plan = await session.get(Plan, scenes[0].plan_id)
    found = (plan.content or {}).get(MOMENTS) if plan is not None else None
    return found if isinstance(found, dict) else {}


def moment(scene: Scene, moments: dict[str, Any]) -> tuple[int | None, int]:
    """When this line was said in the video: its start and how long, as the voice is placed
    from — not where the voice put it.

    A dubbed line's own timing is moved to where its voice is (`follow`), so the moment it
    was said is kept beside it. Placing from the moved timing would move every line again on
    each new voice, a little further each time. A line whose timing is no longer what the
    voice set has been moved by hand (or by "Fix the pace"), and that is its moment now.
    """
    kept = moments.get(str(scene.id))
    if isinstance(kept, dict) and kept.get("placed") == [scene.source_start_ms, scene.duration_ms]:
        said = kept.get("said")
        if isinstance(said, list) and len(said) == 2:
            return int(said[0]), int(said[1])
    return scene.source_start_ms, scene.duration_ms


async def follow(
    session: AsyncSession,
    scenes: Sequence[Scene],
    cues: list[speak.Cue],
    spans: list[tuple[int, int]],
) -> int:
    """Each line shown while its voice says it: its timing set to where the voice put it,
    and the moment it was said kept (`moment`). Returns how many lines moved.

    The voice is the clock of a dub, as it is of a narration: a caption that goes before its
    line has been said, or stays after the voice has moved on, reads as out of sync however
    close the voice is to the mouth. A line with no speech, or on a lane with no timestamps,
    keeps its timing.
    """
    if not scenes:
        return 0
    plan = await session.get(Plan, scenes[0].plan_id)
    if plan is None:
        return 0
    kept = dict((plan.content or {}).get(MOMENTS) or {})
    moved = 0
    ordered = sorted(scenes, key=lambda s: s.index)
    for scene, cue, (start, end) in zip(ordered, cues, spans, strict=True):
        if end <= start or scene.source_start_ms is None:
            continue
        kept[str(scene.id)] = {
            "said": [cue.start_ms, cue.duration_ms],
            "placed": [start, end - start],
        }
        if (scene.source_start_ms, scene.duration_ms) != (start, end - start):
            scene.source_start_ms, scene.duration_ms = start, end - start
            moved += 1
    plan.content = {**(plan.content or {}), MOMENTS: kept}
    return moved


@dataclass(frozen=True, slots=True)
class Said:
    """One spoken line against its room: how long the voice takes to say it at the project's
    pace, and how long it has before the next line starts — as `speak.place` measures both."""

    scene: Scene
    text: str
    said_ms: int
    room_ms: int


async def said(
    session: AsyncSession, assets: Any, project: Project, scenes: Sequence[Scene]
) -> list[Said]:
    """Every line already spoken in the project's voice, measured against its room. A line
    not spoken yet in this voice is left out: there is nothing to measure."""
    if not project.voice_id:
        return []
    speed = speed_of(project)
    out: list[Said] = []
    for upload, group in uploads_of(project, scenes).items():
        cues, total = await lines_of(session, project, group, upload)
        keys = [line_key(c.text, voice=project.voice_id, language=project.language) for c in cues]
        pcm = await _stored_pcm(session, assets, set(keys))
        ordered = sorted(group, key=lambda s: s.index)
        #: Up to the line said next, which is not always the one listed next (`speak.place`).
        said_in = sorted(range(len(cues)), key=lambda i: (cues[i].start_ms, i))
        then = {
            i: (cues[j].start_ms if j is not None else total)
            for i, j in zip(said_in, [*said_in[1:], None], strict=True)
        }
        for i, (scene, cue, key) in enumerate(zip(ordered, cues, keys, strict=True)):
            clip = pcm.get(key)
            if clip is None:
                continue
            room = then[i] - cue.start_ms
            natural = len(clip) // speak.WIDTH * 1000 // speak.RATE
            out.append(Said(scene, cue.text, round(natural / speed), room))
    return out


async def state(session: AsyncSession, project: Project, scenes: Sequence[Scene]) -> str:
    """Whether the voice on these lines says what they say now: `none`, `stale` or `ready`.

    `stale` is the one that matters. A line retyped, a cue moved, a different voice picked —
    and the voice generated before still plays, saying the old words at the old times. It is
    read off the fingerprint each track was stored under, so it is exactly "would generating
    again make something different", with no flag of its own to drift.
    """
    if not any(s.vo_asset_id for s in scenes):
        return "none"
    if not project.voice_id:
        return "stale"
    if _narrated(project):
        tracks = {s.vo_asset_id for s in scenes}
        if len(tracks) != 1 or None in tracks:
            return "stale"
        track = await session.get(Asset, next(iter(tracks)))
        want = narration_key(
            [s.script_line for s in sorted(scenes, key=lambda s: s.index)],
            voice=project.voice_id,
            language=narration_language(project),
            speed=speed_of(project),
            volume=volume_of(project),
        )
        return "ready" if track is not None and want in _keys(track, "narration") else "stale"
    for upload, group in uploads_of(project, scenes).items():
        tracks = {s.vo_asset_id for s in group}
        if len(tracks) != 1 or None in tracks:
            return "stale"
        track = await session.get(Asset, next(iter(tracks)))
        cues, _ = await lines_of(session, project, group, upload)
        want = fingerprint(
            cues,
            voice=project.voice_id,
            language=project.language,
            speed=speed_of(project),
            volume=volume_of(project),
            fill=fills(project),
        )
        if track is None or want not in _keys(track, "dub"):
            return "stale"
    return "ready"


@dataclass(frozen=True, slots=True)
class Unspoken:
    """What generating the voice now would have to speak."""

    #: Distinct lines with no speech stored yet: two lines saying the same words are spoken
    #: once, and count once.
    count: int
    #: The scenes those lines are on, in order — so the editor can say which they are.
    scenes: list[uuid.UUID]


async def unspoken_lines(
    session: AsyncSession, project: Project, scenes: Sequence[Scene]
) -> Unspoken:
    """The lines generating the voice now would have to speak — the ones whose words, voice
    or language have no speech stored yet — and the scenes they are on.

    None means the voice is out of date only in *where* its lines sit: a subtitle moved or
    retimed. Then generating again is placement alone, costs no quota, and the editor does it
    without being asked, so the voice follows the subtitles as they are dragged.
    """
    if not project.voice_id:
        return Unspoken(0, [])
    keyed: list[tuple[Scene, str]] = []
    if _narrated(project):
        language = narration_language(project)
        keyed = [
            (s, line_key(s.script_line, voice=project.voice_id, language=language)) for s in scenes
        ]
    for upload, group in ({} if _narrated(project) else uploads_of(project, scenes)).items():
        cues, _ = await lines_of(session, project, group, upload)
        #: `lines_of` makes one cue per scene, in the scenes' order.
        ordered = sorted(group, key=lambda s: s.index)
        keyed.extend(
            (scene, line_key(c.text, voice=project.voice_id, language=project.language))
            for scene, c in zip(ordered, cues, strict=True)
        )
    if not keyed:
        return Unspoken(0, [])
    have = await _stored(session, {key for _, key in keyed})
    missing = [(scene, key) for scene, key in keyed if key not in have]
    return Unspoken(
        count=len({key for _, key in missing}),
        scenes=[scene.id for scene, _ in sorted(missing, key=lambda x: x[0].index)],
    )


async def unspoken(session: AsyncSession, project: Project, scenes: Sequence[Scene]) -> int:
    """How many lines generating the voice now would have to speak (`unspoken_lines`)."""
    return (await unspoken_lines(session, project, scenes)).count


async def unspoken_ms(
    session: AsyncSession,
    project: Project,
    scenes: Sequence[Scene],
    upload: uuid.UUID | None,
    voice: str | None = None,
) -> int:
    """How much speech generating these lines' voice would make: the length of every line
    with no speech stored yet, each counted once however often it is said.

    What generating the voice is charged on. Charging the whole track instead billed every
    re-placing — which the editor does by itself, each time a subtitle is dragged — as though
    all of it had been spoken again: on an hour-long recap, a nudged line cost an hour of voice.
    A line's length is its window; a narrated line has no window until it is said, so its
    current span stands in — the estimate from planning, or how long it took last time.

    `voice` asks the same question of another voice than the project's — the price quoted for
    switching quality, where nothing is stored yet in the new one.
    """
    voice = voice or project.voice_id
    if not voice:
        return 0
    if _narrated(project):
        language = narration_language(project)
        timed = [
            (line_key(s.script_line, voice=voice, language=language), s.duration_ms) for s in scenes
        ]
    else:
        cues, _ = await lines_of(session, project, scenes, upload)
        timed = [
            (line_key(c.text, voice=voice, language=project.language), c.duration_ms) for c in cues
        ]
    have = await _stored(session, {key for key, _ in timed})
    owed: dict[str, int] = {}
    for key, ms in timed:
        if key not in have:
            owed.setdefault(key, max(0, ms))
    return sum(owed.values())


async def _stored(session: AsyncSession, keys: set[str]) -> set[str]:
    """Which of these line keys already have speech stored."""
    if not keys:
        return set()
    have: set[str] = set()
    for found in await session.scalars(
        select(Asset).where(Asset.kind == AssetKind.AUDIO.value, _matching("dub_line", list(keys)))
    ):
        have |= _keys(found, "dub_line")
    return have & keys


#: Fingerprints an audio file is known by besides its first: kept to the most recent few, since
#: an alias only saves re-placing a track, and the list should not grow with every retime.
_ALIASES = 64


def _keys(asset: Asset, field: str) -> set[str]:
    """Every fingerprint this stored audio answers to under `field`."""
    p = asset.provenance or {}
    out = set(p.get(f"{field}_aliases") or [])
    if p.get(field):
        out.add(str(p[field]))
    return out


def _claim(asset: Asset, field: str, key: str) -> None:
    """Record that this audio is what `key` sounds like.

    Stored audio is deduplicated by its bytes, so a second fingerprint can arrive at a file
    the first already labelled — a cue made longer without moving its speech is a different
    fingerprint and the very same track. The first label was never overwritten (another
    lookup depends on it), and so the second was never written at all: the voice read as out
    of date for ever, however often it was generated again. Identical bytes are the same
    audio, so both labels are true; the second is kept as an alias.
    """
    p = dict(asset.provenance or {})
    if not p.get(field):
        p[field] = key
    elif p[field] != key:
        aliases = [k for k in (p.get(f"{field}_aliases") or []) if k != key]
        p[f"{field}_aliases"] = [*aliases, key][-_ALIASES:]
    else:
        return
    asset.provenance = p


def _matching(field: str, keys: list[str]) -> Any:
    """Stored audio known by any of these fingerprints, under its label or an alias."""
    return or_(
        Asset.provenance[field].astext.in_(keys),
        Asset.provenance[f"{field}_aliases"].has_any(array(keys)),
    )


def volume_of(project: Project) -> float:
    """The voice's loudness for this project (`api.schemas.DubAudio.voice_volume`), 1 unset."""
    try:
        volume = float((project.dub_audio or {}).get("voice_volume", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return min(2.0, max(0.0, volume))


def fits_lines(project: Project) -> bool:
    """Whether generating this project's voice shortens the lines too long to say in their
    time (`api.schemas.DubAudio.fit_lines`) — off unless the creator turned it on."""
    return (project.dub_audio or {}).get("fit_lines") is True


def fills(project: Project) -> bool:
    """Whether this project's voice fills each line's window (`RecipeSpec.fills_windows`)."""
    return spec(project.recipe).fills_windows


def speed_of(project: Project) -> float:
    """The voice's pace for this project (`api.schemas.DubAudio.speed`), 1 when unset."""
    try:
        speed = float((project.dub_audio or {}).get("speed", 1.0))
    except (TypeError, ValueError):
        return 1.0
    return min(10.0, max(0.1, speed))


#: The breath after each narrated line, counted as part of it so the cues stay contiguous: a
#: caption stays on screen through the breath after its sentence rather than blinking off.
NARRATION_GAP_MS = 220


def narration_language(project: Project) -> str:
    """What a narration is spoken in: the project's language, which its script is written in.

    Not the first caption language, which it used to be. That is what is *burnt on*, chosen
    as "Subtitled in" — so picking English subtitles for a Burmese narration re-voiced it in
    English, reading a Burmese script, from a voice list fetched for Burmese. What is heard
    and what is read are separate choices, as they are for a dub.
    """
    return project.language


def narration_key(
    texts: list[str], *, voice: str, language: str, speed: float, volume: float
) -> str:
    """What makes a narration this narration: the lines in order, the voice, language, pace and
    level. Not the timings — a narration *makes* the timings."""
    voice = speak.speaker(language, voice)
    digest = hashlib.sha256()
    #: `narration2`: tracks built before engine headers were unwrapped carry a click a line,
    #: and must not be found again.
    digest.update(f"narration2|{len(voice)}:{voice}{len(language)}:{language}".encode())
    digest.update(f"speed:{speed:.2f}volume:{volume:.2f}".encode())
    for text in texts:
        text = respell.said(text, language)
        digest.update(f"{len(text)}:{text}".encode())
    return digest.hexdigest()


async def narration(
    session: AsyncSession, assets: Any, project: Project, scenes: Sequence[Scene]
) -> tuple[Asset, list[int]]:
    """A narrated video's voice: its lines one after another, and how long each took.

    The lane where the voice is the clock — each line is as long as it takes to say, and that
    becomes its cue. Built from the per-line cache, so a reworded line is the only one spoken
    again; the pace and level are applied to the speech already made, so changing either
    speaks nothing and simply re-times the video. Returns the track and every line's span.
    Speaks nothing itself: `say_narration` first, in the light pool.
    """
    texts, voice, language, key = _narration_of(project, scenes)
    speed, volume = speed_of(project), volume_of(project)
    found = await _narrated_as(session, key)
    if found is not None:
        return found, [int(x) for x in found.provenance["spans"]]

    clips = await _lines(
        session, assets, [speak.Cue(t, 0, 0) for t in texts], voice=voice, language=language
    )
    if speed != 1.0:
        clips = [await speak._atempo(c, speed) for c in clips]
    breath = b"\x00\x00" * (NARRATION_GAP_MS * speak.RATE // 1000)
    track = bytearray()
    spans: list[int] = []
    for clip in clips:
        track += clip + breath
        spans.append(len(clip) // speak.WIDTH * 1000 // speak.RATE + NARRATION_GAP_MS)
    audio = speak.wav(await speak._gain(bytes(track), volume))
    asset = await assets.put_bytes(
        audio, kind=AssetKind.AUDIO, mime="audio/wav", duration_ms=sum(spans)
    )
    _claim(asset, "narration", key)
    if not (asset.provenance or {}).get("spans"):
        asset.provenance = {**(asset.provenance or {}), "spans": spans}
    await session.flush()
    log.info("dubtrack.narrated", lines=len(texts), voice=voice, speed=speed, ms=sum(spans))
    return asset, spans


async def say_narration(
    session: AsyncSession, assets: Any, project: Project, scenes: Sequence[Scene]
) -> int:
    """Speak and store whichever of a narration's lines `narration` will need and has no
    speech for — none, when the very narration is stored already. Returns how many."""
    texts, voice, language, key = _narration_of(project, scenes)
    if await _narrated_as(session, key) is not None:
        return 0
    return await _say(session, assets, texts, voice=voice, language=language)


def _narration_of(project: Project, scenes: Sequence[Scene]) -> tuple[list[str], str, str, str]:
    """A narration's lines in order, its voice, its language and its key."""
    texts = [s.script_line for s in sorted(scenes, key=lambda s: s.index)]
    language = narration_language(project)
    voice = project.voice_id or ""
    key = narration_key(
        texts, voice=voice, language=language, speed=speed_of(project), volume=volume_of(project)
    )
    return texts, voice, language, key


async def _narrated_as(session: AsyncSession, key: str) -> Asset | None:
    """The narration stored under this key, with the spans it was timed by."""
    found = await session.scalar(
        select(Asset).where(Asset.kind == AssetKind.AUDIO.value, _matching("narration", [key]))
    )
    return found if found is not None and (found.provenance or {}).get("spans") else None


def _narrated(project: Project) -> bool:
    from lumina.domain.recipes import spec

    return spec(project.recipe).timed_by_narration
