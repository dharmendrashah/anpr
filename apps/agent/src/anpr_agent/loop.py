"""Report, wait, repeat. A hub that cannot be reached never stops the agent."""

from __future__ import annotations

import logging
from collections.abc import Callable

from anpr_agent.collect import Collector
from anpr_agent.hub import DEFAULT_POLL_S, Hub, HubError

MAX_BACKOFF_S = 300
log = logging.getLogger("anpr_agent")


class Agent:
    def __init__(
        self,
        collector: Collector,
        hub: Hub,
        sleep: Callable[[float], None],
    ) -> None:
        self._collector = collector
        self._hub = hub
        self._sleep = sleep
        self._failures = 0

    def step(self) -> float:
        """Send one report; return how many seconds to wait before the next."""
        try:
            ack = self._hub.report(self._collector.collect().to_json())
        except HubError as problem:
            self._failures += 1
            wait = float(min(MAX_BACKOFF_S, DEFAULT_POLL_S * 2 ** (self._failures - 1)))
            log.warning(
                "report failed (%d in a row): %s; trying again in %.0f s",
                self._failures,
                problem,
                wait,
            )
            return wait
        if self._failures:
            log.info("the hub answers again after %d failed reports", self._failures)
        self._failures = 0
        return float(ack.poll_seconds)

    def run(self, stop: Callable[[], bool] = lambda: False) -> None:
        while not stop():
            self._sleep(self.step())
