import pytest
from anpr_core.boxes import Box
from anpr_core.fakes import MemoryObjectStore, MemoryRecordRepository
from anpr_core.front_rules import REAR_SIDE
from anpr_core.labels import Annotation
from anpr_core.ports import DetectionError
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_ml.prelabel import prelabel, tidy


def _ai(confidence: float) -> Annotation:
    return Annotation(
        class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1), confidence=confidence, origin="ai"
    )


def _truck(confidence: float = 0.95) -> Annotation:
    """A truck front that covers the middle of the image, where `_ai` puts its plate."""
    return Annotation(
        class_id=1, box=Box(cx=0.5, cy=0.4, w=0.6, h=0.7), confidence=confidence, origin="ai"
    )


def _kerb(confidence: float = 0.85) -> Annotation:
    """A plate-shaped mark far from the truck, like the yellow kerb stones."""
    return Annotation(
        class_id=0, box=Box(cx=0.9, cy=0.9, w=0.06, h=0.05), confidence=confidence, origin="ai"
    )


class StubDetector:
    """Returns fixed boxes per image uri, or raises DetectionError for uris in `broken`."""

    def __init__(self, boxes: dict[str, list[Annotation]], broken: set[str] | None = None) -> None:
        self._boxes = boxes
        self._broken = broken or set()
        self.seen: list[bytes] = []

    def detect(self, image: bytes) -> list[Annotation]:
        self.seen.append(image)
        uri = image.decode()
        if uri in self._broken:
            raise DetectionError(f"cannot read {uri}")
        return self._boxes.get(uri, [])


def _repo_with(*records: ImageRecord) -> tuple[MemoryRecordRepository, MemoryObjectStore]:
    repo, store = MemoryRecordRepository(), MemoryObjectStore()
    for record in records:
        repo.save(record)
        store.write_bytes(record.uri, record.uri.encode())  # the "image" is just its own uri
    return repo, store


def _rec(name: str, status: ReviewStatus = ReviewStatus.NEW) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=10,
        height=10,
        device="d",
        group=name,
        status=status,
    )


def test_proposals_are_stored_and_images_wait_for_a_person() -> None:
    repo, store = _repo_with(_rec("a"))
    detector = StubDetector({"gs://b/a.jpg": [_truck(), _ai(0.8)]})
    report = prelabel(repo, store, detector)
    assert (report.proposed, report.auto_accepted, report.failed) == (1, 0, 0)
    record = repo.get("a")
    assert record is not None
    assert record.status is ReviewStatus.PROPOSED
    assert record.proposals == [_truck(), _ai(0.8)]
    assert record.annotations == []  # nothing is trusted until a person reviews it


def test_confident_images_are_auto_accepted_when_asked() -> None:
    repo, store = _repo_with(_rec("a"), _rec("b"))
    detector = StubDetector(
        {"gs://b/a.jpg": [_truck(), _ai(0.97)], "gs://b/b.jpg": [_truck(), _ai(0.6)]}
    )
    report = prelabel(repo, store, detector, auto_accept_min_confidence=0.9)
    assert (report.auto_accepted, report.proposed) == (1, 1)
    accepted, unsure = repo.get("a"), repo.get("b")
    assert accepted is not None
    assert unsure is not None
    assert accepted.status is ReviewStatus.AUTO_ACCEPTED
    assert accepted.annotations == [_truck(), _ai(0.97)]
    assert unsure.status is ReviewStatus.PROPOSED


def test_images_with_no_boxes_are_never_auto_accepted() -> None:
    repo, store = _repo_with(_rec("a"))
    prelabel(repo, store, StubDetector({}), auto_accept_min_confidence=0.9)
    record = repo.get("a")
    assert record is not None
    assert record.status is ReviewStatus.UNUSABLE  # nothing found: no vehicle front


