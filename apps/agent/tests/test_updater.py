import pytest
from anpr_agent.hub import GateSeen
from anpr_agent.shell import ShellResult
from anpr_agent.update import (
    FRESH_S,
    IMAGE_REPO,
    PULL_RETRY_S,
    VERIFY_WINDOW_S,
    Baseline,
    UpdateError,
    baseline_of,
    image_for,
    parse_image,
    unmet,
)
from update_support import Crash, World

NEW = f"{IMAGE_REPO}:1.7.0"
OLD = f"{IMAGE_REPO}:1.6.0"
GOOD = 12  # steps that are enough to download, check, switch and watch a healthy gate


def test_a_healthy_gate_is_switched_after_the_download_and_the_check() -> None:
    world = World()
    updater = world.updater()
    world.run(updater, "1.7.0", GOOD)
    assert world.calls == [f"pull {NEW}", f"check {NEW}", f"up {NEW}"]
    assert world.setting.current() == NEW
    assert updater.status() == ("done", "now running 1.7.0")
    assert world.store.state.previous_image == OLD
    assert world.store.saved[:2] == ["switching", "verifying"]


def test_the_switch_is_saved_before_the_env_file_is_touched() -> None:
    world = World()
    updater = world.updater()
    seen: list[tuple[str, str | None]] = []
    original = world.setting.set

    def spy(image: str) -> None:
        seen.append((world.store.state.phase, world.store.state.previous_image))
        original(image)

    world.setting.set = spy  # type: ignore[method-assign]  # watching the order of two calls
    world.run(updater, "1.7.0", GOOD)
    assert seen[0] == ("switching", OLD)


def test_the_cpu_suffix_of_the_running_image_is_kept() -> None:
    world = World(suffix="-cpu")
    world.run(world.updater(), "1.7.0", GOOD)
    assert world.setting.current() == f"{NEW}-cpu"


def test_nothing_is_switched_while_vehicles_are_passing() -> None:
    world = World()
    updater = world.updater()
    world.run(updater, "1.7.0", 8, quiet=False)
    assert world.calls == [f"pull {NEW}"]  # downloaded, not checked or switched
    assert world.setting.current() == OLD
    assert updater.status()[0] == "waiting"
    world.run(updater, "1.7.0", GOOD)
    assert world.setting.current() == NEW


def test_no_order_and_an_order_for_the_running_version_do_nothing() -> None:
    world = World()
    updater = world.updater()
    world.run(updater, None, 3)
    world.run(updater, "1.6.0", 3)
    assert world.calls == []
    assert updater.status() == ("idle", "")


def test_a_gate_whose_compose_file_does_not_name_the_image_needs_the_installer() -> None:
    world = World()
    world.setting.image = None
    updater = world.updater()
    world.run(updater, "1.7.0", 3)
    assert world.calls == []
    assert updater.status()[0] == "needs_reinstall"


def test_an_image_the_agent_does_not_manage_is_never_replaced() -> None:
    world = World()
    world.setting.image = "example.com/other/thing:1.6.0"
    updater = world.updater()
    world.run(updater, "1.7.0", 3)
    assert world.calls == []
    assert updater.status()[0] == "failed"


@pytest.mark.parametrize("target", ["1.7", "1.7.0; rm -rf /", "latest", "../1.7.0", "1.7.0-cpu"])
def test_a_target_that_is_not_a_version_is_refused_before_any_download(target: str) -> None:
    world = World()
    updater = world.updater()
    world.run(updater, target, 3)
    assert world.calls == []
    assert updater.status()[0] == "failed"


def test_a_failed_download_changes_nothing_and_is_tried_again_later() -> None:
    world = World()
    world.pull_result = ShellResult(1, "", "denied")
    updater = world.updater()
    world.run(updater, "1.7.0", 3)
    assert world.calls == [f"pull {NEW}"]
    assert updater.status()[0] == "failed"
    assert "denied" in updater.status()[1]
    world.clock.t += PULL_RETRY_S
    world.pull_result = ShellResult(0, "")
    world.run(updater, "1.7.0", GOOD)
    assert world.setting.current() == NEW


def test_a_download_that_takes_too_long_is_given_up() -> None:
    world = World()
    world.pull_result = None  # type: ignore[assignment]  # a download that never ends
    updater = world.updater()
    world.run(updater, "1.7.0", 2)
    world.clock.t += 16 * 60
    world.run(updater, "1.7.0", 2)
    assert "took too long" in updater.status()[1]


def test_a_new_image_that_refuses_this_gate_is_not_switched_to_or_retried() -> None:
    world = World()
    world.check_result = ShellResult(1, "", "bad config")
    updater = world.updater()
    world.run(updater, "1.7.0", 10)
    assert world.calls == [f"pull {NEW}", f"check {NEW}"]
    assert updater.status()[0] == "failed"
    assert "bad config" in updater.status()[1]
    world.check_result = ShellResult(0, "")
    world.run(updater, "1.7.0", 10)
    assert world.setting.current() == OLD  # the owner has not asked for anything new
    world.run(updater, "1.8.0", 2)
    assert world.calls[-1] == f"pull {IMAGE_REPO}:1.8.0"


