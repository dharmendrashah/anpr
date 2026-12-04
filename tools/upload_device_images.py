#!/usr/bin/env python3
"""Upload the images a weighbridge device saved to the cloud bucket, so they can be used as labels.

Run it ON the device, with the Python that has google-cloud-storage installed (the ANPR virtual
environment). It is safe to run more than once: files that are already in the bucket are skipped,
and it never deletes or changes anything on the device.

What it uploads
  - the plate crop and the vehicle frame of every detection in the device database
  - with --include-photos, also the entry / exit / top photos

Where it puts them
  gs://<bucket>/<prefix>/<device>/<YYYY-MM-DD>/<original file name>
  for example
  gs://tmsvideo/images/sohar/wb1-right/2026-09-22/20260922_095730_241424_1858_plate.jpg

First run with --dry-run to see what would be uploaded.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_DB = "/home/itgo/anpr/anpr_detections.db"
DEFAULT_SNAPSHOTS = "/home/itgo/anpr/static/snapshots"
DEFAULT_CREDENTIALS = "/home/itgo/anpr/cloud/gcloud.json"
DEFAULT_BUCKET = "tmsvideo"
DEFAULT_PREFIX = "images/sohar"

DATE_IN_NAME = re.compile(r"^(\d{4})(\d{2})(\d{2})_")
DEVICE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DETECTION_COLUMNS = ("plate_image_path", "vehicle_image_path")


@dataclass(frozen=True)
class Item:
    local: Path
    object_name: str
    size: int


def read_image_paths(db: Path, include_photos: bool) -> list[str]:
    """Read the image paths from the device database, read-only, without duplicates."""
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    try:
        paths: list[str] = []
        for column in DETECTION_COLUMNS:
            query = (
                f"SELECT {column} FROM anpr_detections "
                f"WHERE {column} IS NOT NULL AND {column} != ''"
            )
            paths.extend(str(row[0]) for row in connection.execute(query))
        if include_photos:
            query = "SELECT path FROM detection_photos WHERE path IS NOT NULL AND path != ''"
            paths.extend(str(row[0]) for row in connection.execute(query))
    finally:
        connection.close()
    return list(dict.fromkeys(paths))


def resolve_local(raw_path: str, snapshots_dir: Path) -> Path | None:
    """Use the path from the database; fall back to the same file name in the snapshots folder."""
    path = Path(raw_path)
    if path.is_file():
        return path
    fallback = snapshots_dir / path.name
    return fallback if fallback.is_file() else None


def day_of(file_name: str) -> str:
    match = DATE_IN_NAME.match(file_name)
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}" if match else "undated"


def object_name_for(prefix: str, device: str, file_name: str) -> str:
    return f"{prefix.strip('/')}/{device}/{day_of(file_name)}/{file_name}"


def build_plan(
    raw_paths: list[str], snapshots_dir: Path, prefix: str, device: str, since: str | None
) -> tuple[list[Item], int, int]:
    """Return the items to upload, the missing-file count and the count skipped by --since."""
    items: list[Item] = []
    missing = 0
    too_old = 0
    for raw in raw_paths:
        local = resolve_local(raw, snapshots_dir)
        if local is None:
            missing += 1
            continue
        day = day_of(local.name)
        if since is not None and day != "undated" and day < since:
            too_old += 1
            continue
        items.append(Item(local, object_name_for(prefix, device, local.name), local.stat().st_size))
    return items, missing, too_old


def upload_one(bucket: Any, item: Item) -> str:
    """Upload one file. Returns "uploaded" or "exists". Never overwrites an existing object."""
    from google.api_core.exceptions import PreconditionFailed

    blob = bucket.blob(item.object_name)
    attempts = 3
    for attempt in range(1, attempts + 1):
        try:
            blob.upload_from_filename(
                str(item.local), content_type="image/jpeg", if_generation_match=0
            )
            return "uploaded"
        except PreconditionFailed:
            return "exists"
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(2 * attempt)
    raise RuntimeError("unreachable")


def run_upload(bucket: Any, items: list[Item], workers: int) -> tuple[Counter[str], list[str]]:
    """Upload all items with a small thread pool. Returns outcome counts and error messages."""
    counts: Counter[str] = Counter()
    errors: list[str] = []
    total = len(items)
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(upload_one, bucket, item): item for item in items}
        for future in as_completed(futures):
            item = futures[future]
            done += 1
            try:
                counts[future.result()] += 1
            except Exception as error:  # report every failure at the end, keep going
                counts["failed"] += 1
                errors.append(f"{item.local.name}: {error}")
            if done % 100 == 0 or done == total:
                print(
                    f"  {done}/{total}  uploaded={counts['uploaded']} "
                    f"exists={counts['exists']} failed={counts['failed']}"
                )
    return counts, errors


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload a weighbridge device's saved images to the cloud bucket."
    )
    parser.add_argument(
        "--device",
        required=True,
        help="Device label, for example wb1-right, wb1-left, wb2-right, wb2-left",
    )
    parser.add_argument(
        "--db", default=DEFAULT_DB, help=f"Detections database (default {DEFAULT_DB})"
    )
    parser.add_argument(
        "--snapshots-dir", default=DEFAULT_SNAPSHOTS, help="Folder with the saved images"
    )
    parser.add_argument(
        "--credentials",
        default=DEFAULT_CREDENTIALS,
        help="Service account JSON used by the device uploader",
    )
    parser.add_argument("--bucket", default=DEFAULT_BUCKET)
    parser.add_argument("--prefix", default=DEFAULT_PREFIX)
    parser.add_argument(
        "--include-photos",
        action="store_true",
        help="Also upload entry/exit/top photos (much larger)",
    )
    parser.add_argument(
        "--since", help="Only files from this day on, YYYY-MM-DD (default: everything)"
    )
    parser.add_argument(
        "--limit", type=int, help="Upload at most this many files (for a first test)"
    )
    parser.add_argument("--workers", type=int, default=4, help="Parallel uploads (default 4)")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show what would be uploaded, upload nothing"
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if not DEVICE_NAME.match(args.device):
        print("--device may only contain lower-case letters, digits and dashes", file=sys.stderr)
        return 2
    if args.since is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.since):
        print("--since must look like 2026-11-19", file=sys.stderr)
        return 2

    db = Path(args.db)
    if not db.is_file():
        print(f"Database not found: {db}", file=sys.stderr)
        return 2

    raw_paths = read_image_paths(db, args.include_photos)
    items, missing, too_old = build_plan(
        raw_paths, Path(args.snapshots_dir), args.prefix, args.device, args.since
    )
    if args.limit is not None:
        items = items[: max(0, args.limit)]

    total_mb = sum(item.size for item in items) / 1_000_000
    print(f"Device {args.device}: {len(raw_paths)} images in the database")
    print(f"  to upload: {len(items)} files, {total_mb:.1f} MB")
    print(f"  missing on disk: {missing}   older than --since: {too_old}")
    for item in items[:3]:
        print(f"  example: {item.local.name} -> gs://{args.bucket}/{item.object_name}")

    if args.dry_run:
        print("Dry run: nothing was uploaded.")
        return 0
    if not items:
        print("Nothing to upload.")
        return 0

    from google.cloud import storage

    client = storage.Client.from_service_account_json(args.credentials)
    bucket = client.bucket(args.bucket)
    counts, errors = run_upload(bucket, items, max(1, args.workers))

    print(
        f"Done: uploaded={counts['uploaded']} already there={counts['exists']} "
        f"failed={counts['failed']}"
    )
    for message in errors[:10]:
        print(f"  error: {message}", file=sys.stderr)
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
