"""What the device agent reports about its machine, and how the hub turns it into a health status.

The agent runs on the gate machine, outside the gate container (plan: .docs/23).
It reports readings only. The thresholds live here, on the hub side, so they change without
touching any gate.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal

from anpr_core.edge import ID_PATTERN, EdgeDevice, parse_time
from pydantic import BaseModel, Field, field_validator

HEALTH_LEVELS = ("green", "amber", "red")
POLL_SECONDS = 30  # how often the agent reports
STALE_AFTER = timedelta(minutes=3)  # no report or heartbeat for this long means red
CLOCK_OFF_SECONDS = 30  # event times are only worth trusting if the clock is this close
DISK_AMBER, DISK_RED = 85.0, 95.0
MEMORY_AMBER = 90.0
TEMPERATURE_AMBER = 80.0
QUEUE_AMBER = 100  # events waiting on the device
RESTARTS_AMBER = 3  # container restarts in the last hour
UPDATE_TROUBLE = ("failed", "rolled_back")


class NetworkInterface(BaseModel):
    name: str = Field(max_length=32)
    up: bool
    mac: str | None = Field(default=None, max_length=32)
    addresses: list[str] = Field(default_factory=list, max_length=8)


class DiskUse(BaseModel):
    path: str = Field(max_length=120)
    total_gb: float = Field(ge=0)
    used_gb: float = Field(ge=0)


class AgentReport(BaseModel):
    """One reading of the gate machine. Any reading may be missing; a missing one is never bad."""

    agent_version: str = Field(max_length=32)
    sent_at: str  # the machine's own clock, so the hub can see how far off it is
    hostname: str = Field(default="", max_length=120)
    os: str = Field(default="", max_length=120)
    kernel: str = Field(default="", max_length=120)
    hardware: str = Field(default="", max_length=120)  # for example the Jetson model
    power_mode: str | None = Field(default=None, max_length=60)
    uptime_s: int | None = Field(default=None, ge=0)
    reboot_required: bool = False
    interfaces: list[NetworkInterface] = Field(default_factory=list, max_length=16)
    gateway: str | None = Field(default=None, max_length=64)
    dns: list[str] = Field(default_factory=list, max_length=8)
    rtt_ms: dict[str, float | None] = Field(default_factory=dict, max_length=8)  # None: no answer
    ram_total_mb: int | None = Field(default=None, ge=0)
    ram_used_mb: int | None = Field(default=None, ge=0)
    swap_total_mb: int | None = Field(default=None, ge=0)
    swap_used_mb: int | None = Field(default=None, ge=0)
    disks: list[DiskUse] = Field(default_factory=list, max_length=8)
    cpu_load_pct: float | None = Field(default=None, ge=0, le=100)
    gpu_load_pct: float | None = Field(default=None, ge=0, le=100)
    cpu_temp_c: float | None = None
    gpu_temp_c: float | None = None
    throttled: bool | None = None
    gate_image: str | None = Field(default=None, max_length=200)
    container_state: str | None = Field(default=None, max_length=32)  # running, exited, missing
    container_started_at: str | None = None
    container_restarts_hour: int = Field(default=0, ge=0)
    update_state: str | None = Field(default=None, max_length=32)  # idle, updating, failed, ...
    update_note: str | None = Field(default=None, max_length=200)
    agent_note: str | None = Field(default=None, max_length=200)  # an agent update that was undone

    @field_validator("sent_at", "container_started_at")
    @classmethod
    def _a_real_time(cls, value: str | None) -> str | None:
        if value is not None:
            parse_time(value)  # raises ValueError for anything that is not a time
        return value


class AgentRecord(BaseModel):
    """The latest report of one device, with what the hub saw when it arrived."""

    id: str = Field(pattern=ID_PATTERN)  # the device id
    received_at: str
    clock_offset_s: float  # the machine's clock minus the hub's; the network delay is not removed
    seen_ip: str | None = None  # the address the hub saw the request come from
    console_seen_at: str | None = None  # when someone last had this gate's console open
    shell_until: str | None = None  # the free shell is armed until then (set by the owner)
    report: AgentReport


class HealthReason(BaseModel):
    level: Literal["amber", "red"]
    text: str


class Health(BaseModel):
    status: Literal["green", "amber", "red"]
    reasons: list[HealthReason]
    agent: bool  # an agent has reported for this device


_Add = Callable[[Literal["amber", "red"], str], None]


def clock_offset(report: AgentReport, received_at: str) -> float:
    return (parse_time(report.sent_at) - parse_time(received_at)).total_seconds()


def assess(device: EdgeDevice, record: AgentRecord | None, now: str) -> Health:
    """The device's health: red when it is down or its data cannot be trusted, amber when it needs
    attention soon. Readings the machine does not give are skipped, never counted as bad."""
    reasons: list[HealthReason] = []

    def add(level: Literal["amber", "red"], text: str) -> None:
        reasons.append(HealthReason(level=level, text=text))

    when = parse_time(now)
    if device.last_seen_at is None:
        add("red", "the gate software has never reported")
    elif when - parse_time(device.last_seen_at) > STALE_AFTER:
        add("red", "no word from the gate software for over 3 minutes")
    else:
        for camera, status in sorted(device.camera_status.items()):
            if status != "ok":
                add("red", f"camera {camera}: {status}")
        if device.queue_depth is not None and device.queue_depth > QUEUE_AMBER:
            add("amber", f"{device.queue_depth} events are waiting to be sent")

    if record is not None:
        _machine_reasons(record, when, add)
    reasons.sort(key=lambda r: r.level != "red")
    status = "red" if any(r.level == "red" for r in reasons) else "amber" if reasons else "green"
    return Health(status=status, reasons=reasons, agent=record is not None)


def _machine_reasons(record: AgentRecord, when: datetime, add: _Add) -> None:
    report = record.report
    if when - parse_time(record.received_at) > STALE_AFTER:
        add("red", "no report from the device agent for over 3 minutes")
        return  # the readings below are old; do not judge the machine on them
    if abs(record.clock_offset_s) > CLOCK_OFF_SECONDS:
        add("red", f"the machine clock is {record.clock_offset_s:+.0f} s off")
    if report.container_state is not None and report.container_state != "running":
        add("red", f"the gate container is {report.container_state}")
    for disk in report.disks:
        used = _percent(disk.used_gb, disk.total_gb)
        if used is not None and used > DISK_RED:
            add("red", f"disk {disk.path} is {used:.0f}% full")
        elif used is not None and used > DISK_AMBER:
            add("amber", f"disk {disk.path} is {used:.0f}% full")
    memory = _percent(report.ram_used_mb, report.ram_total_mb)
    if memory is not None and memory > MEMORY_AMBER:
        add("amber", f"memory is {memory:.0f}% used")
    hottest = max(
        (t for t in (report.cpu_temp_c, report.gpu_temp_c) if t is not None), default=None
    )
    if hottest is not None and hottest > TEMPERATURE_AMBER:
        add("amber", f"running hot at {hottest:.0f} C")
    if report.throttled:
        add("amber", "the processor is being slowed down (throttled)")
    if report.container_restarts_hour >= RESTARTS_AMBER:
        add(
            "amber",
            f"the gate container restarted {report.container_restarts_hour} times in an hour",
        )
    if report.update_state in UPDATE_TROUBLE:
        add("amber", f"the last software update {report.update_state.replace('_', ' ')}")
    if report.agent_note:
        add("amber", f"an agent update was undone: {report.agent_note}")
    if report.reboot_required:
        add("amber", "a reboot is needed")


def _percent(used: float | None, total: float | None) -> float | None:
    if used is None or not total:
        return None
    return 100.0 * used / total
