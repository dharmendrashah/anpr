import json
from datetime import timezone
from pathlib import Path
from typing import Any

import pytest
from anpr_core.edge import EdgeDecision, EventIn, FrameRead
from anpr_edge.config import ConfigError, load_config, read_token
from anpr_edge.events import build_event, encode_picture
from anpr_edge.models import model_id
from anpr_edge.types import Judgement
from edge_support import ITS_PLATE, NEAR_TRUCK, at, picture
from PIL import Image

GOOD: dict[str, Any] = {
    "device_id": "gate-01",
    "hub_url": "https://hub.example",
    "cameras": [{"id": "cam-1", "kind": "rtsp", "source": "rtsp://cam/1"}],
    "models": {"truck_front": "t.pt", "plate": "p.pt", "plate_digits": "d.pt"},
}


def _write(tmp_path: Path, **changes: Any) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({**GOOD, **changes}))
    return path


def test_a_minimal_config_gets_sensible_defaults(tmp_path: Path) -> None:
    config = load_config(_write(tmp_path))
    assert (config.vehicle_conf, config.read_confidence) == (0.5, 0.85)
    assert (config.contested_share, config.min_agreeing_frames, config.blurry_below) == (
        0.5,
        1,
        None,
    )
    assert config.cameras[0].frame_stride == 5
    assert config.token_env == "ANPR_EDGE_TOKEN"


def test_a_pass_needs_five_frames_unless_the_gate_says_otherwise(tmp_path: Path) -> None:
    assert load_config(_write(tmp_path)).min_pass_frames == 5
    assert load_config(_write(tmp_path, min_pass_frames=1)).min_pass_frames == 1
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, min_pass_frames=0))


def test_the_minimum_front_size_defaults_to_the_readable_size_and_can_be_changed(
    tmp_path: Path,
) -> None:
    assert load_config(_write(tmp_path)).min_front_area == 0.05
    assert load_config(_write(tmp_path, min_front_area=0.03)).min_front_area == 0.03
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, min_front_area=0))


