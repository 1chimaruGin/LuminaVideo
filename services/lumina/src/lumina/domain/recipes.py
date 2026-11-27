"""Every recipe, defined once: the steps it is made of, and what kind of video it is.

A recipe is not a subsystem. It is a list of steps — transcribe, translate, write, plan,
voice, captions, compose … each a job with its own engine — grouped into phases:

- **prepare**: what turns the creator's brief or upload into a plan with scenes.
- **draft**: what the plan needs made before it can be watched (pictures, the narration).
- **voice**: the voice the creator asks for once the words are right.
- **export**: one finished video, per shape.
- **join**: another video added onto this one.
- **tracks**: the captions put into more languages.

Code asks `spec(recipe)` what a recipe does — `.plays_edit`, `.listens`, `.voices_at_draft` …
— and never branches on its name: a flag or a fact of the phases here. So a seventh recipe is
one entry below rather than a change in every module that branches on one.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from lumina.domain.jobs import Stage


class Recipe(StrEnum):
    """A recipe is an entry point into the same steps, not a subsystem of its own."""

    EXPLAINER = "explainer"
    DUB = "dub"
    NARRATE = "narrate"
    RECAP = "recap"
    CLIP_LONG_VIDEO = "clip_long_video"
    SUBTITLE_ONLY = "subtitle_only"


class Phase(StrEnum):
    PREPARE = "prepare"
    DRAFT = "draft"
    VOICE = "voice"
    EXPORT = "export"
    JOIN = "join"
    TRACKS = "tracks"


#: Every recipe's export: captions drawn, then the video put together.
_EXPORT = (Stage.CAPTIONS, Stage.COMPOSE)

#: Every recipe's captions can be put into more languages: the lines translated, then shown.
_TRACKS = (Stage.TRANSLATE,)

#: An upload heard: its speech made ready, and heard if the engine runs here (the asr pool,
#: ffmpeg and local models), then sent to the engine that hears it (the light pool). Two steps
#: because the two halves need different machines.
_LISTEN = (Stage.AUDIO, Stage.TRANSCRIBE)

#: Another upload joined on: heard, its lines laid on the plan, then translated.
_JOIN = (*_LISTEN, Stage.PLAN, Stage.TRANSLATE)

#: A voice: its lines spoken (the light pool, waiting on an engine), then put together (the
#: render pool, ffmpeg). Two steps because the two halves need different machines.
_VOICE = (Stage.SPEAK, Stage.VOICE)

#: A voice over the creator's upload: first its voices taken out of the upload's sound, once
#: (the asr pool, a local model), so the dub can keep the music and effects under it.
_DUB_VOICE = (Stage.SEPARATE, *_VOICE)


@dataclass(frozen=True)
class RecipeSpec:
    """One recipe: its phases of steps, and the facts about it the rest of the code asks."""

    recipe: Recipe
    #: The steps of each phase, in order. A phase a recipe does not have is absent.
    phases: Mapping[Phase, tuple[Stage, ...]]
    #: Begins from a file the creator already has, so nothing can be planned before an upload.
    needs_source: bool = False
    #: Its lines are written about the video rather than heard in it (Recap).
    writes_over_source: bool = False
    #: Hands back the creator's video whole, with something drawn on it — against Clip, which
    #: keeps the moments and drops the rest. Without this Subtitle inherited Clip's cutting.
    keeps_whole_source: bool = False
    #: Rendered from the creator's footage through the project's edit (`project.sequence`).
    plays_edit: bool = False
    #: Another video can be joined onto it: its lines are what is said, so a joined video is
    #: heard and its lines added the same way.
    joins: bool = False
    #: Heard lines that are pieces of one sentence are joined as they are translated
    #: (`translate.translate_segments`'s `join`). Whisper cuts Chinese at every clause — a
    #: median subtitle of 1.4 s, one in five under a second — and what is read or said in
    #: the target is the sentence. Not where the lines are written (a recap, a narration) or
    #: chosen as moments (a clip).
    merges_heard_lines: bool = False
    #: Its clock comes from the narration rather than the footage: a line is as long as it
    #: takes to say, and the picture adapts to the voice.
    timed_by_narration: bool = False
    #: Its voice fills each line's window, slowed a little where it comes in short
    #: (`speak.MIN_TEMPO`). A recap talks over the whole video with the original off, so a
    #: line that ended early left dead air — 13% of one recap, up to 4.6 s at a time; in a dub
    #: the same gap is a pause the speaker took, and is kept.
    fills_windows: bool = False
    #: The pace its voice starts at (`DubAudio.speed`), the creator's to change. A dub's
    #: translated lines run longer than the speech they replace; at the natural pace most of
    #: a drama's did not fit, and 1.5x is the pace creators settled on for it.
    voice_speed: float = 1.0
    #: It can move to another switchable lane after it exists (a subtitle becomes a dub by
    #: adding the voice, and goes back by removing it).
    switchable: bool = False
    #: It takes an upload but works without one (Narrate: footage under the script is welcome,
    #: and with none the lines go on a styled background).
    source_optional: bool = False
    #: The shape a new project starts in, when not the one it was filmed in. A clip is cut out
    #: of a long video to be posted as a short, so it starts vertical.
    shape: str | None = None
    #: The stage names the web app's progress strip shows for this recipe, as it did before
    #: phases existed. Each phase's own steps are on the project (`Project.phases`).
    progress: tuple[Stage, ...] = ()

    def _prepares(self, stage: Stage) -> bool:
        return stage in self.phases.get(Phase.PREPARE, ())

    @property
    def requires_source(self) -> bool:
        """It cannot start without an upload."""
        return self.needs_source and not self.source_optional

    @property
    def listens(self) -> bool:
        """Its upload is heard (or its subtitle file read) to find the lines. Against Narrate,
        whose upload is a bed: the words are already in the box, and listening to the footage
        replaced the creator's script with someone else's speech."""
        return self._prepares(Stage.TRANSCRIBE)

    @property
    def finds_moments(self) -> bool:
        """It keeps only the moments worth posting (Clip), chosen on their own screen."""
        return self._prepares(Stage.ANALYZE)

    @property
    def hears_ahead(self) -> bool:
        """Its making needs only the upload's sound, so it can start from that alone while
        the video is still on its way up — the sound is a twentieth of the video, and an
        upload that took minutes no longer comes before the listening. The video is attached
        when it arrives (`PUT /projects/{id}/source`); nothing that shows or renders the
        picture runs before then. Not a recap, which looks at the picture to write, nor a
        clip, whose first cut is made on the video."""
        return self.listens and not self.writes_over_source and not self.finds_moments

    @property
    def reads_script(self) -> bool:
        """The creator's words are the script — split into lines, never rewritten (Narrate)."""
        return self._prepares(Stage.WRITE) and not self.writes_over_source

    @property
    def lays_pictures(self) -> bool:
        """The creator's own pictures and clips are matched to its lines (Narrate)."""
        return self._prepares(Stage.PICTURES)

    @property
    def draws(self) -> bool:
        """It makes its own pictures (Generate); every other recipe keeps the creator's."""
        return Stage.GENERATE in self.steps

    @property
    def speaks(self) -> bool:
        """A voice is part of what it makes, whenever that voice is spoken."""
        return Stage.VOICE in self.steps

    @property
    def voices_at_draft(self) -> bool:
        """Its voice is spoken with the draft, held and priced with it."""
        return Stage.VOICE in self.phases.get(Phase.DRAFT, ())

    @property
    def steps(self) -> tuple[Stage, ...]:
        """Every step the recipe can run, in phase order, each once."""
        seen: dict[Stage, None] = {}
        for phase in Phase:
            for stage in self.phases.get(phase, ()):
                seen.setdefault(stage)
        return tuple(seen)

    @property
    def keeps_background(self) -> bool:
        """Its voice goes over the creator's upload, whose voices are taken out of its sound
        first so the dub can keep the rest (`Stage.SEPARATE`)."""
        return Stage.SEPARATE in self.steps

    @property
    def voiced_on_request(self) -> bool:
        """Its voice is made when the creator asks — once the words are right — rather than
        with the draft. A dub's voice made at the start found no voice, kept the original
        audio and shipped the creator's own speech."""
        return Stage.VOICE in self.phases.get(Phase.VOICE, ()) and Stage.VOICE not in (
            self.phases.get(Phase.DRAFT, ())
        )

    @property
    def voice_editable(self) -> bool:
        """The editor shows and controls its voice: spoken from lines the creator edits, and
        stale when they change."""
        return Stage.VOICE in self.phases.get(Phase.VOICE, ())


