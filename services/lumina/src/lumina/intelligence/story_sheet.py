"""The story sheet: what a translator reads before it translates a track.

A batch of forty lines does not know the story: who everyone is, how a misheard name is really
spelled, who is a woman, which lines are a song. One request reads the whole transcript first
and writes it down (`written`), and every batch is sent that sheet (`sheet_text`) and the
video's own lines around it (`episode_text`). The names it spelled are kept for the channel's
next episode (`names_found`, `state.channels.remember_names`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

import httpx
import structlog
from pydantic import BaseModel, Field, ValidationError

from lumina.intelligence.languages import endonym_of
from lumina.platform import ai, failures
from lumina.platform.ai import limits

log = structlog.get_logger(__name__)


#: A track this short has no story to read first: a sheet would cost as much as the
#: translation and tell it little the lines do not.
STORY_MIN_LINES = 20
#: How much of the transcript the sheet is written from. About an hour of drama; a longer
#: track is read from its start, which is where the people are introduced.
STORY_CHARS = 24_000
#: Room for the thinking and the sheet.
STORY_TOKENS = 8_000
#: The most people and notes a sheet carries: it goes with every batch, so it must stay a
#: page, not a wiki.
STORY_PEOPLE = 30
STORY_NOTES = 10
STORY_ADDRESSES = 15


class StoryPerson(BaseModel):
    """Someone a story sheet names."""

    heard: list[str] = Field(
        description="Every way the transcript writes this person's name or what they are "
        "called, copied exactly, most common first."
    )
    spelled: str = Field(
        description="The one spelling of the name in the target language, used every time."
    )
    gender: Literal["female", "male", "unknown"]
    who: str = Field(description="Who they are to the others, in a few words of English.")


class StoryAddress(BaseModel):
    """How one person speaks to another, decided once for the whole video.

    Each batch chose these for itself, so a husband could call his wife one thing in the first
    forty lines and another in the next (26 November); a person translating decides once and
    keeps it. Written in the target language's own words, which is where the choice is made.
    """

    speaker: str = Field(description="Who speaks: the name as the people list spells it.")
    to: str = Field(description="Whom they speak to: the name as the people list spells it.")
    says: str = Field(
        description="In the target language's own words: the speaker's word for 'I', for "
        "'you', what they call the other, and the tone — e.g. 'ငါ / မင်း; rough, teasing'."
    )


class Story(BaseModel):
    """What a track is about, read off the whole of it before it is translated (`story_of`)."""

    setting: str = Field(
        description="Where and when it takes place, and what kind of video it is, in one or "
        "two English sentences."
    )
    people: list[StoryPerson] = Field(default_factory=list)
    addresses: list[StoryAddress] = Field(default_factory=list)
    notes: list[str] = Field(
        default_factory=list,
        description="What a translator seeing forty lines at a time would get wrong, one "
        "short English sentence each.",
    )


_SYSTEM = """You read the whole transcript of a video before it is translated, and write the notes
its translator needs. The translator sees the lines forty at a time and never the whole; these
notes are how it knows the story.

Write:
1. The setting: where and when it takes place, and what kind of video it is.
2. The people: everyone named, or called by a title or a family word. For each: every way the
   transcript writes them — it is speech-to-text, and hears one name several ways (顾淮安 and
   顾怀安 are one man, and a name may be misheard as an ordinary word) — the one spelling of
   the name in the target language, whether they are a woman or a man, and who they are to
   the others.
3. How they speak to each other: for each pair of people who talk to one another, in the
   target language's own words, the speaker's word for "I", for "you", what they call the
   other, and the tone — decided once here, from who they are to each other, so every part of
   the translation says it the same way. A pair only, never everyone with everyone.
4. Notes: what a translator reading forty lines at a time would get wrong. A pronoun the
   transcript writes wrongly for someone (Chinese transcripts often write 他 for a woman); a
   word misheard the same way throughout; where a song is sung or plays over the scene,
   quoting the first words of its lines as the transcript writes them, so the translator
   knows them for lyrics rather than speech; how particular people speak to each other —
   roughly, politely, as husband and wife.

