import pytest
from anpr_core.camera_control import (
    CameraControl,
    CameraValues,
    CameraVersion,
    Conflict,
    VersionRef,
    VersionState,
    differences,
    supports_control,
    supports_range,
    supports_snapshot,
)
from pydantic import ValidationError

T0 = "2026-12-10T10:00:00Z"
T1 = "2026-12-10T10:00:30Z"
T2 = "2026-12-10T10:02:00Z"

FOUND = CameraValues(
    exposure_mode="automatic",
    shutter=100,
    gain=0,
    noise_2d=128,
    noise_3d=128,
    sharpness=128,
    bitrate=4352,
)


def night(**changes: object) -> CameraValues:
    return CameraValues.model_validate(
        {**FOUND.model_dump(), "exposure_mode": "manual", "shutter": 250, "gain": 40, **changes}
    )


def seen() -> CameraControl:
    """A camera the gate has read once."""
    blank = CameraControl(device_id="gate", camera_id="left")
    return blank.observe(FOUND, reachable=True, error=None, controllable=True, now=T0)


def save(
    control: CameraControl,
    values: CameraValues,
    base_version: int | None = None,
    copied_from: VersionRef | None = None,
) -> CameraControl:
    return control.propose(
        values, note="try", by="admin", now=T1, base_version=base_version, copied_from=copied_from
    )


def version(control: CameraControl, number: int) -> CameraVersion:
    found = control.get(number)
    assert found is not None
    return found


def test_the_first_good_read_becomes_version_0_as_found() -> None:
    control = seen()
    assert control.active_version == 0
    first = version(control, 0)
    assert (first.note, first.state, first.values) == ("As found", VersionState.APPLIED, FOUND)


def test_a_later_read_does_not_replace_version_0() -> None:
    again = seen().observe(night(), reachable=True, error=None, controllable=True, now=T1)
    assert [v.version for v in again.versions] == [0]
    assert version(again, 0).values == FOUND


def test_a_save_makes_the_next_version_pending_with_an_expiry_and_changes_nothing_yet() -> None:
    control = save(seen(), night())
    made = control.pending()
    assert made is not None
    assert (made.version, made.created_by, made.expires_at) == (1, "admin", "2026-12-10T10:01:30Z")
    assert control.active_version == 0


def test_the_gate_reporting_success_makes_the_version_active() -> None:
    control = save(seen(), night()).report(1, ok=True, error=None, now=T2)
    assert control.active_version == 1
    done = version(control, 1)
    assert (done.state, done.applied_at, done.expires_at) == (VersionState.APPLIED, T2, None)
    assert control.pending() is None


def test_a_failure_keeps_the_old_version_active_and_shows_the_reason() -> None:
    control = save(seen(), night()).report(1, ok=False, error="shutter is 100 after", now=T2)
    assert control.active_version == 0
    failed = version(control, 1)
    assert (failed.state, failed.error) == (VersionState.FAILED, "shutter is 100 after")


def test_a_change_the_gate_never_answered_fails_after_a_minute_and_a_late_report_is_ignored() -> (
    None
):
    waiting = save(seen(), night())
    assert waiting.expire(T1).pending() is not None
    expired = waiting.expire(T2)
    assert expired.pending() is None
    failed = version(expired, 1)
    assert failed.state is VersionState.FAILED
    assert "did not answer" in (failed.error or "")
    late = expired.report(1, ok=True, error=None, now=T2)
    assert late.active_version == 0


def test_only_one_change_can_wait_at_a_time_until_it_expires() -> None:
    waiting = save(seen(), night())
    with pytest.raises(Conflict, match="still being applied"):
        save(waiting, night(gain=50))
    again = waiting.propose(night(gain=50), note="", by="admin", now=T2)
    assert [v.version for v in again.versions] == [0, 1, 2]


def test_saving_over_a_newer_version_is_refused_with_the_version_that_won() -> None:
    control = save(seen(), night()).report(1, ok=True, error=None, now=T2)
    with pytest.raises(Conflict, match="changed to v1 while you were editing"):
        save(control, night(gain=60), base_version=0)


def test_a_save_that_changes_nothing_is_refused() -> None:
    with pytest.raises(ValueError, match="Nothing changed"):
        save(seen(), FOUND)


def test_an_unread_unreachable_or_uncontrollable_camera_cannot_be_changed() -> None:
    with pytest.raises(Conflict, match="not read this camera"):
        save(CameraControl(device_id="gate", camera_id="left"), night())
    down = seen().observe(None, reachable=False, error="refused", controllable=True, now=T1)
    with pytest.raises(Conflict, match="refused"):
        save(down, night())
    folder = seen().observe(FOUND, reachable=True, error=None, controllable=False, now=T1)
    with pytest.raises(ValueError, match="cannot be controlled"):
        save(folder, night())


def test_a_copy_remembers_where_it_came_from() -> None:
    ref = VersionRef(device_id="gate-b", camera_id="right", version=2)
    made = save(seen(), night(), copied_from=ref).pending()
    assert made is not None
    assert made.copied_from == ref


