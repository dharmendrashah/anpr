import pytest
from anpr_core.boxes import Box
from anpr_core.fakes import MemoryObjectStore, MemoryRecordRepository
from anpr_core.labels import Annotation
from anpr_core.ports import DetectionError
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_ml.prelabel import prelabel


def _ai(confidence: float) -> Annotation:
    return Annotation(
        class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1), confidence=confidence, origin="ai"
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
    detector = StubDetector({"gs://b/a.jpg": [_ai(0.8)]})
    report = prelabel(repo, store, detector)
    assert (report.proposed, report.auto_accepted, report.failed) == (1, 0, 0)
    record = repo.get("a")
    assert record is not None
    assert record.status is ReviewStatus.PROPOSED
    assert record.proposals == [_ai(0.8)]
    assert record.annotations == []  # nothing is trusted until a person reviews it


def test_confident_images_are_auto_accepted_when_asked() -> None:
    repo, store = _repo_with(_rec("a"), _rec("b"))
    detector = StubDetector({"gs://b/a.jpg": [_ai(0.97)], "gs://b/b.jpg": [_ai(0.6)]})
    report = prelabel(repo, store, detector, auto_accept_min_confidence=0.9)
    assert (report.auto_accepted, report.proposed) == (1, 1)
    accepted, unsure = repo.get("a"), repo.get("b")
    assert accepted is not None
    assert unsure is not None
    assert accepted.status is ReviewStatus.AUTO_ACCEPTED
    assert accepted.annotations == [_ai(0.97)]
    assert unsure.status is ReviewStatus.PROPOSED


def test_images_with_no_boxes_are_never_auto_accepted() -> None:
    repo, store = _repo_with(_rec("a"))
    prelabel(repo, store, StubDetector({}), auto_accept_min_confidence=0.9)
    record = repo.get("a")
    assert record is not None
    assert record.status is ReviewStatus.PROPOSED


def test_a_share_of_auto_accepted_images_is_flagged_for_audit() -> None:
    repo, store = _repo_with(*[_rec(f"i{n}") for n in range(40)])
    detector = StubDetector({f"gs://b/i{n}.jpg": [_ai(0.99)] for n in range(40)})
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
    detector = StubDetector({"gs://b/a.jpg": [_ai(0.7)]})
    assert prelabel(repo, store, detector).proposed == 0
    assert prelabel(repo, store, detector, redo_proposed=True).proposed == 1


def test_one_bad_image_does_not_stop_the_run() -> None:
    repo, store = _repo_with(_rec("a"), _rec("b"))
    detector = StubDetector({"gs://b/b.jpg": [_ai(0.8)]}, broken={"gs://b/a.jpg"})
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
    assert report.proposed == 2
    assert len(repo.list(ReviewStatus.NEW)) == 3
