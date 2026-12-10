import copy
import json
from pathlib import Path
from typing import Any

import pytest
from anpr_edge.camera_settings import (
    ENHANCE,
    EXPOSURE,
    VIDEO,
    Camera,
    CameraError,
    Profile,
    load_profile,
    main,
)
from pydantic import ValidationError

BASE = "http://cam"


def reply(data: Any, code: int = 0, words: str = "Succeed") -> dict[str, Any]:
    return {"Response": {"ResponseCode": code, "ResponseString": words, "Data": data}}


def start() -> dict[str, Any]:
    return {
        EXPOSURE: {
            "Mode": 0,
            "ShutterInfo": {"Shutter": 100, "MinShutter": 100000},
            "GainInfo": {"Gain": 0, "MaxGain": 100},
            "WideDynamic": {"Mode": 0},
        },
        ENHANCE: {"Sharpness": 128, "2DNoiseReduce": 128, "3DNoiseReduce": 128, "Brightness": 128},
        VIDEO: {
            "StreamNum": 2,
            "VideoEncoderCfg": [
                {"StreamID": 0, "VideoStreamCfg": {"BitRate": 4352, "FrameRate": 25}},
                {"StreamID": 1, "VideoStreamCfg": {"BitRate": 512, "FrameRate": 25}},
            ],
        },
    }


class FakeResponse:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeCamera:
    """Answers like the camera: a whole object comes back, a partial one is refused."""

    def __init__(self) -> None:
        self.data = start()
        self.status = 200
        self.unreachable = False
        self.forget_writes = False
        self.log: list[str] = []

    def get(self, url: str, *, timeout: float) -> FakeResponse:
        assert timeout > 0
        self.log.append("GET " + url)
        if self.unreachable:
            raise ConnectionError("no route")
        resource = url.removeprefix(BASE)
        if self.status != 200:
            return FakeResponse(self.status, {})
        if resource not in self.data:
            return FakeResponse(200, reply("null", code=4))
        return FakeResponse(200, reply(copy.deepcopy(self.data[resource])))

    def put(self, url: str, *, json: object, timeout: float) -> FakeResponse:
        assert timeout > 0
        self.log.append("PUT " + url)
        resource = url.removeprefix(BASE)
        if not isinstance(json, dict) or json.keys() != self.data[resource].keys():
            return FakeResponse(200, reply("null", code=1, words="Invalid Param"))
        if not self.forget_writes:
            self.data[resource] = copy.deepcopy(json)
        return FakeResponse(200, reply(None))


@pytest.fixture
def fake() -> FakeCamera:
    return FakeCamera()


def camera(fake: FakeCamera) -> Camera:
    return Camera("cam", fake)


def test_it_shows_every_setting_in_words(fake: FakeCamera) -> None:
    now = camera(fake).current()
    assert now["exposure_mode"] == "automatic"
    assert now["shutter"] == 100
    assert now["noise_3d"] == 128
    assert now["bitrate"] == 4352  # the main stream, not the sub stream


def test_a_difference_lists_only_what_is_not_already_as_wanted(fake: FakeCamera) -> None:
    profile = Profile(shutter=250, gain=0, noise_3d=80)
    changes = camera(fake).changes(profile)
    assert [(c.name, c.current, c.wanted) for c in changes] == [
        ("shutter", 100, 250),
        ("noise_3d", 128, 80),
    ]


def test_only_picks_one_setting(fake: FakeCamera) -> None:
    changes = camera(fake).changes(Profile(shutter=250, noise_3d=80), only="noise_3d")
    assert [c.name for c in changes] == ["noise_3d"]


def test_an_unknown_setting_name_is_refused(fake: FakeCamera) -> None:
    with pytest.raises(CameraError, match="unknown setting"):
        camera(fake).changes(Profile(shutter=250), only="colour")


def test_applying_sends_the_whole_object_and_keeps_everything_else(
    fake: FakeCamera, tmp_path: Path
) -> None:
    before = start()
    cam = camera(fake)
    cam.apply(cam.changes(Profile(exposure_mode="manual", shutter=250, gain=40)), tmp_path)
    expected = copy.deepcopy(before[EXPOSURE])
    expected["Mode"] = 1
    expected["ShutterInfo"]["Shutter"] = 250
    expected["GainInfo"]["Gain"] = 40
    assert fake.data[EXPOSURE] == expected
    assert fake.data[ENHANCE] == before[ENHANCE]


def test_only_the_main_stream_bitrate_changes(fake: FakeCamera, tmp_path: Path) -> None:
    cam = camera(fake)
    cam.apply(cam.changes(Profile(bitrate=8192)), tmp_path)
    streams = fake.data[VIDEO]["VideoEncoderCfg"]
    assert streams[0]["VideoStreamCfg"] == {"BitRate": 8192, "FrameRate": 25}
    assert streams[1]["VideoStreamCfg"]["BitRate"] == 512


