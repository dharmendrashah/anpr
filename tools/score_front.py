#!/usr/bin/env python3
"""Score a candidate front detector against the gate champion on the exam.

Reads only, unless `--record` is given. The first run also writes the frozen exam list (a small
file in the hub's own bucket). With `--record` the result is kept on the candidate's model record,
which is what a pilot release checks.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/score_front.py \\
      --candidate truck_front-abc123 [--champion truck_front-def456] [--record]

Without `--champion`, the current truck_front champion is used.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from anpr_core.front_rules import VEHICLE_CONF, VEHICLE_IMGSZ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="model id of the candidate")
    parser.add_argument("--champion", help="model id of the gate's detector (default: champion)")
    parser.add_argument("--record", action="store_true", help="keep the result on the candidate")
    parser.add_argument("--conf", type=float, default=VEHICLE_CONF)
    parser.add_argument("--imgsz", type=int, default=VEHICLE_IMGSZ)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--exam", default="v1", help="name of the frozen exam list")
    args = parser.parse_args(argv)

    from anpr_core.registry import champion_of
    from anpr_core.tasks import HUB_CLASSES, TRUCK_FRONT
    from anpr_gcp.clients import create_object_store, create_repositories
    from anpr_ml.engine import UltralyticsDetector, load_yolo
    from anpr_ml.front_scorer import (
        load_or_freeze_exam,
        record_front_exam,
        score_front_detectors,
    )
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    credentials = _local_credentials()
    records, models, _ = create_repositories(config.project, config.database, credentials)
    store = create_object_store(config.project, credentials)
    champion = models.get(args.champion) if args.champion else champion_of(models, "truck_front")
    candidate = models.get(args.candidate)
    if champion is None or candidate is None:
        print("could not find the champion or the candidate model record")
        return 2
    everything = records.list()
    uri = f"gs://{config.bucket}/exam/front-{args.exam}.json"
    ids, created = load_or_freeze_exam(everything, store, uri)
    class_ids = {0: HUB_CLASSES.id_of(TRUCK_FRONT.class_name)}

    with tempfile.TemporaryDirectory() as tmp:

        def detector(record_id: str, weights_uri: str) -> UltralyticsDetector:
            path = Path(tmp) / f"{record_id}.pt"
            path.write_bytes(store.read_bytes(weights_uri))
            return UltralyticsDetector(
                load_yolo(path), class_ids, imgsz=args.imgsz, conf=args.conf, device=args.device
            )

        run = score_front_detectors(
            everything,
            ids,
            store,
            detector(champion.id, champion.weights_uri),
            detector(candidate.id, candidate.weights_uri),
        )
    print(f"exam {args.exam}: {len(ids)} images ({'frozen now' if created else 'frozen earlier'})")
    print(f"champion {champion.id}, candidate {candidate.id}")
    print(json.dumps(run.result.model_dump(), indent=2))
    if run.ignored:
        print(f"not scored (no clear answer): {run.ignored}")
    if run.added_since_freeze:
        print(f"flagged after the freeze, not scored: {run.added_since_freeze}")
    if args.record:
        record_front_exam(models, candidate.id, run.result, f"front-{args.exam} vs {champion.id}")
        print(f"kept on {candidate.id}")
    return 0 if run.result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
