import base64
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from anpr_gcp.signing import (
    LINK_LIFETIME,
    STABLE_LINK_LIFETIME,
    UPLOAD_LIFETIME,
    GcsUrlSigner,
)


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


def _stable_signer(client: FakeClient, now: datetime) -> GcsUrlSigner:
    return GcsUrlSigner(client, "api@p.iam.gserviceaccount.com", lambda: "tok", True, lambda: now)


def _fake_iam(monkeypatch: pytest.MonkeyPatch) -> None:
    def sign(message: str, token: str, email: str, universe: str | None = None) -> str:
        assert universe == "googleapis.com", f"signing host would be iamcredentials.{universe}"
        return base64.b64encode(f"{token}|{email}|{message}".encode()).decode()

    monkeypatch.setattr("google.cloud.storage._signing._sign_message", sign)


def test_a_stable_link_is_the_same_all_day_and_changes_the_next_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_iam(monkeypatch)
    client = FakeClient()
    uri = "gs://hub/images/edge/g1/a b.jpg"
    morning = _stable_signer(client, datetime(2026, 12, 16, 0, 0, 5, tzinfo=timezone.utc)).sign(uri)
    night = _stable_signer(client, datetime(2026, 12, 16, 23, 59, 59, tzinfo=timezone.utc)).sign(
        uri
    )
    tomorrow = _stable_signer(client, datetime(2026, 12, 17, 0, 0, 1, tzinfo=timezone.utc)).sign(
        uri
    )
    assert morning == night
    assert tomorrow != morning
    assert client.calls == []  # it did not go through the per-second signer


def test_a_stable_link_is_signed_from_midnight_for_two_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_iam(monkeypatch)
    now = datetime(2026, 12, 16, 15, 30, tzinfo=timezone.utc)
    link = urlparse(_stable_signer(FakeClient(), now).sign("gs://hub/images/edge/g1/a b.jpg"))
    query = parse_qs(link.query)
    assert link.netloc == "storage.googleapis.com"
    assert link.path == "/hub/images/edge/g1/a%20b.jpg"
    assert query["X-Goog-Date"] == ["20261216T000000Z"]
    assert query["X-Goog-Expires"] == [str(int(STABLE_LINK_LIFETIME.total_seconds()))]
    assert query["X-Goog-Credential"] == [
        "api@p.iam.gserviceaccount.com/20261216/auto/storage/goog4_request"
    ]


def test_a_stable_link_still_needs_a_gcs_uri() -> None:
    with pytest.raises(ValueError, match="gs://"):
        _stable_signer(FakeClient(), datetime.now(timezone.utc)).sign("https://x/y.jpg")
