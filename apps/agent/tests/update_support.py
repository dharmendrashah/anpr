"""A pretend gate for the update tests: Docker, the .env image line, the state file and the hub's
view of the gate software all move together the way the real ones do."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from agent_support import FakeRunning
from anpr_agent.docker import ContainerInfo
from anpr_agent.hub import Ack, GateSeen, UpdateOrder
from anpr_agent.shell import NOT_RUN, Running, ShellResult
from anpr_agent.update import IMAGE_REPO, Updater, UpdateState, parse_image

START = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc)


class Crash(Exception):
    """The agent process dying: the updater does not catch it."""


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class Setting:
    def __init__(self, image: str | None) -> None:
        self.image = image
        self.history: list[str] = []

    def current(self) -> str | None:
        return self.image

    def set(self, image: str) -> None:
        self.image = image
        self.history.append(image)


class Store:
    def __init__(self) -> None:
        self.state = UpdateState()
        self.saved: list[str] = []

    def load(self) -> UpdateState:
        return self.state

    def save(self, state: UpdateState) -> None:
        self.state = state
        self.saved.append(state.phase)


class World:
    """The gate. `reported` is the version the gate software tells the hub; None means it follows
    whatever image is running, which is what a healthy gate does."""

    def __init__(self, running: str = "1.6.0", suffix: str = "") -> None:
        self.clock = Clock()
        self.setting = Setting(f"{IMAGE_REPO}:{running}{suffix}")
        self.store = Store()
        self.calls: list[str] = []
        self.checked: list[str] = []
        self.pull_result = ShellResult(0, "")
        self.check_result = ShellResult(0, "")
        self.broken_images: set[str] = set()  # images whose `up` fails
        self.reported: str | None = None
        self.models: tuple[str, ...] = ("plate", "plate_digits", "truck_front")
        self.cameras: dict[str, str] = {"cam-1": "ok"}
        self.queue = 0
        self.stale = False
        self.no_view = False
        self.restarting = False
        self.crash_at: str | None = None
        self.ups = 0
        self._starts = 0
        self._started_image = self.setting.image
        self._start_id = "start-0"

    # --- Docker ---
    def gate_container(self) -> ContainerInfo | None:
        if self.restarting:
            self._starts += 1
            self._start_id = f"start-{self._starts}"
        return ContainerInfo("running", self._start_id, self._started_image)

    def start_pull(self, image: str) -> Running:
        self._crash("pull")
        self.calls.append(f"pull {image}")
        return FakeRunning(self.pull_result)

    def check(self, image: str) -> ShellResult:
        self.calls.append(f"check {image}")
        self.checked.append(image)
        return self.check_result

    def up(self) -> ShellResult:
        self.ups += 1
        self._crash("up" if self.ups == 1 else f"up{self.ups}")
        image = self.setting.image
        self.calls.append(f"up {image}")
        if image in self.broken_images:
            return ShellResult(1, "", "no such image or it will not start")
        if image != self._started_image:
            self._starts += 1
            self._start_id = f"start-{self._starts}"
            self._started_image = image
        return ShellResult(0, "")

    def _crash(self, where: str) -> None:
        if self.crash_at == where:
            self.crash_at = None
            raise Crash(where)

    # --- the hub's side ---
    def ack(self, target: str | None, *, quiet: bool = True) -> Ack:
        now = START + timedelta(seconds=self.clock.t)
        seen = now - timedelta(seconds=600 if self.stale else 5)
        parsed = parse_image(self._started_image or "")
        version = self.reported or (parsed[0] if parsed else None)
        gate = None
        if not self.no_view:
            gate = GateSeen(
                software_version=version,
                last_seen_at=seen.strftime("%Y-%m-%dT%H:%M:%SZ"),
                models=self.models,
                camera_status=self.cameras,
                queue_depth=self.queue,
            )
        return Ack(
            poll_seconds=30,
            server_time=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            update=None if target is None else UpdateOrder(target, quiet),
            gate=gate,
        )

    # --- the agent's side ---
    def updater(self) -> Updater:
        return Updater(self, self.setting, self.store, self.clock)

    def step(self, updater: Updater, target: str | None, *, quiet: bool = True) -> None:
        updater.advance(self.ack(target, quiet=quiet))
        self.clock.t += 5

    def run(self, updater: Updater, target: str | None, steps: int, *, quiet: bool = True) -> None:
        for _ in range(steps):
            self.step(updater, target, quiet=quiet)


__all__ = ["NOT_RUN", "Crash", "World"]
