"""The host reader against a small fake of /proc and /sys, and answers the programs would give."""

import json
from pathlib import Path
from typing import Any

import pytest
from agent_support import FakeShell
from anpr_agent.host import LinuxHost
from anpr_agent.shell import ShellResult

IP_ADDR = [
    {
        "ifname": "lo",
        "flags": ["LOOPBACK", "UP", "LOWER_UP"],
        "operstate": "UNKNOWN",
        "addr_info": [],
    },
    {
        "ifname": "eth0",
        "flags": ["BROADCAST", "UP", "LOWER_UP"],
        "operstate": "UP",
        "address": "aa:bb:cc:dd:ee:ff",
        "addr_info": [
            {"family": "inet", "local": "172.19.22.40", "prefixlen": 24},
            {"family": "inet6", "local": "fe80::1", "prefixlen": 64},
        ],
    },
    {"ifname": "wlan0", "flags": ["BROADCAST", "UP"], "operstate": "DOWN", "addr_info": []},
    {"ifname": "docker0", "flags": ["UP"], "operstate": "UP", "addr_info": []},
    {"ifname": "veth12ab", "flags": ["UP"], "operstate": "UP", "addr_info": []},
    {
        "ifname": "tun0",
        "flags": ["POINTOPOINT", "LOWER_UP"],
        "operstate": "UNKNOWN",
        "addr_info": [],
    },
]


def _write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _jetson(root: Path) -> None:
    _write(root, "etc/os-release", 'NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 22.04.4 LTS"\n')
    _write(root, "proc/sys/kernel/osrelease", "5.15.136-tegra\n")
    _write(root, "proc/device-tree/model", "NVIDIA Jetson Orin Nano Developer Kit\x00")
    _write(root, "proc/uptime", "90061.55 300000.0\n")
    _write(
        root,
        "proc/meminfo",
        "MemTotal:        7782400 kB\nMemFree: 100 kB\nMemAvailable:    3891200 kB\n"
        "SwapTotal:       3891200 kB\nSwapFree:        3891200 kB\n",
    )
    _write(root, "proc/loadavg", "2.00 1.50 1.00 1/300 9999\n")
    _write(root, "proc/cpuinfo", "".join(f"processor\t: {n}\nmodel name : x\n\n" for n in range(6)))
    _write(root, "sys/devices/platform/bus@0/17000000.gpu/load", "125\n")
    for number, (kind, milli) in enumerate(
        [("cpu-thermal", 52500), ("gpu-thermal", 49000), ("soc0-thermal", 80000)]
    ):
        _write(root, f"sys/class/thermal/thermal_zone{number}/type", kind + "\n")
        _write(root, f"sys/class/thermal/thermal_zone{number}/temp", f"{milli}\n")
    _write(root, "run/systemd/resolve/resolv.conf", "nameserver 8.8.8.8\nnameserver 1.1.1.1\n")
    _write(root, "var/run/reboot-required", "")


def _shell() -> FakeShell:
    route = [{"dst": "default", "gateway": "172.19.22.1", "dev": "eth0"}]
    return FakeShell(
        {
            "ip -j addr": ShellResult(0, json.dumps(IP_ADDR)),
            "ip -j route show default": ShellResult(0, json.dumps(route)),
            "nvpmodel -q": ShellResult(0, "NV Power Mode: 15W\n1\n"),
        }
    )


def _host(root: Path, shell: FakeShell | None = None) -> LinuxHost:
    return LinuxHost(
        shell or _shell(),
        root,
        disk_paths=("/", "/var/lib/anpr-edge", "/elsewhere"),
        disk_usage=lambda path: (
            {"/": (233_000_000_000, 0, 100_000_000_000)}.get(path, (0, 0, 0))
            if path != "/elsewhere"
            else (_ for _ in ()).throw(FileNotFoundError(path))
        ),
        hostname=lambda: "jetson-wb1",
    )


def test_a_jetson_is_read_in_full(tmp_path: Path) -> None:
    _jetson(tmp_path)
    report = _host(tmp_path).read()
    assert (report.hostname, report.os, report.kernel) == (
        "jetson-wb1",
        "Ubuntu 22.04.4 LTS",
        "5.15.136-tegra",
    )
    assert report.hardware == "NVIDIA Jetson Orin Nano Developer Kit"
    assert (report.power_mode, report.uptime_s, report.reboot_required) == ("15W", 90061, True)
    assert (report.ram_total_mb, report.ram_used_mb) == (7600, 3800)
    assert (report.swap_total_mb, report.swap_used_mb) == (3800, 0)
    assert report.cpu_load_pct == 33.3  # a load of 2 on 6 processors
    assert report.gpu_load_pct == 12.5
    assert (report.cpu_temp_c, report.gpu_temp_c) == (
        52.5,
        49.0,
    )  # the soc zone is not the processor
    assert report.dns == ("8.8.8.8", "1.1.1.1")
    assert report.gateway == "172.19.22.1"


