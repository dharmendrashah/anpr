#!/usr/bin/env python3
"""Count passes and accepted reads per gate and per hour, from the hub's real events (plan, S0.1).

Read only. Run on a laptop with `ANPR_GCP_TOKEN=$(gcloud auth print-access-token)`, or with
`GOOGLE_APPLICATION_CREDENTIALS` pointing at a key file.

  uv run python tools/read_volumes.py --days 30
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from anpr_core.edge import EdgeEvent
from anpr_core.site import load_zone
from anpr_core.volumes import GateVolume, gate_volumes

DEFAULT_ZONE = "Asia/Muscat"
HOUR_ROW = "  hour  " + " ".join(f"{h:>3}" for h in range(24))


def _row(label: str, values: tuple[int, ...]) -> str:
    return f"  {label:<6}" + " ".join(f"{v:>3}" for v in values)


def render(rows: list[GateVolume]) -> str:
    """The report as text: one block per gate, then the fleet total."""
    lines: list[str] = []
    for row in rows:
        low, high = row.accept_share_bounds
        lines += [
            f"{row.gate}: {row.captures} captures over {row.days} days, {row.accepted} accepted "
            f"({row.accept_share:.0%}, 95% between {low:.0%} and {high:.0%})",
            f"  accepted per day {row.accepted_per_day:.1f}, at night "
            f"{row.night_accepted_per_day:.1f} (night captures {row.night_captures})",
            HOUR_ROW,
            _row("seen", row.captures_by_hour),
            _row("read", row.accepted_by_hour),
            "",
        ]
    if rows:
        captures = sum(r.captures for r in rows)
        accepted = sum(r.accepted for r in rows)
        lines.append(f"fleet: {captures} captures, {accepted} accepted, {len(rows)} gates")
    else:
        lines.append("no events in the window")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30, help="how far back to read")
    parser.add_argument("--zone", default=DEFAULT_ZONE, help="the site time zone")
    args = parser.parse_args(argv)
    if args.days < 1:
        print("--days must be at least 1", file=sys.stderr)
        return 2

    from anpr_gcp.clients import create_edge_repositories
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    _, events = create_edge_repositories(config.project, config.database, _local_credentials())
    start = datetime.now(timezone.utc) - timedelta(days=args.days)
    found: list[EdgeEvent] = events.list_between(start, None)
    print(render(gate_volumes(found, load_zone(args.zone))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
