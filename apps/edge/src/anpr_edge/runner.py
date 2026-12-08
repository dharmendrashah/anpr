"""The gate's brain: frames in, queued events out, with per-camera health for the heartbeat."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime

from anpr_core.edge import HeartbeatIn

from anpr_edge.events import build_event
from anpr_edge.passes import PassSettings, PassTracker
from anpr_edge.pipeline import FramePipeline
from anpr_edge.spool import Spool
from anpr_edge.types import Frame, Judgement

logger = logging.getLogger(__name__)

SILENT_AFTER_SECONDS = 30.0  # a camera with no frames for this long is reported as a problem


class GateRunner:
    def __init__(
        self,
        *,
        pipeline: FramePipeline,
        spool: Spool,
        settings: PassSettings,
        camera_ids: list[str],
        models: dict[str, str],
        software_version: str,
        jpeg_quality: int,
        new_id: Callable[[], str],
        clock: Callable[[], float],
    ) -> None:
        self._pipeline = pipeline
        self._spool = spool
        self._models = models
        self._version = software_version
        self._quality = jpeg_quality
        self._new_id = new_id
        self._clock = clock
        self._trackers = {camera: PassTracker(settings) for camera in camera_ids}
        self._last_frame: dict[str, float | None] = dict.fromkeys(camera_ids)
        self._errors: dict[str, str] = {}
        self._lock = threading.Lock()  # cameras run in their own threads

    def process(self, frame: Frame) -> list[str]:
        """Look at one frame. Returns the ids of any events that were queued because of it."""
        tracker = self._trackers.get(frame.camera_id)
        if tracker is None:
            raise KeyError(f"unknown camera {frame.camera_id!r}")
        self._last_frame[frame.camera_id] = self._clock()
        try:
            observation = self._pipeline.observe(frame)  # the slow part: outside the lock
        except Exception as error:  # a bad frame must never stop the camera
            logger.exception("could not analyse a frame of %s", frame.camera_id)
            self._errors[frame.camera_id] = f"analysis failed: {type(error).__name__}"
            return []
        self._errors.pop(frame.camera_id, None)
        with self._lock:
            if observation is not None:
                return self._queue(tracker.add(observation))
            return self._queue(tracker.tick(frame.captured_at))

    def flush(self, now: datetime) -> list[str]:
        """Close passes whose vehicle has left. Call regularly, in case a camera goes silent."""
        with self._lock:
            return [i for t in self._trackers.values() for i in self._queue(t.tick(now))]

    def finish(self) -> list[str]:
        """Report whatever is still pending (the input ended)."""
        with self._lock:
            return [i for t in self._trackers.values() for i in self._queue(t.finish())]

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
            models=self._models,
            queue_depth=self._spool.count(),
            camera_status=status,
        )

    def _queue(self, judgement: Judgement | None) -> list[str]:
        if judgement is None:
            return []
        event, jpeg = build_event(
            judgement,
            models=self._models,
            software_version=self._version,
            new_id=self._new_id,
            jpeg_quality=self._quality,
        )
        self._spool.add(event, jpeg)
        logger.info(
            "pass on %s: %s %s%s (%d frames)",
            judgement.camera_id,
            judgement.decision.value,
            judgement.digits or "-",
            f" at {judgement.ocr_confidence:.2f}" if judgement.ocr_confidence is not None else "",
            judgement.frames_seen,
        )
        return [event.id]
