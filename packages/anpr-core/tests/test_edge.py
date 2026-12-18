import pytest
from anpr_core.edge import (
    EdgeDecision,
    EdgeDevice,
    EdgeEvent,
    EventIn,
    FrameRead,
    ProposedRead,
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


# --- when a capture needs a person ------------------------------------------------------------


def _look(**changes: object) -> list[str]:
    from anpr_core.edge import look_reasons

    return look_reasons(_event(**changes))


@pytest.mark.parametrize("kind", ["green", "green_strip", "white"])
def test_a_rare_plate_colour_needs_a_person_even_when_the_read_is_confident(kind: str) -> None:
    assert _look(vehicle_area=0.2, frames_seen=6, agreeing_frames=6, plate_kind=kind) == [
        "rare_plate"
    ]


@pytest.mark.parametrize("kind", [None, "red", "other"])
def test_a_red_or_unnamed_plate_is_not_a_rare_one(kind: str | None) -> None:
    assert _look(vehicle_area=0.2, frames_seen=6, agreeing_frames=6, plate_kind=kind) == []


def test_a_confident_read_of_a_large_front_needs_nobody() -> None:
    assert _look(vehicle_area=0.2, frames_seen=6, agreeing_frames=6) == []


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"decision": EdgeDecision.HELD}, "held"),
        ({"decision": EdgeDecision.NO_PLATE, "digits": None}, "no_plate"),
        ({"vehicle_area": 0.05}, "small_vehicle"),
        ({"frames_seen": 10, "agreeing_frames": 5}, "frames_disagree"),
    ],
)
def test_each_sign_of_trouble_is_named(changes: dict[str, object], reason: str) -> None:
    assert reason in _look(**changes)


def test_a_backend_that_finds_no_vehicle_or_fails_needs_a_look() -> None:
    from anpr_core.edge import Verification, VerificationStatus

    nothing = Verification(status=VerificationStatus.NOT_FOUND, queried="1871")
    assert "backend_not_found" in _look(verification=nothing)
    down = Verification(status=VerificationStatus.ERROR, message="timeout")
    assert _look(verification=down) == ["backend_failed"]  # no backend success, no measurement
    refused = Verification(status=VerificationStatus.REJECTED, message="no digits")
    assert _look(verification=refused) == ["backend_failed"]
    skipped = Verification(status=VerificationStatus.SKIPPED)
    assert _look(verification=skipped) == []  # not asked: other reasons cover it


@pytest.mark.parametrize(
    ("match_type", "matched"),
    [("FIRST_3_DIGITS", "187"), ("LAST_4_DIGITS", "1871"), ("ALL_DIGITS", "1873")],
)
def test_a_partial_backend_match_needs_a_look_so_it_does_not_train_unchecked(
    match_type: str, matched: str
) -> None:
    from anpr_core.edge import Verification, VerificationStatus

    partial = Verification(
        status=VerificationStatus.VERIFIED,
        queried="1871",
        match_type=match_type,
        matched_value=matched,
    )
    assert _look(digits="1871", verification=partial) == ["backend_partial"]


def test_the_signs_add_up_and_a_big_confident_front_is_never_flagged_for_size() -> None:
    both = _look(decision=EdgeDecision.HELD, vehicle_area=0.04)
    assert both == ["held", "small_vehicle"]
    assert "small_vehicle" not in _look(vehicle_area=0.08)  # the limit itself is fine


def test_the_frame_vote_is_only_judged_when_there_are_enough_frames() -> None:
    assert _look(frames_seen=2, agreeing_frames=0) == []
    assert _look(frames_seen=3, agreeing_frames=2) == []  # 2 of 3 is enough
    assert "frames_disagree" in _look(frames_seen=3, agreeing_frames=1)


