"""Readings of the gate machine itself, taken from /proc, /sys and a few programs.

Every reading may fail on a given machine (another board, no permission, a missing program): a
failed reading is left empty, never guessed. The Jetson-only readings (GPU load, power mode) are
the part that could not be proved off a real device; see the status file.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from anpr_agent.report import Disk, Interface, Report
from anpr_agent.shell import Shell

COMMAND_TIMEOUT_S = 10.0
SKIPPED_INTERFACES = ("lo", "veth", "docker", "br-", "virbr")
GPU_LOAD_FILES = (  # thousandths of full load; the path differs between Jetson boards
    "sys/devices/gpu.0/load",
    "sys/devices/platform/gpu.0/load",
    "sys/devices/platform/bus@0/17000000.gpu/load",
    "sys/devices/platform/17000000.gpu/load",
)
SANE_TEMPERATURE_C = (-20.0, 150.0)


class HostReader(Protocol):
    def read(self) -> Report: ...


class LinuxHost:
    def __init__(
        self,
        shell: Shell,
        root: Path = Path("/"),
        disk_paths: tuple[str, ...] = ("/",),
        disk_usage: Callable[[str], tuple[int, int, int]] = shutil.disk_usage,
        hostname: Callable[[], str] = socket.gethostname,
    ) -> None:
        self._shell = shell
        self._root = root
        self._disk_paths = disk_paths
        self._disk_usage = disk_usage
        self._hostname = hostname

    def read(self) -> Report:
        ram_total, ram_used, swap_total, swap_used = self._memory()
        cpu_temp, gpu_temp = self._temperatures()
        return Report(
            hostname=self._hostname(),
            os=self._os_name(),
            kernel=(self._file("proc/sys/kernel/osrelease") or "").strip(),
            hardware=self._hardware(),
            power_mode=self._power_mode(),
            uptime_s=self._uptime(),
            reboot_required=self._exists("var/run/reboot-required")
            or self._exists("run/reboot-required"),
            interfaces=self._interfaces(),
            gateway=self._gateway(),
            dns=self._dns(),
            ram_total_mb=ram_total,
            ram_used_mb=ram_used,
            swap_total_mb=swap_total,
            swap_used_mb=swap_used,
            disks=self._disks(),
            cpu_load_pct=self._cpu_load(),
            gpu_load_pct=self._gpu_load(),
            cpu_temp_c=cpu_temp,
            gpu_temp_c=gpu_temp,
        )

    def _file(self, relative: str) -> str | None:
        try:
            return (self._root / relative).read_text(errors="replace")
        except (OSError, TypeError):
            # Python 3.10 raises TypeError, not OSError, when a sysfs file read gives no data
            # (seen on a Jetson thermal zone), so a file like that counts as unreadable.
            return None

    def _exists(self, relative: str) -> bool:
        return (self._root / relative).exists()

    def _os_name(self) -> str:
        for line in (self._file("etc/os-release") or "").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip("\"'")
        return ""

    def _hardware(self) -> str:
        model = self._file("proc/device-tree/model") or self._file("sys/class/dmi/id/product_name")
        return (model or "").replace("\x00", "").strip()

    def _power_mode(self) -> str | None:
        result = self._shell.run(["nvpmodel", "-q"], COMMAND_TIMEOUT_S)
        if not result.ok:
            return None
        for line in result.out.splitlines():
            if line.startswith("NV Power Mode:"):
                return line.split(":", 1)[1].strip() or None
        return None

    def _uptime(self) -> int | None:
        try:
            return int(float((self._file("proc/uptime") or "").split()[0]))
        except (IndexError, ValueError):
            return None

    def _memory(self) -> tuple[int | None, int | None, int | None, int | None]:
        kb: dict[str, int] = {}
        for line in (self._file("proc/meminfo") or "").splitlines():
            match = re.match(r"(\w+):\s+(\d+) kB", line)
            if match:
                kb[match.group(1)] = int(match.group(2))

        def mb(value: int | None) -> int | None:
            return None if value is None else value // 1024

        total, available = kb.get("MemTotal"), kb.get("MemAvailable")
        swap_total, swap_free = kb.get("SwapTotal"), kb.get("SwapFree")
        ram_used = None if total is None or available is None else total - available
        swap_used = None if swap_total is None or swap_free is None else swap_total - swap_free
        return mb(total), mb(ram_used), mb(swap_total), mb(swap_used)

    def _cpu_load(self) -> float | None:
        """The one-minute load average as a share of the processors (a long queue reads above 100,
        which the report caps)."""
        try:
            load = float((self._file("proc/loadavg") or "").split()[0])
        except (IndexError, ValueError):
            return None
        cpus = len(re.findall(r"^processor\s*:", self._file("proc/cpuinfo") or "", re.MULTILINE))
        return round(100.0 * load / max(1, cpus or (os.cpu_count() or 1)), 1)

    def _gpu_load(self) -> float | None:
        for relative in GPU_LOAD_FILES:
            raw = self._file(relative)
            if raw is not None:
                try:
                    return int(raw.strip()) / 10.0
                except ValueError:
                    return None
        return None

    def _temperatures(self) -> tuple[float | None, float | None]:
        cpu: list[float] = []
        gpu: list[float] = []
        zones = sorted((self._root / "sys/class/thermal").glob("thermal_zone*"))
        for zone in zones:
            kind = self._file(f"sys/class/thermal/{zone.name}/type") or ""
            try:
                celsius = (
                    int((self._file(f"sys/class/thermal/{zone.name}/temp") or "").strip()) / 1000
                )
            except ValueError:
                continue
            if not SANE_TEMPERATURE_C[0] < celsius < SANE_TEMPERATURE_C[1]:
                continue
            name = kind.strip().lower()
            if "gpu" in name:
                gpu.append(celsius)
            elif "cpu" in name or name == "x86_pkg_temp":
                cpu.append(celsius)
        return (max(cpu) if cpu else None, max(gpu) if gpu else None)

    def _json(self, args: list[str]) -> object:
        result = self._shell.run(args, COMMAND_TIMEOUT_S)
        if not result.ok:
            return None
        try:
            return json.loads(result.out)
        except ValueError:
            return None

    def _interfaces(self) -> tuple[Interface, ...]:
        data = self._json(["ip", "-j", "addr"])
        found: list[Interface] = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("ifname", ""))
            if not name or name.startswith(SKIPPED_INTERFACES):
                continue
            flags = item.get("flags")
            up = item.get("operstate") == "UP" or (isinstance(flags, list) and "LOWER_UP" in flags)
            infos = item.get("addr_info")
            addresses = (
                tuple(
                    f"{info['local']}/{info['prefixlen']}"
                    for info in infos
                    if isinstance(info, dict)
                    and "local" in info
                    and "prefixlen" in info
                    and not str(info["local"]).startswith("fe80")
                )
                if isinstance(infos, list)
                else ()
            )
            mac = item.get("address")
            found.append(Interface(name, up, str(mac) if mac else None, addresses))
        return tuple(found)

    def _gateway(self) -> str | None:
        data = self._json(["ip", "-j", "route", "show", "default"])
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and item.get("gateway"):
                return str(item["gateway"])
        return None

    def _dns(self) -> tuple[str, ...]:
        text = self._file("run/systemd/resolve/resolv.conf") or self._file("etc/resolv.conf")
        servers = re.findall(r"^nameserver\s+(\S+)", text or "", re.MULTILINE)
        return tuple(servers)

    def _disks(self) -> tuple[Disk, ...]:
        seen: set[tuple[int, int]] = set()
        disks: list[Disk] = []
        for path in self._disk_paths:
            try:
                total, _used, free = self._disk_usage(path)
            except OSError:
                continue
            used = total - free
            if (total, used) in seen:  # the same disk under two paths
                continue
            seen.add((total, used))
            disks.append(Disk(path, round(total / 1e9, 2), round(used / 1e9, 2)))
        return tuple(disks)
