"""Turn the device's judgement into the event the hub expects, and its picture into a JPEG."""

from __future__ import annotations

import io
from collections.abc import Callable

from anpr_core.edge import EventIn

from anpr_edge.types import Judgement


def encode_picture(judgement: Judgement, quality: int) -> bytes:
    buffer = io.BytesIO()
    judgement.image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def build_event(
    judgement: Judgement,
    *,
    models: dict[str, str],
    software_version: str,
    new_id: Callable[[], str],
    jpeg_quality: int,
) -> tuple[EventIn, bytes]:
    event = EventIn(
        id=new_id(),
        camera_id=judgement.camera_id,
        captured_at=judgement.captured_at.isoformat(),
        decision=judgement.decision,
        detections=list(judgement.detections),
        vehicle_area=min(1.0, judgement.vehicle_area),
        digits=judgement.digits,
        letters=judgement.letters,
        ocr_confidence=judgement.ocr_confidence,
        plate_sharpness=judgement.plate_sharpness,
        frames_seen=judgement.frames_seen,
        agreeing_frames=judgement.agreeing_frames,
        other_vehicles=judgement.other_vehicles,
        latency_ms=judgement.latency_ms,
        models=models,
        software_version=software_version,
    )
    return event, encode_picture(judgement, jpeg_quality)