def test_a_share_of_auto_accepted_images_is_flagged_for_audit() -> None:
    repo, store = _repo_with(*[_rec(f"i{n}") for n in range(40)])
    detector = StubDetector({f"gs://b/i{n}.jpg": [_truck(), _ai(0.99)] for n in range(40)})
    prelabel(repo, store, detector, auto_accept_min_confidence=0.9, audit_fraction=1.0)
    assert all(r.audit_pending for r in repo.list())
    repo2, store2 = _repo_with(*[_rec(f"i{n}") for n in range(40)])
    prelabel(repo2, store2, detector, auto_accept_min_confidence=0.9, audit_fraction=0.0)
    assert not any(r.audit_pending for r in repo2.list())


@pytest.mark.parametrize("status", [ReviewStatus.REVIEWED, ReviewStatus.AUTO_ACCEPTED])
def test_trusted_images_are_never_touched(status: ReviewStatus) -> None:
    repo, store = _repo_with(_rec("a", status))
    detector = StubDetector({"gs://b/a.jpg": [_ai(0.5)]})
    report = prelabel(repo, store, detector, redo_proposed=True)
    assert (report.proposed, report.auto_accepted, report.failed) == (0, 0, 0)
    assert detector.seen == []


def test_proposed_images_are_redone_only_on_request() -> None:
    repo, store = _repo_with(_rec("a", ReviewStatus.PROPOSED))
    detector = StubDetector({"gs://b/a.jpg": [_truck(), _ai(0.7)]})
    assert prelabel(repo, store, detector).proposed == 0
    assert prelabel(repo, store, detector, redo_proposed=True).proposed == 1


def test_one_bad_image_does_not_stop_the_run() -> None:
    repo, store = _repo_with(_rec("a"), _rec("b"))
    detector = StubDetector({"gs://b/b.jpg": [_truck(), _ai(0.8)]}, broken={"gs://b/a.jpg"})
    report = prelabel(repo, store, detector)
    assert (report.proposed, report.failed) == (1, 1)
    broken = repo.get("a")
    assert broken is not None
    assert broken.status is ReviewStatus.NEW  # stays queued for the next run


def test_a_missing_file_counts_as_a_failure() -> None:
    repo, store = _repo_with(_rec("a"))
    del store.files["gs://b/a.jpg"]
    assert prelabel(repo, store, StubDetector({})).failed == 1


def test_limit_caps_the_batch() -> None:
    repo, store = _repo_with(*[_rec(f"i{n}") for n in range(5)])
    report = prelabel(repo, store, StubDetector({}), limit=2)
    assert report.rejected == 2  # nothing found counts as no vehicle front
    assert len(repo.list(ReviewStatus.NEW)) == 3


def test_a_plate_off_the_truck_is_dropped_before_anyone_sees_it() -> None:
    """Regression: kerb marks were proposed as plates, and some were auto-accepted (L19)."""
    repo, store = _repo_with(_rec("a"))
    detector = StubDetector({"gs://b/a.jpg": [_truck(), _ai(0.9), _kerb(0.85)]})
    prelabel(repo, store, detector, auto_accept_min_confidence=0.7)
    record = repo.get("a")
    assert record is not None
    assert record.proposals == [_truck(), _ai(0.9)]
    assert record.status is ReviewStatus.AUTO_ACCEPTED
    assert record.annotations == [_truck(), _ai(0.9)]


def test_a_confident_plate_without_a_truck_is_still_rejected() -> None:
    repo, store = _repo_with(_rec("a"))
    prelabel(
        repo, store, StubDetector({"gs://b/a.jpg": [_ai(0.99)]}), auto_accept_min_confidence=0.5
    )
    record = repo.get("a")
    assert record is not None
    assert record.status is ReviewStatus.UNUSABLE


def test_a_truck_without_a_plate_on_it_goes_to_a_person() -> None:
    repo, store = _repo_with(_rec("a"))
    detector = StubDetector({"gs://b/a.jpg": [_truck(), _kerb(0.99)]})
    prelabel(repo, store, detector, auto_accept_min_confidence=0.5)
    record = repo.get("a")
    assert record is not None
    assert record.proposals == [_truck()]
    assert record.status is ReviewStatus.PROPOSED


