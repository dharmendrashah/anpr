import pytest
from anpr_core.contracts import (
    check_job_repository,
    check_model_repository,
    check_record_repository,
)
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_gcp.firestore import (
    TIMEOUT_SECONDS,
    FirestoreJobRepository,
    FirestoreModelRepository,
    FirestoreRecordRepository,
)
from fakes import FakeFirestoreClient, tuple_filter


def test_record_repository_meets_the_contract() -> None:
    check_record_repository(FirestoreRecordRepository(FakeFirestoreClient(), tuple_filter))


def test_model_repository_meets_the_contract() -> None:
    check_model_repository(FirestoreModelRepository(FakeFirestoreClient(), tuple_filter))


def test_job_repository_meets_the_contract() -> None:
    check_job_repository(FirestoreJobRepository(FakeFirestoreClient(), tuple_filter))


def _image(image_id: str) -> ImageRecord:
    return ImageRecord(
        id=image_id,
        uri="gs://b/x.jpg",
        width=10,
        height=10,
        device="d",
        group="g",
    )


def test_records_are_stored_as_plain_json_in_their_collection() -> None:
    client = FakeFirestoreClient()
    FirestoreRecordRepository(client, tuple_filter).save(_image("a"))
    stored = client.data["images"]["a"]
    assert stored["status"] == "new"  # enums are stored as their values
    assert stored["annotations"] == []


def test_document_ids_with_slashes_are_rejected() -> None:
    with pytest.raises(ValueError, match="invalid document id"):
        FirestoreRecordRepository(FakeFirestoreClient(), tuple_filter).save(_image("a/b"))


def test_every_call_has_a_timeout() -> None:
    client = FakeFirestoreClient()
    repo = FirestoreRecordRepository(client, tuple_filter)
    repo.save(_image("a"))
    repo.get("a")
    repo.list()
    repo.list(ReviewStatus.NEW)
    assert client.timeouts == [TIMEOUT_SECONDS] * 4


def test_a_corrupt_document_fails_loudly_instead_of_being_ignored() -> None:
    client = FakeFirestoreClient()
    client.collection("images").document("bad").set({"id": "bad"}, timeout=1.0)
    with pytest.raises(ValueError, match="validation error"):
        FirestoreRecordRepository(client, tuple_filter).get("bad")
