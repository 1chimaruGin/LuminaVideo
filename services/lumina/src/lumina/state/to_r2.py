"""Copy every stored file from local disk into the bucket, once, before switching to it.

    python -m lumina.state.to_r2            # copy what is missing, then report
    python -m lumina.state.to_r2 --check    # report only

Storage keys are the same in both places — content-addressed paths — so a file copied here is
found under the key its asset row already has, and nothing in the database changes. Files
already in the bucket are skipped, so it is safe to run again after an interruption. The
working folders (`.uploads`, `.cache`) are not media and are left behind.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lumina.config import get_settings
from lumina.state.assets import CACHE_DIR, S3Blobs

SKIP = {CACHE_DIR, ".uploads"}


def files(root: Path) -> list[Path]:
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP) and p.suffix != ".part"
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report only, copy nothing")
    args = parser.parse_args()

    settings = get_settings()
    root = Path(settings.local_media_root)
    store = S3Blobs()
    local = files(root)
    present: set[str] = set()
    pages = store.client.get_paginator("list_objects_v2")
    for page in pages.paginate(Bucket=store.bucket):
        present.update(o["Key"] for o in page.get("Contents", []))

    missing = [p for p in local if p.relative_to(root).as_posix() not in present]
    size = sum(p.stat().st_size for p in missing)
    print(f"{len(local)} files on disk, {len(missing)} not in the bucket ({size / 1e6:.0f} MB)")
    if args.check or not missing:
        return 0

    def copy(p: Path) -> str:
        key = p.relative_to(root).as_posix()
        store.put_file(key, p)
        return key

    done = 0
    with ThreadPoolExecutor(8) as pool:
        for _ in pool.map(copy, missing):
            done += 1
            if done % 50 == 0 or done == len(missing):
                print(f"  copied {done}/{len(missing)}", flush=True)
    print("done — every file on disk is now in the bucket")
    return 0


if __name__ == "__main__":
    sys.exit(main())
