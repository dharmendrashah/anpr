"""Firestore as the record, model and job repositories."""

from __future__ import annotations

import builtins
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Generic, Protocol, TypeVar

from anpr_core.agent import AgentRecord
from anpr_core.camera_control import CameraControl, control_id
from anpr_core.capture_filter import captured_within, newest_first, stored_bounds
from anpr_core.commands import Command
from anpr_core.edge import EdgeDevice, EdgeEvent
from anpr_core.errors import TooManyEvents
from anpr_core.jobs import JobRecord
from anpr_core.models import ModelRecord
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.releases import Release, version_key
from anpr_core.software import SoftwareVersion, UpdateTarget
from anpr_core.stamps import UPDATED_FIELD, stamp_now
from pydantic import BaseModel

TIMEOUT_SECONDS = 60.0

T = TypeVar("T", bound=BaseModel)

# Builds the filter object Firestore expects: (field, operator, value) -> filter.
FieldFilterFactory = Callable[[str, str, str], object]


class _Snapshot(Protocol):
    @property
    def exists(self) -> bool: ...

    def to_dict(self) -> dict[str, object] | None: ...


class _Document(Protocol):
    def get(self, *, timeout: float) -> _Snapshot: ...

    def set(self, document_data: Mapping[str, object], *, timeout: float) -> object: ...


class _Query(Protocol):
    def stream(self, *, timeout: float) -> Iterable[_Snapshot]: ...

    def where(self, *, filter: object) -> _Query: ...


class _Collection(_Query, Protocol):
    def document(self, document_id: str) -> _Document: ...


class FirestoreClient(Protocol):
    """The part of `google.cloud.firestore.Client` this adapter uses."""

    def collection(self, collection_path: str) -> _Collection: ...


def _without_stamp(data: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in data.items() if k != UPDATED_FIELD}


class _Documents(Generic[T]):
    """One collection holding one kind of record, stored as plain JSON."""

    def __init__(
        self,
        client: FirestoreClient,
        name: str,
        model: type[T],
        field_filter: FieldFilterFactory,
    ) -> None:
        self._collection = client.collection(name)
        self._model = model
        self._field_filter = field_filter

    def get(self, document_id: str) -> T | None:
        snapshot = self._collection.document(document_id).get(timeout=TIMEOUT_SECONDS)
        data = snapshot.to_dict() if snapshot.exists else None
        return self._model.model_validate(_without_stamp(data)) if data is not None else None

    def save(self, document_id: str, record: T) -> None:
        if not document_id or "/" in document_id:
            raise ValueError(f"invalid document id: {document_id!r}")
        document = {**record.model_dump(mode="json"), UPDATED_FIELD: stamp_now()}
        self._collection.document(document_id).set(document, timeout=TIMEOUT_SECONDS)

    def stream(
        self, field: str | None = None, value: str | None = None, operator: str = "=="
    ) -> list[T]:
        query: _Query = self._collection
        if field is not None and value is not None:
            query = self._collection.where(filter=self._field_filter(field, operator, value))
        return self._read(query)

    def stream_between(
        self, field: str, low: str | None, high: str | None, limit: int | None = None
    ) -> list[T]:
        """Records with `low` <= `field` < `high`. A bound left as None is open.

        Stops reading and raises `TooManyEvents` as soon as more than `limit` are found.
        """
        query: _Query = self._collection
        if low is not None:
            query = query.where(filter=self._field_filter(field, ">=", low))
        if high is not None:
            query = query.where(filter=self._field_filter(field, "<", high))
        return self._read(query, limit)

    def stream_changed(self, since: str) -> list[T]:
        """Records saved at or after `since` (a stamp). A record last saved before stamps existed
        is not found."""
        return self.stream(UPDATED_FIELD, since, ">=")

    def _read(self, query: _Query, limit: int | None = None) -> list[T]:
        records: list[T] = []
        for snapshot in query.stream(timeout=TIMEOUT_SECONDS):
            data = snapshot.to_dict()
            if data is not None:
                if limit is not None and len(records) >= limit:
                    raise TooManyEvents(limit)
                records.append(self._model.model_validate(_without_stamp(data)))
        return records


class FirestoreRecordRepository:
    def __init__(
        self, client: FirestoreClient, field_filter: FieldFilterFactory, name: str = "images"
    ) -> None:
        self._docs = _Documents(client, name, ImageRecord, field_filter)

    def get(self, image_id: str) -> ImageRecord | None:
        return self._docs.get(image_id)

    def list(self, status: ReviewStatus | None = None) -> list[ImageRecord]:
        found = self._docs.stream("status", status.value) if status else self._docs.stream()
        return sorted(found, key=lambda record: record.id)

    def save(self, record: ImageRecord) -> None:
        self._docs.save(record.id, record)

    def changed_since(self, since: str) -> builtins.list[ImageRecord]:
        return self._docs.stream_changed(since)


class FirestoreModelRepository:
    def __init__(
        self, client: FirestoreClient, field_filter: FieldFilterFactory, name: str = "models"
    ) -> None:
        self._docs = _Documents(client, name, ModelRecord, field_filter)

    def get(self, model_id: str) -> ModelRecord | None:
        return self._docs.get(model_id)

    def list(self, task: str | None = None) -> list[ModelRecord]:
        found = self._docs.stream("task", task) if task else self._docs.stream()
        return sorted(found, key=lambda model: model.created_at)

    def save(self, record: ModelRecord) -> None:
        self._docs.save(record.id, record)


