import pytest
from anpr_core.contracts import (
    check_agent_record_repository,
    check_camera_control_repository,
    check_command_repository,
    check_edge_device_repository,
    check_edge_event_repository,
    check_job_repository,
    check_model_repository,
    check_record_repository,
    check_release_repository,
    check_software_version_repository,
    check_update_target_repository,
)
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_gcp.firestore import (
    TIMEOUT_SECONDS,
    FirestoreAgentRecordRepository,
    FirestoreCameraControlRepository,
    FirestoreCommandRepository,
    FirestoreEdgeDeviceRepository,
    FirestoreEdgeEventRepository,
    FirestoreJobRepository,
    FirestoreModelRepository,
    FirestoreRecordRepository,
    FirestoreReleaseRepository,
    FirestoreSoftwareVersionRepository,
    FirestoreUpdateTargetRepository,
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


def test_edge_device_repository_meets_the_contract() -> None:
    check_edge_device_repository(FirestoreEdgeDeviceRepository(FakeFirestoreClient(), tuple_filter))


def test_camera_control_repository_meets_the_contract() -> None:
    check_camera_control_repository(
        FirestoreCameraControlRepository(FakeFirestoreClient(), tuple_filter)
    )


def test_agent_record_repository_meets_the_contract() -> None:
    check_agent_record_repository(
        FirestoreAgentRecordRepository(FakeFirestoreClient(), tuple_filter)
    )


def test_edge_event_repository_meets_the_contract() -> None:
    check_edge_event_repository(FirestoreEdgeEventRepository(FakeFirestoreClient(), tuple_filter))


def test_release_repository_meets_the_contract() -> None:
    check_release_repository(FirestoreReleaseRepository(FakeFirestoreClient(), tuple_filter))


def test_edge_records_live_in_their_own_collections_without_secrets_in_clear() -> None:
    client = FakeFirestoreClient()
    check_edge_device_repository(FirestoreEdgeDeviceRepository(client, tuple_filter))
    stored = client.data["edge_devices"]["a-gate"]
    assert stored["token_hash"] == "hash-a"
    assert "token" not in stored  # only the hash is ever written


def test_software_version_repository_meets_the_contract() -> None:
    check_software_version_repository(
        FirestoreSoftwareVersionRepository(FakeFirestoreClient(), tuple_filter)
    )


def test_update_target_repository_meets_the_contract() -> None:
    check_update_target_repository(
        FirestoreUpdateTargetRepository(FakeFirestoreClient(), tuple_filter)
    )


def test_command_repository_meets_the_contract() -> None:
    check_command_repository(FirestoreCommandRepository(FakeFirestoreClient(), tuple_filter))


def test_a_save_stamps_the_time_and_a_read_does_not_show_the_stamp() -> None:
    client = FakeFirestoreClient()
    repo = FirestoreRecordRepository(client, tuple_filter)
    repo.save(_image("a"))
    assert str(client.data["images"]["a"]["_updated"]).endswith("Z")
    assert repo.get("a") == _image("a")
    assert repo.list() == [_image("a")]


def test_changed_since_finds_only_records_saved_from_that_stamp() -> None:
    client = FakeFirestoreClient()
    repo = FirestoreRecordRepository(client, tuple_filter)
    for name in "abc":
        repo.save(_image(name))
    client.data["images"]["a"]["_updated"] = "2026-12-01T00:00:00.000000Z"
    client.data["images"]["b"]["_updated"] = "2026-12-02T00:00:00.000000Z"
    client.data["images"]["x"] = dict(client.data["images"]["c"])
    client.data["images"]["x"]["id"] = "x"
    del client.data["images"]["x"]["_updated"]  # saved before stamps existed
    assert [r.id for r in repo.changed_since("2026-12-02T00:00:00.000000Z")] == ["b", "c"]
    assert repo.changed_since("2999-01-01T00:00:00.000000Z") == []


def test_changed_since_works_for_captures_too() -> None:
    client = FakeFirestoreClient()
    repo = FirestoreEdgeEventRepository(client, tuple_filter)
    check_edge_event_repository(repo)
    assert len(repo.changed_since("2000-01-01T00:00:00.000000Z")) == 4
    assert repo.changed_since("2999-01-01T00:00:00.000000Z") == []
