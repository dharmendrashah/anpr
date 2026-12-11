from anpr_core.edge import CaptureOutcome, CaptureReview, EdgeDecision, EdgeEvent
from anpr_core.image_trace import backfill, trace_event
from anpr_core.records import ImageRecord, NotFrontKind, ReviewStatus, image_id_for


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


class _Records:
    def __init__(self, *records: ImageRecord) -> None:
        self.items = {r.id: r for r in records}
        self.saved: list[str] = []

    def get(self, image_id: str) -> ImageRecord | None:
        return self.items.get(image_id)

    def list(self, status: ReviewStatus | None = None) -> list[ImageRecord]:
        return list(self.items.values())

    def save(self, record: ImageRecord) -> None:
        self.items[record.id] = record
        self.saved.append(record.id)


def _stored(event_id: str) -> EdgeEvent:
    return _event(id=event_id, image_uri=f"gs://b/images/edge/d/2026-12-10/{event_id}.jpg")


def test_backfill_traces_the_images_that_exist_and_skips_the_rest() -> None:
    event = _stored("e1")
    assert event.image_uri is not None
    records = _Records(_image().model_copy(update={"id": image_id_for(event.image_uri)}))
    events = [event, _stored("never-imported"), _event(id="no-picture")]
    assert backfill(events, records, apply=True) == (1, 1)
    assert records.items[image_id_for(event.image_uri)].event_id == "e1"


def test_backfill_changes_nothing_without_apply_and_nothing_twice() -> None:
    event = _stored("e1")
    assert event.image_uri is not None
    records = _Records(_image().model_copy(update={"id": image_id_for(event.image_uri)}))
    assert backfill([event], records, apply=False) == (1, 1)
    assert records.saved == []
    backfill([event], records, apply=True)
    assert backfill([event], records, apply=True) == (1, 0)
    assert records.saved == [image_id_for(event.image_uri)]
