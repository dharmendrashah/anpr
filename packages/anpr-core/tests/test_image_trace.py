from anpr_core.edge import CaptureOutcome, CaptureReview, EdgeDecision, EdgeEvent
from anpr_core.image_trace import trace_event
from anpr_core.records import ImageRecord, NotFrontKind


def _image() -> ImageRecord:
    return ImageRecord(id="i", uri="gs://b/i.jpg", width=10, height=10, device="d", group="g")


def _event(**changes: object) -> EdgeEvent:
    values: dict[str, object] = {
        "id": "e1",
        "device_id": "d",
        "gate": "G",
        "camera_id": "c",
        "captured_at": "2026-12-10T06:00:00Z",
        "decision": EdgeDecision.READ,
        "vehicle_area": 0.2,
        "settings_version": 5,
    }
    return EdgeEvent(**{**values, **changes})


def test_an_image_takes_its_capture_id_time_front_size_and_settings_version() -> None:
    image = _image()
    assert trace_event(image, _event()) is True
    assert (image.event_id, image.captured_at) == ("e1", "2026-12-10T06:00:00Z")
    assert (image.front_area, image.settings_version) == (0.2, 5)


def test_what_the_person_said_is_copied_only_when_the_capture_was_checked() -> None:
    unchecked = _image()
    trace_event(unchecked, _event())
    assert (unchecked.near_enough, unchecked.not_front_kind) == (None, None)
    review = CaptureReview(
        outcome=CaptureOutcome.NOT_FRONT,
        checked_at="2026-12-10T07:00:00Z",
        near_enough=None,
        not_front_kind=NotFrontKind.REAR,
    )
    checked = _image()
    trace_event(checked, _event(review=review))
    assert checked.not_front_kind is NotFrontKind.REAR


def test_tracing_twice_changes_nothing_the_second_time() -> None:
    image = _image()
    trace_event(image, _event())
    assert trace_event(image, _event()) is False


def test_an_older_image_record_without_the_new_fields_still_loads() -> None:
    old = {"id": "i", "uri": "gs://b/i.jpg", "width": 10, "height": 10, "device": "d", "group": "g"}
    image = ImageRecord.model_validate(old)
    assert (image.event_id, image.exam, image.not_front_kind) == (None, False, None)
