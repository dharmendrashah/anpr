"""The report must always be one the hub accepts, whatever the machine says."""

from typing import Any

import pytest
from anpr_agent.report import Disk, Interface, Report
from anpr_core.agent import AgentReport

NOW = "2026-12-11T10:00:00Z"


def _hub_accepts(report: Report) -> AgentReport:
    return AgentReport.model_validate(report.to_json())


def test_the_agent_and_the_hub_name_the_same_fields() -> None:
    assert set(Report().to_json()) == set(AgentReport.model_fields)


def test_an_empty_report_with_a_time_is_accepted() -> None:
    _hub_accepts(Report(agent_version="0.1.0", sent_at=NOW))


def test_a_full_realistic_report_is_accepted_unchanged() -> None:
    report = Report(
        agent_version="0.1.0",
        sent_at=NOW,
        hostname="jetson-wb1",
        interfaces=(Interface("eth0", True, "aa:bb:cc:dd:ee:ff", ("172.19.22.40/24",)),),
        rtt_ms={"hub": 42.0, "camera-left": None},
        disks=(Disk("/", 233.4, 120.2),),
        cpu_load_pct=41.5,
        container_state="running",
        container_started_at="2026-12-10T08:00:00.123456Z",
    )
    sent = _hub_accepts(report)
    assert sent.rtt_ms == {"hub": 42.0, "camera-left": None}
    assert sent.disks[0].used_gb == 120.2


def test_values_outside_the_hubs_limits_are_cut_to_fit_not_refused() -> None:
    report = Report(
        agent_version="v" * 100,
        sent_at=NOW,
        hostname="h" * 500,
        interfaces=tuple(
            Interface(f"eth{n}" * 10, True, "m" * 90, ("a" * 99,) * 20) for n in range(30)
        ),
        dns=tuple(f"10.0.0.{n}" for n in range(20)),
        rtt_ms={f"t{n}": 1.0 for n in range(20)},
        disks=tuple(Disk("/" * 300, 1.0, 1.0) for _ in range(20)),
        cpu_load_pct=250.0,
        gpu_load_pct=-5.0,
        ram_used_mb=-1,
        uptime_s=-9,
        container_restarts_hour=-2,
        update_note="n" * 900,
    )
    sent = _hub_accepts(report)
    assert (len(sent.interfaces), len(sent.dns), len(sent.rtt_ms), len(sent.disks)) == (16, 8, 8, 8)
    assert (sent.cpu_load_pct, sent.gpu_load_pct) == (100.0, 0.0)
    assert (sent.ram_used_mb, sent.uptime_s, sent.container_restarts_hour) == (0, 0, 0)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_reading_that_is_not_a_number_is_dropped_so_the_json_stays_valid(bad: float) -> None:
    report = Report(
        agent_version="0.1.0",
        sent_at=NOW,
        cpu_temp_c=bad,
        cpu_load_pct=bad,
        rtt_ms={"hub": bad},
        disks=(Disk("/", bad, bad),),
    )
    body: dict[str, Any] = report.to_json()
    assert (body["cpu_temp_c"], body["cpu_load_pct"], body["rtt_ms"]) == (None, None, {"hub": None})
    assert body["disks"] == [{"path": "/", "total_gb": 0.0, "used_gb": 0.0}]
    _hub_accepts(report)