def test_the_old_values_are_saved_first_and_undo_puts_them_back(
    fake: FakeCamera, tmp_path: Path
) -> None:
    cam = camera(fake)
    files = cam.apply(cam.changes(Profile(shutter=500, noise_2d=90)), tmp_path)
    assert len(files) == 2  # one file per settings object
    assert fake.data[EXPOSURE]["ShutterInfo"]["Shutter"] == 500
    for file in files:
        cam.undo(file)
    assert fake.data == start()


def test_a_change_the_camera_does_not_keep_is_reported_with_the_undo_file(
    fake: FakeCamera, tmp_path: Path
) -> None:
    fake.forget_writes = True
    cam = camera(fake)
    with pytest.raises(CameraError, match=r"shutter is 100 after the change, not 250.*\.json"):
        cam.apply(cam.changes(Profile(shutter=250)), tmp_path)
    assert list(tmp_path.glob("*.json"))


def test_a_camera_that_refuses_the_object_is_reported(fake: FakeCamera, tmp_path: Path) -> None:
    class Strict(FakeCamera):
        def put(self, url: str, *, json: object, timeout: float) -> FakeResponse:
            return FakeResponse(200, reply("null", code=1, words="Invalid Param"))

    strict = Strict()
    cam = Camera("cam", strict)
    with pytest.raises(CameraError, match="Invalid Param"):
        cam.apply(cam.changes(Profile(shutter=250)), tmp_path)


@pytest.mark.parametrize("status", [401, 500])
def test_login_and_server_errors_are_said_plainly(fake: FakeCamera, status: int) -> None:
    fake.status = status
    with pytest.raises(CameraError, match="refused the login" if status == 401 else "HTTP 500"):
        camera(fake).current()


def test_an_unreachable_camera_is_reported(fake: FakeCamera) -> None:
    fake.unreachable = True
    with pytest.raises(CameraError, match="could not reach"):
        camera(fake).current()


def test_a_reply_that_is_not_lapi_is_reported(fake: FakeCamera) -> None:
    class Odd(FakeCamera):
        def get(self, url: str, *, timeout: float) -> FakeResponse:
            return FakeResponse(200, ValueError("not json"))

    with pytest.raises(CameraError, match="LAPI form"):
        Camera("cam", Odd()).current()


def test_undo_will_not_write_to_a_resource_the_tool_does_not_change(
    fake: FakeCamera, tmp_path: Path
) -> None:
    file = tmp_path / "x.json"
    file.write_text(json.dumps({"resource": "/LAPI/V1.0/System/Reboot", "data": {}}))
    with pytest.raises(CameraError, match="does not name a setting"):
        camera(fake).undo(file)
    assert not any(line.startswith("PUT") for line in fake.log)


@pytest.mark.parametrize(
    "bad", [{"shutter": 5}, {"gain": 101}, {"bitrate": 10}, {"exposure_mode": "iris"}, {"hue": 1}]
)
def test_a_profile_with_a_value_out_of_range_or_unknown_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Profile.model_validate(bad)


def test_the_example_profile_is_valid() -> None:
    example = Path(__file__).parent.parent / "camera-profile.night.example.json"
    assert load_profile(example).shutter == 250


def test_a_missing_profile_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(CameraError, match="profile"):
        load_profile(tmp_path / "nope.json")


# --- the command line ---------------------------------------------------------------------------


def run(fake: FakeCamera, *argv: str) -> int:
    return main(["--camera", "cam", *argv], session=fake)


def test_show_prints_each_setting(fake: FakeCamera, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["show", "--camera", "cam"], session=fake)
    assert code == 0
    assert "shutter" in capsys.readouterr().out


