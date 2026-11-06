"""Files left behind by something deleted, removed where nothing else uses them.

Queued by whatever was deleted — a project, a split, an account (`retention.drop_later`) —
in the same transaction as the delete. At-least-once like every stage: a file already gone is
skipped, and one still in use is kept, however many times this runs.
"""

from __future__ import annotations

import uuid
from typing import Any

from lumina.execution.stages._shared import Ctx, log
from lumina.state.retention import drop_unused


async def drop_files(ctx: Ctx, payload: dict[str, Any]) -> dict[str, Any]:
    files = [uuid.UUID(str(f)) for f in payload.get("files", [])]
    dropped = await drop_unused(ctx.session, files)
    log.info("stage.drop_files", why=payload.get("why"), dropped=dropped, of=len(files))
    return {"dropped": dropped, "of": len(files)}