RECIPES: dict[Recipe, RecipeSpec] = {
    spec.recipe: spec
    for spec in (
        # An idea becomes a script, pictures and a narration, all made here.
        RecipeSpec(
            Recipe.EXPLAINER,
            phases={
                Phase.PREPARE: (Stage.PLAN, Stage.TRANSLATE),
                Phase.DRAFT: (Stage.GENERATE, *_VOICE),
                Phase.EXPORT: _EXPORT,
                Phase.TRACKS: _TRACKS,
            },
            progress=(Stage.PLAN, Stage.GENERATE, Stage.VOICE, Stage.CAPTIONS, Stage.COMPOSE),
        ),
        # The creator's own video with a different voice on it: heard, translated, laid out,
        # and spoken when the creator asks, once the subtitles are right.
        RecipeSpec(
            Recipe.DUB,
            phases={
                Phase.PREPARE: (*_LISTEN, Stage.PLAN, Stage.TRANSLATE),
                Phase.VOICE: _DUB_VOICE,
                Phase.EXPORT: _EXPORT,
                Phase.TRACKS: _TRACKS,
                Phase.JOIN: _JOIN,
            },
            needs_source=True,
            keeps_whole_source=True,
            plays_edit=True,
            joins=True,
            merges_heard_lines=True,
            switchable=True,
            voice_speed=1.5,
            progress=(Stage.INGEST, Stage.TRANSCRIBE, Stage.CAPTIONS, Stage.VOICE, Stage.COMPOSE),
        ),
        # The creator writes the words: the script is split into lines (and grown toward the
        # length asked for), the voice says them, and their own footage runs underneath.
        RecipeSpec(
            Recipe.NARRATE,
            phases={
                # Translated only when the form names a spoken language other than the one the
                # script turned out to be in; otherwise the step finds nothing to do.
                Phase.PREPARE: (Stage.WRITE, Stage.PLAN, Stage.PICTURES, Stage.TRANSLATE),
                Phase.DRAFT: _VOICE,
                Phase.VOICE: _VOICE,
                Phase.EXPORT: _EXPORT,
                Phase.TRACKS: _TRACKS,
            },
            needs_source=True,
            source_optional=True,
            timed_by_narration=True,
            progress=(Stage.PLAN, Stage.VOICE, Stage.CAPTIONS, Stage.COMPOSE),
        ),
        # A dub with written words: heard (and watched, when asked), a recap written across the
        # whole of it, then voiced on request and mixed exactly as a dub is.
        RecipeSpec(
            Recipe.RECAP,
            phases={
                Phase.PREPARE: (*_LISTEN, Stage.WRITE, Stage.PLAN),
                Phase.VOICE: _DUB_VOICE,
                Phase.EXPORT: _EXPORT,
                Phase.TRACKS: _TRACKS,
            },
            needs_source=True,
            writes_over_source=True,
            keeps_whole_source=True,
            plays_edit=True,
            fills_windows=True,
            progress=(
                Stage.INGEST,
                Stage.TRANSCRIBE,
                Stage.ANALYZE,
                Stage.CAPTIONS,
                Stage.VOICE,
                Stage.COMPOSE,
            ),
        ),
        # Keeps the source's own frames: its best moments are found and cut, nothing is drawn
        # and nothing is voiced.
        RecipeSpec(
            Recipe.CLIP_LONG_VIDEO,
            phases={
                Phase.PREPARE: (*_LISTEN, Stage.ANALYZE, Stage.PLAN, Stage.TRANSLATE),
                Phase.EXPORT: _EXPORT,
                Phase.TRACKS: _TRACKS,
            },
            needs_source=True,
            plays_edit=True,
            shape="9:16",
            progress=(
                Stage.INGEST,
                Stage.TRANSCRIBE,
                Stage.ANALYZE,
                Stage.CAPTIONS,
                Stage.COMPOSE,
            ),
        ),
        # The cheapest lane, with the clearest job: the video is finished, it just cannot be
        # watched on mute.
        RecipeSpec(
            Recipe.SUBTITLE_ONLY,
            phases={
                Phase.PREPARE: (*_LISTEN, Stage.PLAN, Stage.TRANSLATE),
                Phase.EXPORT: _EXPORT,
                Phase.TRACKS: _TRACKS,
                Phase.JOIN: _JOIN,
            },
            needs_source=True,
            keeps_whole_source=True,
            plays_edit=True,
            joins=True,
            merges_heard_lines=True,
            switchable=True,
            progress=(Stage.INGEST, Stage.TRANSCRIBE, Stage.CAPTIONS, Stage.COMPOSE),
        ),
    )
}


def spec(recipe: str) -> RecipeSpec:
    """The recipe's definition, or the Explainer's for an unknown one.

    Falling back rather than raising is deliberate: an unrecognised recipe should degrade to
    the full pipeline, which is always correct if wasteful, rather than fail a user's upload.
    """
    try:
        return RECIPES[Recipe(recipe)]
    except ValueError:
        return RECIPES[Recipe.EXPLAINER]
