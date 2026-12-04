import pytest
from anpr_core.contracts import check_object_store
from anpr_gcp.gcs import TIMEOUT_SECONDS, GcsObjectStore, split_uri
from fakes import FakeStorageClient, ForbiddenError


def test_the_adapter_meets_the_object_store_contract() -> None:
    check_object_store(GcsObjectStore(FakeStorageClient()), "gs://hub/contract-test/")


def test_uris_are_split_into_bucket_and_name() -> None:
    assert split_uri("gs://hub/images/a.jpg") == ("hub", "images/a.jpg")
    assert split_uri("gs://hub") == ("hub", "")


@pytest.mark.parametrize("uri", ["http://hub/a", "hub/a.jpg", "gs:///a.jpg", ""])
def test_bad_uris_are_rejected(uri: str) -> None:
    with pytest.raises(ValueError, match=r"gs://|bucket"):
        split_uri(uri)


def test_every_call_has_a_timeout() -> None:
    client = FakeStorageClient()
    store = GcsObjectStore(client)
    store.write_bytes("gs://hub/a.jpg", b"x")
    store.read_bytes("gs://hub/a.jpg")
    store.list_uris("gs://hub/")
    assert client.timeouts == [TIMEOUT_SECONDS] * 3


def test_content_type_follows_the_file_extension() -> None:
    client = FakeStorageClient()
    store = GcsObjectStore(client)
    for name in ("a.jpg", "b.JPG", "c.json", "d.pt", "noextension"):
        store.write_bytes(f"gs://hub/{name}", b"x")
    types = client.bucket("hub").content_types
    assert types == {
        "a.jpg": "image/jpeg",
        "b.JPG": "image/jpeg",
        "c.json": "application/json",
        "d.pt": "application/octet-stream",
        "noextension": "application/octet-stream",
    }


def test_other_errors_are_not_hidden_as_missing_files() -> None:
    client = FakeStorageClient()
    client.forbidden = True
    with pytest.raises(ForbiddenError):
        GcsObjectStore(client).read_bytes("gs://hub/a.jpg")