def test_a_gate_the_hub_has_not_heard_from_is_not_switched() -> None:
    world = World()
    world.stale = True
    updater = world.updater()
    world.run(updater, "1.7.0", 6)
    assert world.calls == [f"pull {NEW}"]
    assert "not reporting" in updater.status()[1]


def test_when_the_new_version_will_not_start_the_old_one_is_put_back() -> None:
    world = World()
    world.broken_images.add(NEW)
    updater = world.updater()
    world.run(updater, "1.7.0", GOOD + 8)
    assert world.setting.current() == OLD
    assert world.calls[-2:] == [f"up {NEW}", f"up {OLD}"]
    state, note = updater.status()
    assert state == "rolled_back"
    assert "docker compose up failed" in note
    assert world.store.state.failed_target == "1.7.0"


@pytest.mark.parametrize(
    ("breakage", "why"),
    [
        ({"reported": "1.6.0"}, "reports 1.6.0, not 1.7.0"),
        ({"models": ("plate",)}, "no model loaded for plate_digits, truck_front"),
        ({"cameras": {"cam-1": "down"}}, "camera cam-1 is not ok"),
        ({"queue": 500}, "the queue is 500, over 100"),
        ({"stale": True}, "not lately heard"),
        ({"no_view": True}, "gave no word"),
    ],
)
def test_a_new_version_that_does_not_look_right_to_the_hub_is_rolled_back(
    breakage: dict[str, object], why: str
) -> None:
    world = World()
    updater = world.updater()
    world.run(updater, "1.7.0", 4)  # downloaded, checked, switched, watching
    assert world.setting.current() == NEW
    for name, value in breakage.items():
        setattr(world, name, value)
    steps_in_window = VERIFY_WINDOW_S // 5 + 3
    world.run(updater, "1.7.0", steps_in_window)
    assert world.setting.current() == OLD
    state, note = updater.status()
    assert state in ("updating", "rolled_back")
    # the rolled-back gate has to look right again before it is called settled
    for name in breakage:
        setattr(world, name, getattr(World(), name))
    world.run(updater, "1.7.0", 8)
    state, note = updater.status()
    assert state == "rolled_back"
    assert why in note