@pytest.mark.parametrize(
    "changes",
    [
        {"device_id": "a b"},
        {"hub_url": "ftp://x"},
        {"cameras": []},
        {"cameras": [{"id": "c", "kind": "usb", "source": "0"}]},
        {"cameras": GOOD["cameras"] * 2},
        {"read_confidence": 0},
        {"read_confidence": 1.5},
        {"contested_share": 0},
        {"min_agreeing_frames": 0},
        {"blurry_below": 0},
        {"max_spool_mb": 1},
        {"surprise": 1},
        {"models": {"plate": "p.pt"}},
    ],
)
def test_a_config_that_makes_no_sense_is_refused_with_a_message(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    with pytest.raises(ConfigError, match="has problems"):
        load_config(_write(tmp_path, **changes))


def test_a_missing_or_broken_file_is_refused_with_a_message(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "nope.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_config(broken)


def test_the_token_comes_from_the_environment_never_the_file(tmp_path: Path) -> None:
    config = load_config(_write(tmp_path))
    assert read_token(config, {"ANPR_EDGE_TOKEN": "  " + "t" * 30 + "\n"}) == "t" * 30
    for environ in ({}, {"ANPR_EDGE_TOKEN": ""}, {"ANPR_EDGE_TOKEN": "short"}):
        with pytest.raises(ConfigError, match="ANPR_EDGE_TOKEN"):
            read_token(config, environ)
    with pytest.raises(ConfigError, match="has problems"):  # a token in the file is not allowed
        load_config(_write(tmp_path, token="x" * 30))


def _judgement(**changes: Any) -> Judgement:
    values: dict[str, Any] = {
        "camera_id": "cam-1",
        "captured_at": at(5),
        "decision": EdgeDecision.READ,
        "detections": (NEAR_TRUCK, ITS_PLATE),
        "vehicle_area": 0.25,
        "digits": "1871",
        "letters": None,
        "ocr_confidence": 0.93,
        "plate_sharpness": 1.8,
        "frames_seen": 6,
        "agreeing_frames": 5,
        "other_vehicles": 0,
        "latency_ms": 310,
        "image": picture(),
        "models": {"plate": "plate-abc"},
        "release_version": "1.2.0",
    }
    return Judgement(**{**values, **changes})


def test_a_judgement_becomes_the_event_the_hub_validates() -> None:
    event, jpeg = build_event(
        _judgement(),
        software_version="0.1.0",
        event_id="evt-1",
        jpeg_quality=80,
    )
    assert (event.id, event.camera_id, event.decision) == ("evt-1", "cam-1", EdgeDecision.READ)
    assert event.digits == "1871"
    assert event.models == {"plate": "plate-abc"}
    assert event.release_version == "1.2.0"
    assert [d.class_id for d in event.detections] == [1, 0]
    assert event.captured_at.endswith("+00:00")
    assert jpeg.startswith(b"\xff\xd8")


def test_the_event_carries_the_plate_width_in_pixels_and_the_camera_version() -> None:
    event, _ = build_event(
        _judgement(), software_version="0.1.0", event_id="e", jpeg_quality=80, settings_version=3
    )
    assert event.plate_width_px == 77  # 0.12 of a 640 px frame
    assert event.settings_version == 3
    unknown, _ = build_event(_judgement(), software_version="0.1.0", event_id="e", jpeg_quality=80)
    assert unknown.settings_version is None


def test_the_event_carries_the_frame_reads_and_the_hub_contract_accepts_them() -> None:
    frames = (FrameRead(t_ms=0, digits="1871", confidence=0.9, sharpness=1.5), FrameRead(t_ms=300))
    event, _ = build_event(
        _judgement(frames=frames), software_version="0.1.0", event_id="e", jpeg_quality=80
    )
    assert [f.t_ms for f in event.frames] == [0, 300]
    assert EventIn.model_validate(event.model_dump(mode="json")).frames == event.frames


def test_a_vehicle_filling_the_frame_does_not_break_the_area_limit() -> None:
    event, _ = build_event(
        _judgement(vehicle_area=1.0000001),
        software_version="0.1.0",
        event_id="e",
        jpeg_quality=80,
    )
    assert event.vehicle_area == 1.0


def test_the_picture_is_a_real_jpeg_at_full_size_and_better_quality_is_larger() -> None:
    low = encode_picture(_judgement(), 40)
    high = encode_picture(_judgement(), 95)
    assert len(high) > len(low)
    import io

    assert Image.open(io.BytesIO(high)).size == (640, 480)


def test_a_model_is_named_from_its_content_not_its_file_name(tmp_path: Path) -> None:
    one, two, same = tmp_path / "a.pt", tmp_path / "b.pt", tmp_path / "c.pt"
    one.write_bytes(b"weights")
    same.write_bytes(b"weights")
    two.write_bytes(b"other")
    assert model_id("plate", one) == model_id("plate", same)
    assert model_id("plate", one) != model_id("plate", two)
    assert model_id("plate", one).startswith("plate-")
    assert len(model_id("plate", one)) == 16
    assert at(0).tzinfo is timezone.utc


def test_the_example_config_shipped_with_the_device_is_valid() -> None:
    example = Path(__file__).parents[1] / "config.example.json"
    config = load_config(example)
    assert config.cameras[0].kind == "rtsp"
    assert config.hub_url.startswith("https://")


def test_the_device_names_a_model_exactly_as_the_hub_registry_does(tmp_path: Path) -> None:
    """The dashboard compares what a gate runs with the registry, so the ids must agree."""
    from anpr_core.registry import _model_id

    weights = tmp_path / "best.pt"
    weights.write_bytes(b"w" * 3_000_000 + b"tail")  # larger than the hashing chunk
    assert model_id("truck_front", weights) == _model_id("truck_front", weights.read_bytes())


def test_backend_verification_is_off_unless_configured_and_needs_its_own_token(
    tmp_path: Path,
) -> None:
    from anpr_edge.config import read_backend_token

    assert load_config(_write(tmp_path)).verification is None
    verification = {"url": "https://backend.example/v", "weighbridge": "WB01"}
    config = load_config(_write(tmp_path, verification=verification))
    assert config.verification is not None
    assert config.verification.timeout_seconds == 5.0
    assert read_backend_token(config.verification, {"ANPR_BACKEND_TOKEN": "b" * 30}) == "b" * 30
    for environ in ({}, {"ANPR_BACKEND_TOKEN": "short"}):
        with pytest.raises(ConfigError, match="ANPR_BACKEND_TOKEN"):
            read_backend_token(config.verification, environ)
    for bad in (
        {"url": "ftp://x", "weighbridge": "w"},
        {"url": "https://x"},
        {**verification, "timeout_seconds": 0},
        {**verification, "token": "inline-secret"},
    ):
        with pytest.raises(ConfigError, match="has problems"):
            load_config(_write(tmp_path, verification=bad))


def test_a_camera_direction_is_inbound_unless_set(tmp_path: Path) -> None:
    config = load_config(_write(tmp_path))
    assert config.cameras[0].bound == "inbound"
    camera = {"id": "cam-1", "kind": "rtsp", "source": "rtsp://c", "bound": "outbound"}
    assert load_config(_write(tmp_path, cameras=[camera])).cameras[0].bound == "outbound"
    with pytest.raises(ConfigError):
        load_config(_write(tmp_path, cameras=[{**camera, "bound": "sideways"}]))
