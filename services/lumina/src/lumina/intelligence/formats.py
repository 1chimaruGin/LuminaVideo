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

import re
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

ORIGINS_IDEAS = [
    "Why are keyboards QWERTY?",
    "Why do jeans have a tiny pocket?",
    "Why does a week have seven days?",
    "Why do we say OK?",
    "Why are shipping containers 20 feet long?",
    "Why is the save icon a floppy disk?",
    "Why are pizza boxes square?",
    "Why do pencils have six sides?",
]

#: Origins: why an everyday thing is the way it is (`research/series/formats.md` §3, the
#: approved jeans pilot). Who started it changes with the topic, drawn once for the episode.
ORIGINS = rc.Recipe(
    format=(
        "A brisk narrated explainer: why an everyday thing is the way it is, traced to one "
        "person, one year and one problem."
    ),
    summary="Why is it like that? One person, one year, one problem.",
    language="en",
    length_s=60,
    shots=13,
    seconds_per_shot=4.6,
    beats=[
        rc.Beat(name="The object today", share=10, does="The everyday thing, and the question"),
        rc.Beat(
            name="What it was for",
            share=20,
            does="What the thing was first made for, and the problem that made it needed then",
        ),
        rc.Beat(
            name="The decision", share=30, does="Who fixed it and how, with the year and place"
        ),
        rc.Beat(name="How it spread", share=20, does="Why everyone copied it"),
        rc.Beat(name="And that's why", share=20, does="Back to today, with a twist"),
    ],
    hook=(
        "The everyday object close up, then the question and the year: 'Why are keyboards "
        "QWERTY? It started in 1874, with a typewriter that kept jamming.'"
    ),
    narration="One curious, brisk, slightly playful narrator talking to the viewer.",
    on_screen_text="A title card with the year it began, and at most two big numbers.",
    motion="Paper cut-outs settling into place and slow pushes; little moves.",
    sound="A light, curious score, quiet under the voice.",
    claims="At most three numbers, the year it began among them; the rest in plain words.",
    ending=(
        "'And that's why…', back to the object today with a twist ('We don't need it any "
        "more. We kept it anyway.'), then a question to the viewer."
    ),
    look="",
    roles=[
        rc.Role(
            id="maker",
            title="The one who started it",
            line="The person whose problem or decision began it.",
            when="topic",
        )
    ],
    ideas=ORIGINS_IDEAS,
    avoid=[],
)

ORIGINS_RULES = (
    "The question in the title is the one answered: say plainly what the thing was first made "
    "for, and every line serves that answer; a fact about something else, however true, is cut. "
    "Name each person or company once, plainly, before they matter. The thing in the question "
    "is in every line and every picture; another invention or detail gets one line at most, and "
    "only if the answer needs it.\n"
    "Follow ONE thread, the object from its problem to today: no detours to other inventions, "
    "no country hopping. The last spoken line starts 'And that's why'. A picture is never "
    "presented as a real archive photograph.\n"
    "Give the first shot a card {kicker: 'ORIGINS', big: the question in at most six words, "
    "small: 'SINCE' and the year}, and the last shot a card {kicker: 'AND THAT\u2019S WHY', "
    "big: the object, small: the twist in at most six words}. Give a stat {big, small} on at "
    "most two shots: the year it began or one striking number ('1873' / 'the first rivet')."
)
ORIGINS_EXTRAS: list[Extra] = ["card", "stat"]

ONE_DAY_IDEAS = [
    "A Roman legionary, AD 79",
    "A servant in an Edo samurai house, 1700",
    "A temple builder at Bagan, 1100",
    "A Viking on a raid, 793",
    "A worker on the Great Pyramid",
    "A plague doctor, 1656",
    "A Silk Road merchant crossing the Taklamakan",
    "A lighthouse keeper, 1890",
]

#: One Day As…: a day in history in the second person (`research/series/formats.md` §2, the
#: approved Rome pilot). "You" changes with the topic, drawn once and kept in every picture.
ONE_DAY = rc.Recipe(
    format=(
        "A second-person history explainer: YOU wake up as someone in the past, and the "
        "narrator walks you through your day, from dawn to night: what you eat, earn and fear."
    ),
    summary="You wake up in the past. This is your day.",
    language="en",
    length_s=60,
    shots=13,
    seconds_per_shot=4.6,
    beats=[
        rc.Beat(name="Wake", share=10, does="The hour and the place you wake in, and who you are"),
        rc.Beat(name="Work", share=30, does="What you do all day, with one surprising detail"),
        rc.Beat(name="Food and pay", share=20, does="One real number, in everyday terms"),
        rc.Beat(name="The danger", share=20, does="The danger you live with"),
        rc.Beat(name="Night", share=10, does="How your day ends"),
        rc.Beat(name="The line", share=10, does="The line that lands, about the rest of your life"),
    ],
    hook=(
        "The hour, the place and who you are, in the second person: 'It's 5 a.m. in Rome, AD "
        "79. You're a legionary, and you march twenty miles before lunch.'"
    ),
    narration="One warm, close narrator, in the present tense and the second person.",
    on_screen_text="A day clock from waking to sleep; a place-and-year card; one pay card.",
    motion="Slow push-ins and drifts over painted scenes; little moves.",
    sound="A warm score of the time and place, quiet under the voice.",
    claims=(
        "At most three numbers, money told in everyday things (a loaf, a day's pay); what "
        "historians do not know is said plainly."
    ),
    ending=(
        "The line that lands ('And you'll do this for twenty-five years.'), then the question: "
        "'Would you take this life? Tell me below.'"
    ),
    look="",
    roles=[
        rc.Role(
            id="you",
            title="You",
            line="The person whose day it is; everything happens to you.",
            when="topic",
        )
    ],
    ideas=ONE_DAY_IDEAS,
    avoid=[],
)

