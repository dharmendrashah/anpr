"""Report, wait, repeat. A hub that cannot be reached never stops the agent."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace

from anpr_agent.cleanup import Cleaner
from anpr_agent.collect import Collector
from anpr_agent.commands import CommandRunner
from anpr_agent.hub import DEFAULT_POLL_S, CommandOrder, Hub, HubError
from anpr_agent.report import Report
from anpr_agent.selfupdate import SelfUpdater
from anpr_agent.update import Updater

MAX_BACKOFF_S = 300
RESULT_TRIES = 3
RESULT_RETRY_S = 2.0
log = logging.getLogger("anpr_agent")


class Agent:
    def __init__(
        self,
        collector: Collector,
        hub: Hub,
        sleep: Callable[[float], None],
        updater: Updater | None = None,
        cleaner: Cleaner | None = None,
        commands: CommandRunner | None = None,
        swap: SelfUpdater | None = None,
    ) -> None:
        self._collector = collector
        self._hub = hub
        self._sleep = sleep
        self._updater = updater
        self._cleaner = cleaner
        self._commands = commands
        self._swap = swap
        self._leaving = False
        self._failures = 0
        self._told: tuple[str | None, tuple[str, str]] | None = None

    def step(self) -> float:
        """Send one report; return how many seconds to wait before the next."""
        try:
            ack = self._hub.report(self._report().to_json())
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
        wait = float(ack.poll_seconds)
        if self._swap is not None and not self._swap.restart_wanted:
            self._swap.confirm()
        if self._commands is not None:
            self._commands.learn_key()
        if ack.command is not None and self._commands is not None:
            self._answer(ack.command, ack.server_time)
        if self._swap is not None and self._swap.restart_wanted:
            self._leaving = True  # the file was replaced: leave so systemd starts the new one
            return wait
        if self._updater is None:
            return wait
        self._updater.advance(ack)
        self._tell(ack.update.target if ack.update else None)
        if self._cleaner is not None and self._updater.settled():
            self._cleaner.run_if_due()
        hint = self._updater.wait_hint()
        return wait if hint is None else min(wait, hint)

    def _answer(self, order: CommandOrder, hub_time: str | None) -> None:
        assert self._commands is not None
        code, output = self._commands.run(order, hub_time)
        for attempt in range(RESULT_TRIES):
            try:
                self._hub.send_result(order.id, code, output)
                return
            except HubError as problem:
                log.warning("could not send the result of command %s: %s", order.id, problem)
                if attempt + 1 < RESULT_TRIES:
                    self._sleep(RESULT_RETRY_S)

    def _tell(self, ordered: str | None) -> None:
        """Log the hub's order and the update state, each time either changes."""
        assert self._updater is not None
        now = (ordered, self._updater.status())
        if now == self._told:
            return
        self._told = now
        state, note = now[1]
        log.info("update: hub asks for %s; state %s %s", ordered or "no change", state, note)

    def _report(self) -> Report:
        report = self._collector.collect()
        if self._swap is not None:
            report = replace(report, agent_note=self._swap.note())
        if self._updater is None:
            return report
        state, note = self._updater.status()
        return replace(report, update_state=state, update_note=note or None)

    def run(self, stop: Callable[[], bool] = lambda: False) -> None:
        """Report until stopped, or until the agent's own file has been replaced or put back."""
        while not stop() and not self._leaving:
            wait = self.step()
            if self._swap is not None and self._swap.overdue():
                self._leaving = True
            if self._swap is not None and (left := self._swap.seconds_left()) is not None:
                wait = min(wait, left)  # the new agent has a deadline; do not sleep past it
            if not self._leaving:
                self._sleep(wait)
