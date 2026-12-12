#!/usr/bin/env python3
"""Add live gate pictures to the golden set: the same number for every gate and for day and night.

Only pictures a person checked, one per vehicle, with a plate box and a front box, that are not
exam pictures, not background and do not touch the exam. Dry run by default; `--apply` marks them
golden. Asking again picks the same pictures. It only writes the hub's own `images` collection.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/sample_live_golden.py
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence

from anpr_core.exam import ExamKeys, taken_at
from anpr_core.oman import OMAN
from anpr_core.records import ImageRecord, ReviewStatus

SEED = "live-golden-1"
DAY_FROM, DAY_TO = 7, 17  # Oman hours; the sun is up from about 06:30 to 17:30 in December


def period(record: ImageRecord) -> str:
    moment = taken_at(record)
    if moment is None:
        return "unknown"
    return "day" if DAY_FROM <= moment.astimezone(OMAN).hour < DAY_TO else "night"


def _order(value: str) -> bytes:
    return hashlib.sha1(f"{SEED}:{value}".encode(), usedforsecurity=False).digest()


def pick_live_golden(
    records: Sequence[ImageRecord], per_cell: int
) -> dict[tuple[str, str], list[str]]:
    """Up to `per_cell` ids for each gate and period, one picture per vehicle."""
    exam = ExamKeys(records)
    usable = [
        r
        for r in records
        if r.status is ReviewStatus.REVIEWED
        and r.event_id is not None
        and not (r.golden or r.exam or r.background)
        and {0, 1} <= {a.class_id for a in r.annotations}
        and period(r) != "unknown"
        and not exam.touches(r)
    ]
    first_of_group: dict[str, ImageRecord] = {}
    for record in sorted(usable, key=lambda r: _order(r.id)):
        first_of_group.setdefault(record.group, record)
    cells: dict[tuple[str, str], list[str]] = defaultdict(list)
    for record in sorted(first_of_group.values(), key=lambda r: _order(r.group)):
        cell = cells[(record.device, period(record))]
        if len(cell) < per_cell:
            cell.append(record.id)
    return dict(sorted(cells.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-cell", type=int, default=10, help="pictures per gate and period")
    parser.add_argument("--apply", action="store_true", help="mark them golden (else a dry run)")
    args = parser.parse_args(argv)
    if args.per_cell < 1:
        print("--per-cell must be at least 1", file=sys.stderr)
        return 2

    from anpr_gcp.clients import create_repositories
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    records, _, _ = create_repositories(config.project, config.database, _local_credentials())
    everything = records.list()
    chosen = pick_live_golden(everything, args.per_cell)
    by_id = {r.id: r for r in everything}
    for (device, when), ids in chosen.items():
        print(f"{device:16} {when:6} {len(ids)}")
    ids = [i for cell in chosen.values() for i in cell]
    if args.apply:
        for image_id in ids:
            record = by_id[image_id]
            record.golden = True
            records.save(record)
    now = Counter(r.golden for r in everything)[True]
    verb = "marked" if args.apply else "would mark"
    print(f"{verb} {len(ids)} golden (the set has {now} now)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
