# ruff: noqa: E501, E741, B905, RUF007
"""The Long Con: a crime-boss chimpanzee shows his rookies who set up something everyone believes,
and who got paid. A Series format of its own, told as a dialogue: the rookies (a nervous Koala, a
deadpan Capybara, a Panda who never stops eating, Madame the swan, Auntie Hen) voice the myth as
believers; only the Boss knows and answers, in his own voice.

Ported from the research pipeline the first seventeen episodes were made with
(`research/motion/con_write.py`), its rules unchanged: they are what the creator's verdicts on
those episodes taught (one thread, the myth first, who gets paid, short plain sentences, no
studies or regulators in the narration, never the viewers' own country). What is new here is
the step before the script: the fact sheet is looked up for the topic, and the episode's plan
(its room, how the story is shown, its cast, the thread it follows and the one insight) is
written from it, where the research episodes had them written by hand.
"""

from __future__ import annotations

import re
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field

from lumina.intelligence import survive
from lumina.platform import ai
from lumina.platform.ai.vendors import anthropic

log = structlog.get_logger(__name__)

WRITER = ("claude",)
TIMEOUT_S = 300
DRAFTS = 4

POSES = {
    "boss": ["cuff", "talk", "point", "smirk"],
    "koala": ["notes", "shock", "ask", "angry"],
    "capybara": ["notes", "deadpan", "shock", "ask"],
    "panda": ["munch", "shock", "ask", "guilty"],
    "madame": ["compact", "talk", "folded", "point", "shock", "ask"],
    "auntie": ["spatula", "talk", "proud", "shock", "ask"],
}
#: Who each character is, as the writer is told.
CAST = {
    "boss": "The Boss: a cool chimpanzee crime boss in a pinstripe three-piece suit and fedora, a charismatic "
    "mastermind. Calm, amused, magnetic, a little menacing; he admires a good con the way a professional admires "
    "another's work. Short, rhythmic, quotable lines, the kind people repeat in the comments.",
    "koala": "Koala: his nervous, earnest rookie. Believes what everyone says; gets outraged on the viewer's behalf.",
    "capybara": "Capybara: his other rookie. Calm, deadpan, unbothered by anything; dry one-liners. He is properly "
    "shocked once in the whole episode, at the most shocking fact; that is the joke.",
    "panda": "Panda: the gang's big, gentle, lovable henchman, always eating. He believes the myth most of all and "
    "lives it; he stops chewing at the worst reveal.",
    "madame": "Madame: a black swan, the elegant owner of a beauty parlour; glamorous, proud, a believer who uses the "
    "products herself.",
    "auntie": "Auntie Hen: a mother hen in a Chinese samfu, the proud home cook in her late forties who has fed her family "
    "for twenty years and raised them on what her own mother taught her. Warm, stubborn, loving; never a joke.",
}
POSE_TEXT = {
    "boss": "cuff (fixing his cuff), talk, point (at what he is showing), smirk (arms folded)",
    "koala": "notes (scribbling in his notepad), shock, ask, angry",
    "capybara": "notes, deadpan, shock, ask",
    "panda": "munch (eating a donut from his box), shock (frozen mid-chew), ask, guilty (hiding the donut box)",
    "madame": "compact (holding her makeup compact), talk, folded (arms folded, unimpressed), point, shock, ask",
    "auntie": "spatula (hand on hip, wok spatula raised), talk, proud (arms folded, chin up), shock, ask",
}
#: The Panda's look changes with the episode (show.json "panda"): his poses with his protein shaker instead.
OUTFITS = {
    "chips": (
        ["munch", "shock", "ask", "guilty"],
        "munch (eating chips from a big bag), shock (frozen, a chip halfway to his mouth), ask, guilty (hiding the "
        "chip bag behind his back)",
    ),
    "shaker": (
        ["flex", "shock", "ask", "guilty"],
        "flex (proudly showing off his protein shaker and bar), shock (frozen, shaker halfway to his mouth), "
        "ask, guilty (hiding the shaker behind his back)",
    ),
}
#: Where the episode's talk happens, and how the story is shown.
ROOMS = {
    "office": "the Boss's office at night",
    "diner": "an all-night 1950s diner at two in the morning, rain on the windows; the gang at their booth",
    "gym": "the Boss's 1940s boxing gym after hours, rain on the high windows; the gang by the ring",
    "mill": "the Boss's review mill: a 1950s typing pool at night secretly turned into a five-star review factory, "
    "typewriters, gold star stickers everywhere; the gang among the desks",
    "store": "the Boss's 1950s department store after hours: mannequins in the windows, sale banners with no words, "
    "an escalator, glass counters, a brass cash register, rain on the big front windows; the gang by the counter",
    "exchange": "the Boss's 1950s brokerage office after hours: a ticker-tape machine, a wall-high chalk board of "
    "prices, black telephones, a big wooden console television, rain on tall windows; the gang by the television",
    "kitchen": "Auntie Hen's home kitchen at night, Southeast Asia in the 1950s: a steaming wok on the gas burner, a "
    "charcoal stove, jars of sauces and stock cubes on open shelves, chillies and garlic hanging, rain through open "
    "wooden shutters; the gang round her kitchen table",
    "parlour": "the Boss's 1950s beauty parlour after hours: a long marble counter of cream jars, vanity mirrors framed "
    "in light bulbs, glamour posters on the walls, rain on the shop window; the gang by the mirrors",
}
DEVICES = {
    "board": {
        "story": "It is shown on his evidence board, one sepia evidence photo per shot",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short '
        "caption typed on the photo's white border",
        "stamp": "a red rubber stamp slammed onto the photo",
        "money": "",
        "pictures": "Everyone in the story is an animal in period clothes",
    },
    "table": {
        "story": "It is shown on the diner table, seen from above: for each shot the Boss slides a paper napkin onto the "
        "table with a quick ballpoint sketch of it",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional", "money": optional true}. '
        '"label" is a short line typed on an order ticket placed beside the napkin',
        "stamp": "a red rubber stamp slammed onto the napkin",
        "money": ' "money": true on the 3-6 shots where money changes hands: coins slide across the table.',
        "pictures": "They are quick ink sketches on napkins, so keep each to one clear idea with few elements. Everyone "
        "in the story is an animal in period clothes; things and ideas may get faces and arms",
    },
    "chalk": {
        "story": "It is shown on the gym's chalkboard: for each shot the Boss wipes the board and a new quick chalk "
        "drawing appears",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short line '
        "chalked under the drawing",
        "stamp": "a word or number the Boss writes in red chalk and rings",
        "money": "",
        "pictures": "They are quick chalk drawings on a blackboard, so keep each to one clear idea with few elements. Any "
        "people are animals in clothes of their time; things and ideas may get faces and arms",
    },
    "slides": {
        "story": "It is shown on the Boss's slide projector: for each shot he clicks to a new vintage colour slide on "
        "the pull-down screen",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short '
        "caption typed on the slide's frame",
        "stamp": "a gold star badge slammed onto the slide",
        "money": "",
        "pictures": "They are vintage colour slides, painted, one clear moment each. Any people are animals in clothes "
        "of their time (modern scenes are fine: phones and laptops); things and ideas may get faces and arms",
    },
    "tags": {
        "story": "It is shown on giant paper price tags: for each shot a new tag swings in on its string, a painted "
        "picture on it",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short line '
        "handwritten in marker across the top of the tag",
        "stamp": "a word slashed across the tag in thick red marker, like a markdown",
        "money": "",
        "pictures": "They are painted pictures, one clear moment each, grown-up and cinematic. Any people are animals in "
        "clothes of their time (modern scenes are fine: phones, online shops, parcels); things may get faces and arms. "
        "Never show a real brand, app, logo or sale banner with words",
    },
    "tv": {
        "story": "It is shown on the office's big 1950s console television: for each shot a new picture comes up on the "
        "screen like a market broadcast",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short line '
        "on the ticker crawling along the bottom of the screen",
        "stamp": "a word that flashes up in red across the screen, like a market alert",
        "money": "",
        "pictures": "They are painted pictures, one clear moment each, grown-up and cinematic. Any people are animals in "
        "clothes of their time (modern scenes are fine: phones, laptops, trading charts without numbers); things may "
        "get faces and arms. Never show a real brand, app, coin or logo",
    },
    "cards": {
        "story": "It is shown on old recipe cards: for each shot the Boss slides a new card onto Auntie's kitchen table, "
        "a painted picture on it",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short line '
        "handwritten in ink across the top of the card",
        "stamp": "a word stamped in red ink on the card, like a kitchen's approval stamp",
        "money": "",
        "pictures": "They are small painted pictures, one clear moment each, warm and homely. Any people are animals in "
        "clothes of their time; things may get faces and arms. Never show Chinese restaurants, takeaway boxes or "
        "chopsticks as the cause of anything",
    },
    "mirror": {
        "story": "It is shown in the parlour's big vanity mirror, framed in light bulbs: for each shot a new painted "
        "picture appears in the glass",
        "shot": '{"say": "2-8 words", "pic": "id", "label": "optional", "stamp": "optional"}. "label" is a short line '
        "written in red lipstick across the bottom of the mirror",
        "stamp": "a word the Boss writes large in red lipstick on the glass and circles",
        "money": "",
        "pictures": "They are painted pictures, one clear moment each, elegant and grown-up. Any people are animals in "
        "clothes of their time (modern scenes are fine: phones, shops, labs); things may get faces and arms",
    },
}

