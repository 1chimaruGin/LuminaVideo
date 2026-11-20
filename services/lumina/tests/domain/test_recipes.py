"""Every recipe defined once; every answer the code used to read from a recipe set unchanged.

The recipes each flag holds for are the values the code shipped with when they were sets
(`PLAYS_EDIT`, `VOICED_ON_REQUEST` …) and branches on a recipe's name. If one of them changes, a
behaviour changed — make that a decision, not a side effect of editing a row.
"""

from __future__ import annotations

from lumina.domain.jobs import STAGE_POOL, Pool, Stage
from lumina.domain.recipes import RECIPES, Phase, Recipe, spec

E, D, N, R, C, S = (
    Recipe.EXPLAINER,
    Recipe.DUB,
    Recipe.NARRATE,
    Recipe.RECAP,
    Recipe.CLIP_LONG_VIDEO,
    Recipe.SUBTITLE_ONLY,
)


def _holds(flag: str) -> set[Recipe]:
    return {r for r in Recipe if getattr(spec(r.value), flag)}


def test_what_each_recipe_does_is_what_it_always_did() -> None:
    shipped = {
        "needs_source": {C, S, D, N, R},
        "writes_over_source": {R},
        "keeps_whole_source": {S, D, R},
        "plays_edit": {S, D, R, C},
        "joins": {S, D},
        "timed_by_narration": {N},
        "voiced_on_request": {D, R},
        "voice_editable": {D, N, R},
        "switchable": {S, D},
        #: Every source lane but Narrate, which works with no footage.
        "requires_source": {C, S, D, R},
        #: The lanes that used to branch on their names.
        "listens": {C, S, D, R},
        "finds_moments": {C},
        "reads_script": {N},
        "lays_pictures": {N},
        "draws": {E},
        "speaks": {E, D, N, R},
        "voices_at_draft": {E, N},
    }
    for flag, was in shipped.items():
        assert _holds(flag) == was, flag


def test_only_a_clip_starts_vertical() -> None:
    assert {r: spec(r.value).shape for r in Recipe if spec(r.value).shape} == {C: "9:16"}


def test_the_progress_strip_shows_what_it_did() -> None:
    assert [s.value for s in spec(D).progress] == [
        "ingest",
        "transcribe",
        "captions",
        "voice",
        "compose",
    ]
    assert [s.value for s in spec(E).progress] == [
        "plan",
        "generate",
        "voice",
        "captions",
        "compose",
    ]


def test_every_recipe_prepares_and_exports() -> None:
    for recipe, defined in RECIPES.items():
        assert defined.phases.get(Phase.PREPARE), recipe
        assert defined.phases[Phase.EXPORT] == (Stage.CAPTIONS, Stage.COMPOSE), recipe


def test_only_recipes_that_join_have_a_join_phase() -> None:
    assert {r for r, s in RECIPES.items() if Phase.JOIN in s.phases} == _holds("joins")


def test_every_step_has_a_pool() -> None:
    for defined in RECIPES.values():
        for stage in defined.steps:
            assert stage in STAGE_POOL, stage


def test_an_upload_is_made_ready_in_the_asr_pool_and_heard_from_the_light_pool() -> None:
    """Decoding an upload is ffmpeg, and a local model hears it there too; a hosted engine is
    waited on. Wherever a recipe listens, the sound is made ready first, in a pool of its own —
    not the render pool, where a long Chinese upload held up every export."""
    for recipe, defined in RECIPES.items():
        for phase, steps in defined.phases.items():
            if Stage.TRANSCRIBE in steps:
                at = steps.index(Stage.TRANSCRIBE)
                assert at > 0 and steps[at - 1] is Stage.AUDIO, (recipe, phase)
    assert STAGE_POOL[Stage.AUDIO] is Pool.ASR
    assert STAGE_POOL[Stage.TRANSCRIBE] is Pool.LIGHT


def test_a_voice_is_spoken_in_the_light_pool_and_put_together_in_the_render_pool() -> None:
    """Speaking waits on an engine; putting the track together is ffmpeg. Wherever a recipe
    makes its voice, it is those two steps, in that order, each in its own pool."""
    for recipe, defined in RECIPES.items():
        for phase in (Phase.DRAFT, Phase.VOICE):
            steps = defined.phases.get(phase, ())
            if Stage.VOICE in steps:
                assert steps[-2:] == (Stage.SPEAK, Stage.VOICE), (recipe, phase)
    assert STAGE_POOL[Stage.SPEAK] is STAGE_POOL[Stage.PREVIEW] is Pool.LIGHT
    assert STAGE_POOL[Stage.VOICE] is STAGE_POOL[Stage.AUDITION] is Pool.CPU_RENDER


def test_only_a_recap_fills_its_windows_with_voice() -> None:
    """A recap talks over the whole video with the original off, so a short line is dead air;
    in every other recipe the same gap is a pause in what was said, and is kept."""
    assert [r for r, d in RECIPES.items() if d.fills_windows] == [Recipe.RECAP]


def test_an_unknown_recipe_is_treated_as_an_explainer() -> None:
    assert spec("no-such-lane") is RECIPES[E]
