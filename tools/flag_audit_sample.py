#!/usr/bin/env python3
"""Send a random sample of auto-accepted pictures to the audit queue for a person to check.

The person types the plate blind and sees the boxes, and the save keeps the AI's original boxes in
`proposals`, so the share of wrong auto-accepted boxes can be counted afterwards. Dry run by
default; `--apply` saves. Running it again flags only enough to reach `--count` waiting pictures.
It only writes the hub's own `images` collection.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/flag_audit_sample.py
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Sequence

from anpr_core.records import ImageRecord, ReviewStatus

SEED = "audit-check-1"


def pick_sample(records: Sequence[ImageRecord], count: int, seed: str = SEED) -> list[str]:
    """The ids to flag so that `count` auto-accepted pictures are waiting for a person.

    The choice is a seeded random draw by id, so it does not depend on the order of the list or on
    the gate or the day.
    """
    auto = [r for r in records if r.status is ReviewStatus.AUTO_ACCEPTED]
    waiting = sum(r.audit_pending for r in auto)
    free = [r for r in auto if not r.audit_pending]
    free.sort(key=lambda r: hashlib.sha1(f"{seed}:{r.id}".encode(), usedforsecurity=False).digest())
    return [r.id for r in free[: max(0, count - waiting)]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=150, help="pictures waiting for a person")
    parser.add_argument("--apply", action="store_true", help="save the flags (else a dry run)")
    args = parser.parse_args(argv)
    if args.count < 1:
        print("--count must be at least 1", file=sys.stderr)
        return 2

    from anpr_gcp.clients import create_repositories
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    records, _, _ = create_repositories(config.project, config.database, _local_credentials())
    everything = records.list()
    chosen = pick_sample(everything, args.count)
    if args.apply:
        by_id = {r.id: r for r in everything}
        for image_id in chosen:
            record = by_id[image_id]
            record.audit_pending = True
            records.save(record)
    verb = "flagged" if args.apply else "would flag"
    total = sum(r.status is ReviewStatus.AUTO_ACCEPTED for r in everything)
    print(f"{verb} {len(chosen)} of {total} auto-accepted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