def test_only_the_best_plate_on_a_truck_is_kept_by_default() -> None:
    repo, store = _repo_with(_rec("a"))
    light = Annotation(
        class_id=0, box=Box(cx=0.5, cy=0.2, w=0.05, h=0.04), confidence=0.4, origin="ai"
    )
    prelabel(repo, store, StubDetector({"gs://b/a.jpg": [_truck(), light, _ai(0.8)]}))
    record = repo.get("a")
    assert record is not None
    assert record.proposals == [_truck(), _ai(0.8)]


def _stored(name: str, status: ReviewStatus, boxes: list[Annotation]) -> ImageRecord:
    record = _rec(name, status)
    record.proposals = boxes
    if status is ReviewStatus.AUTO_ACCEPTED:
        record.annotations = list(boxes)
    return record


def test_tidy_cleans_stored_proposals_and_sends_bad_auto_accepts_back_to_review() -> None:
    clean = _stored("clean", ReviewStatus.AUTO_ACCEPTED, [_truck(), _ai(0.9)])
    polluted = _stored("polluted", ReviewStatus.AUTO_ACCEPTED, [_truck(), _ai(0.9), _kerb()])
    no_plate = _stored("noplate", ReviewStatus.AUTO_ACCEPTED, [_truck(), _kerb()])
    queued = _stored("queued", ReviewStatus.PROPOSED, [_truck(), _ai(0.9), _kerb(0.3)])
    repo, _ = _repo_with(clean, polluted, no_plate, queued)

    report = tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0)

    assert (report.checked, report.changed, report.demoted, report.promoted) == (4, 3, 1, 1)
    assert repo.get("clean") == clean  # nothing to fix, nothing rewritten
    fixed = repo.get("polluted")
    assert fixed is not None
    assert fixed.annotations == [_truck(), _ai(0.9)]
    assert fixed.status is ReviewStatus.AUTO_ACCEPTED
    demoted = repo.get("noplate")
    assert demoted is not None
    assert (demoted.status, demoted.annotations, demoted.proposals) == (
        ReviewStatus.PROPOSED,
        [],
        [_truck()],
    )
    promoted = repo.get("queued")
    assert promoted is not None
    assert promoted.status is ReviewStatus.AUTO_ACCEPTED  # the only blemish was removed


def test_tidy_never_touches_what_a_person_decided() -> None:
    reviewed = _stored("r", ReviewStatus.REVIEWED, [_truck(), _kerb()])
    reviewed.annotations = [_kerb()]  # the person's choice, even if odd
    unusable = _stored("u", ReviewStatus.UNUSABLE, [_kerb()])
    repo, _ = _repo_with(reviewed, unusable)
    report = tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0)
    assert (report.checked, report.changed) == (0, 0)
    assert repo.get("r") == reviewed
    assert repo.get("u") == unusable


def _rear_proposal(name: str) -> ImageRecord:
    record = _stored(name, ReviewStatus.PROPOSED, [])
    record.background = True
    record.proposals = [
        Annotation(class_id=REAR_SIDE, box=Box(cx=0.5, cy=0.5, w=0.4, h=0.3), origin="ai")
    ]
    return record


def test_tidy_leaves_a_rear_proposal_for_a_person_instead_of_rejecting_it() -> None:
    # Regression: it has no truck front, so tidy marked it unusable and dropped the box.
    rear = _rear_proposal("rear")
    repo, _ = _repo_with(rear)
    report = tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0)
    assert (report.checked, report.changed) == (0, 0)
    assert repo.get("rear") == rear


def test_prelabel_does_not_redo_a_rear_proposal() -> None:
    rear = _rear_proposal("rear")
    repo, store = _repo_with(rear)
    detector = StubDetector({"gs://b/rear.jpg": [_truck()]})
    prelabel(repo, store, detector, redo_proposed=True)
    assert detector.seen == []
    assert repo.get("rear") == rear


