"""Turn the device's judgement into the event the hub expects, and its picture into a JPEG."""

from __future__ import annotations

import io

from anpr_core.controller import HandoverReport
from anpr_core.edge import EventIn, Timings
from anpr_core.front_rules import PLATE

from anpr_edge.types import Judgement
from anpr_edge.verification import VerifyResult


def encode_picture(judgement: Judgement, quality: int) -> bytes:
    buffer = io.BytesIO()
    judgement.image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def build_event(
    judgement: Judgement,
    *,
    event_id: str,
    software_version: str,
    jpeg_quality: int,
    verified: VerifyResult | None = None,
    settings_version: int | None = None,
    handover: HandoverReport | None = None,
) -> tuple[EventIn, bytes]:
    event = EventIn(
        id=event_id,
        camera_id=judgement.camera_id,
        captured_at=judgement.captured_at.isoformat(),
        decision=judgement.decision,
        detections=list(judgement.detections),
        vehicle_area=min(1.0, judgement.vehicle_area),
        digits=judgement.digits,
        letters=judgement.letters,
        ocr_confidence=judgement.ocr_confidence,
        plate_sharpness=judgement.plate_sharpness,
        plate_width_px=_plate_width(judgement),
        settings_version=settings_version,
        frames_seen=judgement.frames_seen,
        agreeing_frames=judgement.agreeing_frames,
        other_vehicles=judgement.other_vehicles,
        latency_ms=judgement.latency_ms,
        timings=_timings(judgement, verified),
        verification=verified.verification if verified else None,
        handover=handover,
        frames=list(judgement.frames),
        models=dict(judgement.models),
        release_version=judgement.release_version,
        software_version=software_version,
    )
    return event, encode_picture(judgement, jpeg_quality)


def _plate_width(judgement: Judgement) -> int | None:
    plate = next((a for a in judgement.detections if a.class_id == PLATE), None)
    return None if plate is None else round(plate.box.w * judgement.image.width)


def _timings(judgement: Judgement, verified: VerifyResult | None) -> Timings:
    stages = judgement.stages
    backend_ms = verified.elapsed_ms if verified else None
    return Timings(
        vehicle_ms=stages.vehicle_ms,
        plate_ms=stages.plate_ms,
        ocr_ms=stages.ocr_ms,
        backend_ms=backend_ms,
        total_ms=judgement.latency_ms + (backend_ms or 0),
    )
