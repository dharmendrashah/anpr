"""Send the queued events to the hub, one at a time, and never send one twice.

For each event: report it (the hub answers with a link for the picture), send the picture, tell the
hub it arrived. Every step can be repeated safely, so any failure just means "try again later".
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from anpr_edge.hub_client import AuthError, HubClient, RejectedError, TransientError
from anpr_edge.spool import Spool, SpoolError

logger = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 300.0
AUTH_RETRY_SECONDS = 60.0


@dataclass
class SendReport:
    sent: int = 0
    postponed: int = 0  # waiting for the hub: kept in the queue
    rejected: int = 0  # set aside: the hub will never accept them
    auth_failed: bool = False


@dataclass
class Sender:
    spool: Spool
    client: HubClient
    clock: Callable[[], float]  # seconds, any origin
    _attempts: dict[str, int] = field(default_factory=dict)
    _retry_at: dict[str, float] = field(default_factory=dict)
    _auth_blocked_until: float = 0.0

    def drain(self, limit: int = 50) -> SendReport:
        report = SendReport()
        now = self.clock()
        if now < self._auth_blocked_until:
            report.auth_failed = True
            return report
        for event_id in self.spool.pending()[:limit]:
            if self._retry_at.get(event_id, 0.0) > now:
                report.postponed += 1
                continue
            try:
                self._send(event_id)
            except AuthError as error:
                logger.error("the hub does not accept this device: %s", error)
                self._auth_blocked_until = now + AUTH_RETRY_SECONDS
                report.auth_failed = True
                return report  # every event would fail the same way
            except TransientError as error:
                self._postpone(event_id, str(error), now)
                report.postponed += 1
            except (RejectedError, SpoolError) as error:
                logger.error("setting event %s aside: %s", event_id, error)
                self.spool.reject(event_id, str(error))
                self._forget(event_id)
                report.rejected += 1
            else:
                self.spool.remove(event_id)
                self._forget(event_id)
                report.sent += 1
        return report

    def _send(self, event_id: str) -> None:
        event, jpeg = self.spool.load(event_id)
        posted = self.client.post_event(event)
        if posted.upload_url is not None:
            self.client.upload_picture(posted.upload_url, jpeg)
            self.client.confirm(event_id)

    def _postpone(self, event_id: str, reason: str, now: float) -> None:
        attempts = self._attempts.get(event_id, 0) + 1
        self._attempts[event_id] = attempts
        delay = min(MAX_BACKOFF_SECONDS, 2.0**attempts)
        self._retry_at[event_id] = now + delay
        logger.warning("event %s will be retried in %.0f s: %s", event_id, delay, reason)

    def _forget(self, event_id: str) -> None:
        self._attempts.pop(event_id, None)
        self._retry_at.pop(event_id, None)
