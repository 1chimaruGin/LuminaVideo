"""Ask for the editor's light copy of every large video uploaded before copies existed.

New uploads get theirs when they arrive (`uploads._want_proxy`). This queues the same job for
the ones already stored, so the editor plays them as smoothly. Idempotent: an upload that has a
copy, or whose job is already queued, is left alone — the queue collapses identical work.

    uv run python scripts/backfill_proxies.py           # queue them
    uv run python scripts/backfill_proxies.py --dry-run # only count them
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select

from lumina.api.routers.uploads import PROXY_ABOVE
from lumina.db.base import sessionmaker_for
from lumina.db.models import Asset
from lumina.domain.assets import AssetKind
from lumina.domain.jobs import Stage
from lumina.queue import Queue


async def main(dry: bool) -> None:
    async with sessionmaker_for()() as session:
        rows = (
            await session.scalars(select(Asset).where(Asset.kind == AssetKind.VIDEO.value))
        ).all()
        wanted = [
            a
            for a in rows
            if not (a.provenance or {}).get("proxy")
            and min(a.width or 0, a.height or 0) > PROXY_ABOVE
        ]
        print(f"{len(wanted)} of {len(rows)} videos need a light copy")
        if dry:
            return
        for a in wanted:
            await Queue(session).enqueue(Stage.PROXY, {"asset_id": str(a.id)})
        await session.commit()
        print("queued")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    asyncio.run(main(parser.parse_args().dry_run))
