"""When heard lines that are pieces of one sentence may be joined as they are translated.

A speech engine cuts speech where it pauses, not where sentences end: Whisper cuts Chinese at
every clause, a subtitle a second long. Where the recipe allows it
(`RecipeSpec.merges_heard_lines`), the translator is shown when each line is said and may write
a sentence's translation on its first piece, answering "" for each piece joined into it
(`rule`). The answer is not trusted: `runs` holds every join to the limits a heard line is
held to, and a join past them is asked again line by line (`translate._Checked._batch`).
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence

from lumina.intelligence.languages import get_pack
from lumina.transcript.lines import MAX_MS, PAUSE_MS, ends_at, seen

#: How a line a new speaker starts is shown where lines may be joined (`intelligence.turns`).
NEW_SPEAKER = "(new speaker)"

#: Joined lines: the longest gap between two lines that may be one sentence, and the longest
#: a joined line may stay on screen — the same limits `lines.group` cuts heard words by, so a
#: line joined here is one `group` could have made.
JOIN_GAP_MS = PAUSE_MS
JOIN_MAX_MS = MAX_MS


def rule(count: int) -> str:
    """What a request that lets lines be joined adds to rule 1 of `translate._SYSTEM`."""
    return (
        "These lines are speech cut into pieces by a speech engine, often in the middle of a "
        "sentence. Each starts with when it is said, in seconds from the start of the video. "
        "Where lines that follow one another are one sentence said by one speaker, join them: "
        "write the whole sentence's translation on the first of them, and answer each line "
        'joined into it with an empty string "". Join only lines less than '
        f"{JOIN_GAP_MS / 1000:g} s apart, and never into a line longer than "
        f"{JOIN_MAX_MS / 1000:g} s from its first start to its last end, or longer than two "
        "caption rows. Never join a question to its answer, a reply to what it answers, or "
        "two speakers; when unsure, do not join. A line with a full sentence of its own stays "
        "its own line, and a line that ends a sentence (with a full stop, a question mark or "
        "an exclamation mark, in any script) is never "
        "joined to the line after it — the next sentence is a line of its own. "
        f"A line marked {NEW_SPEAKER} is said by someone other than the line "
        "before it: never join it into that line, and do not repeat the mark. Return exactly "
        f"{count} items either way: one per line, in order.\n"
    )


def row_chars(target: str) -> int:
    """How many characters of the target fit one caption row, as a reader counts them."""
    try:
        return get_pack(target).typography.line_chars
    except Exception:
        return 42


#: How far past two rows a joined line may run before the join is refused. A model counts
#: Burmese characters roughly at best, and a little over two rows still reads; a join that
#: needs a third row does not.
JOIN_ROOM = 1.25


def grouped(said: Sequence[str]) -> list[list[int]]:
    """An answer that may join lines, as runs of indices: each a line with words, and the lines
    after it answered "" — joined into it. A first line answered "" starts a run of its own."""
    runs: list[list[int]] = []
    for i, text in enumerate(said):
        if text.strip() or not runs:
            runs.append([i])
        else:
            runs[-1].append(i)
    return runs


def runs(
    out: list[str],
    windows: Sequence[tuple[int, int]],
    target: str,
    turns: Sequence[bool] | None = None,
    said: Sequence[str] | None = None,
    source: str = "",
) -> tuple[list[list[int]], list[int]]:
    """An answer that may join lines, as runs — each a line and the lines joined into it —
    and the lines of every join that broke the limits, to be asked again one by one.

    Held to here, not trusted: a join across a pause or past `JOIN_MAX_MS` puts a subtitle up
    over silence or longer than anyone reads it, and one past two rows covers the picture.
    A join into a line `turns` marks as a new speaker's puts two people in one subtitle — the
    turns step split them, with no pause between, for exactly that (`intelligence.turns`).
    A batch's first line answered "" — joined into a line the request never showed — is
    refused the same way. So is a join past a line of `said` (the source lines) that ends a
    sentence: a run is one sentence, and the next one is said by someone else as often as not
    — a remark about a couple ran on into the attendant's directions (27 November).
    """
    try:
        pack = get_pack(source) if source else None
    except KeyError:
        pack = None

    def closes(i: int) -> bool:
        return said is not None and ends_at(said[i], pack) == 2

    groups = grouped(out)
    room = 2 * row_chars(target) * JOIN_ROOM

    def fits(run: list[int]) -> bool:
        said = out[run[0]]
        if not said.strip():
            return False
        if len(run) == 1:
            return True
        if turns is not None and any(turns[i] for i in run[1:]):
            return False
        if any(closes(i) for i in run[:-1]):
            return False
        apart = all(windows[b][0] - windows[a][1] < JOIN_GAP_MS for a, b in itertools.pairwise(run))
        span = windows[run[-1]][1] - windows[run[0]][0]
        return apart and span <= JOIN_MAX_MS and seen(said.replace("\n", " ")) <= room

    runs: list[list[int]] = []
    refused: list[int] = []
    for run in groups:
        if fits(run):
            runs.append(run)
        else:
            refused += run
    return runs, refused
