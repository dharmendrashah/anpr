"""Switching the gate to the version the owner chose, and proving it works or putting it back.

The owner picks a version on the hub; the hub's answer to each report carries that order. This
module never decides which version to run. It only carries the order out, in small steps that
each survive the agent restarting:

    idle -> (pull, wait for a quiet moment, check the new image)
         -> switching -> verifying -> idle (done)
                              \\-> rolling_back -> verifying_rollback -> idle (rolled back)

The phase is saved before each risky step. A gate is judged only on what the hub itself saw from
the gate software (its version, its models, its cameras, its queue), plus Docker saying the
container stays up. The agent never leaves a gate on a version that was not confirmed.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from anpr_agent.docker import GateDocker
from anpr_agent.hub import Ack, GateSeen
from anpr_agent.shell import Running

log = logging.getLogger("anpr_agent")

IMAGE_REPO = "ghcr.io/dharmendrashah/anpr-edge"
_IMAGE = re.compile(re.escape(IMAGE_REPO) + r":(\d+\.\d+\.\d+)(-cpu)?")
_VERSION = re.compile(r"\d+\.\d+\.\d+")

PULL_TIMEOUT_S = 15 * 60
PULL_RETRY_S = 10 * 60  # a pull that failed changed nothing, so it is tried again later
VERIFY_WINDOW_S = 240  # how long a new version has to show it works
STABLE_CHECKS = 3  # checks in a row with the same container start time
FRESH_S = 180  # the hub must have heard from the gate software this recently
QUEUE_FLOOR = 100  # a queue this short is never a reason to go back
BUSY_POLL_S = 5.0

IDLE, SWITCHING, VERIFYING = "idle", "switching", "verifying"
ROLLING_BACK, VERIFYING_ROLLBACK = "rolling_back", "verifying_rollback"
NEEDS_REINSTALL = "needs_reinstall"
TROUBLE = ("failed", "rolled_back", NEEDS_REINSTALL)


class UpdateError(Exception):
    """An order that cannot be carried out. The message is for the owner."""


class ImageSetting(Protocol):
    """Which image the gate's compose file runs."""

    def current(self) -> str | None:
        """None when this gate's compose file does not take the image from a setting."""
        ...

    def set(self, image: str) -> None: ...


@dataclass(frozen=True)
class Baseline:
    """How the gate looked just before the switch: the new version must not be worse."""

    models: tuple[str, ...] = ()
    cameras_ok: tuple[str, ...] = ()
    queue: int = 0


@dataclass(frozen=True)
class UpdateState:
    phase: str = IDLE
    target_image: str | None = None
    previous_image: str | None = None
    baseline: Baseline | None = None
    verify_since: float | None = None
    reason: str = ""  # why the switch is being undone
    failed_target: str | None = None  # not tried again until the owner asks for something else
    last_state: str = "idle"
    last_note: str = ""


class StateStore(Protocol):
    def load(self) -> UpdateState: ...

    def save(self, state: UpdateState) -> None: ...


def parse_image(image: str) -> tuple[str, str] | None:
    """The version and the suffix ("" or "-cpu") of an image this agent manages."""
    match = _IMAGE.fullmatch(image)
    return None if match is None else (match.group(1), match.group(2) or "")


def image_for(target: str, current: str) -> str:
    """The image for `target`, built from a fixed repository, never from what the hub sends."""
    if _VERSION.fullmatch(target) is None:
        raise UpdateError(f"{target!r} is not a version")
    parsed = parse_image(current)
    if parsed is None:
        raise UpdateError("the gate runs an image this agent does not manage")
    return f"{IMAGE_REPO}:{target}{parsed[1]}"


def _version_of(image: str | None) -> str | None:
    parsed = parse_image(image) if image else None
    return None if parsed is None else parsed[0]


def baseline_of(gate: GateSeen | None, server_time: str | None) -> Baseline | None:
    """None when the hub has not lately heard from the gate: then it is not a moment to switch."""
    if gate is None or gate.software_version is None or not _fresh(gate, server_time):
        return None
    return Baseline(
        models=tuple(sorted(gate.models)),
        cameras_ok=tuple(sorted(c for c, s in gate.camera_status.items() if s == "ok")),
        queue=gate.queue_depth or 0,
    )


