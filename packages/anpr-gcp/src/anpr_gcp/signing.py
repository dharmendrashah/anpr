"""Short-lived links to stored images, so the browser can show them without a public bucket."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Protocol

from anpr_gcp.gcs import split_uri

LINK_LIFETIME = timedelta(minutes=30)


class _SignableBlob(Protocol):
    def generate_signed_url(
        self,
        *,
        version: str,
        expiration: timedelta,
        method: str,
        service_account_email: str,
        access_token: str,
        content_type: str | None = None,
    ) -> str: ...


class _Bucket(Protocol):
    def blob(self, blob_name: str) -> _SignableBlob: ...


class SigningClient(Protocol):
    def bucket(self, bucket_name: str) -> _Bucket: ...


UPLOAD_LIFETIME = timedelta(minutes=15)


class GcsUrlSigner:
    """Signs through the IAM API, so no private key file is needed (`UrlSigner` port)."""

    def __init__(
        self,
        client: SigningClient,
        service_account_email: str,
        access_token: Callable[[], str],
    ) -> None:
        self._client = client
        self._email = service_account_email
        self._access_token = access_token

    def sign(self, uri: str) -> str:
        bucket, name = split_uri(uri)
        return (
            self._client.bucket(bucket)
            .blob(name)
            .generate_signed_url(
                version="v4",
                expiration=LINK_LIFETIME,
                method="GET",
                service_account_email=self._email,
                access_token=self._access_token(),
            )
        )

    def sign_upload(self, uri: str, content_type: str) -> str:
        """A link that accepts one PUT of this exact content type, and nothing else."""
        bucket, name = split_uri(uri)
        return (
            self._client.bucket(bucket)
            .blob(name)
            .generate_signed_url(
                version="v4",
                expiration=UPLOAD_LIFETIME,
                method="PUT",
                service_account_email=self._email,
                access_token=self._access_token(),
                content_type=content_type,
            )
        )