def test_a_smeared_start_of_the_pass_does_not_make_a_sharp_certain_read_disagree() -> None:
    from anpr_core.edge import FrameRead

    smeared = [
        FrameRead(t_ms=i, digits=d, sharpness=0.3) for i, d in enumerate(["3811", "8133", "371"])
    ]
    sharp = [FrameRead(t_ms=10 + i, digits="1871", sharpness=2.0) for i in range(4)]
    assert _look(frames_seen=7, agreeing_frames=4, frames=[*smeared, *sharp]) == []
    wobbly = [
        FrameRead(t_ms=i, digits=d, sharpness=2.0)
        for i, d in enumerate(["1871", "1873", "3811", "1871"])
    ]
    assert "frames_disagree" in _look(frames_seen=4, agreeing_frames=2, frames=wobbly)


def test_a_read_the_backend_confirmed_on_all_digits_is_not_flagged_for_frames() -> None:
    from anpr_core.edge import Verification, VerificationStatus

    def checked(match_type: str, matched: str) -> Verification:
        return Verification(
            status=VerificationStatus.VERIFIED,
            queried="1871",
            match_type=match_type,
            matched_value=matched,
        )

    split = {"frames_seen": 10, "agreeing_frames": 5, "digits": "1871"}
    assert _look(**split, verification=checked("ALL_DIGITS", "1871")) == []
    assert "frames_disagree" in _look(**split, verification=checked("LAST_3_DIGITS", "871"))
    assert "frames_disagree" in _look(**split, verification=checked("ALL_DIGITS", "1873"))


def test_a_capture_the_backend_confirmed_needs_nobody_even_when_small_or_held() -> None:
    from anpr_core.edge import Verification, VerificationStatus

    verified = Verification(
        status=VerificationStatus.VERIFIED,
        queried="1871",
        match_type="ALL_DIGITS",
        matched_value="1871",
    )
    assert _look(digits="1871", vehicle_area=0.01, verification=verified) == []
    assert _look(digits="1871", decision="held", verification=verified) == []
    assert "small_vehicle" in _look(digits="1871", vehicle_area=0.01)


@pytest.mark.parametrize("outcome", ["right", "corrected", "not_front", "unreadable"])
def test_a_checked_capture_needs_nobody_whatever_it_showed(outcome: str) -> None:
    from anpr_core.edge import CaptureReview

    checked = CaptureReview(outcome=outcome, checked_at="2026-12-09T10:00:00Z")
    assert _look(decision=EdgeDecision.HELD, vehicle_area=0.01, review=checked) == []


def test_a_review_round_trips_and_refuses_unknown_outcomes() -> None:
    from anpr_core.edge import CaptureReview

    review = CaptureReview(outcome="corrected", checked_at="t", plate="56300", image_id="abc")
    event = _event(review=review)
    assert EdgeEvent.model_validate_json(event.model_dump_json()).review == review
    with pytest.raises(ValidationError):
        CaptureReview(outcome="maybe", checked_at="t")


def test_a_plate_may_have_seven_digits_but_not_eight() -> None:
    base = {"id": "e1", "camera_id": "c", "captured_at": "2026-12-09T10:00:00Z", "decision": "read"}
    assert EventIn(**base, digits="1234567").digits == "1234567"
    assert FrameRead(t_ms=0, digits="1234567").digits == "1234567"
    assert ProposedRead(digits="1234567", readable=True, confidence=0.9).digits == "1234567"
    for bad in ("12345678", "12a"):
        with pytest.raises(ValidationError, match="digits"):
            EventIn(**base, digits=bad)
        with pytest.raises(ValidationError, match="digits"):
            FrameRead(t_ms=0, digits=bad)


def test_a_frame_log_front_area_is_a_fraction_and_older_logs_without_it_still_load() -> None:
    assert FrameRead(t_ms=0, front_area=0.25).front_area == 0.25
    assert FrameRead(t_ms=0).front_area is None
    for bad in (-0.1, 1.5):
        with pytest.raises(ValidationError, match="front_area"):
            FrameRead(t_ms=0, front_area=bad)