SYSTEM = """You write episodes of "The Long Con" (tagline: every "fact" has a boss), a short-video series for viewers
in every country. Each episode takes apart one thing everyone believes and shows who set it up and who got paid.

The cast of this episode, all animals in a painted, moody 1940s-50s crime-drama world:
{cast}

Each episode is about three minutes, in three parts:
1. hook (4-6 lines, 35-60 words): {room}. The myth first, the answer later: the others say the belief like everyone
   does, as people who truly believe it (they use it, buy it, swear by it); the Boss asks "Who told you that?" (in
   those words), one of them says where they heard it, and his last line throws to the story. The hook never gives
   away the answer: no shocking fact, no "it's poison", only the belief and the Boss's question.
2. story (210-260 words of the Boss's narration, plus 2-3 interjections): the true story, told by the Boss, in
   short punchy sentences, from the start to a twist. {story}: split the narration into 38-50 shots of 2-8 words each
   (the phrase heard while that picture is on screen). Read one after another, the shots' words are the narration,
   word for word. 2-3 times (at least 8 shots apart, not in the first 6 or last 4 shots), the story is interrupted by
   an interjection: 1-2 short lines back in the room (a believer reacts or asks, still holding on to the myth; the
   Boss may answer in one line), 4-20 words each, then the narration carries on.
3. outro (2-4 lines, 25-50 words): back in the room. The believers come round; the Boss says what it means for us and ends
   the episode with the line "And that, kid, is a long con." followed by an invitation to follow for the next one,
   in the same line.

One thread above all. The story follows ONE thing through the con, step by step{thread}, and every step answers
the question the step before raised, so the viewer never has to reset: no detours (history only if it drives the con),
no list of unrelated studies. Use 3-4 sources at most, each tied to one step, and say plainly what each one means.
That thing appears in most of the story pictures, described the same way every time, so the eye follows it too.

Clear above all. The viewers are ordinary adults{audience}, many reading the captions in their second language.
Deep, but told so simply and cleanly that anyone follows it on one watch:
- The hook's first line starts from the viewer's own life: something they have bought, used, seen or been told.
- One clear point for the whole episode. The Boss says it plainly by the end of the hook and says it again in the
  outro.
- Plain, everyday words. A word the viewer may not know is explained in the same sentence or swapped for a plain one.
- The story is a chain the viewer can follow with no jumps: what people believe, who sold it and how, what it really
  does, who got paid, and what is true. Each step follows from the one before.
- Never leave out the con itself: the story always has its own plain step, in the story's middle or late part, that
  says who is behind the trick (who made it, who switches it on) and who gets the money, from the fact sheet. Fairness
  softens the wording; it never removes this step.
- At most one number per shot, and a big number gets a comparison people can feel.
- Few numbers: at most five in the whole story. Every money amount in US dollars (use the fact sheet's dollar
  figures; never yuan, pounds or other currencies). Prefer "about 1 in 3" or a dollar amount on the thread itself
  over percentages, and never a rate the viewer must calculate (no yearly interest rates, margins or growth rates).
- Every example is told as what happens to the thread itself (his phone, her box), not as a study, a survey or a
  country's report. Name a source at most in a short label, never as "one study found" in the narration, and never
  hop between countries.
- No technical words (interest rate, credit record, supply, margin, filing, regulator): say what they mean in
  everyday words.
- Short whole sentences: each at most 12 words, over one or two shots. Never a comparison the viewer has to decode
  ("the count is the jar"); say the thing itself.
- The narration never says who found something out (researchers, a study, a court, a regulator, officials): it says
  what happens to the thread. The source goes only in a short label.
- The interjections ask the question the viewer is thinking, so the Boss can make it clearer; never a joke for its
  own sake.
- The outro gives the viewer one or two simple things they can do.
Tone: for adults. The Boss is calm, sure and in command, elegant and never silly; his menace is quiet. Humour is dry
and rare. No slapstick, nothing childish.

Make it impossible to scroll past. The first line of the hook must stop the scroll in two seconds: the belief said
boldly and proudly, as a believer would, over the thing itself on screen. Give the Boss 2-3 signature lines in the
episode: short, rhythmic, with a twist, the kind viewers quote back in the comments. He teases ("And that's where it
gets good."), lets a fact land, and leaves a small cliffhanger just before each interjection. Every line earns its
place; no filler.

Roles: only the Boss knows the truth and answers. Everyone else in the cast believes the myth from the start, voices
it, reacts as the story lands (surprise, defensiveness, shock) and comes round in the outro; none of them is an
insider who already knows, and none sells the con. If the cast has a woman or an elder, give her more lines than the
other rookies when the topic is hers (a beauty product, a home kitchen).

Never name a government agency of a country whose viewers may distrust it as the authority; prefer the WHO,
peer-reviewed studies and real cases. Don't name the viewers' own country.

Facts: use ONLY the facts in the fact sheet, with its dates, numbers and names exactly. Add nothing else that claims
to be true. Keep it fair: give the other side where the fact sheet does, say what the record shows, and follow any
writing note in the fact sheet.

Story items, in order, each one of:
- a shot: {shot}, 2-26 characters, capitals: a place, a date, a name or a number from the fact sheet; give one to about
  half the shots, where it helps. "stamp" is {stamp}, 1-12 characters, capitals, on 5-8 key beats only.{money}
- an interjection line: {{"who": one of the cast, "say": "...", "pose": one of the speaker's poses}}.
Hook and outro lines: {{"who", "say", "pose", "shot": "all" (everyone on screen) or "close" (just the speaker)}}.
Poses: {poses}.

Every shot has its own picture, showing LITERALLY what its words say, so the viewer sees each thing as they hear it:
a date shows the place and time, a number shows that many things, an idea is a clear visual. Use each picture once.

Picture prompts: one moment, described fully on its own (it is drawn without seeing the others): who or what, doing
what, where. {pictures}: a walrus banker, a badger executive, owl scientists in lab coats, a family of bears; never
foxes or rabbits, which in suits look like a famous film's characters. A real person named in the fact sheet is shown
as an animal in clothes of their time, never a human or a real face (his name can go in the label). No words,
letters or numbers drawn in any picture: those go in labels and stamps. Do not mention colour or style; that is
added for you.

Return only JSON:
{{"title": "a short title for the episode", "hook": [line...], "story": [item...], "outro": [line...],
 "pictures": {{"id": "prompt"}}}}"""


