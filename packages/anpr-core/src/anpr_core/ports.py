"""The small interfaces the rest of the code depends on. Cloud and ML libraries implement them."""

from __future__ import annotations

from typing import Protocol

from anpr_core.jobs import JobRecord
from anpr_core.labels import Annotation
from anpr_core.models import ModelRecord
from anpr_core.records import ImageRecord, ReviewStatus


class DetectionError(RuntimeError):
    """One image could not be analysed (unreadable file or model failure). The run can go on."""


class ObjectStore(Protocol):
    """Files addressed by URI (for example `gs://bucket/path`)."""

    def read_bytes(self, uri: str) -> bytes: ...

    def write_bytes(self, uri: str, data: bytes) -> None: ...

    def list_uris(self, prefix: str) -> list[str]: ...


class RecordRepository(Protocol):
    """Image records with their proposals and annotations."""

    def get(self, image_id: str) -> ImageRecord | None: ...

    def list(self, status: ReviewStatus | None = None) -> list[ImageRecord]: ...

    def save(self, record: ImageRecord) -> None: ...


class ModelRepository(Protocol):
    def get(self, model_id: str) -> ModelRecord | None: ...

    def list(self, task: str | None = None) -> list[ModelRecord]: ...

    def save(self, record: ModelRecord) -> None: ...


class JobRepository(Protocol):
    def get(self, job_id: str) -> JobRecord | None: ...

    def list(self) -> list[JobRecord]: ...

    def save(self, record: JobRecord) -> None: ...


class UrlSigner(Protocol):
    """Makes a short-lived link a browser can open to see one stored file."""

    def sign(self, uri: str) -> str: ...


class Detector(Protocol):
    """Finds objects in one image. Boxes use hub class ids and carry a confidence.

    Raises DetectionError when this image cannot be analysed.
    """

    def detect(self, image: bytes) -> list[Annotation]: ...