ONE_DAY_RULES = (
    "Second person and present tense throughout. Facts from museums and historians only; what "
    "is not known is said plainly ('No one wrote down his name. We know his tools.'). 'You' is "
    "a real adult of the time and place, the same person in every picture, dressed for it.\n"
    "For every shot also give: clock, the time of your day as HH:MM, from the hour you wake to "
    "the hour you sleep, never going back. Give the first shot a card {kicker: 'ONE DAY AS', "
    "big: who you are in at most four words, small: the place and the year}, and one shot a "
    "stat {big, small} for your pay or a price ('1 loaf' / 'half a day\u2019s pay'). Leave the "
    "script's limit empty."
)
ONE_DAY_EXTRAS: list[Extra] = ["clock", "card", "stat"]

#: The look a format is always drawn in, whoever its characters are; a format not here is
#: drawn in the look of who "you" is, chosen by the creator.
FORMAT_LOOK = {"origins": "collage", "one_day": "painted", "long_con": "longcon"}

#: Words a format's extras show besides the writer's cards, where they differ from Could You
#: Survive?'s (`execution.stages.like.SCREEN_WORDS`).
LABELS: dict[str, dict[str, str]] = {"one_day": {"clock": "YOUR DAY"}}


def picks_you(fmt: str) -> bool:
    """Whether the creator chooses who "you" is (and so the look): not for a format whose
    characters change with its topic and whose look is its own."""
    return fmt not in FORMAT_LOOK


#: Story (Create → Story, 8 Nov 2026): the creator's own characters, who talk in their own voices,
#: with a narrator or without one, in the kind of story they pick. Stills with camera moves.
KINDS: dict[str, str] = {
    "drama": "Drama: real feelings, a small conflict that matters, an ending that lands quietly.",
    "funny": "Funny: everyday comedy; the joke is in character and timing, a twist at the end, "
    "never mean.",
    "love": "Love: warm, a little awkward, two people and one moment that changes things.",
    "horror": "Horror: dread that builds, the unseen more than the seen, one scare near the end; "
    "never gore.",
    "mystery": "Mystery: a question in the first line, clues the viewer can follow, an answer "
    "that was fair.",
    "lesson": "Life lesson: a short story with one point about money, work, family or habit, "
    "shown, never preached.",
    "folk": "Folk & faith: told like an old tale or a teaching story, simple and kind, with its "
    "wisdom in what happens, never in a sermon; respectful of every faith.",
    "bedtime": "Bedtime: gentle and calm for children, nothing frightening, a soft ending.",
    "joke": "A joke, told as a short story. Tell THE JOKE BELOW faithfully: its people, its "
    "situation, EVERY one of its steps in its order, and its punchline. Keep every detail and "
    "every word that says when something happens ('when they finally finished', 'afterwards'): "
    "a step dropped or moved makes the joke fall apart. Never soften, shorten or leave out a "
    "line because it is cheeky or adult; say it plainly, the way the joke does. Keep all its "
    "numbers. The setup is told straight and believable, as if it were true — nobody winks, "
    "nobody hints at the ending. The punchline is the last line, in the joke's own words; "
    "nothing comes after it, and it is never explained. The pictures show only what the joke "
    "tells: nothing it does not say happened is ever seen happening (a wish granted is said, "
    "never shown coming true). The narrator tells it, quoting the characters, in as many lines "
    "as the joke needs; a character may say a short line of their own.",
}

STORY_TALK = (
    "Characters speak. Each shot's 'speaker' is who says its line aloud: a character's id for "
    "words they say themselves — short, natural, the way people really talk, each character in "
    "their own way of talking — or '' for the narrator. A spoken line is only what they say, "
    "never 'he says'. {narrator} Introduce each character by name early, in a line someone "
    "says. Every character on the cast speaks at least once. It is fiction: there is no fact "
    "sheet; invent the story, believable inside its own world, with one clear point.\n"
    "The kind of story: {kind}"
)
WITH_NARRATOR = (
    "The narrator sets the scene and moves time on, in at most a third of the lines; the "
    "characters carry the story."
)
JOKE_NARRATOR = (
    "The narrator tells the joke and moves time on, in as many lines as it needs; the "
    "characters say their own short lines."
)
NO_NARRATOR = "There is no narrator: every line is said by a character; 'speaker' is never ''."