def test_interfaces_skip_loopback_and_container_plumbing_and_link_local_addresses(
    tmp_path: Path,
) -> None:
    _jetson(tmp_path)
    nets = {n.name: n for n in _host(tmp_path).read().interfaces}
    assert sorted(nets) == ["eth0", "tun0", "wlan0"]
    assert (nets["eth0"].up, nets["eth0"].mac, nets["eth0"].addresses) == (
        True,
        "aa:bb:cc:dd:ee:ff",
        ("172.19.22.40/24",),
    )
    assert nets["wlan0"].up is False
    assert nets["tun0"].up is True  # no operstate of UP, but the link carries


def test_one_disk_seen_under_two_paths_is_listed_once_and_a_missing_path_is_skipped(
    tmp_path: Path,
) -> None:
    _jetson(tmp_path)
    disks = _host(tmp_path).read().disks
    assert [d.path for d in disks] == ["/", "/var/lib/anpr-edge"]  # the zero-size one differs
    assert (disks[0].total_gb, disks[0].used_gb) == (233.0, 133.0)


def test_a_machine_with_nothing_readable_gives_an_empty_report_not_an_error(tmp_path: Path) -> None:
    report = _host(tmp_path, FakeShell()).read()
    assert (report.os, report.kernel, report.hardware) == ("", "", "")
    assert (report.uptime_s, report.ram_total_mb, report.cpu_load_pct, report.gpu_load_pct) == (
        None,
        None,
        None,
        None,
    )
    assert (report.cpu_temp_c, report.gpu_temp_c, report.power_mode, report.gateway) == (
        None,
        None,
        None,
        None,
    )
    assert (report.interfaces, report.dns, report.reboot_required) == ((), (), False)


def test_garbage_in_the_files_and_the_programs_is_ignored(tmp_path: Path) -> None:
    _write(tmp_path, "proc/uptime", "soon")
    _write(tmp_path, "proc/meminfo", "MemTotal: lots kB\n")
    _write(tmp_path, "proc/loadavg", "busy")
    _write(tmp_path, "sys/devices/gpu.0/load", "n/a")
    _write(tmp_path, "sys/class/thermal/thermal_zone0/type", "cpu-thermal")
    _write(tmp_path, "sys/class/thermal/thermal_zone0/temp", "hot")
    _write(tmp_path, "sys/class/thermal/thermal_zone1/type", "gpu-thermal")
    _write(tmp_path, "sys/class/thermal/thermal_zone1/temp", "-274000")
    shell = FakeShell(
        {
            "ip -j addr": ShellResult(0, "not json"),
            "ip -j route show default": ShellResult(0, json.dumps({"not": "a list"})),
            "nvpmodel -q": ShellResult(0, "something unexpected"),
        }
    )
    report = _host(tmp_path, shell).read()
    assert (report.uptime_s, report.ram_total_mb, report.cpu_load_pct, report.gpu_load_pct) == (
        None,
        None,
        None,
        None,
    )
    assert (report.cpu_temp_c, report.gpu_temp_c, report.power_mode) == (None, None, None)
    assert (report.interfaces, report.gateway) == ((), None)


def test_a_failing_program_means_no_reading(tmp_path: Path) -> None:
    shell = FakeShell({"ip -j addr": ShellResult(1, json.dumps(IP_ADDR))})
    assert _host(tmp_path, shell).read().interfaces == ()


def test_a_pc_without_a_device_tree_names_itself_from_dmi(tmp_path: Path) -> None:
    _write(tmp_path, "sys/class/dmi/id/product_name", "OptiPlex 7090\n")
    _write(tmp_path, "sys/class/thermal/thermal_zone0/type", "x86_pkg_temp\n")
    _write(tmp_path, "sys/class/thermal/thermal_zone0/temp", "61000\n")
    report = _host(tmp_path, FakeShell()).read()
    assert (report.hardware, report.cpu_temp_c) == ("OptiPlex 7090", 61.0)


def test_a_sysfs_file_that_fails_the_way_a_jetson_thermal_zone_does_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression L56: Python 3.10 raised TypeError on one thermal zone and the agent died."""
    _jetson(tmp_path)
    broken = tmp_path / "sys/class/thermal/thermal_zone0/temp"
    real = Path.read_text

    def read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self == broken:
            raise TypeError("can't concat NoneType to bytes")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    report = _host(tmp_path, _shell()).read()
    assert (report.cpu_temp_c, report.gpu_temp_c) == (None, 49.0)
    assert report.hardware  # the rest of the machine is still read
