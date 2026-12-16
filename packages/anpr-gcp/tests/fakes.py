"""Fake Google clients, shaped like the parts of the real clients the adapters use."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import NamedTuple


class NotFoundError(Exception):
    """Looks like google.api_core.exceptions.NotFound."""

    code = 404


class ForbiddenError(Exception):
    code = 403


class RangeNotSatisfiableError(Exception):
    code = 416


class FakeBlob:
    def __init__(self, bucket: FakeBucket, name: str) -> None:
        self._bucket = bucket
        self._name = name
        self.cache_control: str | None = None

    @property
    def name(self) -> str:
        return self._name

    def patch(self, *, timeout: float) -> None:
        self._bucket.client.timeouts.append(timeout)
        if self._name not in self._bucket.objects:
            raise NotFoundError(self._name)
        if self._bucket.client.forbidden:
            raise ForbiddenError("no access")
        self._bucket.cache_controls[self._name] = self.cache_control or ""

    def download_as_bytes(
        self, *, start: int | None = None, end: int | None = None, timeout: float
    ) -> bytes:
        self._bucket.client.timeouts.append(timeout)
        if self._bucket.client.forbidden:
            raise ForbiddenError("no access")
        try:
            data = self._bucket.objects[self._name]
        except KeyError as error:
            raise NotFoundError(self._name) from error
        if start is None:
            return data
        if start >= len(data):
            raise RangeNotSatisfiableError(self._name)  # as the real service answers
        return data[start : None if end is None else end + 1]

    def upload_from_string(self, data: bytes, *, content_type: str, timeout: float) -> None:
        self._bucket.client.timeouts.append(timeout)
        self._bucket.objects[self._name] = data
        self._bucket.content_types[self._name] = content_type


class FakeBucket:
    def __init__(self, client: FakeStorageClient) -> None:
        self.client = client
        self.objects: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        self.cache_controls: dict[str, str] = {}

    def blob(self, blob_name: str) -> FakeBlob:
        return FakeBlob(self, blob_name)


class FakeStorageClient:
    def __init__(self) -> None:
        self.buckets: dict[str, FakeBucket] = {}
        self.timeouts: list[float] = []
        self.forbidden = False

    def bucket(self, bucket_name: str) -> FakeBucket:
        return self.buckets.setdefault(bucket_name, FakeBucket(self))

    def list_blobs(self, bucket_or_name: str, *, prefix: str, timeout: float) -> Iterable[FakeBlob]:
        self.timeouts.append(timeout)
        bucket = self.bucket(bucket_or_name)
        return [bucket.blob(n) for n in sorted(bucket.objects) if n.startswith(prefix)]


class FakeSnapshot:
    def __init__(self, data: dict[str, object] | None) -> None:
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict[str, object] | None:
        return dict(self._data) if self._data is not None else None


class FakeQuery:
    def __init__(self, docs: dict[str, dict[str, object]], timeouts: list[float]) -> None:
        self._docs, self._timeouts = docs, timeouts

    def stream(self, *, timeout: float) -> Iterable[FakeSnapshot]:
        self._timeouts.append(timeout)
        return [FakeSnapshot(data) for data in self._docs.values()]

    def where(self, *, filter: object) -> FakeQuery:
        assert isinstance(filter, FakeFilter)
        assert filter.operator in ("==", ">=", "<", "<=")
        compare: dict[str, Callable[[object], bool]] = {
            "==": lambda have: have == filter.value,
            ">=": lambda have: str(have) >= filter.value,
            "<": lambda have: str(have) < filter.value,
            "<=": lambda have: str(have) <= filter.value,
        }
        kept = {
            k: d for k, d in self._docs.items() if compare[filter.operator](d.get(filter.field, ""))
        }
        return FakeQuery(kept, self._timeouts)


class FakeDocument:
    def __init__(self, docs: dict[str, dict[str, object]], key: str, timeouts: list[float]) -> None:
        self._docs, self._key, self._timeouts = docs, key, timeouts

    def get(self, *, timeout: float) -> FakeSnapshot:
        self._timeouts.append(timeout)
        return FakeSnapshot(self._docs.get(self._key))

    def set(self, document_data: Mapping[str, object], *, timeout: float) -> object:
        self._timeouts.append(timeout)
        self._docs[self._key] = dict(document_data)
        return object()


class FakeCollection(FakeQuery):
    def document(self, document_id: str) -> FakeDocument:
        return FakeDocument(self._docs, document_id, self._timeouts)


class FakeFilter(NamedTuple):
    field: str
    operator: str
    value: str


class FakeFirestoreClient:
    def __init__(self) -> None:
        self.data: dict[str, dict[str, dict[str, object]]] = {}
        self.timeouts: list[float] = []

    def collection(self, collection_path: str) -> FakeCollection:
        return FakeCollection(self.data.setdefault(collection_path, {}), self.timeouts)


def tuple_filter(field: str, operator: str, value: str) -> object:
    return FakeFilter(field, operator, value)
