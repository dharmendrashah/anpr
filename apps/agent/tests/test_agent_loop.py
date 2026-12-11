from datetime import datetime

import pytest
from agent_support import FakeClock, FakeDocker, FakeHost, FakeHub, FakeProber
from anpr_agent.collect import Collector, RestartCounter
from anpr_agent.docker import ContainerInfo
from anpr_agent.hub import Ack, HubError
from anpr_agent.loop import Agent
from anpr_agent.update import IMAGE_REPO
from anpr_core.agent import AgentReport
from update_support import World

RUNNING = ContainerInfo("running", "2026-12-10T08:00:00Z", "ghcr.io/x/anpr-edge:1.7.0")


def _collector(docker: FakeDocker, clock: FakeClock, prober: FakeProber | None = None) -> Collector:
    return Collector(
        "0.1.0",
        FakeHost(),
        docker,
        prober or FakeProber(),
        {"hub": ("hub.example", 443)},
        clock.now,
    )


def test_a_report_carries_the_version_the_time_the_container_and_the_round_trips() -> None:
    prober = FakeProber({"hub": 42.0})
    report = _collector(FakeDocker(RUNNING), FakeClock(), prober).collect()
    assert (report.agent_version, report.sent_at) == ("0.1.0", "2026-12-11T10:00:00Z")
    assert (report.hostname, report.rtt_ms) == ("jetson-wb1", {"hub": 42.0})
    assert (report.container_state, report.gate_image) == ("running", "ghcr.io/x/anpr-edge:1.7.0")
    assert prober.asked == {"hub": ("hub.example", 443)}
    AgentReport.model_validate(report.to_json())


def test_when_docker_does_not_answer_the_container_is_left_out() -> None:
    report = _collector(FakeDocker(None), FakeClock()).collect()
    assert (report.container_state, report.gate_image, report.container_restarts_hour) == (
        None,
        None,
        0,
    )


def test_restarts_are_counted_over_the_last_hour_only() -> None:
    clock = FakeClock()
    counter = RestartCounter()
    start = clock.now()
    assert counter.observe("t1", start) == 0
    assert counter.observe("t1", start) == 0
    assert counter.observe("t2", start) == 1
    assert counter.observe(None, start) == 1  # an unreadable moment changes nothing
    assert counter.observe("t3", start) == 2
    later = datetime.fromisoformat("2026-12-11T11:00:01+00:00")
    assert counter.observe("t3", later) == 0


def test_the_agent_waits_as_long_as_the_hub_says() -> None:
    hub = FakeHub(Ack(poll_seconds=2))
    agent = Agent(_collector(FakeDocker(RUNNING), FakeClock()), hub, lambda _: None)
    assert agent.step() == 2.0
    assert len(hub.sent) == 1


def test_an_unreachable_hub_is_retried_with_a_growing_wait_that_resets_on_success() -> None:
    hub = FakeHub(HubError("down"), HubError("down"), HubError("down"), Ack(30))
    agent = Agent(_collector(FakeDocker(RUNNING), FakeClock()), hub, lambda _: None)
    assert [agent.step() for _ in range(3)] == [30.0, 60.0, 120.0]
    assert agent.step() == 30.0
    hub_down = FakeHub(HubError("down"))
    always = Agent(_collector(FakeDocker(RUNNING), FakeClock()), hub_down, lambda _: None)
    assert max(always.step() for _ in range(20)) == 300.0  # the wait stops growing


def test_run_reports_until_told_to_stop() -> None:
    hub = FakeHub(Ack(5))
    waits: list[float] = []
    agent = Agent(_collector(FakeDocker(RUNNING), FakeClock()), hub, waits.append)
    agent.run(stop=lambda: len(waits) >= 3)
    assert waits == [5.0, 5.0, 5.0]
    assert len(hub.sent) == 3


@pytest.mark.parametrize("answer", [True, "30", None, 0, 9999])
def test_a_odd_poll_time_from_the_hub_is_made_sane(answer: object) -> None:
    from anpr_agent.hub import _poll_seconds

    assert 2 <= _poll_seconds({"poll_seconds": answer}) <= 300


def test_the_report_carries_the_update_state_and_the_ack_moves_the_update_on() -> None:
    world = World()
    hub = FakeHub(world.ack("1.7.0"))
    updater = world.updater()
    agent = Agent(_collector(FakeDocker(RUNNING), FakeClock()), hub, lambda _: None, updater)
    assert agent.step() == 5.0  # the update is busy, so the hub is visited sooner
    assert hub.sent[0]["update_state"] == "idle"
    assert world.calls == [f"pull {IMAGE_REPO}:1.7.0"]
    agent.step()
    assert hub.sent[1]["update_state"] == "updating"
    assert "downloading" in str(hub.sent[1]["update_note"])


def test_a_hub_that_cannot_be_reached_does_not_move_an_update() -> None:
    world = World()
    updater = world.updater()
    agent = Agent(
        _collector(FakeDocker(RUNNING), FakeClock()),
        FakeHub(HubError("down")),
        lambda _: None,
        updater,
    )
    agent.step()
    assert world.calls == []


def test_an_agent_without_an_updater_reports_no_update_state() -> None:
    hub = FakeHub(Ack(30))
    Agent(_collector(FakeDocker(RUNNING), FakeClock()), hub, lambda _: None).step()
    assert hub.sent[0]["update_state"] is None


def test_the_order_and_each_change_of_update_state_are_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    hub = FakeHub(world.ack("1.7.0"))
    agent = Agent(
        _collector(FakeDocker(RUNNING), FakeClock()), hub, lambda _: None, world.updater()
    )
    with caplog.at_level("INFO", logger="anpr_agent"):
        agent.step()
        agent.step()
        agent.step()
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("update:")]
    assert lines[0].startswith("update: hub asks for 1.7.0; state")
    assert len(lines) == len(set(lines))  # the same line is never repeated back to back


def test_old_images_are_cleaned_only_when_no_update_is_under_way() -> None:
    from anpr_agent.cleanup import Cleaner

    class Counting:
        pruned = 0

        def of_repo(self, repo: str) -> list[str]:
            return []

        def remove(self, image: str) -> bool:
            return True

        def prune_unnamed(self) -> bool:
            self.pruned += 1
            return True

    images = Counting()
    world = World()
    cleaner = Cleaner(images, lambda: f"{IMAGE_REPO}:1.6.0", IMAGE_REPO, lambda: 1.0)
    busy = Agent(
        _collector(FakeDocker(RUNNING), FakeClock()),
        FakeHub(world.ack("1.7.0")),
        lambda _: None,
        world.updater(),
        cleaner,
    )
    busy.step()
    assert images.pruned == 0  # an image is being fetched for a switch
    idle_world = World()
    idle = Agent(
        _collector(FakeDocker(RUNNING), FakeClock()),
        FakeHub(idle_world.ack(None)),
        lambda _: None,
        idle_world.updater(),
        cleaner,
    )
    idle.step()
    assert images.pruned == 1
