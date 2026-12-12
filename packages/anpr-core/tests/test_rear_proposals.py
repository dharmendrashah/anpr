from anpr_core.boxes import Box
from anpr_core.edge import CaptureOutcome, CaptureReview, EdgeDecision, EdgeEvent
from anpr_core.fakes import MemoryRecordRepository
from anpr_core.front_rules import REAR_SIDE, TRUCK_FRONT
from anpr_core.labels import Annotation
from anpr_core.rear_proposals import is_rear_proposal, propose_rear_boxes, rear_box_from
from anpr_core.records import ImageRecord, NotFrontKind, ReviewStatus, image_id_for

FRONT = Box(cx=0.5, cy=0.5, w=0.4, h=0.3)


def _event(
    name: str, kind: NotFrontKind | None = NotFrontKind.REAR, **changes: object
) -> EdgeEvent:
    review = CaptureReview(
        outcome=CaptureOutcome.NOT_FRONT, checked_at="2026-12-10T07:00:00Z", not_front_kind=kind
    )
    values: dict[str, object] = {
        "id": name,
        "device_id": "d",
        "gate": "G",
        "camera_id": "c",
        "captured_at": "2026-12-10T06:00:00Z",
        "decision": EdgeDecision.NO_PLATE,
        "vehicle_area": 0.2,
        "settings_version": 1,
        "image_uri": f"gs://b/images/edge/d/2026-12-10/{name}.jpg",
        "detections": [Annotation(class_id=TRUCK_FRONT, box=FRONT, origin="ai")],
        "review": review,
    }
    return EdgeEvent(**{**values, **changes})


def _picture(event: EdgeEvent, **changes: object) -> ImageRecord:
    assert event.image_uri is not None
    values: dict[str, object] = {
        "id": image_id_for(event.image_uri),
        "uri": event.image_uri,
        "width": 10,
        "height": 10,
        "device": "d",
        "group": "g",
        "status": ReviewStatus.REVIEWED,
        "background": True,
    }
    return ImageRecord(**{**values, **changes})


def _repo(*records: ImageRecord) -> MemoryRecordRepository:
    repo = MemoryRecordRepository()
    for record in records:
        repo.save(record)
    return repo


def test_the_gates_front_box_becomes_a_rear_or_side_proposal_a_person_must_confirm() -> None:
    event = _event("e1", NotFrontKind.SIDE)
    repo = _repo(_picture(event))
    report = propose_rear_boxes([event], repo, apply=True)
    assert report.proposed == 1
    record = repo.get(image_id_for(event.image_uri or ""))
    assert record is not None
    assert record.status is ReviewStatus.PROPOSED
    assert record.proposals == [Annotation(class_id=REAR_SIDE, box=FRONT, origin="ai")]
    assert record.annotations == []
    assert record.background
    assert is_rear_proposal(record)


def test_a_dry_run_saves_nothing_and_a_second_run_changes_nothing() -> None:
    event = _event("e1")
    repo = _repo(_picture(event))
    assert propose_rear_boxes([event], repo, apply=False).proposed == 1
    assert repo.list()[0].status is ReviewStatus.REVIEWED
    propose_rear_boxes([event], repo, apply=True)
    again = propose_rear_boxes([event], repo, apply=True)
    assert (again.proposed, again.already) == (0, 1)


def test_a_capture_with_no_kind_or_no_vehicle_is_left_to_a_person() -> None:
    events = [_event("a", None), _event("b", NotFrontKind.NO_VEHICLE)]
    repo = _repo(*(_picture(e) for e in events))
    report = propose_rear_boxes(events, repo, apply=True)
    assert (report.proposed, report.skipped_kind) == (0, 2)


def test_golden_exam_and_already_boxed_pictures_are_never_touched() -> None:
    events = [_event(name) for name in ("g", "x", "b")]
    pictures = [
        _picture(events[0], golden=True),
        _picture(events[1], exam=True),
        _picture(events[2], annotations=[Annotation(class_id=REAR_SIDE, box=FRONT)]),
    ]
    repo = _repo(*pictures)
    report = propose_rear_boxes(events, repo, apply=True)
    assert (report.proposed, report.skipped_state) == (0, 3)
    assert all(r.status is ReviewStatus.REVIEWED for r in repo.list())


def test_a_capture_without_a_picture_or_a_gate_box_is_counted_not_proposed() -> None:
    no_picture = _event("p")
    no_box = _event("n", detections=[])
    repo = _repo(_picture(no_box))
    report = propose_rear_boxes([no_picture, no_box], repo, apply=True)
    assert (report.no_image, report.no_box, report.proposed) == (1, 1, 0)
    assert rear_box_from(no_box) is None


def test_a_front_or_a_capture_nobody_checked_is_ignored() -> None:
    front = _event("f", review=CaptureReview(outcome=CaptureOutcome.RIGHT, checked_at="t"))
    unchecked = _event("u", review=None)
    repo = _repo(_picture(front), _picture(unchecked))
    assert propose_rear_boxes([front, unchecked], repo, apply=True).proposed == 0
    assert all(r.status is ReviewStatus.REVIEWED for r in repo.list())