#: The looks a story can be drawn in: drawn characters only, never real-looking people (the
#: creator's ruling on the first sketch, 8 Nov 2026).
STORY_LOOKS = {"cozy": "cozy", "caveman": "cave", "painted": "painted", "anime": "anime",
               "clay": "clay", "water": "water", "beanie": "pop"}  # fmt: skip


_SAID = re.compile(r"^\s*([^:\uff1a]{1,40}?)\s*[:\uff1a]\s*(.+)$")  # a colon, or the full-width one


def speakers_of(lines: list[str], roles: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """A story's own script, line by line: "Grug: I made fire." is Grug's ("I made fire.");
    a line with no character's name before it is the narrator's ('')."""
    by_name = {str(r["title"]).strip().lower(): r["id"] for r in roles}
    said, who = [], []
    for line in lines:
        m = _SAID.match(line)
        speaker = by_name.get(m.group(1).strip().lower(), "") if m else ""
        said.append(m.group(2).strip() if m and speaker else line)
        who.append(speaker)
    return said, who


def story_plan(
    kind: str,
    characters: list[dict[str, Any]],
    *,
    narrator: bool,
    look: str,
    motion: str = "stills",
    seconds: int = 60,
    joke: str = "",
    own_voices: bool = False,
) -> dict[str, Any]:
    """A story's plan (`Episode.character`): its recipe, the talking rules, its characters as the
    roles that stay (each drawn once, then in every picture), and their voices — all one voice,
    the narrator's, unless the creator asks for each character's own."""
    roles: list[dict[str, Any]] = []
    voices: dict[str, str] = {}
    for k, c in enumerate(characters[:4]):
        rid = re.sub(r"[^a-z0-9]+", "", str(c.get("name", "")).lower())[:16] or f"c{k + 1}"
        while rid in {r["id"] for r in roles}:
            rid += str(k)
        roles.append({
            "id": rid,
            "title": str(c.get("name", "")).strip()[:40] or f"Character {k + 1}",
            "line": str(c.get("description", "")).strip()[:200],
            "when": "every",
            "description": str(c.get("description", "")).strip()[:500],
            "sex": c.get("sex") if c.get("sex") in ("male", "female") else "other",
        })  # fmt: skip
        if c.get("voice"):
            voices[rid] = str(c["voice"])
    #: A joke's narrator tells as much of it as the joke needs (8 Nov 2026: held to a third of
    #: the lines, the genie joke lost "when they finally finished" and fell apart).
    told = JOKE_NARRATOR if kind == "joke" else WITH_NARRATOR
    rules = STORY_TALK.format(
        narrator=told if narrator else NO_NARRATOR, kind=KINDS.get(kind, KINDS["drama"])
    )
    if kind == "joke" and joke.strip():
        #: The creator's joke, word for word: the story is this joke, told well.
        rules += f"\n\nTHE JOKE:\n{joke.strip()}"
    return {
        "kind": "recipe",
        "story": {"kind": kind if kind in KINDS else "drama", "narrator": narrator},
        "look": STORY_LOOKS.get(look, "cozy"),
        "recipe": STORY.model_dump(),
        "rules": rules,
        "extras": [],
        "roles": roles,
        "voices": voices,
        "also": [],
        "motion": motion,
        "seconds": seconds,
        #: The joke itself, checked against the script so no step of it is lost.
        "joke": joke.strip() if kind == "joke" else "",
        #: Told in one voice, the narrator's, characters and all (`like.voices_of`), unless the
        #: creator asks for each character's own (8 Nov 2026: "One voice is default").
        "one_voice": not own_voices,
    }


#: Each built-in format: its recipe, its rules for the writer and the extras on screen.
BUILT_IN: dict[str, tuple[rc.Recipe, str, list[Extra]]] = {
    "survive": (SURVIVE, SURVIVE_RULES, SURVIVE_EXTRAS),
    "story": (STORY, "", []),
    "origins": (ORIGINS, ORIGINS_RULES, ORIGINS_EXTRAS),
    "one_day": (ONE_DAY, ONE_DAY_RULES, ONE_DAY_EXTRAS),
}


def plan(fmt: str, you: survive.Character, *, motion: str, seconds: int = 60) -> dict[str, Any]:
    """An episode's plan for a built-in format, as a series made like a sample keeps one
    (`Episode.character`): its recipe, its rules and extras, its look and "you" as its role."""
    recipe, rules, extras = BUILT_IN[fmt]
    roles = [r.model_dump() for r in recipe.roles]
    if picks_you(fmt):
        roles[0]["description"] = rc.who_design(you)
    return {
        "kind": "recipe",
        "you": you.model_dump(),
        "look": FORMAT_LOOK.get(fmt) or rc.who_look(you),
        "recipe": recipe.model_dump(),
        "rules": rules,
        "extras": list(extras),
        "labels": dict(LABELS.get(fmt, {})),
        "roles": roles,
        "also": [],
        "motion": motion,
        "seconds": seconds,
    }


__all__ = [
    "BUILT_IN",
    "FORMAT_LOOK",
    "ONE_DAY",
    "ORIGINS",
    "SURVIVE",
    "SURVIVE_IDEAS",
    "picks_you",
    "plan",
]
