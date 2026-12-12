#!/usr/bin/env python3
"""Propose a rear or side box on every picture a person marked as a rear or side.

The box is the gate's own front box on that capture, relabelled. The picture goes back to the
"To review" queue with the proposal; a person confirms it there. Dry run by default: it prints
the counts. `--apply` saves. Running it twice changes nothing the second time. It only writes the
hub's own `images` collection.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/propose_rear_boxes.py
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from anpr_core.edge import EdgeEvent
from anpr_core.rear_proposals import propose_rear_boxes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=90, help="how far back to read captures")
    parser.add_argument("--apply", action="store_true", help="save the proposals (else a dry run)")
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
    report = propose_rear_boxes(found, records, apply=args.apply)
    verb = "proposed" if args.apply else "would propose"
    print(f"{len(found)} captures: {verb} {report.proposed}; already proposed {report.already}")
    print(
        f"no picture {report.no_image}, no gate box {report.no_box}, "
        f"no rear or side kind {report.skipped_kind}, not waiting {report.skipped_state}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