def test_tidy_without_an_auto_accept_threshold_only_cleans() -> None:
    clean = _stored("clean", ReviewStatus.AUTO_ACCEPTED, [_truck(), _ai(0.9)])
    repo, _ = _repo_with(clean)
    report = tidy(repo, auto_accept_min_confidence=None, audit_fraction=0.0)
    assert report.demoted == 1  # nothing is trusted unless a threshold says so


def test_tidy_twice_changes_nothing_the_second_time() -> None:
    polluted = _stored("p", ReviewStatus.AUTO_ACCEPTED, [_truck(), _ai(0.9), _kerb()])
    repo, _ = _repo_with(polluted)
    tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0)
    assert tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0).changed == 0


def test_an_image_where_no_vehicle_front_is_found_is_rejected_outright() -> None:
    repo, store = _repo_with(_rec("a"))
    report = prelabel(
        repo, store, StubDetector({"gs://b/a.jpg": [_ai(0.99)]}), auto_accept_min_confidence=0.5
    )
    record = repo.get("a")
    assert record is not None
    assert (report.rejected, report.proposed, report.auto_accepted) == (1, 0, 0)
    assert record.status is ReviewStatus.UNUSABLE
    assert record.annotations == []
    assert record.proposals == [_ai(0.99)]  # kept, so a person can see what the AI found


def test_an_image_with_no_boxes_at_all_is_rejected_too() -> None:
    repo, store = _repo_with(_rec("a"))
    report = prelabel(repo, store, StubDetector({}))
    assert report.rejected == 1


def test_tidy_rejects_stored_images_without_a_vehicle_front() -> None:
    lonely = _stored("lonely", ReviewStatus.PROPOSED, [_ai(0.9)])
    accepted_without_truck = _stored("acc", ReviewStatus.AUTO_ACCEPTED, [_ai(0.9)])
    repo, _ = _repo_with(lonely, accepted_without_truck)
    report = tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0)
    assert (report.rejected, report.demoted) == (2, 1)
    for name in ("lonely", "acc"):
        record = repo.get(name)
        assert record is not None
        assert (record.status, record.annotations) == (ReviewStatus.UNUSABLE, [])


def test_with_two_vehicles_only_the_nearest_one_is_proposed() -> None:
    repo, store = _repo_with(_rec("a"))
    far = Annotation(
        class_id=1, box=Box(cx=0.06, cy=0.3, w=0.1, h=0.1), confidence=0.96, origin="ai"
    )
    far_plate = Annotation(
        class_id=0, box=Box(cx=0.06, cy=0.34, w=0.03, h=0.02), confidence=0.9, origin="ai"
    )
    prelabel(repo, store, StubDetector({"gs://b/a.jpg": [far, far_plate, _truck(), _ai(0.9)]}))
    record = repo.get("a")
    assert record is not None
    assert record.proposals == [_truck(), _ai(0.9)]


def test_tidy_drops_the_far_vehicle_from_stored_images() -> None:
    far = Annotation(
        class_id=1, box=Box(cx=0.1, cy=0.3, w=0.08, h=0.08), confidence=0.9, origin="ai"
    )
    stored = _stored("two", ReviewStatus.AUTO_ACCEPTED, [far, _truck(), _ai(0.9)])
    repo, _ = _repo_with(stored)
    tidy(repo, auto_accept_min_confidence=0.7, audit_fraction=0.0)
    record = repo.get("two")
    assert record is not None
    assert (record.status, record.annotations) == (ReviewStatus.AUTO_ACCEPTED, [_truck(), _ai(0.9)])


def test_a_vehicle_too_far_away_to_read_is_rejected() -> None:
    repo, store = _repo_with(_rec("a"))
    tiny = Annotation(
        class_id=1, box=Box(cx=0.5, cy=0.4, w=0.1, h=0.1), confidence=0.97, origin="ai"
    )
    prelabel(repo, store, StubDetector({"gs://b/a.jpg": [tiny]}))
    record = repo.get("a")
    assert record is not None
    assert record.status is ReviewStatus.UNUSABLE
