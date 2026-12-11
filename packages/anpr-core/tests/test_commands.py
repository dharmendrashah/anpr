from anpr_core.commands import Command, agent_poll_seconds, current, hand_off, settled
from anpr_core.fakes import MemoryCommandRepository

T0 = "2026-12-11T10:00:00Z"


def _command(
    command_id: str = "c1", created: str = T0, device: str = "gate-a", **changes: object
) -> Command:
    return Command(
        id=command_id, device_id=device, kind="run", text="df -h", created_at=created
    ).model_copy(update=changes)


def test_a_command_not_picked_up_in_ten_minutes_expires() -> None:
    assert settled(_command(), "2026-12-11T10:10:00Z").status == "queued"
    expired = settled(_command(), "2026-12-11T10:10:01Z")
    assert (expired.status, expired.finished_at) == ("expired", "2026-12-11T10:10:01Z")


def test_a_command_with_no_result_after_five_minutes_has_failed() -> None:
    running = _command(status="running", started_at=T0)
    assert settled(running, "2026-12-11T10:05:00Z").status == "running"
    lost = settled(running, "2026-12-11T10:05:01Z")
    assert lost.status == "failed"
    assert "did not report" in lost.output


def test_a_finished_command_is_left_as_it_is() -> None:
    done = _command(status="done", exit_code=0, started_at=T0, finished_at=T0)
    assert settled(done, "2026-12-12T10:00:00Z") == done


def test_the_oldest_waiting_command_is_handed_over_once_and_marked_running() -> None:
    repo = MemoryCommandRepository()
    repo.save(_command("c2", "2026-12-11T10:00:02Z"))
    repo.save(_command("c1", "2026-12-11T10:00:01Z"))
    first = hand_off(repo, "gate-a", "2026-12-11T10:00:05Z")
    assert first is not None
    assert (first.id, first.status, first.started_at) == ("c1", "running", "2026-12-11T10:00:05Z")
    assert hand_off(repo, "gate-a", "2026-12-11T10:00:06Z") is None  # one at a time
    stored = repo.get("c1")
    assert stored is not None
    repo.save(stored.model_copy(update={"status": "done"}))
    second = hand_off(repo, "gate-a", "2026-12-11T10:00:07Z")
    assert second is not None
    assert second.id == "c2"


def test_another_gates_commands_are_not_handed_over() -> None:
    repo = MemoryCommandRepository()
    repo.save(_command(device="gate-b"))
    assert hand_off(repo, "gate-a", T0) is None


def test_listing_applies_and_saves_expiry() -> None:
    repo = MemoryCommandRepository()
    repo.save(_command())
    assert [c.status for c in current(repo, "gate-a", "2026-12-11T11:00:00Z")] == ["expired"]
    stored = repo.get("c1")
    assert stored is not None
    assert stored.status == "expired"


def test_the_agent_calls_often_only_around_a_command() -> None:
    def poll(history: list[Command], now: str) -> int:
        return agent_poll_seconds(history, now, 30, 2)

    assert poll([], T0) == 30
    assert poll([_command()], T0) == 2  # waiting
    done = _command(status="done", started_at=T0, finished_at="2026-12-11T10:00:10Z")
    assert poll([done], "2026-12-11T10:02:10Z") == 2
    assert poll([done], "2026-12-11T10:02:11Z") == 30


def test_the_agent_calls_often_while_the_console_page_is_open() -> None:
    assert agent_poll_seconds([], T0, 30, 2, "2026-12-11T09:59:45Z") == 2
    assert agent_poll_seconds([], T0, 30, 2, "2026-12-11T09:59:44Z") == 30
    assert agent_poll_seconds([], T0, 30, 2, None) == 30
