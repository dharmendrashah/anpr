import pytest
from anpr_core.edge import (
    EdgeDecision,
    EdgeDevice,
    EdgeEvent,
    hash_token,
    image_uri_for,
    new_device_token,
    parse_time,
)
from anpr_core.records import suggest_plate
from pydantic import ValidationError


def _device(**changes: object) -> EdgeDevice:
    values: dict[str, object] = {
        "id": "gate-01",
        "gate": "WB01 in",
        "created_at": "2026-12-09T08:00:00Z",
        "token_hash": "h",
    }
    return EdgeDevice(**{**values, **changes})


def _event(**changes: object) -> EdgeEvent:
    values: dict[str, object] = {
        "id": "evt-1",
        "device_id": "gate-01",
        "gate": "WB01 in",
        "camera_id": "cam-1",
        "captured_at": "2026-12-09T10:15:30.123456+00:00",
        "decision": EdgeDecision.READ,
        "digits": "1871",
        "letters": "WA",
    }
    return EdgeEvent(**{**values, **changes})


def test_tokens_are_random_long_and_only_their_hash_is_kept() -> None:
    first, second = new_device_token(), new_device_token()
    assert first != second
    assert len(first) >= 40
    assert hash_token(first) == hash_token(first)
    assert hash_token(first) != hash_token(second)
    assert first not in hash_token(first)


@pytest.mark.parametrize("bad", ["", "a b", "a/b", "x" * 65, "gate.1", "../x"])
def test_ids_that_could_be_used_to_escape_a_path_are_refused(bad: str) -> None:
    with pytest.raises(ValidationError):
        _device(id=bad)
    with pytest.raises(ValidationError):
        _event(id=bad)


def test_a_device_is_online_only_when_it_was_heard_from_recently() -> None:
    now = "2026-12-09T10:00:00Z"
    assert not _device().is_online(now)
    assert _device(last_seen_at="2026-12-09T09:58:00Z").is_online(now)
    assert not _device(last_seen_at="2026-12-09T09:50:00Z").is_online(now)
    assert _device(last_seen_at="2026-12-09T11:27:30+01:30").is_online(now)  # other time zones


def test_the_picture_goes_where_the_usual_import_and_review_screen_expect_it() -> None:
    uri = image_uri_for("hub", _event())
    assert uri == (
        "gs://hub/images/edge/gate-01/2026-12-09/20261209_101530_123456_1871WA_vehicle.jpg"
    )
    assert suggest_plate(uri) == "1871WA"  # the review screen starts from the edge's own read


def test_an_event_with_no_read_still_gets_a_unique_safe_name() -> None:
    uri = image_uri_for("hub", _event(digits=None, letters=None, id="evt_ab-12"))
    assert uri.endswith(
        "_xevtab12_vehicle.jpg"
    )  # no underscore inside the read: it would split the name
    assert suggest_plate(uri) is None


def test_times_with_and_without_a_zone_are_understood() -> None:
    assert parse_time("2026-12-09T10:00:00Z") == parse_time("2026-12-09T10:00:00+00:00")
    assert parse_time("2026-12-09T10:00:00").tzinfo is not None


def test_confidences_and_areas_must_be_fractions() -> None:
    with pytest.raises(ValidationError):
        _event(ocr_confidence=1.5)
    with pytest.raises(ValidationError):
        _event(vehicle_area=-0.1)
    with pytest.raises(ValidationError):
        _event(frames_seen=0)


def test_timings_and_verification_travel_with_the_event_and_survive_a_round_trip() -> None:
    from anpr_core.edge import Timings, Verification, VerificationStatus

    timings = Timings(vehicle_ms=40, plate_ms=25, ocr_ms=12, backend_ms=180, total_ms=257)
    verification = Verification(
        status=VerificationStatus.VERIFIED,
        queried="1871",
        match_type="ALL_DIGITS",
        matched_value="1871",
        http_status=200,
    )
    event = _event(timings=timings, verification=verification)
    again = EdgeEvent.model_validate_json(event.model_dump_json())
    assert again.timings == timings
    assert again.verification == verification


def test_an_event_without_timings_or_verification_is_still_valid() -> None:
    event = _event()
    assert (event.timings, event.verification) == (None, None)


@pytest.mark.parametrize(
    "bad",
    [{"vehicle_ms": -1}, {"total_ms": 9_999_999}, {"surprise": 1}],
)
def test_timings_that_make_no_sense_are_refused(bad: dict[str, int]) -> None:
    from anpr_core.edge import Timings

    with pytest.raises(ValidationError):
        Timings(**bad)


@pytest.mark.parametrize("bad", [{"status": "maybe"}, {"status": "verified", "http_status": 99}])
def test_a_verification_that_makes_no_sense_is_refused(bad: dict[str, object]) -> None:
    from anpr_core.edge import Verification

    with pytest.raises(ValidationError):
        Verification(**bad)
