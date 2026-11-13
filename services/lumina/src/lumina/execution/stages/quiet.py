"""Where a voice track says nothing — so the editor can cut a recap's dead air.

A recap talks over the whole video with the original sound off under it, so where its voice
stops the video goes silent: a line written short of its scene left up to 17 s of picture
with nothing heard (one 71-minute recap, 13 November). The editor's clean-up offers those
stretches to cut from the edit, as it offers long pauses in speech. Cutting is the edit
alone — the voice is laid out in its upload's time and cut with the picture (`compose`), so
nothing is spoken again.

Measured once per track and kept on the track's own row (`provenance["quiet"]`), as the
editor's light copy is (`ingest.proxy`): a track is immutable, so what is quiet in it never
changes, and a re-voiced recap is a new track measured anew. Beside the work: no recipe, no
credits, and at-least-once like every stage — a track already measured is not measured again.
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path
from typing import Any

from lumina.db.models import Asset
from lumina.execution.stages._shared import Ctx, log
from lumina.transcript import speech

#: The shortest silence kept on the track's row. Short enough that the editor can choose its
#: own threshold above it; long enough that the breaths between sentences are not listed.
KEPT_MS = 500


async def run(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    """Measure one voice track's silences and keep them on its row."""
    asset_id = uuid.UUID(str(payload["asset_id"]))
    row = await ctx.session.get(Asset, asset_id)
    if row is None:
        return {"skipped": "gone"}
    found = (row.provenance or {}).get("quiet")
    if found is not None:
        return {"quiet": len(found)}
    with tempfile.TemporaryDirectory(prefix="lumina-quiet-") as tmp:
        path = await ctx.assets.save_to(asset_id, Path(tmp) / "voice.wav")
        #: Numpy over raw samples: about a second for an hour, but not on the event loop.
        quiet = await asyncio.to_thread(speech.silences, path, longer_than_ms=KEPT_MS)
    row.provenance = {
        **(row.provenance or {}),
        "quiet": [[s.start_ms, s.end_ms] for s in quiet],
    }
    log.info("stage.quiet", asset=str(asset_id), quiet=len(quiet))
    return {"quiet": len(quiet)}


def dead_air(quiet: list[list[int]], windows: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The silences that fall where the voice is meant to be speaking (`windows`, merged).

    Only those: outside a voiced line the original's own sound plays (`compose`, `dub_under`),
    so a quiet voice there is not a quiet video. Both lists sorted, in the upload's time.
    """
    out: list[tuple[int, int]] = []
    for a, b in quiet:
        for lo, hi in windows:
            if lo >= b:
                break
            start, end = max(a, lo), min(b, hi)
            if end > start:
                out.append((start, end))
    return out