class FirestoreJobRepository:
    def __init__(
        self, client: FirestoreClient, field_filter: FieldFilterFactory, name: str = "jobs"
    ) -> None:
        self._docs = _Documents(client, name, JobRecord, field_filter)

    def get(self, job_id: str) -> JobRecord | None:
        return self._docs.get(job_id)

    def list(self) -> list[JobRecord]:
        return sorted(self._docs.stream(), key=lambda job: job.created_at, reverse=True)

    def save(self, record: JobRecord) -> None:
        self._docs.save(record.id, record)


class FirestoreReleaseRepository:
    def __init__(
        self, client: FirestoreClient, field_filter: FieldFilterFactory, name: str = "releases"
    ) -> None:
        self._docs = _Documents(client, name, Release, field_filter)

    def get(self, version: str) -> Release | None:
        return self._docs.get(version)

    def list(self) -> list[Release]:
        return sorted(self._docs.stream(), key=lambda r: version_key(r.version), reverse=True)

    def save(self, release: Release) -> None:
        self._docs.save(release.version, release)


class FirestoreEdgeDeviceRepository:
    def __init__(
        self, client: FirestoreClient, field_filter: FieldFilterFactory, name: str = "edge_devices"
    ) -> None:
        self._docs = _Documents(client, name, EdgeDevice, field_filter)

    def get(self, device_id: str) -> EdgeDevice | None:
        return self._docs.get(device_id)

    def get_by_token_hash(self, token_hash: str) -> EdgeDevice | None:
        found = self._docs.stream("token_hash", token_hash)
        return found[0] if found else None

    def list(self) -> list[EdgeDevice]:
        return sorted(self._docs.stream(), key=lambda device: device.id)

    def save(self, device: EdgeDevice) -> None:
        self._docs.save(device.id, device)


class FirestoreAgentRecordRepository:
    def __init__(
        self,
        client: FirestoreClient,
        field_filter: FieldFilterFactory,
        name: str = "agent_reports",
    ) -> None:
        self._docs = _Documents(client, name, AgentRecord, field_filter)

    def get(self, device_id: str) -> AgentRecord | None:
        return self._docs.get(device_id)

    def list(self) -> list[AgentRecord]:
        return sorted(self._docs.stream(), key=lambda record: record.id)

    def save(self, record: AgentRecord) -> None:
        self._docs.save(record.id, record)


class FirestoreSoftwareVersionRepository:
    def __init__(
        self,
        client: FirestoreClient,
        field_filter: FieldFilterFactory,
        name: str = "software_versions",
    ) -> None:
        self._docs = _Documents(client, name, SoftwareVersion, field_filter)

    def get(self, version: str) -> SoftwareVersion | None:
        return self._docs.get(version)

    def list(self) -> list[SoftwareVersion]:
        return sorted(self._docs.stream(), key=lambda v: version_key(v.version))

    def save(self, version: SoftwareVersion) -> None:
        self._docs.save(version.version, version)


class FirestoreUpdateTargetRepository:
    def __init__(
        self,
        client: FirestoreClient,
        field_filter: FieldFilterFactory,
        name: str = "update_targets",
    ) -> None:
        self._docs = _Documents(client, name, UpdateTarget, field_filter)

    def get(self, device_id: str) -> UpdateTarget | None:
        return self._docs.get(device_id)

    def list(self) -> list[UpdateTarget]:
        return sorted(self._docs.stream(), key=lambda target: target.id)

    def save(self, target: UpdateTarget) -> None:
        self._docs.save(target.id, target)


class FirestoreCommandRepository:
    def __init__(
        self,
        client: FirestoreClient,
        field_filter: FieldFilterFactory,
        name: str = "device_commands",
    ) -> None:
        self._docs = _Documents(client, name, Command, field_filter)

    def get(self, command_id: str) -> Command | None:
        return self._docs.get(command_id)

    def list_for_device(self, device_id: str, limit: int) -> list[Command]:
        mine = self._docs.stream("device_id", device_id)
        return sorted(mine, key=lambda c: (c.created_at, c.id), reverse=True)[:limit]

    def save(self, command: Command) -> None:
        self._docs.save(command.id, command)


class FirestoreCameraControlRepository:
    def __init__(
        self,
        client: FirestoreClient,
        field_filter: FieldFilterFactory,
        name: str = "camera_control",
    ) -> None:
        self._docs = _Documents(client, name, CameraControl, field_filter)

    def get(self, device_id: str, camera_id: str) -> CameraControl | None:
        return self._docs.get(control_id(device_id, camera_id))

    def list_for_device(self, device_id: str) -> list[CameraControl]:
        found = self._docs.stream("device_id", device_id)
        return sorted(found, key=lambda control: control.id)

    def list(self) -> list[CameraControl]:
        return sorted(self._docs.stream(), key=lambda control: control.id)

    def save(self, control: CameraControl) -> None:
        self._docs.save(control.id, control)


class FirestoreEdgeEventRepository:
    def __init__(
        self, client: FirestoreClient, field_filter: FieldFilterFactory, name: str = "edge_events"
    ) -> None:
        self._docs = _Documents(client, name, EdgeEvent, field_filter)

    def get(self, event_id: str) -> EdgeEvent | None:
        return self._docs.get(event_id)

    def save(self, event: EdgeEvent) -> None:
        self._docs.save(event.id, event)

    def changed_since(self, since: str) -> list[EdgeEvent]:
        return self._docs.stream_changed(since)

    def list_since(self, since: str) -> list[EdgeEvent]:
        found = self._docs.stream("captured_at", since, ">=")
        return sorted(found, key=lambda event: (event.captured_at, event.id), reverse=True)

    def list_between(
        self, start: datetime | None, end: datetime | None, limit: int | None = None
    ) -> list[EdgeEvent]:
        low, high = stored_bounds(start, end)
        found = self._docs.stream_between("captured_at", low, high, limit)
        return newest_first(e for e in found if captured_within(e, start, end))
