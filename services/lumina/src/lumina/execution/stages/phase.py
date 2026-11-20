"""What every phase's steps are handed: what was asked for, and what the steps so far found.

A phase (`domain.recipes.Phase`) runs as a chain of jobs (`execution.pipeline`), and each of its
steps takes the same two things — an `Ask`, fixed when the phase started, and a `Found`, grown
step by step — and returns the `Found` it leaves for the next. They are one pair of types for
every phase rather than one per phase so the runner can carry them without knowing which phase
it is running; each phase reads only the fields it needs, and says which.

Both travel between jobs as JSON (on the project, and as a DATA asset per step), so each has its
own round trip.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from lumina.intelligence import recap


@dataclass(frozen=True, slots=True)
class Ask:
    """What the creator asked a phase to do: everything its steps need from the request that
    started it, and nothing that only the request knows.

    Making a project reads most of it. Voicing reads none (the voice and the lines are the
    project's). Joining reads `source_asset_id` and `transcript_asset_id` — the upload added.
    Adding caption languages reads `tracks` and `caption_languages`.
    """

    #: The brief, the script, or the name to plan from.
    brief: str
    target_ms: int
    language: str
    #: Whether the creator asked for that length, rather than the form's default.
    target_asked: bool = False
    keep_title: bool = False
    narrator: recap.Narrator = "third"
    look: recap.Look = "frames"
    source_asset_id: uuid.UUID | None = None
    transcript_asset_id: uuid.UUID | None = None
    #: The upload's sound, taken out in the creator's browser: 16 kHz mono WAV, what listening
    #: decodes the video to (`stages.prepare_audio`). Heard instead of the video's own when it
    #: is there and reads; and all there is to hear while the video is still uploading
    #: (`RecipeSpec.hears_ahead`).
    listen_asset_id: uuid.UUID | None = None
    #: Narrate's pictures and clips, in the order they were given.
    pool: tuple[uuid.UUID, ...] = ()
    #: Explainer's one picture, shown under every scene.
    picture: uuid.UUID | None = None
    #: The caption languages to translate the lines into.
    tracks: tuple[str, ...] = ()
    #: The burnt-in languages, in order, once those are translated — or None to leave them be.
    #: Applied at the end, never before: a language on screen with no translation would
    #: export the source words under its name.
    caption_languages: tuple[str, ...] | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            **{k: getattr(self, k) for k in _PLAIN_ASK},
            "source_asset_id": _str(self.source_asset_id),
            "transcript_asset_id": _str(self.transcript_asset_id),
            "listen_asset_id": _str(self.listen_asset_id),
            "pool": [str(i) for i in self.pool],
            "picture": _str(self.picture),
            "tracks": list(self.tracks),
            "caption_languages": (
                list(self.caption_languages) if self.caption_languages is not None else None
            ),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Ask:
        shown = data.get("caption_languages")
        return cls(
            **{k: data[k] for k in _PLAIN_ASK if k in data},
            source_asset_id=_uuid(data.get("source_asset_id")),
            transcript_asset_id=_uuid(data.get("transcript_asset_id")),
            listen_asset_id=_uuid(data.get("listen_asset_id")),
            pool=tuple(uuid.UUID(i) for i in data.get("pool") or ()),
            picture=_uuid(data.get("picture")),
            tracks=tuple(data.get("tracks") or ()),
            caption_languages=tuple(shown) if shown is not None else None,
        )


#: The fields of an `Ask` that JSON carries as they are.
_PLAIN_ASK = ("brief", "target_ms", "language", "target_asked", "keep_title", "narrator", "look")


@dataclass(frozen=True, slots=True)
class Found:
    """What a phase's steps have found so far — and, after the last, what it is charged on."""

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
    #: The upload's speech made ready to hear, by the step before transcription
    #: (`listen.prepare_audio`): the engine it was cut for, its pieces and where someone speaks
    #: — or, from an engine that runs here, what it heard.
    audio: dict[str, Any] = field(default_factory=dict)
    #: The transcript as heard, line by line with timings and words — what the steps after
    #: transcription (moments, a recap, a joined clip's lines) work from.
    heard: list[dict[str, Any]] = field(default_factory=list)
    #: Which of the lines a model wrote, so the editor can mark them.
    grown: list[int] = field(default_factory=list)
    #: The plan the plan step made.
    plan_id: uuid.UUID | None = None
    #: Milliseconds of lines translated — what translation is charged on.
    translated_ms: int = 0
    #: The same, per caption language, where several were translated at once (a joined clip).
    tracks: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            **{k: getattr(self, k) for k in _PLAIN_FOUND},
            "windows": [list(w) for w in self.windows],
            "plan_id": _str(self.plan_id),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Found:
        return cls(
            **{k: data[k] for k in _PLAIN_FOUND if k in data},
            windows=[(int(a), int(b)) for a, b in data.get("windows") or []],
            plan_id=_uuid(data.get("plan_id")),
        )


#: The fields of a `Found` that JSON carries as they are.
_PLAIN_FOUND = (
    "brief",
    "target_ms",
    "moments",
    "lines",
    "words",
    "watched",
    "audio",
    "heard",
    "grown",
    "translated_ms",
    "tracks",
)


def _str(value: uuid.UUID | None) -> str | None:
    return str(value) if value is not None else None


def _uuid(value: Any) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None
