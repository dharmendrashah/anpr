#!/usr/bin/env python3
"""Take still pictures at random moments of a gate camera's recorded video, and add them to the hub.

These are pictures nobody chose to save. People review them the usual way, which shows how often the
front detector calls a rear or a side a front. Reads the recordings bucket only; the pictures go to
the hub's own bucket, then become image records the review queue shows.

  GOOGLE_APPLICATION_CREDENTIALS=$PWD/.creds/gcp.json uv run python tools/sample_frames.py \\
      --device gate-wb1-left --camera front --start 2026-12-09T05:00:00Z \\
      --end 2026-12-09T13:00:00Z --count 100 [--dry-run]

Needs ffmpeg on the PATH. The camera's video folder and clock nudge come from the gate's Settings.
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta

from anpr_core.edge import parse_time
from anpr_core.frame_sampling import moments_near, sample_moments


def _near_events(args: argparse.Namespace, start: datetime, end: datetime) -> list[datetime]:
    from anpr_gcp.clients import create_edge_repositories
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    _, events = create_edge_repositories(config.project, config.database, _local_credentials())
    times = [
        parse_time(e.captured_at)
        for e in events.list_between(start, end)
        if e.device_id == args.device
    ]
    chosen = random.Random(args.seed).sample(times, min(args.count, len(times)))
    return moments_near(chosen, args.seed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="the gate, for example gate-wb1-left")
    parser.add_argument("--camera", required=True, help="the camera id set in the gate's Settings")
    parser.add_argument("--start", required=True, help="UTC, like 2026-12-09T05:00:00Z")
    parser.add_argument("--end", required=True)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", default="raw-1", help="the same seed picks the same moments")
    parser.add_argument(
        "--near-events",
        action="store_true",
        help="pick moments 30 s before to 3 min after this gate's own passes, where vehicles are",
    )
    parser.add_argument("--dry-run", action="store_true", help="show the moments, save nothing")
    args = parser.parse_args(argv)

    start, end = parse_time(args.start), parse_time(args.end)
    if args.near_events:
        moments = _near_events(args, start, end)
    else:
        moments = sample_moments(start, end, args.count, args.seed)
    if args.dry_run:
        first = f", first {moments[0]:%Y-%m-%d %H:%M:%S}Z" if moments else ""
        print(f"{len(moments)} moments{first}")
        return 0

    import importlib

    from anpr_gcp.clients import create_edge_repositories, create_object_store, create_repositories
    from anpr_ml.frames import FfmpegGrabber, sample_frames
    from anpr_ml.ingest import ingest_images
    from anpr_ml.wiring import CloudConfig, _local_credentials

    config = CloudConfig()
    credentials = _local_credentials()
    devices, _ = create_edge_repositories(config.project, config.database, credentials)
    device = devices.get(args.device)
    source = device.video.get(args.camera) if device else None
    if source is None:
        print("that gate has no video folder for that camera; set it in the gate's Settings")
        return 2
    store = create_object_store(config.project, credentials)
    records, _, _ = create_repositories(config.project, config.database, credentials)

    auth = importlib.import_module("google.auth")
    requests = importlib.import_module("google.auth.transport.requests")
    scoped, _ = auth.default(scopes=["https://www.googleapis.com/auth/devstorage.read_only"])

    def token() -> str:
        if not scoped.valid:
            scoped.refresh(requests.Request())
        return str(scoped.token)

    root = "gs://tmsvideo/recordings/sohar"
    destination = f"gs://{config.bucket}"
    report = sample_frames(
        store,
        store,
        FfmpegGrabber(token),
        recordings=f"{root}/{source.folder.removeprefix('recordings/sohar/')}",
        destination=destination,
        device=args.device,
        moments=moments,
        recorder_shift=timedelta(seconds=source.nudge_seconds),
    )
    print(
        f"pictures: added {report.added}, already there {report.existing}, "
        f"no video {report.no_video}, failed {report.failed}"
    )
    prefix = f"{destination}/images/edge/raw/{args.device}/"
    imported = ingest_images(store, records, prefix)
    print(f"image records: added {imported.added}, already there {imported.existing}")
    return 0 if report.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
