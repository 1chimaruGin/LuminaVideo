"""Lumina's own formats, made the same way as a series made like a sample: a recipe the writer
follows, and the rules and on-screen extras that are the format's own.

Every Series episode goes one way (`execution.stages.like`): facts → script (written from the
recipe, heard by the director) → storyboard → the pictures moved (or not) → the video. What a
format adds is said here: its recipe, its writing rules, and which extras its script fills and
its video shows (the survival clock, the health bar, a title card, a big number, the verdict).

"Could You Survive?" was its own pipeline until 6 Nov 2026, with Stick drawn by code over the
pictures; it is now this recipe, and "you" is drawn into the pictures like any character.
"""

from __future__ import annotations

from typing import Any, Literal

from lumina.intelligence import recipe as rc
from lumina.intelligence import survive

Extra = Literal["clock", "health", "card", "stat", "verdict"]

SURVIVE_IDEAS = [
    "24 hours at the South Pole, in jeans",
    "Lost in the Sahara with one bottle of water",
    "15 seconds in space without a suit",
    "Trapped in a lift for three days",
    "A week on a desert island with only coconuts",
    "A night on Everest's summit ridge",
    "Overboard in the North Atlantic in winter",
    "A heatwave at 50°C with no shade",
]

SURVIVE = rc.Recipe(
    format=(
        "A dry narrated survival explainer: YOU are dropped into an extreme situation, and the "
        "narrator says, minute by minute, what happens to you and why."
    ),
    summary="Could you survive it? Minute by minute, what really happens to you.",
    language="en",
    length_s=60,
    shots=13,
    seconds_per_shot=4.6,
    beats=[
        rc.Beat(name="The hook", share=10, does="'Could you survive …?' with you in the place"),
        rc.Beat(name="The conditions", share=10, does="Where you are, with one number"),
        rc.Beat(
            name="The threats",
            share=45,
            does="Three or four threats in time order, each opening with its time in words",
        ),
        rc.Beat(name="The twist", share=15, does="The thing nobody expects"),
        rc.Beat(name="The verdict", share=10, does="How long you would last, in words"),
        rc.Beat(name="The question", share=10, does="What's the one thing you'd bring?"),
    ],
    hook="A 'Could you survive …?' question, with you already in the place.",
    narration=(
        "One calm, dry narrator talking to YOU, the way a friend tells it, never a textbook; "
        "the humour is in the understatement."
    ),
    on_screen_text=(
        "A survival clock and a health bar throughout; a title card at the start and the end; "
        "a big number for the conditions; the verdict stamped."
    ),
    motion="Stills with slow camera moves, and the moments that matter moving.",
    sound="An understated, tense score that fits the place, quiet under the voice.",
    claims="At most three numbers, the most striking; everything else in plain words.",
    ending=(
        "The verdict, then the question to the viewer: 'What's the one thing you'd bring? Tell "
        "me below.'"
    ),
    look="",
    roles=[
        rc.Role(
            id="you",
            title="You",
            line="Dropped into the situation; everything happens to you.",
            when="every",
        )
    ],
    ideas=SURVIVE_IDEAS,
    avoid=[],
)

#: Said to the writer for "Could You Survive?", with the extras its script fills.
SURVIVE_RULES = (
    "Never gory, never grim: harm shows in the health bar and the clock, and the words dead, "
    "die, death, kill and body (meaning a corpse) are never said — the verdict is how long you "
    "would last, not what happens after. The threats each start with their time in words "
    "('Minute five.', 'Hour one.'). The verdict line starts 'Verdict:' and is a range in words "
    "when the facts give no exact time. The last line asks: 'What's the one thing you'd "
    "bring? Tell me below.'\n"
    "For every shot also give: clock, the survival clock at that moment as HH:MM, never going "
    "back; health, 1.0 at the start, falling as things get worse, never rising. Give a card "
    "{kicker, big, small} on the first shot (the title: 'COULD YOU SURVIVE', the situation, "
    "the place) and the last; a stat {big, small} on the conditions shot and at most two "
    "threats ('-28°C' / 'summer · light wind'); verdict, two to five words, on the verdict shot "
    "('Hours, not a day'). And the script's limit: the clock's end (24:00 for a day, 01:00 for "
    "an hour, 00:15 for fifteen seconds)."
)
SURVIVE_EXTRAS: list[Extra] = ["clock", "health", "card", "stat", "verdict"]

STORY_IDEAS = [
    "What if there is no next life?",
    "The day I almost gave up",
    "A letter to my younger self",
    "Why I started building",
]

#: A story of the creator's own, told by one narrator: most often their own script, word for
#: word (`recipe.stage`); written by the writer only when they give it a topic.
STORY = rc.Recipe(
    format=(
        "A short narrated story told by one calm offscreen narrator: one person, one moment "
        "of their life, and what changes in them."
    ),
    summary="Your story, told in your words, a picture for every line.",
    language="en",
    length_s=75,
    shots=16,
    seconds_per_shot=4.6,
    beats=[
        rc.Beat(name="The hook", share=10, does="A moment that stops the scroll"),
        rc.Beat(name="The trouble", share=30, does="What weighs on the person, shown in their day"),
        rc.Beat(name="The turn", share=35, does="What they hear or see that changes them"),
        rc.Beat(name="The change", share=15, does="The same day, lived differently"),
        rc.Beat(name="The line", share=10, does="One line worth sending to a friend"),
    ],
    hook="Open inside the moment: a feeling the viewer has had, before anything is explained.",
    narration="One warm, unhurried narrator; short sentences; plain words.",
    on_screen_text="Subtitles only.",
    motion="Mostly stills with slow camera moves; the moments that matter move.",
    sound="A soft, emotional score under the voice.",
    claims="At most three numbers, each one felt.",
    ending="A line worth sending, then a question to the viewer.",
    look="",
    roles=[
        rc.Role(
            id="you",
            title="The one it is about",
            line="The person the story follows; everything happens to them.",
            when="every",
        )
    ],
    ideas=STORY_IDEAS,
    avoid=[],
)

#: Each built-in format: its recipe, its rules for the writer and the extras on screen.
BUILT_IN: dict[str, tuple[rc.Recipe, str, list[Extra]]] = {
    "survive": (SURVIVE, SURVIVE_RULES, SURVIVE_EXTRAS),
    "story": (STORY, "", []),
}


def plan(fmt: str, you: survive.Character, *, motion: str, seconds: int = 60) -> dict[str, Any]:
    """An episode's plan for a built-in format, as a series made like a sample keeps one
    (`Episode.character`): its recipe, its rules and extras, its look and "you" as its role."""
    recipe, rules, extras = BUILT_IN[fmt]
    role = recipe.roles[0].model_dump()
    role["description"] = rc.who_design(you)
    return {
        "kind": "recipe",
        "you": you.model_dump(),
        "look": rc.who_look(you),
        "recipe": recipe.model_dump(),
        "rules": rules,
        "extras": list(extras),
        "roles": [role],
        "also": [],
        "motion": motion,
        "seconds": seconds,
    }


__all__ = ["BUILT_IN", "SURVIVE", "SURVIVE_IDEAS", "plan"]