def _fresh(gate: GateSeen, server_time: str | None) -> bool:
    if gate.last_seen_at is None or server_time is None:
        return False
    try:
        age = _time(server_time) - _time(gate.last_seen_at)
    except ValueError:
        return False
    return abs(age.total_seconds()) <= FRESH_S


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def unmet(
    gate: GateSeen | None, base: Baseline, version: str, server_time: str | None
) -> str | None:
    """The first thing that is not yet as it should be, or None when the gate looks right."""
    if gate is None:
        return "the hub gave no word on the gate software"
    if gate.software_version != version:
        return f"the gate software reports {gate.software_version or 'nothing'}, not {version}"
    if not _fresh(gate, server_time):
        return "the hub has not lately heard from the gate software"
    if not set(base.models) <= set(gate.models):
        missing = sorted(set(base.models) - set(gate.models))
        return f"no model loaded for {', '.join(missing)}"
    down = [c for c in base.cameras_ok if gate.camera_status.get(c) != "ok"]
    if down:
        return f"camera {', '.join(down)} is not ok"
    limit = max(base.queue, QUEUE_FLOOR)
    if gate.queue_depth is None or gate.queue_depth > limit:
        return f"the queue is {gate.queue_depth}, over {limit}"
    return None


class Updater:
    def __init__(
        self,
        docker: GateDocker,
        setting: ImageSetting,
        store: StateStore,
        clock: Callable[[], float],
    ) -> None:
        self._docker = docker
        self._setting = setting
        self._store = store
        self._clock = clock
        self._state = _resumed(store.load())
        self._live: tuple[str, str] | None = None  # shown while it lasts; never saved
        self._pull: Running | None = None
        self._pull_image: str | None = None
        self._pull_started = 0.0
        self._pulled: str | None = None
        self._retry_note = ""
        self._retry_at: dict[str, float] = {}  # an image whose download failed, and when to retry
        self._streak = 0
        self._started_at: str | None = None

    def status(self) -> tuple[str, str]:
        """The update state and note for the report."""
        phase = self._state.phase
        if phase in (SWITCHING, VERIFYING):
            return "updating", f"switching to {_version_of(self._state.target_image)}"
        if phase in (ROLLING_BACK, VERIFYING_ROLLBACK):
            return "updating", f"going back to {_version_of(self._state.previous_image)}"
        return self._live or (self._state.last_state, self._state.last_note)

    def settled(self) -> bool:
        """True when no update is under way and no image has been fetched for one."""
        return self._state.phase == IDLE and self._pull is None and self._pulled is None

    def wait_hint(self) -> float | None:
        """A shorter wait while a switch is being watched."""
        busy = self._state.phase != IDLE or self._pull is not None
        return BUSY_POLL_S if busy else None

    def advance(self, ack: Ack) -> None:
        """One step. It never raises: a problem is logged and the step is tried again."""
        try:
            self._advance(ack)
        except (OSError, UpdateError) as problem:
            log.error("update step failed: %s", problem)

    def _advance(self, ack: Ack) -> None:
        phase = self._state.phase
        if phase == IDLE:
            self._idle(ack)
        elif phase == SWITCHING:
            self._switch()
        elif phase == VERIFYING:
            self._verify(ack, forward=True)
        elif phase == ROLLING_BACK:
            self._roll_back()
        else:
            self._verify(ack, forward=False)

    # --- idle: decide, pull, check ---------------------------------------------------------

    def _idle(self, ack: Ack) -> None:
        order = ack.update
        running = self._setting.current()
        if order is None or _version_of(running) == order.target:
            self._settled()
            return
        if order.target == self._state.failed_target:
            self._drop_pull()
            self._live = None
            return
        if running is None:
            self._live = (NEEDS_REINSTALL, "run the installer once more on this gate")
            return
        try:
            image = image_for(order.target, running)
        except UpdateError as problem:
            self._give_up(order.target, "failed", str(problem))
            return
        if self._pulled != image:
            self._pull_step(order.target, image)
            return
        if not order.quiet:
            self._live = ("waiting", f"{order.target} is ready; waiting for a quiet moment")
            return
        base = baseline_of(ack.gate, ack.server_time)
        if base is None:
            self._live = ("waiting", "the gate software is not reporting; not switching")
            return
        checked = self._docker.check(image)
        if not checked.ok:
            self._give_up(
                order.target,
                "failed",
                f"the new version refused this gate: {_last_line(checked.err)}",
            )
            return
        self._live = None
        self._save(
            UpdateState(
                phase=SWITCHING,
                target_image=image,
                previous_image=running,
                baseline=base,
                last_state=self._state.last_state,
                last_note=self._state.last_note,
            )
        )
        self._switch()

    def _settled(self) -> None:
        """Nothing to do: forget a pull and a failure the owner has now moved on from."""
        self._drop_pull()
        self._pulled = None
        self._live = None
        state = self._state
        if state.failed_target is not None or state.last_state in TROUBLE:
            self._save(replace(state, failed_target=None, last_state="idle", last_note=""))

    def _pull_step(self, target: str, image: str) -> None:
        now = self._clock()
        if self._pull is not None and self._pull_image != image:
            self._drop_pull()
        if self._pull is None:
            if now < self._retry_at.get(image, 0.0):
                self._live = ("failed", self._retry_note)
                return
            self._pull = self._docker.start_pull(image)
            self._pull_image, self._pull_started = image, now
            self._live = ("updating", f"downloading {target}")
            return
        result = self._pull.poll()
        if result is None:
            if now - self._pull_started > PULL_TIMEOUT_S:
                self._drop_pull()
                self._pull_failed(image, "the download took too long", now)
            return
        self._pull = None
        if result.ok:
            self._pulled = image
        else:
            self._pull_failed(image, result.err, now)

    def _pull_failed(self, image: str, why: str, now: float) -> None:
        self._retry_at[image] = now + PULL_RETRY_S
        self._retry_note = f"download failed, will try again: {_last_line(why)}"
        self._live = ("failed", self._retry_note)

    def _drop_pull(self) -> None:
        if self._pull is not None:
            self._pull.kill()
        self._pull = None

    # --- switching and verifying -----------------------------------------------------------

    def _switch(self) -> None:
        state = self._state
        if state.target_image is None:
            raise UpdateError("a switch with no target is saved")
        self._setting.set(state.target_image)
        result = self._docker.up()
        if not result.ok:
            self._begin_roll_back(f"docker compose up failed: {result.err}")
            return
        self._watch(VERIFYING)

    def _begin_roll_back(self, reason: str) -> None:
        self._save(replace(self._state, phase=ROLLING_BACK, reason=reason))
        self._roll_back()

    def _roll_back(self) -> None:
        state = self._state
        if state.previous_image is None:
            raise UpdateError("a rollback with no earlier image is saved")
        self._setting.set(state.previous_image)
        result = self._docker.up()
        if not result.ok:
            note = f"{state.reason}; the old version would not start: {result.err}"
            self._end("failed", note, state, _version_of(state.target_image))
            return
        self._watch(VERIFYING_ROLLBACK)

    def _watch(self, phase: str) -> None:
        self._streak, self._started_at = 0, None
        self._save(replace(self._state, phase=phase, verify_since=self._clock()))

    def _verify(self, ack: Ack, *, forward: bool) -> None:
        state = self._state
        image = state.target_image if forward else state.previous_image
        version = _version_of(image)
        if version is None or state.baseline is None or state.verify_since is None:
            raise UpdateError("a saved switch is missing what it needs to be checked")
        container = self._container_problem()
        problem = unmet(ack.gate, state.baseline, version, ack.server_time) or container
        self._streak = 0 if problem else self._streak + 1
        if problem is None and self._streak >= STABLE_CHECKS:
            if forward:
                self._end("done", f"now running {version}", state, None)
            else:
                self._end("rolled_back", state.reason, state, _version_of(state.target_image))
            return
        if problem is not None and self._clock() - state.verify_since > VERIFY_WINDOW_S:
            if forward:
                self._begin_roll_back(problem)
            else:
                note = f"{state.reason}; the old version could not be confirmed: {problem}"
                self._end("failed", note, state, _version_of(state.target_image))

    def _container_problem(self) -> str | None:
        """Docker's view: running, and on the same start as the last check."""
        container = self._docker.gate_container()
        if container is None or container.state != "running" or container.started_at is None:
            self._started_at = None
            return "the gate container is not running"
        changed = self._started_at is not None and container.started_at != self._started_at
        self._started_at = container.started_at
        return "the gate container restarted during the check" if changed else None

    def _end(self, last: str, note: str, state: UpdateState, failed_target: str | None) -> None:
        self._save(
            UpdateState(
                previous_image=state.previous_image,
                target_image=state.target_image,
                failed_target=failed_target,
                last_state=last,
                last_note=note,
            )
        )

    def _give_up(self, target: str, last: str, note: str) -> None:
        self._save(replace(self._state, failed_target=target, last_state=last, last_note=note))
        self._live = None

    def _save(self, state: UpdateState) -> None:
        self._store.save(state)
        self._state = state


def _last_line(text: str) -> str:
    """Docker writes progress lines before the real message; the message is the last line."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else "no message"


def _resumed(state: UpdateState) -> UpdateState:
    """After a restart a switch is redone, which is safe, and watched for a fresh window."""
    if state.phase == VERIFYING:
        return replace(state, phase=SWITCHING)
    if state.phase == VERIFYING_ROLLBACK:
        return replace(state, phase=ROLLING_BACK)
    return state