def test_settings_changed_outside_the_hub_show_as_drift() -> None:
    control = seen()
    assert control.drift == []
    other = FOUND.model_copy(update={"shutter": 500, "gain": 9})
    drifted = control.observe(other, reachable=True, error=None, controllable=True, now=T1)
    assert drifted.drift == ["shutter", "gain"]
    back = drifted.observe(FOUND, reachable=True, error=None, controllable=True, now=T2)
    assert back.drift == []


def test_a_read_while_a_change_is_waiting_does_not_claim_drift() -> None:
    waiting = save(seen(), night())
    seen_now = waiting.observe(night(), reachable=True, error=None, controllable=True, now=T1)
    assert seen_now.drift == []


def test_a_camera_that_stops_answering_keeps_its_last_values_and_says_why() -> None:
    down = seen().observe(None, reachable=False, error="no answer", controllable=True, now=T1)
    assert (down.reachable, down.last_error, down.last_values) == (False, "no answer", FOUND)
    up = down.observe(FOUND, reachable=True, error=None, controllable=True, now=T2)
    assert (up.reachable, up.last_error) == (True, None)


def test_differences_name_only_what_differs() -> None:
    assert differences(night(), FOUND) == ["exposure_mode", "shutter", "gain"]


@pytest.mark.parametrize(
    "fields", [{"shutter": 5}, {"gain": 101}, {"bitrate": 99999}, {"noise_3d": -1}]
)
def test_values_outside_the_cameras_range_are_refused(fields: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        night(**fields)


@pytest.mark.parametrize(
    ("software", "ok"),
    [
        ("1.1.0", True),
        ("1.2.0", True),
        ("2.0.0", True),
        ("1.1.0-cpu", True),
        ("1.0.2", False),
        (None, False),
        ("dev", False),
    ],
)
def test_only_new_enough_gate_software_can_carry_out_changes(
    software: str | None, ok: bool
) -> None:
    assert supports_control(software) is ok


def test_a_picture_is_waited_for_then_tagged_with_the_version_it_was_taken_under() -> None:
    asked = seen().want_snapshot(T1)
    assert asked.snapshot_waiting(T1)
    done = asked.take_snapshot(ok=True, error=None, now=T1)
    assert not done.snapshot_waiting(T1)
    assert done.snapshot is not None
    assert (done.snapshot.settings_version, done.snapshot.error) == (0, None)


def test_a_picture_taken_while_the_camera_drifted_has_no_version() -> None:
    drifted = seen().observe(night(), reachable=True, error=None, controllable=True, now=T1)
    done = drifted.want_snapshot(T1).take_snapshot(ok=True, error=None, now=T1)
    assert done.snapshot is not None
    assert done.snapshot.settings_version is None


def test_a_picture_the_gate_never_sends_fails_after_the_wait() -> None:
    late = seen().want_snapshot(T1).expire(T2)
    assert late.snapshot is not None
    assert "did not answer" in str(late.snapshot.error)
    assert late.snapshot_until is None


def test_snapshots_need_gate_software_1_3_0() -> None:
    assert [supports_snapshot(v) for v in ("1.2.0", "1.3.0", "1.10.0", None)] == [
        False,
        True,
        True,
        False,
    ]


def test_settings_a_gate_did_not_state_are_left_out_of_what_is_sent_and_not_compared() -> None:
    assert "day_night" not in FOUND.model_dump()
    assert "gain_max" not in FOUND.model_dump(mode="json")
    full = night(shutter_slowest=500, gain_max=60, day_night="automatic")
    assert full.model_dump()["shutter_slowest"] == 500
    assert differences(full, FOUND) == ["exposure_mode", "shutter", "gain"]
    assert differences(night(), full) == []
    stated = night(shutter_slowest=30, gain_max=100, day_night="day")
    assert differences(full, stated) == ["shutter_slowest", "gain_max", "day_night"]


@pytest.mark.parametrize("fields", [{"shutter_slowest": 5}, {"gain_max": 101}, {"day_night": "x"}])
def test_limits_and_day_night_outside_the_known_values_are_refused(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        night(**fields)


def test_only_gate_software_1_5_0_knows_the_limits_and_day_night() -> None:
    assert [supports_range(v) for v in ("1.5.0", "1.4.0", "2.0.0", None)] == [
        True,
        False,
        True,
        False,
    ]


def test_a_limit_can_be_set_on_a_camera_whose_active_version_predates_the_limits() -> None:
    old = CameraControl(
        device_id="g",
        camera_id="c",
        controllable=True,
        reachable=True,
        versions=[
            CameraVersion(
                version=0,
                values=FOUND,
                note="As found",
                created_by="gate",
                created_at=T0,
                state=VersionState.APPLIED,
            )
        ],
        active_version=0,
        last_values=FOUND.model_copy(update={"shutter_slowest": 30, "gain_max": 100}),
    )
    changed = old.propose(
        FOUND.model_copy(update={"shutter_slowest": 100}), note="", by="a", now=T1
    )
    assert changed.pending() is not None
    with pytest.raises(ValueError, match="Nothing changed"):
        old.propose(FOUND.model_copy(update={"shutter_slowest": 30}), note="", by="a", now=T1)
