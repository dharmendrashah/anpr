"""The gate's brain: frames in, queued events out, with per-camera health for the heartbeat."""

from __future__ import annotations

import io
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from anpr_core.controller import HandoverReport
from anpr_core.edge import HeartbeatIn, VerificationStatus, confirms_digits

from anpr_edge.events import build_event
from anpr_edge.handover import Handover, not_sent_reason, unconfirmed_result
from anpr_edge.passes import Leading, PassSettings, PassTracker
from anpr_edge.pipeline import FramePipeline
from anpr_edge.spool import Spool
from anpr_edge.types import Frame, Judgement
from anpr_edge.verification import Verifier, VerifyRequest, VerifyResult, verify_judgement

logger = logging.getLogger(__name__)

SILENT_AFTER_SECONDS = 30.0  # a camera with no frames for this long is reported as a problem
EARLY_AGREEING = 2  # frames that must read the same digits before the backend is asked early
EARLY_ASKS = 2  # backend calls made for one pass before it closes


@dataclass
class _Early:
    """What was asked of the backend while a pass was still open (one camera, one pass)."""

    started: datetime  # the pass this belongs to
    event_id: str  # the id the pass's event will carry
    results: dict[str, VerifyResult] = field(default_factory=dict)  # by digits
    asks: int = 0
    offered: bool = False  # the controller was already given a plate for this pass