Rules:
- Only what the transcript shows. Never invent a person or a relation; leave out what is
  unclear.
- A name given below as already spelled keeps that spelling exactly.
- Keep it brief: the notes go with every request."""


def _asked(lines: list[str], *, source: str, target: str, title: str, names: dict[str, str]) -> str:
    """What the story sheet is written from: the video's name, the spellings already saved,
    and as much of the transcript as `STORY_CHARS` allows."""
    text, used = [], 0
    for line in lines:
        used += len(line) + 1
        if used > STORY_CHARS:
            break
        text.append(line)
    cut = len(text) < len(lines)
    saved = "".join(f"- {heard} → {spelled}\n" for heard, spelled in names.items())
    return (
        f"The transcript is in {endonym_of(source)} ({source}); it will be translated to "
        f"{endonym_of(target)} ({target}).\n"
        + (f"The video is called: {title}\n" if title.strip() else "")
        + (f"Names already spelled in {endonym_of(target)}:\n{saved}" if saved else "")
        + (f"Below is the first part of the transcript ({len(text)} of {len(lines)} lines).\n"
           if cut else "")
        + "\n"
        + "\n".join(text)
    )  # fmt: skip


async def story_of(
    lines: list[str], *, source: str, target: str, title: str = "", names: dict[str, str]
) -> Story | None:
    """The story sheet for a track, read by the "translate" engine before it is translated —
    for a caller that keeps what it found (`names_found`) as well as translating with it
    (`translate.translate_segments`'s `story`). None where there is no engine, or no sheet
    (`written`)."""
    if source == target:
        return None
    engine = ai.text("translate")
    if engine is None:
        return None
    return await written(engine, lines, source=source, target=target, title=title, names=names)


async def written(
    engine: ai.TextModel,
    lines: list[str],
    *,
    source: str,
    target: str,
    title: str,
    names: dict[str, str],
) -> Story | None:
    """The story sheet: one request that reads the whole track before any of it is
    translated, and says what a batch of forty lines cannot know on its own — the setting,
    who everyone is, one spelling for each name however the transcript heard it, who is a
    woman, which lines are a song. Sent with every batch (`_ask_text`).

    **Deliberate fallback:** a track too short to need one has none, and so does one whose
    sheet the engine could not write — refused, unavailable, or answered in a shape that does
    not read. The translation then goes ahead as it did before the sheet existed, and the log
    says so (`translate.story_skipped`). Our own bugs are raised.
    """
    if len(lines) < STORY_MIN_LINES:
        return None
    ask = ai.Ask(
        parts=[_asked(lines, source=source, target=target, title=title, names=names)],
        system=[_SYSTEM],
        max_tokens=STORY_TOKENS,
        think=True,
        temperature=0.0,
        stream=True,
    )
    try:
        answer = await engine.structured(ask, Story)
    except (httpx.TransportError, ValidationError) as exc:
        log.warning("translate.story_skipped", engine=engine.name, error=type(exc).__name__)
        return None
    except Exception as exc:
        if limits.status_of(exc) is None and not failures.transient(exc):
            raise
        log.warning(
            "translate.story_skipped",
            engine=engine.name,
            error=type(exc).__name__,
            status=limits.status_of(exc),
        )
        return None
    if answer.value is None or answer.cut_off:
        log.warning("translate.story_skipped", engine=engine.name, reason="no usable answer")
        return None
    log.info(
        "translate.story",
        engine=engine.name,
        people=len(answer.value.people),
        notes=len(answer.value.notes),
    )
    return answer.value


#: Shortest form of a name kept for a channel. One character is a word as often as a name.
NAME_MIN_CHARS = 2


def names_found(story: Story) -> list[tuple[str, str]]:
    """The names a story sheet spelled, as (how the transcript writes it, its spelling) pairs —
    what a channel keeps so the next episode spells each person the same way.

    Each person's commonest form is kept, and other forms only when they share a character with
    it: 顾怀安 is 顾淮安 heard differently, but a name heard as an ordinary word — 神谕, "an
    oracle", for 沈玉 — would then be spelled as her name in every later line that says it."""
    out: list[tuple[str, str]] = []
    for person in story.people:
        spelled = person.spelled.strip()
        heard = [h.strip() for h in person.heard if len(h.strip()) >= NAME_MIN_CHARS]
        if not spelled or not heard:
            continue
        main = heard[0]
        out += [(h, spelled) for h in dict.fromkeys(heard) if h == main or set(h) & set(main)]
    return out


#: How much of the video's own lines go with each batch to be read, in characters. A drama
#: episode is 5-10,000 characters of Chinese, so it goes whole; a long talk goes as the
#: stretch around the batch. Reading costs far less than writing, and it is the same text
#: for every batch.
EPISODE_CHARS = 40_000


def episode_text(lines: Sequence[str], batch: Sequence[int]) -> str:
    """The video's lines in its own language, numbered, for a batch to read before it
    translates its own — and which of them it is translating.

    A batch saw its forty lines and a summary of the rest, and translated like it: a name
    misheard one way at the start and another at the end, the capital (京里) heard as "the
    manager" (经理) for want of the scene where it is plain, the heroine given another
    woman's name (26 November). A person translating reads the whole episode first; the
    batches are kept for how much is written back at once (`batch_size`), not for how much
    is read. Where the whole is longer than `EPISODE_CHARS`, the stretch around the batch.
    """
    if not lines or not batch:
        return ""
    first, last = min(batch), max(batch)
    #: Not numbered. Numbered by their place in the video, they were answered by it: a batch
    #: of lines 41 to 80 came back numbered 41 to 80, none of them the 1 to 40 it was asked
    #: for, and every line was missing — a whole episode failed (27 November). The stretch
    #: being translated is marked instead.
    shown = [(">> " if first <= i <= last else "   ") + line for i, line in enumerate(lines)]
    lo, hi = 0, len(shown)
    if sum(len(x) + 1 for x in shown) > EPISODE_CHARS:
        #: Grown out from the batch a line at a time on each side, until the next would not fit.
        lo, hi = first, last + 1
        room = EPISODE_CHARS - sum(len(x) + 1 for x in shown[lo:hi])
        grew = True
        while grew:
            grew = False
            if lo > 0 and len(shown[lo - 1]) + 1 <= room:
                lo -= 1
                room -= len(shown[lo]) + 1
                grew = True
            if hi < len(shown) and len(shown[hi]) + 1 <= room:
                room -= len(shown[hi]) + 1
                hi += 1
                grew = True
    return (
        "The video's lines in their own language, for reading only — do not translate "
        "these here. Read them first to know the story: who is speaking to whom, what "
        "happens before and after, and what a misheard word or name must really be.\n"
        + "\n".join(shown[lo:hi])
        + "\nThe lines marked >> are the stretch you are translating now. Answer only for the "
        "lines of the request below, with their numbers there, which start at 1."
    )


def sheet_text(story: Story) -> str:
    """The sheet as every batch's request shows it."""
    people = [p for p in story.people if p.spelled.strip() and any(h.strip() for h in p.heard)]
    rows = ["About this video — read it, do not translate it:"]
    if story.setting.strip():
        rows.append(f"Setting: {story.setting.strip()}")
    if people:
        rows.append("People — spell each name exactly as given here, every time:")
        rows += [
            f"- {' / '.join(h.strip() for h in p.heard if h.strip())} → {p.spelled.strip()} "
            f"({p.gender}): {p.who.strip()}"
            for p in people[:STORY_PEOPLE]
        ]
    addresses = [
        a for a in story.addresses if a.speaker.strip() and a.to.strip() and a.says.strip()
    ][:STORY_ADDRESSES]
    if addresses:
        rows.append("How they speak to each other — the same every time:")
        rows += [f"- {a.speaker.strip()} to {a.to.strip()}: {a.says.strip()}" for a in addresses]
    notes = [n.strip() for n in story.notes if n.strip()][:STORY_NOTES]
    if notes:
        rows.append("Notes:")
        rows += [f"- {n}" for n in notes]
    return "\n".join(rows) + "\n" if len(rows) > 1 else ""
