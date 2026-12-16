"""Cloud Storage as an ObjectStore."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

TIMEOUT_SECONDS = 120.0
_SCHEME = "gs://"
_CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".json": "application/json"}


class _Blob(Protocol):
    @property
    def name(self) -> str: ...

    def download_as_bytes(
        self, *, start: int | None = None, end: int | None = None, timeout: float
    ) -> bytes: ...

    def upload_from_string(self, data: bytes, *, content_type: str, timeout: float) -> None: ...

    @property
    def cache_control(self) -> str | None: ...

    @cache_control.setter
    def cache_control(self, value: str | None) -> None: ...

    def patch(self, *, timeout: float) -> None: ...


class _Bucket(Protocol):
    def blob(self, blob_name: str) -> _Blob: ...


class StorageClient(Protocol):
    """The part of `google.cloud.storage.Client` this adapter uses."""

    def bucket(self, bucket_name: str) -> _Bucket: ...

    def list_blobs(
        self, bucket_or_name: str, *, prefix: str, timeout: float
    ) -> Iterable[_Blob]: ...


def split_uri(uri: str) -> tuple[str, str]:
    """`gs://bucket/path/to/file` becomes ("bucket", "path/to/file")."""
    if not uri.startswith(_SCHEME):
        raise ValueError(f"not a gs:// uri: {uri!r}")
    bucket, _, name = uri[len(_SCHEME) :].partition("/")
    if not bucket:
        raise ValueError(f"missing bucket in {uri!r}")
    return bucket, name


def _is_not_found(error: Exception) -> bool:
    # google.api_core.exceptions.NotFound carries the HTTP status in `code`
    return getattr(error, "code", None) == 404


class GcsObjectStore:
    def __init__(self, client: StorageClient) -> None:
        self._client = client

    def read_bytes(self, uri: str) -> bytes:
        bucket, name = split_uri(uri)
        try:
            return self._client.bucket(bucket).blob(name).download_as_bytes(timeout=TIMEOUT_SECONDS)
        except Exception as error:  # translate "not found", let everything else through
            if _is_not_found(error):
                raise FileNotFoundError(uri) from error
            raise

    def write_bytes(self, uri: str, data: bytes) -> None:
        bucket, name = split_uri(uri)
        suffix = name[name.rfind(".") :].lower() if "." in name else ""
        content_type = _CONTENT_TYPES.get(suffix, "application/octet-stream")
        self._client.bucket(bucket).blob(name).upload_from_string(
            data, content_type=content_type, timeout=TIMEOUT_SECONDS
        )

    def read_range(self, uri: str, first: int, last: int) -> bytes:
        bucket, name = split_uri(uri)
        try:
            blob = self._client.bucket(bucket).blob(name)
            return blob.download_as_bytes(start=first, end=last, timeout=TIMEOUT_SECONDS)
        except Exception as error:  # a range past the end is answered with 416
            if _is_not_found(error):
                raise FileNotFoundError(uri) from error
            if getattr(error, "code", None) == 416:
                return b""
            raise

    def set_cache_control(self, uri: str, value: str) -> None:
        bucket, name = split_uri(uri)
        blob = self._client.bucket(bucket).blob(name)
        blob.cache_control = value
        try:
            blob.patch(timeout=TIMEOUT_SECONDS)  # sends only this one field
        except Exception as error:  # translate "not found", let everything else through
            if _is_not_found(error):
                raise FileNotFoundError(uri) from error
            raise

    def list_uris(self, prefix: str) -> list[str]:
        bucket, name_prefix = split_uri(prefix)
        blobs = self._client.list_blobs(bucket, prefix=name_prefix, timeout=TIMEOUT_SECONDS)
        return sorted(f"{_SCHEME}{bucket}/{blob.name}" for blob in blobs)
