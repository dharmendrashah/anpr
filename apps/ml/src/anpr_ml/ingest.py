"""Add images from the object store to the hub, once each."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from anpr_core.ports import ObjectStore, RecordRepository
from anpr_core.records import ImageRecord, group_key, image_id_for
from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)

# The device saves two files per detection. The full frame is what the detectors train on.
FRAME_SUFFIX = "_vehicle.jpg"


@dataclass(frozen=True)
class IngestReport:
    added: int
    existing: int
    skipped: int
    failed: int


def device_of(uri: str) -> str:
    """The device label from `.../<device>/<date>/<file>`, or "unknown"."""
    parts = uri.split("/")
    return parts[-3] if len(parts) >= 3 and parts[-3] else "unknown"


def image_size(data: bytes) -> tuple[int, int]:
    """Width and height from the image header. Raises ValueError for a file that is not an image."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            return int(width), int(height)
    except (UnidentifiedImageError, OSError) as error:
        raise ValueError("not a readable image") from error


def ingest_images(
    store: ObjectStore,
    repo: RecordRepository,
    prefix: str,
    *,
    name_suffix: str = FRAME_SUFFIX,
) -> IngestReport:
    """Create a record for every new image under `prefix`. Safe to run again."""
    added = existing = skipped = failed = 0
    for uri in store.list_uris(prefix):
        if not uri.endswith(name_suffix):
            skipped += 1
            continue
        image_id = image_id_for(uri)
        if repo.get(image_id) is not None:
            existing += 1
            continue
        try:
            width, height = image_size(store.read_bytes(uri))
        except (ValueError, FileNotFoundError) as error:
            logger.warning("skipping %s: %s", uri, error)
            failed += 1
            continue
        device = device_of(uri)
        repo.save(
            ImageRecord(
                id=image_id,
                uri=uri,
                width=width,
                height=height,
                device=device,
                group=group_key(device, uri.rsplit("/", 1)[-1]),
            )
        )
        added += 1
    return IngestReport(added=added, existing=existing, skipped=skipped, failed=failed)