def test_a_restart_loop_is_not_a_pass() -> None:
    world = World()
    updater = world.updater()
    world.run(updater, "1.7.0", 4)
    world.restarting = True
    world.run(updater, "1.7.0", VERIFY_WINDOW_S // 5 + 3)
    assert world.setting.current() == OLD
    world.restarting = False
    world.run(updater, "1.7.0", 8)
    assert updater.status()[0] == "rolled_back"
    assert "restarted" in updater.status()[1]


def test_a_queue_that_was_already_long_is_not_blamed_on_the_new_version() -> None:
    world = World()
    world.queue = 400
    world.run(world.updater(), "1.7.0", GOOD)
    assert world.setting.current() == NEW


def test_a_camera_that_was_already_down_is_not_blamed_on_the_new_version() -> None:
    world = World()
    world.cameras = {"cam-1": "ok", "cam-2": "down"}
    world.run(world.updater(), "1.7.0", GOOD)
    assert world.setting.current() == NEW


def test_when_the_old_version_will_not_come_back_the_gate_is_reported_failed() -> None:
    world = World()
    world.broken_images.update({NEW, OLD})
    updater = world.updater()
    world.run(updater, "1.7.0", GOOD)
    assert updater.status()[0] == "failed"
    assert "would not start" in updater.status()[1]


def test_a_rolled_back_gate_is_not_retried_but_settles_when_the_owner_moves_on() -> None:
    world = World()
    world.broken_images.add(NEW)
    updater = world.updater()
    world.run(updater, "1.7.0", GOOD + 8)
    calls = len(world.calls)
    world.run(updater, "1.7.0", 10)
    assert len(world.calls) == calls
    assert updater.status()[0] == "rolled_back"
    world.run(updater, None, 2)
    assert updater.status() == ("idle", "")
    assert world.store.state.failed_target is None


@pytest.mark.parametrize("crash_at", ["pull", "up"])
def test_an_agent_that_dies_in_the_middle_finishes_the_job_when_it_restarts(crash_at: str) -> None:
    world = World()
    world.crash_at = crash_at
    updater = world.updater()
    with pytest.raises(Crash):
        world.run(updater, "1.7.0", GOOD)
    reborn = world.updater()  # a new process, the same state file
    world.run(reborn, "1.7.0", GOOD)
    assert world.setting.current() == NEW
    assert reborn.status()[0] == "done"


def test_an_agent_that_dies_after_changing_the_env_file_redoes_the_switch() -> None:
    world = World()
    world.crash_at = "up"
    updater = world.updater()
    with pytest.raises(Crash):
        world.run(updater, "1.7.0", GOOD)
    assert world.setting.current() == NEW  # the file was changed, the gate was not yet
    assert world.store.state.phase == "switching"
    world.run(world.updater(), "1.7.0", GOOD)
    assert world.calls[-1] == f"up {NEW}"
    assert world.store.state.last_state == "done"


def test_an_agent_that_dies_while_watching_watches_again_with_a_fresh_window() -> None:
    world = World()
    updater = world.updater()
    world.run(updater, "1.7.0", 5)
    assert world.store.state.phase == "verifying"
    world.clock.t += 3600  # a long time passes while the agent is down
    reborn = world.updater()
    world.run(reborn, "1.7.0", 8)
    assert reborn.status()[0] == "done"
    assert world.setting.current() == NEW


def test_an_agent_that_dies_while_going_back_goes_back_when_it_restarts() -> None:
    world = World()
    world.broken_images.add(NEW)
    world.crash_at = "up2"  # the rollback's own `up`, after the new version failed to start
    updater = world.updater()
    with pytest.raises(Crash):
        world.run(updater, "1.7.0", 6)
    assert world.store.state.phase == "rolling_back"
    world.run(world.updater(), "1.7.0", 8)
    assert world.setting.current() == OLD
    assert world.store.state.last_state == "rolled_back"


def test_the_updater_asks_for_quick_visits_only_while_it_is_busy() -> None:
    world = World()
    updater = world.updater()
    assert updater.wait_hint() is None
    world.run(updater, "1.7.0", 5)
    assert updater.wait_hint() == 5.0
    world.run(updater, "1.7.0", 8)
    assert updater.wait_hint() is None


def test_image_names_come_from_one_repository_whatever_the_hub_says() -> None:
    assert image_for("2.0.1", OLD) == f"{IMAGE_REPO}:2.0.1"
    assert image_for("2.0.1", f"{OLD}-cpu") == f"{IMAGE_REPO}:2.0.1-cpu"
    assert parse_image(f"{IMAGE_REPO}:1.6.0-cpu") == ("1.6.0", "-cpu")
    for odd in (
        "evil.io/x:1.6.0",
        f"{IMAGE_REPO}:latest",
        f"{IMAGE_REPO}:1.6.0-gpu",
        f"{IMAGE_REPO}",
    ):
        assert parse_image(odd) is None
    with pytest.raises(UpdateError):
        image_for("1.7.0", "evil.io/x:1.6.0")


def test_the_baseline_needs_a_gate_the_hub_heard_from_lately() -> None:
    seen = GateSeen("1.6.0", "2026-12-11T10:00:00Z", ("plate",), {"a": "ok", "b": "down"}, 7)
    assert baseline_of(seen, "2026-12-11T10:01:00Z") == Baseline(("plate",), ("a",), 7)
    assert baseline_of(seen, "2026-12-11T10:00:00Z") is not None
    late = f"2026-12-11T10:{FRESH_S // 60 + 1:02d}:00Z"
    assert baseline_of(seen, late) is None
    assert baseline_of(None, late) is None
    assert baseline_of(GateSeen(), "2026-12-11T10:00:00Z") is None
    assert baseline_of(seen, "not a time") is None
    assert baseline_of(seen, None) is None


def test_unmet_says_nothing_when_all_is_as_it_was() -> None:
    seen = GateSeen("1.7.0", "2026-12-11T10:00:00Z", ("plate",), {"a": "ok"}, 7)
    base = Baseline(("plate",), ("a",), 7)
    assert unmet(seen, base, "1.7.0", "2026-12-11T10:00:30Z") is None


def test_a_failed_download_does_not_hold_up_a_different_version_the_owner_asks_for() -> None:
    """Regression L55: the wait before retrying was kept for the gate, not for the image."""
    world = World()
    world.pull_result = ShellResult(1, "", "not found")
    updater = world.updater()
    world.run(updater, "2.0.0", 3)
    world.pull_result = ShellResult(0, "")
    world.run(updater, "1.8.0", GOOD)
    assert world.setting.current() == f"{IMAGE_REPO}:1.8.0"
    assert world.calls.count(f"pull {IMAGE_REPO}:2.0.0") == 1


def test_only_the_last_line_of_dockers_error_goes_into_the_note() -> None:
    world = World()
    world.check_result = ShellResult(
        1, "", " Container x Creating\n Container x Created\nbad config\n"
    )
    updater = world.updater()
    world.run(updater, "1.7.0", 6)
    assert updater.status() == ("failed", "the new version refused this gate: bad config")
