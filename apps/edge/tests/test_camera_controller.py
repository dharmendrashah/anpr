from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from anpr_core.camera_control import (
    CameraReport,
    CameraValues,
    CameraWork,
    CameraWorkItem,
    PendingChange,
    SnapshotJob,
)
from anpr_core.camera_schedule import CameraSchedule, ScheduleRow
from anpr_core.site import Site
from anpr_edge.camera_control import CameraController, login_from
from anpr_edge.camera_settings import Session
from anpr_edge.config import CameraConfig
from anpr_edge.hub_client import TransientError
from test_camera_settings import FakeCamera

FOUND = CameraValues(
    exposure_mode="automatic",
    shutter=100,
    gain=0,
    noise_2d=128,
    noise_3d=128,
    sharpness=128,
    bitrate=4352,
    gain_max=100,
)
NIGHT = FOUND.model_copy(update={"exposure_mode": "manual", "shutter": 250, "gain": 40})
SOURCE = "rtsp://admin:p%40ss@cam:554/stream"


class FakeHub:
    def __init__(self) -> None:
        self.pending: dict[str, PendingChange] = {}
        self.reports: list[CameraReport] = []
        self.down = False
        self.refuse_reports = False
        self.drift: list[str] = []
        self.schedule = CameraSchedule()
        self.site: Site | None = None
        self.active = 0
        self.snapshot: SnapshotJob | None = None

    def camera_work(self) -> CameraWork:
        if self.down:
            raise TransientError("hub down")
        items = [
            CameraWorkItem(
                camera_id=c,
                active_version=self.active,
                drift=[],
                pending=self.pending.get(c),
                schedule=self.schedule,
                site=self.site,
                scheduled_values={0: FOUND, 1: NIGHT},
                snapshot=self.snapshot,
            )
            for c in ["left"]
        ]
        return CameraWork(cameras=items)

    def camera_report(self, report: CameraReport) -> CameraWorkItem:
        if self.down or self.refuse_reports:
            raise TransientError("hub down")
        self.reports.append(report)
        return CameraWorkItem(
            camera_id=report.camera_id, active_version=0, drift=self.drift, pending=None
        )


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class Rig:
    def __init__(self, tmp_path: Path, kind: str = "rtsp", source: str = SOURCE) -> None:
        self.camera = FakeCamera()
        self.hub = FakeHub()
        self.clock = Clock()
        self.logins: list[tuple[str, str]] = []
        self.wall = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        self.jpeg: bytes | None = b"jpeg"
        self.sent: list[tuple[str, bytes]] = []
        self.upload_down = False

        def upload(url: str, jpeg: bytes) -> None:
            if self.upload_down:
                raise TransientError("storage down")
            self.sent.append((url, jpeg))

        def factory(user: str, password: str) -> Session:
            self.logins.append((user, password))
            return self.camera

        config = CameraConfig.model_validate({"id": "left", "kind": kind, "source": source})
        self.controller = CameraController(
            cameras=[config],
            client=self.hub,
            clock=self.clock,
            undo_dir=tmp_path,
            session_factory=factory,
            now=lambda: self.wall,
            picture=lambda camera_id: self.jpeg,
            upload=upload,
        )

    def ask(self, version: int, values: CameraValues) -> None:
        self.hub.pending["left"] = PendingChange(
            version=version, values=values, expires_at="2026-12-10T10:01:00Z"
        )


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def test_the_login_comes_from_the_stream_address_and_is_decoded() -> None:
    found = login_from(SOURCE)
    assert found is not None
    assert (found.host, found.user, found.password) == ("cam", "admin", "p@ss")
    assert login_from("rtsp://cam/stream") is None


def test_the_first_round_reads_the_camera_and_reports_what_it_found(rig: Rig) -> None:
    rig.controller.step()
    assert rig.logins == [("admin", "p@ss")]
    (report,) = rig.hub.reports
    assert (report.reachable, report.observed, report.applied) == (True, FOUND, None)
    assert rig.controller.version_of("left") == 0


def test_a_camera_is_not_read_again_until_the_interval_has_passed(rig: Rig) -> None:
    rig.controller.step()
    rig.controller.step()
    assert len(rig.hub.reports) == 1
    rig.clock.now = 301
    rig.controller.step()
    assert len(rig.hub.reports) == 2


def test_a_waiting_change_is_applied_read_back_and_reported(rig: Rig) -> None:
    rig.controller.step()
    rig.ask(1, NIGHT)
    rig.controller.step()
    report = rig.hub.reports[-1]
    assert report.applied is not None
    assert (report.applied.version, report.applied.ok) == (1, True)
    assert report.observed == NIGHT


def test_a_change_the_camera_does_not_keep_is_put_back_and_reported_with_the_reason(
    rig: Rig,
) -> None:
    rig.controller.step()
    rig.camera.forget_writes = True
    rig.ask(1, NIGHT)
    rig.controller.step()
    report = rig.hub.reports[-1]
    assert report.applied is not None
    assert report.applied.ok is False
    assert "after the change" in (report.applied.error or "")
    assert report.observed == FOUND


def test_a_camera_that_cannot_be_reached_is_reported_unreachable(rig: Rig) -> None:
    rig.camera.unreachable = True
    rig.controller.step()
    (report,) = rig.hub.reports
    assert (report.reachable, report.observed) == (False, None)
    assert "could not reach" in (report.error or "")


def test_a_failed_change_to_an_unreachable_camera_is_reported_failed(rig: Rig) -> None:
    rig.camera.unreachable = True
    rig.ask(1, NIGHT)
    rig.controller.step()
    report = rig.hub.reports[-1]
    assert report.applied is not None
    assert report.applied.ok is False