class GateRunner:
    def __init__(
        self,
        *,
        pipeline: FramePipeline,
        spool: Spool,
        settings: PassSettings,
        camera_ids: list[str],
        software_version: str,
        jpeg_quality: int,
        new_id: Callable[[], str],
        clock: Callable[[], float],
        verifier: Verifier | None = None,
        handover: Handover | None = None,
        settings_version: Callable[[str], int | None] = lambda camera_id: None,
    ) -> None:
        self._settings_version = settings_version
        self._pipeline = pipeline
        self._spool = spool
        self._version = software_version
        self._quality = jpeg_quality
        self._new_id = new_id
        self._clock = clock
        self._verifier = verifier
        self._handover = handover
        self._trackers = {camera: PassTracker(settings) for camera in camera_ids}
        self._early: dict[str, _Early] = {}
        self._last_frame: dict[str, float | None] = dict.fromkeys(camera_ids)
        self._errors: dict[str, str] = {}
        self._newest: dict[str, Frame] = {}
        self.update_status = ""  # how the last model update went, told to the hub
        self.handover_status = ""  # how the last hand-over to the controller went
        self._lock = threading.Lock()  # guards the pass trackers: cameras run in their own threads
        self._spool_lock = threading.Lock()  # a slow backend call must not hold either lock

    @property
    def pipeline(self) -> FramePipeline:
        return self._pipeline

    def newest_jpeg(self, camera_id: str) -> bytes | None:
        """The latest frame of a camera as a picture, or None if it has been silent for a while."""
        seen = self._last_frame.get(camera_id)
        frame = self._newest.get(camera_id)
        if seen is None or frame is None or self._clock() - seen > SILENT_AFTER_SECONDS:
            return None
        buffer = io.BytesIO()
        frame.image.convert("RGB").save(buffer, format="JPEG", quality=self._quality)
        return buffer.getvalue()

    def swap_pipeline(self, pipeline: FramePipeline) -> None:
        """Use new models from the next frame on. A frame already being analysed finishes with
        the old ones and is reported as such, because each observation carries its own models."""
        self._pipeline = pipeline

    def process(self, frame: Frame) -> list[str]:
        """Look at one frame. Returns the ids of any events that were queued because of it."""
        tracker = self._trackers.get(frame.camera_id)
        if tracker is None:
            raise KeyError(f"unknown camera {frame.camera_id!r}")
        self._last_frame[frame.camera_id] = self._clock()
        self._newest[frame.camera_id] = frame
        try:
            observation = self._pipeline.observe(frame)  # the slow part: outside the lock
        except Exception as error:  # a bad frame must never stop the camera
            logger.exception("could not analyse a frame of %s", frame.camera_id)
            self._errors[frame.camera_id] = f"analysis failed: {type(error).__name__}"
            return []
        self._errors.pop(frame.camera_id, None)
        with self._lock:
            judgement = (
                tracker.add(observation)
                if observation is not None
                else tracker.tick(frame.captured_at)
            )
            leading = tracker.leading()
        queued = self._queue(judgement)  # first: it ends the earlier pass this frame may follow
        self._ask_early(frame.camera_id, leading)
        return queued

    def flush(self, now: datetime) -> list[str]:
        """Close passes whose vehicle has left. Call regularly, in case a camera goes silent."""
        with self._lock:
            judgements = [t.tick(now) for t in self._trackers.values()]
        return [i for j in judgements for i in self._queue(j)]

    def finish(self) -> list[str]:
        """Report whatever is still pending (the input ended)."""
        with self._lock:
            judgements = [t.finish() for t in self._trackers.values()]
        return [i for j in judgements for i in self._queue(j)]

    def heartbeat(self) -> HeartbeatIn:
        now = self._clock()
        status: dict[str, str] = {}
        for camera, seen in self._last_frame.items():
            if camera in self._errors:
                status[camera] = self._errors[camera]
            elif seen is None:
                status[camera] = "no frames yet"
            elif now - seen > SILENT_AFTER_SECONDS:
                status[camera] = f"no frames for {int(now - seen)} s"
            else:
                status[camera] = "ok"
        return HeartbeatIn(
            software_version=self._version,
            models=dict(self._pipeline.models),
            release_version=self._pipeline.release_version,
            update_status=self.update_status,
            handover_status=self.handover_status,
            queue_depth=self._spool.count(),
            camera_status=status,
        )

    def _vehicle_at_gate(self, camera_id: str) -> bool:
        """Is a vehicle front still being detected on this camera (the pass is still open)."""
        with self._lock:
            return self._trackers[camera_id].active

    def _hand_over(
        self, event_id: str, camera_id: str, digits: str | None, verified: VerifyResult
    ) -> HandoverReport | None:
        """Offer a confirmed vehicle to the controller, before the picture is encoded: the
        barrier waits. Returns what is already known about the pass: only why it was not sent."""
        if self._handover is None or not self._handover.active:
            return None
        reason = not_sent_reason(verified.verification, digits)
        if reason is not None:
            result = unconfirmed_result(verified.verification)
            if result is not None and digits is not None:
                self._handover.report_unconfirmed(digits, result)
            return HandoverReport(outcome="not_sent", note=reason)
        if digits is not None:
            self._handover.offer(
                event_id, digits, lambda: self._vehicle_at_gate(camera_id), verified.record
            )
        return None  # the controller's answer follows

    def _ask_early(self, camera_id: str, leading: Leading | None) -> None:
        """Ask the backend about a vehicle that is still at the gate, and hand it over as soon
        as the backend confirms, instead of when the pass closes. Only when a controller is
        waiting: otherwise there is nobody to hurry for."""
        verifier, handover = self._verifier, self._handover
        if leading is None or verifier is None or handover is None or not handover.active:
            return
        if leading.agreeing < EARLY_AGREEING:
            return
        with self._lock:
            early = self._early.get(camera_id)
            if early is None or early.started != leading.started:
                early = self._early[camera_id] = _Early(leading.started, self._new_id())
            if early.offered or early.asks >= EARLY_ASKS or leading.digits in early.results:
                return
            early.asks += 1
            call_id = f"{early.event_id}-{early.asks}"  # the backend logs each id once
        result = verifier.verify(
            VerifyRequest(
                event_id=call_id,
                digits=leading.digits,
                letters=leading.letters,
                confidence=leading.confidence,
                camera_id=leading.camera_id,
                captured_at=leading.captured_at,
            )
        )  # outside every lock
        if result.verification.status is not VerificationStatus.ERROR:
            early.results[leading.digits] = result  # an error is worth asking again
        if confirms_digits(result.verification, leading.digits):
            early.offered = True  # only an exact match goes early: a partial one waits for the
            # final vote, because the controller keeps the first record it gets for a vehicle
            handover.offer(
                early.event_id,
                leading.digits,
                lambda: self._vehicle_at_gate(camera_id),
                result.record,
            )

    def _queue(self, judgement: Judgement | None) -> list[str]:
        if judgement is None:
            return []
        with self._lock:
            early = self._early.pop(judgement.camera_id, None)
        event_id = early.event_id if early is not None else self._new_id()
        asked = early.results.get(judgement.digits or "") if early is not None else None
        verified = asked or verify_judgement(self._verifier, judgement, event_id)  # no lock held
        handover = (
            None
            if early is not None and early.offered  # the controller already has this vehicle
            else self._hand_over(event_id, judgement.camera_id, judgement.digits, verified)
        )
        event, jpeg = build_event(
            judgement,
            event_id=event_id,
            software_version=self._version,
            jpeg_quality=self._quality,
            verified=verified,
            settings_version=self._settings_version(judgement.camera_id),
            handover=handover,
        )
        with self._spool_lock:
            self._spool.add(event, jpeg)
        timings = event.timings
        logger.info(
            "pass on %s: %s %s%s (%d frames) vehicle %s plate %s ocr %s backend %s total %s ms: %s",
            judgement.camera_id,
            judgement.decision.value,
            judgement.digits or "-",
            f" at {judgement.ocr_confidence:.2f}" if judgement.ocr_confidence is not None else "",
            judgement.frames_seen,
            *(
                getattr(timings, name) if timings else None
                for name in ("vehicle_ms", "plate_ms", "ocr_ms", "backend_ms", "total_ms")
            ),
            verified.verification.status.value,
        )
        return [event.id]
