#!/usr/bin/env python3
"""Copy each capture's id, time, front size, settings version and answers onto its image.

Dry run by default: it says how many images would change. `--apply` saves them. Running it twice
changes nothing the second time. It only writes the hub's own `images` collection.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/backfill_image_fields.py
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from anpr_core.edge import EdgeEvent
from anpr_core.image_trace import backfill


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=90, help="how far back to read captures")
    parser.add_argument("--apply", action="store_true", help="save the changes (else a dry run)")
    args = parser.parse_args(argv)
    if args.days < 1:
        print("--days must be at least 1", file=sys.stderr)
        return 2

    from anpr_gcp.clients import create_edge_repositories, create_repositories
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    records, _, _ = create_repositories(config.project, config.database, _local_credentials())
    _, events = create_edge_repositories(config.project, config.database, _local_credentials())
    start = datetime.now(timezone.utc) - timedelta(days=args.days)
    found: list[EdgeEvent] = events.list_between(start, None)
    images, changed = backfill(found, records, apply=args.apply)
    verb = "changed" if args.apply else "would change"
    print(f"{len(found)} captures, {images} with an image, {verb} {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
