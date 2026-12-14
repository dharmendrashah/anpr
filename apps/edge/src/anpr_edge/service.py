"""Run the gate: one thread per camera, one maintenance loop for passes, heartbeat and sending.

The hub being unreachable never stops the cameras: events pile up in the spool and are sent later.
A camera thread that dies makes the whole service exit with an error, so Docker restarts it and
the fault is visible instead of one camera going silently dark.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timezone

from anpr_edge.camera_control import POLL_SECONDS, CameraController
from anpr_edge.handover import ControllerHandover
from anpr_edge.hub_client import AuthError, HubClient, RejectedError, TransientError
from anpr_edge.runner import GateRunner
from anpr_edge.sender import Sender
from anpr_edge.sources import FrameSource
from anpr_edge.updater import ModelUpdater

logger = logging.getLogger(__name__)

JOIN_SECONDS = 10.0


class Service:
    def __init__(
        self,
        *,
        runner: GateRunner,
        sources: list[FrameSource],
        sender: Sender,
        client: HubClient,
        stop: threading.Event,
        heartbeat_seconds: float,
        send_interval_seconds: float,
        clock: Callable[[], float],
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        updater: ModelUpdater | None = None,
        cameras: CameraController | None = None,
        handover: ControllerHandover | None = None,
    ) -> None:
        self._runner = runner
        self._sources = sources
        self._sender = sender
        self._client = client
        self._stop = stop
        self._heartbeat_every = heartbeat_seconds
        self._send_every = send_interval_seconds
        self._clock = clock
        self._now = now
        self._updater = updater
        self._cameras = cameras
        self._handover = handover
        self._next_heartbeat = 0.0
        self.failed: list[str] = []

    def run(self) -> int:
        """Block until stopped (or every source has ended). Returns the process exit code."""
        threads = [
            threading.Thread(target=self._watch, args=(source,), name=source.camera_id, daemon=True)
            for source in self._sources
        ]
        for thread in threads:
            thread.start()
        if self._cameras is not None:
            threading.Thread(target=self._control, name="camera-control", daemon=True).start()
        if self._handover is not None:
            threading.Thread(target=self._handover.run, name="handover", daemon=True).start()
        while any(t.is_alive() for t in threads) and not self._stop.is_set():
            self.maintain()
            self._stop.wait(self._send_every)
        self._stop.set()
        for thread in threads:
            thread.join(JOIN_SECONDS)
        self._runner.finish()
        self._sender.drain()  # one last try to hand over what is waiting
        return 1 if self.failed else 0

    def maintain(self) -> None:
        """One round: close finished passes, say we are alive if it is time, send what is queued."""
        self._runner.flush(self._now())
        if self._clock() >= self._next_heartbeat:
            self._heartbeat()
        self._sender.drain()
        self._report_handovers()

    def _report_handovers(self) -> None:
        """Tell the hub how each pass went at the controller, once the hub knows the pass."""
        if self._handover is None:
            return
        for event_id, report in self._handover.pending_reports():
            try:
                self._client.report_handover(event_id, report)
            except (TransientError, AuthError):
                return  # the hub is not reachable: try again next round
            except RejectedError as error:  # most likely the pass has not arrived yet
                logger.info("hand-over of %s not recorded yet: %s", event_id, error)
                continue
            self._handover.delivered(event_id)

    def _heartbeat(self) -> None:
        self._next_heartbeat = self._clock() + self._heartbeat_every
        if self._updater is not None:
            self._runner.update_status = self._updater.status
        if self._handover is not None:
            self._runner.handover_status = self._handover.status
        try:
            wanted = self._client.heartbeat(self._runner.heartbeat())
            if self._updater is not None:
                self._updater.request(wanted)  # downloads in the background if it differs
            if self._handover is not None:
                self._handover.set_link(self._client.controller())
        except (TransientError, AuthError, RejectedError) as error:
            logger.warning("heartbeat not delivered: %s", error)

    def _control(self) -> None:
        """Camera changes run apart from the frames, so a slow camera never stalls a read."""
        while not self._stop.is_set():
            try:
                if self._cameras is not None:
                    self._cameras.step()
            except Exception:
                logger.exception("camera control failed; trying again")
            self._stop.wait(POLL_SECONDS)

    def _watch(self, source: FrameSource) -> None:
        try:
            for frame in source.frames():
                if self._stop.is_set():
                    return
                self._runner.process(frame)
        except Exception:
            logger.exception("camera %s failed", source.camera_id)
            self.failed.append(source.camera_id)
            self._stop.set()
