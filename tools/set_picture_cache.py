#!/usr/bin/env python3
"""Let the browser keep the pictures in the hub's own bucket.

Sets `Cache-Control: private, max-age=86400` on every file under a prefix. New capture pictures get
it when the hub confirms them; this is for the ones stored before that. It changes only file
metadata, never the pictures, and running it twice changes nothing the second time. A dry run only
counts the files; `--apply` sets the header.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/set_picture_cache.py
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor

from anpr_core.ports import ObjectStore, PictureCaching

CACHE_CONTROL = "private, max-age=86400"
THREADS = 16


def mark_all(
    store: ObjectStore, marker: PictureCaching, prefix: str, *, apply: bool
) -> tuple[int, int]:
    """Returns (files found, files marked). A file deleted meanwhile is skipped."""
    uris = [uri for uri in store.list_uris(prefix) if uri.lower().endswith((".jpg", ".jpeg"))]
    if not apply:
        return len(uris), 0

    def mark(uri: str) -> int:
        try:
            marker.set_cache_control(uri, CACHE_CONTROL)
        except FileNotFoundError:
            return 0
        return 1

    with ThreadPoolExecutor(THREADS) as pool:
        return len(uris), sum(pool.map(mark, uris))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="gs://anpr-hub-lh-jss/images/")
    parser.add_argument("--apply", action="store_true", help="set the header (else a dry run)")
    args = parser.parse_args(argv)
    if not args.prefix.startswith("gs://anpr-hub-"):
        print("this only touches the hub's own bucket (gs://anpr-hub-...)", file=sys.stderr)
        return 2

    from anpr_gcp.clients import create_object_store

    store = create_object_store("lh-jss")
    found, marked = mark_all(store, store, args.prefix, apply=args.apply)
    print(f"{found} pictures found, {marked} marked" if args.apply else f"{found} pictures found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
