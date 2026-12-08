from datetime import timedelta

import pytest
from anpr_gcp.signing import LINK_LIFETIME, UPLOAD_LIFETIME, GcsUrlSigner


class FakeBlob:
    def __init__(self, bucket: str, name: str, calls: list[dict[str, object]]) -> None:
        self._id, self._calls = (bucket, name), calls

    def generate_signed_url(
        self,
        *,
        version: str,
        expiration: timedelta,
        method: str,
        service_account_email: str,
        access_token: str,
        content_type: str | None = None,
    ) -> str:
        self._calls.append(
            {
                "version": version,
                "expiration": expiration,
                "method": method,
                "email": service_account_email,
                "token": access_token,
                "content_type": content_type,
            }
        )
        return f"https://storage.example/{self._id[0]}/{self._id[1]}?sig=1"


class FakeBucket:
    def __init__(self, name: str, calls: list[dict[str, object]]) -> None:
        self._name, self._calls = name, calls

    def blob(self, blob_name: str) -> FakeBlob:
        return FakeBlob(self._name, blob_name, self._calls)


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def bucket(self, bucket_name: str) -> FakeBucket:
        return FakeBucket(bucket_name, self.calls)


def test_a_stored_file_gets_a_short_lived_read_only_link() -> None:
    client = FakeClient()
    signer = GcsUrlSigner(client, "api@p.iam.gserviceaccount.com", lambda: "tok")
    assert signer.sign("gs://hub/images/a.jpg") == "https://storage.example/hub/images/a.jpg?sig=1"
    assert client.calls == [
        {
            "version": "v4",
            "expiration": LINK_LIFETIME,
            "method": "GET",
            "email": "api@p.iam.gserviceaccount.com",
            "token": "tok",
            "content_type": None,
        }
    ]
    assert timedelta(hours=1) >= LINK_LIFETIME


def test_only_gcs_uris_can_be_signed() -> None:
    with pytest.raises(ValueError, match="gs://"):
        GcsUrlSigner(FakeClient(), "a@b", lambda: "t").sign("https://elsewhere/x.jpg")


def test_a_device_gets_a_short_lived_link_that_accepts_one_kind_of_file() -> None:
    client = FakeClient()
    signer = GcsUrlSigner(client, "api@p.iam.gserviceaccount.com", lambda: "tok")
    link = signer.sign_upload("gs://hub/images/edge/g1/x.jpg", "image/jpeg")
    assert link == "https://storage.example/hub/images/edge/g1/x.jpg?sig=1"
    [call] = client.calls
    assert (call["method"], call["content_type"]) == ("PUT", "image/jpeg")
    assert call["expiration"] == UPLOAD_LIFETIME
    assert timedelta(minutes=30) >= UPLOAD_LIFETIME


def test_reading_links_do_not_pin_a_content_type() -> None:
    client = FakeClient()
    GcsUrlSigner(client, "a@b", lambda: "t").sign("gs://hub/x.jpg")
    assert client.calls[0]["content_type"] is None


def test_only_gcs_uris_can_be_signed_for_upload() -> None:
    with pytest.raises(ValueError, match="gs://"):
        GcsUrlSigner(FakeClient(), "a@b", lambda: "t").sign_upload("https://x/y.jpg", "image/jpeg")
