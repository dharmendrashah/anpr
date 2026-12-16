"""Short-lived links to stored images, so the browser can show them without a public bucket."""

from __future__ import annotations

import importlib
import urllib.parse
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from anpr_gcp.gcs import split_uri

LINK_LIFETIME = timedelta(minutes=30)
# A stable link is signed as of midnight UTC and valid for two days from then, so at any time of
# the day it has between one and two days left.
STABLE_LINK_LIFETIME = timedelta(days=2)
UNIVERSE = "googleapis.com"  # the library builds the signing host from this; None gives a bad one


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
        stable: bool = False,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        """With `stable`, a file gets the same link all day, on every instance and after every
        restart, so the browser can keep the picture it downloaded. The link is a bearer link for
        one to two days instead of 30 minutes. Use it only for files that never change."""
        self._client = client
        self._email = service_account_email
        self._access_token = access_token
        self._stable = stable
        self._now = now

    def sign(self, uri: str) -> str:
        bucket, name = split_uri(uri)
        if self._stable:
            return self._sign_stable(bucket, name)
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

    def _sign_stable(self, bucket: str, name: str) -> str:
        midnight = (
            self._now().astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        )
        # The library's own signer, because the public one always signs as of the current second
        signing = importlib.import_module("google.cloud.storage._signing")
        link: str = signing.generate_signed_url_v4(
            None,
            f"/{bucket}/{urllib.parse.quote(name.encode('utf-8'), safe=b'/~')}",
            expiration=STABLE_LINK_LIFETIME,
            method="GET",
            service_account_email=self._email,
            access_token=self._access_token(),
            universe_domain=UNIVERSE,
            _request_timestamp=midnight.strftime("%Y%m%dT%H%M%SZ"),
        )
        return link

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
