#!/usr/bin/env python3
"""Score a candidate front detector against the champion on the exam. Reads only; the first run
also writes the frozen exam list (a small file in the hub's own bucket).

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/score_front.py \\
      --champion champion.pt --candidate candidate.pt
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from anpr_core.front_rules import VEHICLE_CONF, VEHICLE_IMGSZ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--champion", type=Path, required=True, help="the front detector at gates")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--conf", type=float, default=VEHICLE_CONF)
    parser.add_argument("--imgsz", type=int, default=VEHICLE_IMGSZ)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--exam", default="v1", help="name of the frozen exam list")
    args = parser.parse_args(argv)

    from anpr_core.tasks import HUB_CLASSES, TRUCK_FRONT
    from anpr_gcp.clients import create_object_store, create_repositories
    from anpr_ml.engine import UltralyticsDetector, load_yolo
    from anpr_ml.front_scorer import load_or_freeze_exam, score_front_detectors
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    credentials = _local_credentials()
    records, _, _ = create_repositories(config.project, config.database, credentials)
    store = create_object_store(config.project, credentials)
    everything = records.list()
    uri = f"gs://{config.bucket}/exam/front-{args.exam}.json"
    ids, created = load_or_freeze_exam(everything, store, uri)
    class_ids = {0: HUB_CLASSES.id_of(TRUCK_FRONT.class_name)}

    def detector(weights: Path) -> UltralyticsDetector:
        return UltralyticsDetector(
            load_yolo(weights), class_ids, imgsz=args.imgsz, conf=args.conf, device=args.device
        )

    run = score_front_detectors(
        everything, ids, store, detector(args.champion), detector(args.candidate)
    )
    print(f"exam {args.exam}: {len(ids)} images ({'frozen now' if created else 'frozen earlier'})")
    print(json.dumps(run.result.model_dump(), indent=2))
    if run.ignored:
        print(f"not scored (no clear answer): {run.ignored}")
    if run.added_since_freeze:
        print(f"flagged after the freeze, not scored: {run.added_since_freeze}")
    return 0 if run.result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