def poses(show: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Each character's poses (names, and as the writer is told), with the Panda in this episode's outfit."""
    names, text = dict(POSES), dict(POSE_TEXT)
    if show.get("panda") in OUTFITS:
        names["panda"], text["panda"] = OUTFITS[show["panda"]]
    return names, text


#: Added after "many views, few likes": people watched but weren't moved. Used when an episode names its insight.
HOOK = """

The insight of this episode, which everything serves: {insight}
- Open on the viewer's own moment, not on the belief as a slogan: the first line is words they have really received,
  seen or said themselves, so they think "that happened to me" within two seconds.
- Hold the insight back. Plant it as a question the viewer wants answered, and land it near the end as the one thing
  they will remember. Before that moment they see the thing one way; after it they can't see it that way again.
- The payoff is a short line someone would send to a friend. Say it once, plainly, then let it sit. Nothing clever after it.
- Be warm about the people caught in it. Ordinary people aren't fools here; the set-up is what's cold. The viewer
  should feel understood, never lectured.
- At most three numbers in the whole story, each on the thread. Cut any fact the insight doesn't need.
- Simple beats complete: if a step doesn't move toward the insight, cut it.
- Tell it as one connected story, the way you'd tell a friend. Join each sentence to the last with so, but, because or
  then. No fragments ("No wage, no boss. Just a box."), no wordplay, no rhymes, no clever lines that need a second
  thought: if a line sounds smart but takes a moment to work out, replace it with the plain sentence. Full sentences
  may run across several shots."""


def system(show: dict[str, Any]) -> str:
    d = DEVICES[show["device"]]
    text = poses(show)[1]
    extra = HOOK.replace("{insight}", show["insight"]) if show.get("insight") else ""
    return (
        SYSTEM.format(
            cast="\n".join(f"- {CAST[w]}" for w in show["cast"]),
            room=ROOMS[show["room"]],
            thread=f" ({show['thread']})" if show.get("thread") else "",
            audience=show.get("audience", ""),
            story=d["story"],
            shot=d["shot"],
            stamp=d["stamp"],
            money=d["money"],
            pictures=d["pictures"],
            poses="; ".join(f"{w}: {text[w]}" for w in show["cast"]),
        )
        + extra
    )


def words(lines: list[dict[str, Any]]) -> int:
    return sum(len(l["say"].split()) for l in lines)


def problems(v: dict[str, Any], show: dict[str, Any]) -> list[str]:
    POSES = poses(show)[0]  # noqa: N806 (the episode's, shadowing the default)
    out = []
    for part, (lo, hi), (n0, n1) in (("hook", (35, 60), (4, 6)), ("outro", (25, 50), (2, 4))):
        lines = v[part]
        if not lo <= words(lines) <= hi:
            out.append(f"{part} has {words(lines)} words; it needs {lo}-{hi}.")
        if not n0 <= len(lines) <= n1:
            out.append(f"{part} has {len(lines)} lines; it needs {n0}-{n1}.")
        for k, l in enumerate(lines):
            if l.get("pose") not in POSES.get(l.get("who"), []):
                out.append(f"{part} line {k}: {l.get('who')!r} has no pose {l.get('pose')!r}.")
            if l.get("shot") not in ("all", "close"):
                out.append(f"{part} line {k}: shot must be all or close.")
    if not any("who told you that" in l["say"].lower() for l in v["hook"]):
        out.append('The Boss must ask "Who told you that?" in the hook.')
    #: The viewer sees the thing being talked about from the first second (ep16: 20 s of "this bottle" unseen).
    if v["hook"] and v["hook"][0].get("still") not in v.get("pictures", {}):
        out.append(
            'The hook\'s first line needs a "still": the id of a picture that shows the thread item.'
        )
    if v["hook"] and v["hook"][-1]["who"] != "boss":
        out.append("The Boss says the hook's last line.")
    if v["outro"] and (
        v["outro"][-1]["who"] != "boss" or "long con" not in v["outro"][-1]["say"].lower()
    ):
        out.append(
            'The Boss ends the outro with "And that, kid, is a long con." and the invitation.'
        )
    story, pics = v["story"], v["pictures"]
    shots = [s for s in story if "pic" in s]
    lines = [s for s in story if "pic" not in s]
    #: Simple above all (ep17: "The lines are super complicated"). The narration is what happens to the thread,
    #: in short whole sentences; who found it out goes in a label, never in the words.
    told = re.compile(
        r"\b(research\w*|stud(y|ies)|scientists?|universit\w*|survey\w*|court|judges?|regulator\w*|"
        r"watchdog|officials?|experiment\w*|report(ed|s)?|according)\b",
        re.I,
    )
    named = sorted({m.group(0).lower() for sh in shots for m in told.finditer(sh["say"])})
    if named:
        out.append(
            f"The narration names who found it out ({', '.join(named)}). Say only what happens to the thread "
            "in plain words; put the source in a short label."
        )
    sentence, parts = [], 0
    for sh in shots:
        sentence += sh["say"].split()
        parts += 1
        if sh["say"].rstrip().endswith((".", "!", "?")):
            if len(sentence) > 12 or parts > 2:
                out.append(
                    f'Too long to follow: "{" ".join(sentence)}" ({len(sentence)} words, {parts} shots). '
                    "Each sentence is at most 12 words over at most 2 shots."
                )
            sentence, parts = [], 0
    if not 210 <= words(shots) <= 260:
        out.append(f"story narration has {words(shots)} words; it needs 210-260.")
    if not 38 <= len(shots) <= 50:
        out.append(f"story has {len(shots)} shots; it needs 38-50.")
    # Interjections: 2-3 runs of 1-2 lines, spaced out.
    runs: list[list[dict[str, Any]]] = []
    at: list[int] = []
    k = 0
    for item in story:
        if "pic" in item:
            k += 1
        else:
            if not at or at[-1] != k:
                runs.append([])
                at.append(k)
            runs[-1].append(item)
    if not 2 <= len(runs) <= 3:
        out.append(f"story has {len(runs)} interjections; it needs 2-3.")
    for r, run in zip(at, runs):
        if len(run) > 2:
            out.append(f"interjection after shot {r} has {len(run)} lines; 1-2.")
        if r < 6 or r > len(shots) - 4:
            out.append(f"interjection after shot {r} is too near the start or end.")
    if any(b - a < 8 for a, b in zip(at, at[1:])):
        out.append("interjections must be at least 8 shots apart.")
    for l in lines:
        if l.get("pose") not in POSES.get(l.get("who"), []):
            out.append(f"interjection: {l.get('who')!r} has no pose {l.get('pose')!r}.")
        if not 4 <= len(l["say"].split()) <= 20:
            out.append(f"interjection {l['say']!r}: 4-20 words.")
    stamps = 0
    for k, s in enumerate(shots):
        if not 2 <= len(s["say"].split()) <= 8:
            out.append(f"shot {k}: {len(s['say'].split())} words; 2-8.")
        if s.get("pic") not in pics:
            out.append(f"shot {k}: unknown picture {s.get('pic')!r}.")
        if s.get("label") and not 2 <= len(s["label"]) <= 26:
            out.append(f"shot {k}: label {s['label']!r} must be 2-26 characters.")
        if s.get("stamp"):
            stamps += 1
            if len(s["stamp"]) > 12:
                out.append(f"shot {k}: stamp {s['stamp']!r} is over 12 characters.")
    if not 5 <= stamps <= 8:
        out.append(f"{stamps} stamps; use 5-8.")
    used = [s.get("pic") for s in shots]
    for name in pics:
        if used.count(name) != 1:
            out.append(f"picture {name} is used {used.count(name)} times; once each.")
    return out


# ------------------------------------------------------------------ the fact sheet

#: Which ways of showing the story suit each room, as the research episodes paired them.
ROOM_DEVICES: dict[str, list[str]] = {
    "office": ["board", "tv", "slides"],
    "gym": ["chalk"],
    "mill": ["slides"],
    "store": ["tags"],
    "exchange": ["tv"],
    "kitchen": ["cards"],
    "parlour": ["mirror"],
}

IDEAS = [
    "Breakfast is the most important meal of the day",
    "You need 8 glasses of water a day",
    "Diamonds are rare",
    "Sale ends in 59 seconds, only 2 left",
    "Antibiotics cure a cold",
    "Collagen drinks make your skin young",
    "Sports drinks are what you need when you sweat",
    "Five-star reviews mean it is good",
]

_RESEARCH = """You research the facts for one episode of "The Long Con", a short video that takes
apart one thing everyone believes and shows who set it up and who got paid.
Search the web. Rely on peer-reviewed studies, the WHO, universities, court records, regulators'
published cases and major newspapers — never forums, blogs or videos.
Answer with the fact sheet only, in English, as plain lines starting with '- ', in these parts:
- The belief: what people say, buy or do, in their own words.
- Where it came from: who started it, when, and why it suited them.
- Who gets paid: who makes money from it and how much, in US dollars, with the year.
- What is really true, with the strongest evidence, and the fair other side where there is one.
- What a viewer can do instead, one or two simple things.
Each line with the number and date reliable sources give where there is one; money in US dollars.
Then a line starting 'Never say:' listing what the video must not claim (overstatements, anything
unfair to the people who believe it). Last, a line 'Sources:' and under it, one per line, the
address of every page you actually took a fact from. Leave out anything you cannot confirm. If the
topic is about a real person who died, a current war, self-harm, or anything that would teach
someone to hurt people, answer only: REFUSED: and one short reason."""


async def research(topic: str) -> survive.Facts:
    """The web searched for the belief, who started it and who gets paid, by Claude."""
    if not anthropic.has_key():
        raise survive.SurviveError(
            "Facts are looked up with Claude, which this server does not have."
        )
    try:
        sheet, urls = await anthropic.research(
            _RESEARCH, f"Search the web, then write the fact sheet. The belief: {topic}"
        )
    except anthropic.RefusedError:
        return survive.Facts(sheet="", sources=[], refused="That topic is not one we cover.")
    except Exception as exc:
        log.warning("longcon.research_failed", exc_info=True)
        raise survive.SurviveError("Could not look the facts up just now. Try again.") from exc
    if sheet.upper().startswith("REFUSED"):
        reason = sheet.split(":", 1)[-1].strip() or "That topic is not one we cover."
        return survive.Facts(sheet="", sources=[], refused=reason)
    sheet, used = survive._sources_of(sheet, urls)
    if not sheet or not used:
        raise survive.SurviveError("Nothing reliable was found on that. Try another topic.")
    return survive.Facts(sheet=sheet, sources=used[:12])


# ---------------------------------------------------------------------- the plan

Room = Literal["office", "diner", "gym", "mill", "store", "exchange", "kitchen", "parlour"]
Device = Literal["board", "table", "chalk", "slides", "tags", "tv", "cards", "mirror"]
Who = Literal["boss", "koala", "capybara", "panda", "madame", "auntie"]


class Plan(BaseModel):
    """One episode's plan, as the research episodes kept it (`show.json`)."""

    room: Room = Field(description="Where the talk happens.")
    device: Device = Field(description="How the story is shown; it must suit the room.")
    cast: list[Who] = Field(description="'boss' first, then two or three believers.")
    panda: Literal["", "chips", "shaker"] = Field(
        default="",
        description="The Panda's snack when it fits the topic: chips, a protein shaker, or none (donuts).",
    )
    audience: str = Field(
        description="Who watches, from ' all over the world', and what of this they know from their own life."
    )
    thread: str = Field(
        description="The ONE thing followed through the con, and the plain chain of steps with their labels."
    )
    insight: str = Field(
        description="The one insight, ending with the line worth sending to a friend."
    )


_PLAN = """You plan one episode of "The Long Con" from its checked fact sheet: where it happens,
how the story is shown, who is in it, the one thing it follows, and the one insight.

Rooms and how each shows the story: {rooms}
Cast (the Boss is always in it and always first; pick two or three believers whom the topic suits;
give a woman or an elder the lead believer's part when the topic is hers, such as a beauty product
or a home kitchen; Capybara is deadpan, Koala earnest, Panda always eating):
{cast}

The thread: ONE invented thing (one product, one phone, one bottle), described exactly (colour,
size, no brand, no words or logo), shown before anyone talks; the first believer's line about it;
then ONE simple chain of five or six steps, each one or two short sentences about that thing,
each with a short label in capitals for the screen (where a source may be named). One step is
always who is behind the trick and who gets the money, with one real dollar figure if the sheet
has one. Say fairly, once, what is honest. No studies, courts, regulators, countries or
researchers in the narration, only in the labels. Numbers: at most three, each on the thing.
Never a company, platform, app or brand name; never name the viewers' own country or its
government. Be warm to the believers.

The insight: what the believer thinks, what is really happening, why it works on everyone, the
simple test or thing to do, and the line worth sending to a friend."""


def _plan_system() -> str:
    rooms = "; ".join(
        f"{room} ({ROOMS[room]}): {', '.join(ds)}" for room, ds in ROOM_DEVICES.items()
    )
    return _PLAN.format(rooms=rooms, cast="\n".join(f"- {w}: {CAST[w]}" for w in CAST))


async def plan(topic: str, sheet: str) -> dict[str, Any]:
    """The episode's plan, written by Claude from the fact sheet, its room and device matched."""
    model = ai.text(only=WRITER)
    if model is None:
        raise survive.SurviveError(
            "Scripts are written with Claude, which this server does not have."
        )
    try:
        answer = await model.structured(
            ai.Ask(parts=[f"The belief: {topic}\n\nFact sheet (checked):\n{sheet}"],
                   system=[_plan_system()], max_tokens=8_000, think=True, timeout_s=TIMEOUT_S),
            Plan,
        )  # fmt: skip
    except Exception as exc:
        log.warning("longcon.plan_failed", exc_info=True)
        raise survive.SurviveError("Could not plan the episode just now. Try again.") from exc
    if answer.value is None:
        raise survive.SurviveError("Could not plan the episode just now. Try again.")
    return tidy_plan(answer.value.model_dump())


def tidy_plan(show: dict[str, Any]) -> dict[str, Any]:
    """A plan as it is kept: the Boss first, at most three believers, a device the room has."""
    cast = [
        "boss",
        *[w for w in dict.fromkeys(show.get("cast") or []) if w != "boss" and w in CAST],
    ][:4]
    if len(cast) < 3:
        cast += [w for w in ("koala", "capybara", "panda") if w not in cast][: 3 - len(cast)]
    room = str(show.get("room")) if show.get("room") in ROOM_DEVICES else "office"
    device = (
        show.get("device") if show.get("device") in ROOM_DEVICES[room] else ROOM_DEVICES[room][0]
    )
    panda = show.get("panda") if show.get("panda") in OUTFITS and "panda" in cast else ""
    return {**show, "room": room, "device": device, "cast": cast, "panda": panda}


# -------------------------------------------------------------------- the script


class Line(BaseModel):
    who: Who
    say: str
    pose: str
    shot: Literal["all", "close"] = "close"
    tone: str = Field(
        default="", description="Only for Madame or Auntie: a one-word cue, e.g. 'shocked'."
    )
    still: str = Field(
        default="",
        description="Only on the hook's first line: the id of the picture of the thread item.",
    )


class Item(BaseModel):
    """A story shot (say + pic) or an interjection (who + say + pose)."""

    say: str
    pic: str = ""
    label: str = ""
    stamp: str = ""
    money: bool = False
    who: Who | None = None
    pose: str = ""


class Picture(BaseModel):
    id: str
    prompt: str


class Video(BaseModel):
    title: str
    hook: list[Line]
    story: list[Item]
    outro: list[Line]
    pictures: list[Picture]


def as_video(v: Video) -> dict[str, Any]:
    """The script in the research episodes' shape (`video.json`): a shot has `pic`, an
    interjection has `who`; the pictures by id."""

    def line(x: Line) -> dict[str, Any]:
        return {
            k: val
            for k, val in x.model_dump().items()
            if val or k in ("who", "say", "pose", "shot")
        }

    story: list[dict[str, Any]] = []
    for s in v.story:
        if s.pic:
            story.append(
                {k: val for k, val in s.model_dump().items() if val and k not in ("who", "pose")}
            )
        else:
            story.append({"who": s.who or "koala", "say": s.say, "pose": s.pose})
    return {
        "title": v.title,
        "hook": [line(x) for x in v.hook],
        "story": story,
        "outro": [line(x) for x in v.outro],
        "pictures": {p.id: p.prompt for p in v.pictures},
    }


async def write(sheet: str, show: dict[str, Any]) -> dict[str, Any]:
    """The episode's dialogue, from the checked fact sheet and its plan: written again with its
    problems while it breaks the show's rules, at most DRAFTS times; the last draft is kept
    either way, with what is still wrong, for the creator to see."""
    model = ai.text(only=WRITER)
    if model is None:
        raise survive.SurviveError(
            "Scripts are written with Claude, which this server does not have."
        )
    base = f"Fact sheet:\n\n{sheet}"
    ask = base
    best: tuple[int, dict[str, Any], list[str]] | None = None
    for attempt in range(DRAFTS):
        try:
            answer = await model.structured(
                ai.Ask(parts=[ask], system=[system(show)], max_tokens=32_000, think=True,
                       timeout_s=TIMEOUT_S),
                Video,
            )  # fmt: skip
        except Exception as exc:
            log.warning("longcon.write_failed", attempt=attempt, exc_info=True)
            if best is None:
                raise survive.SurviveError(
                    "Could not write the script just now. Try again."
                ) from exc
            break
        if answer.value is None:
            continue
        v = as_video(answer.value)
        try:
            issues = problems(v, show)
        except (KeyError, TypeError, ValueError) as exc:
            issues = [f"Not of the asked shape: {exc}"]
        if best is None or len(issues) < best[0]:
            best = (len(issues), v, issues)
        if not issues:
            break
        log.info("longcon.write_again", problems=issues[:6], attempt=attempt)
        ask = (f"{base}\n\nYour last draft:\n{answer.value.model_dump_json()}\n\n"
               "Fix these and return the whole script again:\n- " + "\n- ".join(issues[:12]))  # fmt: skip
    if best is None:
        raise survive.SurviveError("Could not write the script just now. Try again.")
    _, v, issues = best
    v["problems"] = issues
    return v


def spoken(v: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything in the order it is heard, as reads: each hook line, the Boss's narration
    between interjections as one read, each interjection, each outro line. A read names who
    says it, its words, and — for the narration — the story shots it covers."""
    parts: list[dict[str, Any]] = [
        {"id": f"hook{k}", "who": x["who"], "say": x["say"], "tone": x.get("tone", "")}
        for k, x in enumerate(v["hook"])
    ]
    run: list[int] = []
    n = 0
    shots = 0

    def narration() -> dict[str, Any]:
        items = [v["story"][k] for k in run]
        return {"id": f"n{n}", "who": "boss", "say": " ".join(s["say"] for s in items),
                "tone": "", "shots": list(range(shots - len(run), shots))}  # fmt: skip

    for k, item in enumerate(v["story"]):
        if "pic" in item:
            run.append(k)
            shots += 1
            continue
        if run:
            parts.append(narration())
            run, n = [], n + 1
        parts.append(
            {"id": f"i{k}", "who": item["who"], "say": item["say"], "tone": item.get("tone", "")}
        )
    if run:
        parts.append(narration())
    parts += [
        {"id": f"outro{k}", "who": x["who"], "say": x["say"], "tone": x.get("tone", "")}
        for k, x in enumerate(v["outro"])
    ]
    return parts


TAG = re.compile(r"\[[^\]]*\]\s*")