def test_the_hub_being_down_changes_nothing_and_tries_again_next_round(rig: Rig) -> None:
    rig.hub.down = True
    rig.controller.step()
    assert rig.logins == []
    rig.hub.down = False
    rig.controller.step()
    assert len(rig.hub.reports) == 1


def test_a_report_that_was_not_delivered_is_sent_again_next_round(rig: Rig) -> None:
    rig.controller.step()
    rig.hub.reports.clear()
    rig.clock.now = 301
    rig.hub.refuse_reports = True
    rig.controller.step()
    rig.hub.refuse_reports = False
    rig.controller.step()
    assert len(rig.hub.reports) == 1


def test_a_camera_changed_by_hand_has_no_version(rig: Rig) -> None:
    rig.hub.drift = ["shutter"]
    rig.controller.step()
    assert rig.controller.version_of("left") is None


def test_a_recording_is_reported_once_as_not_controllable(tmp_path: Path) -> None:
    rig = Rig(tmp_path, kind="video", source="/data/a.mp4")
    rig.controller.step()
    rig.controller.step()
    (report,) = rig.hub.reports
    assert (report.controllable, report.reachable) == (False, True)
    assert rig.logins == []


def test_a_stream_address_without_a_login_is_reported_unreachable_not_guessed(
    tmp_path: Path,
) -> None:
    rig = Rig(tmp_path, source="rtsp://cam/stream")
    rig.controller.step()
    (report,) = rig.hub.reports
    assert report.controllable is False


UTC = Site(timezone="UTC")
DAY_NIGHT = CameraSchedule(
    rows=[
        ScheduleRow(at="clock", time="06:00", version=0),
        ScheduleRow(at="clock", time="18:00", version=1),
    ]
)


def at_night(rig: Rig) -> None:
    rig.hub.site = UTC
    rig.hub.schedule = DAY_NIGHT
    rig.wall = rig.wall.replace(hour=19)


def test_the_schedule_moves_the_camera_to_the_version_for_the_hour_and_says_it_was_scheduled(
    rig: Rig,
) -> None:
    rig.controller.step()
    at_night(rig)
    rig.controller.step()
    report = rig.hub.reports[-1]
    assert report.applied is not None
    assert (report.applied.version, report.applied.ok, report.applied.scheduled) == (1, True, True)
    assert report.observed == NIGHT


def test_a_slot_is_acted_on_once_so_a_hand_made_version_is_not_undone(rig: Rig) -> None:
    rig.controller.step()
    at_night(rig)
    rig.controller.step()
    sent = len(rig.hub.reports)
    rig.clock.now += 61
    rig.controller.step()
    assert all(r.applied is None for r in rig.hub.reports[sent:])


def test_a_camera_already_on_the_scheduled_version_is_left_alone(rig: Rig) -> None:
    rig.controller.step()
    at_night(rig)
    rig.hub.active = 1
    rig.controller.step()
    assert all(r.applied is None for r in rig.hub.reports)


def test_a_paused_schedule_or_a_gate_without_a_zone_does_nothing(rig: Rig) -> None:
    rig.controller.step()
    at_night(rig)
    rig.hub.schedule = DAY_NIGHT.model_copy(update={"paused": True})
    rig.controller.step()
    rig.hub.schedule = DAY_NIGHT
    rig.hub.site = None
    rig.controller.step()
    assert all(r.applied is None for r in rig.hub.reports)


def test_a_failed_scheduled_change_is_retried_each_minute_then_given_up(rig: Rig) -> None:
    rig.controller.step()
    rig.camera.forget_writes = True
    at_night(rig)
    rig.controller.step()
    rig.clock.now += 30
    rig.controller.step()  # too soon to try again
    tries = [r for r in rig.hub.reports if r.applied is not None]
    assert len(tries) == 1
    assert tries[0].applied is not None
    assert tries[0].applied.ok is False
    for _ in range(12):
        rig.clock.now += 61
        rig.controller.step()
    tries = [r for r in rig.hub.reports if r.applied is not None]
    assert 5 <= len(tries) <= 11  # kept trying for about ten minutes, then stopped


def test_the_next_day_brings_a_new_slot(rig: Rig) -> None:
    rig.controller.step()
    at_night(rig)
    rig.controller.step()
    rig.wall = rig.wall + timedelta(hours=12)  # 07:00 next day
    rig.hub.active = 1
    rig.controller.step()
    report = rig.hub.reports[-1]
    assert report.applied is not None
    assert (report.applied.version, report.applied.scheduled) == (0, True)


def test_a_asked_for_picture_is_sent_to_the_link_and_reported(rig: Rig) -> None:
    rig.controller.step()
    rig.clock.now = 10
    rig.hub.snapshot = SnapshotJob(upload_url="https://up/1")
    rig.controller.step()
    assert rig.sent == [("https://up/1", b"jpeg")]
    snap = rig.hub.reports[-1].snapshot
    assert snap is not None
    assert snap.ok


def test_no_recent_frame_is_reported_as_a_failed_picture(rig: Rig) -> None:
    rig.jpeg = None
    rig.hub.snapshot = SnapshotJob(upload_url="https://up/1")
    rig.controller.step()
    snap = rig.hub.reports[-1].snapshot
    assert snap is not None
    assert (snap.ok, rig.sent) == (False, [])
    assert "no recent picture" in str(snap.error).lower()


def test_a_failed_upload_is_reported_not_raised(rig: Rig) -> None:
    rig.upload_down = True
    rig.hub.snapshot = SnapshotJob(upload_url="https://up/1")
    rig.controller.step()
    snap = rig.hub.reports[-1].snapshot
    assert snap is not None
    assert snap.ok is False
