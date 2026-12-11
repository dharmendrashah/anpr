"""The report the agent sends. Field names match `anpr_core.agent.AgentReport` (a test keeps them
equal). The hub refuses a whole report if one field is out of range, so `to_json` fits every value
into the hub's limits instead of trusting the machine."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Interface:
    name: str
    up: bool
    mac: str | None = None
    addresses: tuple[str, ...] = ()


@dataclass(frozen=True)
class Disk:
    path: str
    total_gb: float
    used_gb: float


@dataclass(frozen=True)
class Report:
    """The host reader fills in what the machine says; the collector adds the rest."""

    agent_version: str = ""
    sent_at: str = ""
    hostname: str = ""
    os: str = ""
    kernel: str = ""
    hardware: str = ""
    power_mode: str | None = None
    uptime_s: int | None = None
    reboot_required: bool = False
    interfaces: tuple[Interface, ...] = ()
    gateway: str | None = None
    dns: tuple[str, ...] = ()
    rtt_ms: Mapping[str, float | None] = field(default_factory=dict)
    ram_total_mb: int | None = None
    ram_used_mb: int | None = None
    swap_total_mb: int | None = None
    swap_used_mb: int | None = None
    disks: tuple[Disk, ...] = ()
    cpu_load_pct: float | None = None
    gpu_load_pct: float | None = None
    cpu_temp_c: float | None = None
    gpu_temp_c: float | None = None
    throttled: bool | None = None
    gate_image: str | None = None
    container_state: str | None = None
    container_started_at: str | None = None
    container_restarts_hour: int = 0
    update_state: str | None = None
    update_note: str | None = None
    agent_note: str | None = None  # an agent update that was undone

    def to_json(self) -> dict[str, object]:
        return {
            "agent_version": _text(self.agent_version, 32),
            "sent_at": self.sent_at,
            "hostname": _text(self.hostname, 120),
            "os": _text(self.os, 120),
            "kernel": _text(self.kernel, 120),
            "hardware": _text(self.hardware, 120),
            "power_mode": _opt_text(self.power_mode, 60),
            "uptime_s": _count(self.uptime_s),
            "reboot_required": self.reboot_required,
            "interfaces": [
                {
                    "name": _text(i.name, 32),
                    "up": i.up,
                    "mac": _opt_text(i.mac, 32),
                    "addresses": [_text(a, 64) for a in i.addresses[:8]],
                }
                for i in self.interfaces[:16]
            ],
            "gateway": _opt_text(self.gateway, 64),
            "dns": [_text(d, 64) for d in self.dns[:8]],
            "rtt_ms": {_text(k, 64): _number(v) for k, v in list(self.rtt_ms.items())[:8]},
            "ram_total_mb": _count(self.ram_total_mb),
            "ram_used_mb": _count(self.ram_used_mb),
            "swap_total_mb": _count(self.swap_total_mb),
            "swap_used_mb": _count(self.swap_used_mb),
            "disks": [
                {
                    "path": _text(d.path, 120),
                    "total_gb": _non_negative(d.total_gb),
                    "used_gb": _non_negative(d.used_gb),
                }
                for d in self.disks[:8]
            ],
            "cpu_load_pct": _percent(self.cpu_load_pct),
            "gpu_load_pct": _percent(self.gpu_load_pct),
            "cpu_temp_c": _number(self.cpu_temp_c),
            "gpu_temp_c": _number(self.gpu_temp_c),
            "throttled": self.throttled,
            "gate_image": _opt_text(self.gate_image, 200),
            "container_state": _opt_text(self.container_state, 32),
            "container_started_at": self.container_started_at,
            "container_restarts_hour": max(0, self.container_restarts_hour),
            "update_state": _opt_text(self.update_state, 32),
            "update_note": _opt_text(self.update_note, 200),
            "agent_note": _opt_text(self.agent_note, 200),
        }


def _text(value: str, limit: int) -> str:
    return value[:limit]


def _opt_text(value: str | None, limit: int) -> str | None:
    return None if value is None else value[:limit]


def _number(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _non_negative(value: float) -> float:
    return max(0.0, value) if math.isfinite(value) else 0.0


def _percent(value: float | None) -> float | None:
    number = _number(value)
    return None if number is None else min(100.0, max(0.0, number))


def _count(value: int | None) -> int | None:
    return None if value is None else max(0, value)
