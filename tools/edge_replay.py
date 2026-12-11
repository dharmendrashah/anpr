#!/usr/bin/env python3
"""Replay the exam through the pipeline a gate runs, and compare it with the hub's scorer.

Pass: the gate keeps or drops the same pictures as the scorer on at least 99%. It also prints how
long each picture took, so run it on the Jetson with `--device cuda` for the latency check.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/edge_replay.py \\
      --front truck_front-abc123 --plate plate-3fe877059f --digits plate_digits-d5b45bfa1f

Each of `--front`, `--plate` and `--digits` is a local .pt file or a model id from the hub.
Reads only. Exit 0 on a pass, 1 on a mismatch, 2 when something could not be found.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
from pathlib import Path

from anpr_core.front_rules import VEHICLE_CONF, VEHICLE_IMGSZ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("front", "plate", "digits"):
        parser.add_argument(f"--{name}", required=True, help="a .pt file or a hub model id")
    parser.add_argument("--exam", default="v1", help="name of the frozen exam list")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args(argv)

    from anpr_core.front_rules import accept_front
    from anpr_core.tasks import HUB_CLASSES, TRUCK_FRONT
    from anpr_edge.config import CameraConfig, EdgeConfig
    from anpr_edge.replay import replay
    from anpr_edge.wiring import build_pipeline
    from anpr_gcp.clients import create_object_store, create_repositories
    from anpr_ml.engine import UltralyticsDetector, load_yolo
    from anpr_ml.front_scorer import exam_truth, freeze_exam
    from anpr_ml.wiring import CloudConfig, _local_credentials
    from PIL import Image

    cloud = CloudConfig()
    credentials = _local_credentials()
    records, models, _ = create_repositories(cloud.project, cloud.database, credentials)
    store = create_object_store(cloud.project, credentials)

    with tempfile.TemporaryDirectory() as tmp:

        def weights(task: str, given: str) -> Path | None:
            if Path(given).is_file():
                return Path(given)
            record = models.get(given)
            if record is None or record.task != task:
                print(f"{given!r} is not a file or a {task} model id")
                return None
            path = Path(tmp) / f"{given}.pt"
            path.write_bytes(store.read_bytes(record.weights_uri))
            return path

        files = {
            "truck_front": weights("truck_front", args.front),
            "plate": weights("plate", args.plate),
            "plate_digits": weights("plate_digits", args.digits),
        }
        if any(path is None for path in files.values()):
            return 2
        found = {task: path for task, path in files.items() if path is not None}
        # Only the gate's defaults matter here (confidence floors, image sizes); the rest is filler.
        config = EdgeConfig(
            device_id="replay",
            hub_url="http://localhost",
            cameras=[CameraConfig(id="replay", kind="directory", source=".")],
        )
        pipeline = build_pipeline(found, {}, "replay", config, args.device)
        scorer_front = UltralyticsDetector(
            load_yolo(found["truck_front"]),
            {0: HUB_CLASSES.id_of(TRUCK_FRONT.class_name)},
            imgsz=VEHICLE_IMGSZ,
            conf=VEHICLE_CONF,
            device=args.device,
        )

        uri = f"gs://{cloud.bucket}/exam/front-{args.exam}.json"
        try:
            stored = json.loads(store.read_bytes(uri))
        except FileNotFoundError:
            print(f"no frozen exam {args.exam!r}: run tools/score_front.py first")
            return 2
        everything = records.list()
        by_id = {r.id: r for r in everything}
        ids = [i for i in freeze_exam(everything, stored) if exam_truth(by_id[i]) is not None]
        pictures: dict[str, Image.Image] = {}
        hub_kept: dict[str, bool] = {}
        for image_id in ids:
            data = store.read_bytes(by_id[image_id].uri)
            pictures[image_id] = Image.open(io.BytesIO(data)).convert("RGB")
            hub_kept[image_id] = accept_front(scorer_front.detect(data), threshold=0.0) is not None
        report = replay(pipeline, pictures, hub_kept)

    print(f"{report.compared} pictures, gate agrees with the scorer on {report.agreed}")
    print(f"agreement {report.agreement:.1%} (needs 99%): {'PASS' if report.passed else 'FAIL'}")
    for m in report.mismatches:
        print(f"  {m.image_id}: gate kept={m.edge_kept}, scorer kept={m.hub_kept}")
    if report.latency:
        lat = report.latency
        print(
            f"time per picture over {lat.count}: median {lat.median_ms:.0f} ms, "
            f"p95 {lat.p95_ms:.0f} ms, max {lat.max_ms:.0f} ms"
        )
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