def test_probe_prints_what_the_camera_says_and_what_it_does_not_have(
    fake: FakeCamera, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.data["/LAPI/V1.0/Channels/0/Image/LampCtrl"] = {"Mode": 2}
    assert main(["probe", "--camera", "cam"], session=fake) == 0
    out = capsys.readouterr().out
    assert '"Mode": 2' in out
    assert "not available" in out
    assert all(line.startswith("GET ") for line in fake.log)


def test_probe_reads_only_the_paths_it_is_given(
    fake: FakeCamera, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.data["/LAPI/V1.0/Channel/0/Image/Defog"] = {"Mode": 0, "Level": 5}
    path = "/LAPI/V1.0/Channel/0/Image/Defog"
    assert main(["probe", "--camera", "cam", "--path", path], session=fake) == 0
    assert '"Level": 5' in capsys.readouterr().out
    assert fake.log == ["GET " + BASE + path]
    with pytest.raises(SystemExit):
        main(["show", "--camera", "cam", "--path", path], session=fake)


def test_diff_changes_nothing(
    fake: FakeCamera, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = tmp_path / "p.json"
    profile.write_text('{"shutter": 250}')
    code = main(["diff", "--camera", "cam", "--profile", str(profile)], session=fake)
    assert code == 0
    assert "100 -> 250" in capsys.readouterr().out
    assert not any(line.startswith("PUT") for line in fake.log)


def test_apply_needs_a_named_setting_or_all(fake: FakeCamera, tmp_path: Path) -> None:
    profile = tmp_path / "p.json"
    profile.write_text('{"shutter": 250}')
    with pytest.raises(SystemExit):
        main(["apply", "--camera", "cam", "--profile", str(profile)], session=fake)
    assert not any(line.startswith("PUT") for line in fake.log)


def test_apply_changes_one_setting_and_saves_the_old_values(
    fake: FakeCamera, tmp_path: Path
) -> None:
    profile = tmp_path / "p.json"
    profile.write_text('{"shutter": 250, "noise_3d": 80}')
    code = main(
        [
            "apply",
            "--camera",
            "cam",
            "--profile",
            str(profile),
            "--only",
            "shutter",
            "--undo-dir",
            str(tmp_path / "undo"),
        ],
        session=fake,
    )
    assert code == 0
    assert fake.data[EXPOSURE]["ShutterInfo"]["Shutter"] == 250
    assert fake.data[ENHANCE]["3DNoiseReduce"] == 128
    assert len(list((tmp_path / "undo").glob("*.json"))) == 1


def test_one_failing_camera_does_not_stop_the_others_and_the_exit_code_says_so(
    fake: FakeCamera, capsys: pytest.CaptureFixture[str]
) -> None:
    class Mixed(FakeCamera):
        def get(self, url: str, *, timeout: float) -> FakeResponse:
            if "bad" in url:
                raise ConnectionError("down")
            return super().get(url.replace("http://good", BASE), timeout=timeout)

    mixed = Mixed()
    code = main(["show", "--camera", "bad", "--camera", "good"], session=mixed)
    assert code == 1
    captured = capsys.readouterr()
    assert "could not reach" in captured.err
    assert "shutter" in captured.out


def test_without_a_login_it_stops_and_never_prints_a_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ANPR_CAMERA_USER", raising=False)
    monkeypatch.delenv("ANPR_CAMERA_PASSWORD", raising=False)
    assert main(["show", "--camera", "cam"]) == 2
    assert "ANPR_CAMERA_PASSWORD" in capsys.readouterr().err


def _config(tmp_path: Path, *sources: tuple[str, str]) -> Path:
    cameras = [
        {"id": f"c{i}", "kind": kind, "source": src} for i, (kind, src) in enumerate(sources)
    ]
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "hub_url": "https://hub.example",
                "device_id": "gate-01",
                "cameras": cameras,
            }
        )
    )
    return path


def test_from_config_uses_the_gates_cameras_and_their_own_logins(
    fake: FakeCamera, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _config(
        tmp_path,
        ("rtsp", "rtsp://admin:pw@cam:554/s"),
        ("directory", "/some/folder"),
    )
    assert main(["probe", "--from-config", str(config)], session=fake) == 0
    out = capsys.readouterr().out
    assert "--- c0" in out
    assert "c1: not a camera with a login" in out


def test_from_config_cannot_change_anything(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["apply", "--from-config", str(tmp_path / "x.json"), "--all", "--profile", "p"])
    with pytest.raises(SystemExit):
        main(["show", "--camera", "cam", "--from-config", str(tmp_path / "x.json")])


def test_from_config_says_when_the_configuration_is_unreadable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["probe", "--from-config", str(tmp_path / "missing.json")]) == 2
    assert "cannot read" in capsys.readouterr().err


def _with_limits(fake: FakeCamera, day_night: int = 1) -> None:
    exposure = fake.data[EXPOSURE]
    exposure["ShutterInfo"]["MaxShutter"] = 30
    exposure["DayNight"] = {"Mode": day_night, "Sensitivity": 5}


def test_a_camera_without_the_limits_reads_them_as_not_known(fake: FakeCamera) -> None:
    now = camera(fake).current()
    assert (now["shutter_slowest"], now["day_night"]) == (None, None)
    assert now["gain_max"] == 100


def test_the_limits_and_day_night_are_read_and_changed_with_the_rest_kept(
    fake: FakeCamera, tmp_path: Path
) -> None:
    _with_limits(fake)
    cam = camera(fake)
    assert cam.current()["day_night"] == "day"
    cam.apply(
        cam.changes(Profile(shutter_slowest=500, gain_max=60, day_night="automatic")), tmp_path
    )
    exposure = fake.data[EXPOSURE]
    assert exposure["ShutterInfo"]["MaxShutter"] == 500
    assert exposure["ShutterInfo"]["Shutter"] == 100  # the fixed value is untouched
    assert exposure["GainInfo"]["MaxGain"] == 60
    assert exposure["DayNight"] == {"Mode": 0, "Sensitivity": 5}


def test_a_day_night_mode_the_tool_does_not_set_reads_as_not_known(fake: FakeCamera) -> None:
    _with_limits(fake, day_night=3)
    assert camera(fake).current()["day_night"] is None
