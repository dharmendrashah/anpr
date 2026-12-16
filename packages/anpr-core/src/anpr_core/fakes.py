"""In-memory versions of the ports, for tests and local experiments."""

from __future__ import annotations

from datetime import datetime

from anpr_core.agent import AgentRecord
from anpr_core.camera_control import CameraControl
from anpr_core.capture_filter import captured_within, newest_first
from anpr_core.commands import Command
from anpr_core.edge import EdgeDevice, EdgeEvent, ProposedRead
from anpr_core.errors import TooManyEvents
from anpr_core.jobs import JobRecord
from anpr_core.models import ModelRecord
from anpr_core.ports import ProposalError
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.releases import Release, version_key
from anpr_core.software import SoftwareVersion, UpdateTarget


class MemoryObjectStore:
    def __init__(self, files: dict[str, bytes] | None = None) -> None:
        self.files: dict[str, bytes] = dict(files or {})
        self.cache_control: dict[str, str] = {}

    def read_bytes(self, uri: str) -> bytes:
        try:
            return self.files[uri]
        except KeyError as error:
            raise FileNotFoundError(uri) from error

    def write_bytes(self, uri: str, data: bytes) -> None:
        self.files[uri] = data

    def list_uris(self, prefix: str) -> list[str]:
        return sorted(uri for uri in self.files if uri.startswith(prefix))

    def read_range(self, uri: str, first: int, last: int) -> bytes:
        return self.read_bytes(uri)[first : last + 1]

    def set_cache_control(self, uri: str, value: str) -> None:
        if uri not in self.files:
            raise FileNotFoundError(uri)
        self.cache_control[uri] = value


class MemoryRecordRepository:
    def __init__(self) -> None:
        self._records: dict[str, ImageRecord] = {}

    def get(self, image_id: str) -> ImageRecord | None:
        record = self._records.get(image_id)
        return record.model_copy(deep=True) if record else None

    def list(self, status: ReviewStatus | None = None) -> list[ImageRecord]:
        records = [r for r in self._records.values() if status is None or r.status is status]
        return [r.model_copy(deep=True) for r in sorted(records, key=lambda r: r.id)]

    def save(self, record: ImageRecord) -> None:
        self._records[record.id] = record.model_copy(deep=True)


class MemoryModelRepository:
    def __init__(self) -> None:
        self._models: dict[str, ModelRecord] = {}

    def get(self, model_id: str) -> ModelRecord | None:
        return self._models.get(model_id)

    def list(self, task: str | None = None) -> list[ModelRecord]:
        found = [m for m in self._models.values() if task is None or m.task == task]
        return sorted(found, key=lambda m: m.created_at)

    def save(self, record: ModelRecord) -> None:
        self._models[record.id] = record


class MemoryJobRepository:
    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}

    def get(self, job_id: str) -> JobRecord | None:
        return self._jobs.get(job_id)

    def list(self) -> list[JobRecord]:
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def save(self, record: JobRecord) -> None:
        self._jobs[record.id] = record


class MemoryEdgeDeviceRepository:
    def __init__(self) -> None:
        self._devices: dict[str, EdgeDevice] = {}

    def get(self, device_id: str) -> EdgeDevice | None:
        return self._devices.get(device_id)

    def get_by_token_hash(self, token_hash: str) -> EdgeDevice | None:
        return next((d for d in self._devices.values() if d.token_hash == token_hash), None)

    def list(self) -> list[EdgeDevice]:
        return sorted(self._devices.values(), key=lambda d: d.id)

    def save(self, device: EdgeDevice) -> None:
        self._devices[device.id] = device


class MemoryAgentRecordRepository:
    def __init__(self) -> None:
        self._records: dict[str, AgentRecord] = {}

    def get(self, device_id: str) -> AgentRecord | None:
        return self._records.get(device_id)

    def list(self) -> list[AgentRecord]:
        return sorted(self._records.values(), key=lambda r: r.id)

    def save(self, record: AgentRecord) -> None:
        self._records[record.id] = record


class MemorySoftwareVersionRepository:
    def __init__(self) -> None:
        self._versions: dict[str, SoftwareVersion] = {}

    def get(self, version: str) -> SoftwareVersion | None:
        return self._versions.get(version)

    def list(self) -> list[SoftwareVersion]:
        return sorted(self._versions.values(), key=lambda v: version_key(v.version))

    def save(self, version: SoftwareVersion) -> None:
        self._versions[version.version] = version


class MemoryUpdateTargetRepository:
    def __init__(self) -> None:
        self._targets: dict[str, UpdateTarget] = {}

    def get(self, device_id: str) -> UpdateTarget | None:
        return self._targets.get(device_id)

    def list(self) -> list[UpdateTarget]:
        return sorted(self._targets.values(), key=lambda t: t.id)

    def save(self, target: UpdateTarget) -> None:
        self._targets[target.id] = target


class MemoryCommandRepository:
    def __init__(self) -> None:
        self._commands: dict[str, Command] = {}

    def get(self, command_id: str) -> Command | None:
        return self._commands.get(command_id)

    def list_for_device(self, device_id: str, limit: int) -> list[Command]:
        mine = [c for c in self._commands.values() if c.device_id == device_id]
        return sorted(mine, key=lambda c: (c.created_at, c.id), reverse=True)[:limit]

    def save(self, command: Command) -> None:
        self._commands[command.id] = command


class MemoryCameraControlRepository:
    def __init__(self) -> None:
        self._controls: dict[str, CameraControl] = {}

    def get(self, device_id: str, camera_id: str) -> CameraControl | None:
        return self._controls.get(f"{device_id}__{camera_id}")

    def list_for_device(self, device_id: str) -> list[CameraControl]:
        return [c for c in self.list() if c.device_id == device_id]

    def list(self) -> list[CameraControl]:
        return sorted(self._controls.values(), key=lambda c: c.id)

    def save(self, control: CameraControl) -> None:
        self._controls[control.id] = control


class MemoryEdgeEventRepository:
    def __init__(self) -> None:
        self._events: dict[str, EdgeEvent] = {}

    def get(self, event_id: str) -> EdgeEvent | None:
        return self._events.get(event_id)

    def save(self, event: EdgeEvent) -> None:
        self._events[event.id] = event

    def list_since(self, since: str) -> list[EdgeEvent]:
        found = [e for e in self._events.values() if e.captured_at >= since]
        return sorted(found, key=lambda e: (e.captured_at, e.id), reverse=True)

    def list_between(
        self, start: datetime | None, end: datetime | None, limit: int | None = None
    ) -> list[EdgeEvent]:
        found = [e for e in self._events.values() if captured_within(e, start, end)]
        if limit is not None and len(found) > limit:
            raise TooManyEvents(limit)
        return newest_first(found)


class MemoryReleaseRepository:
    def __init__(self) -> None:
        self._releases: dict[str, Release] = {}

    def get(self, version: str) -> Release | None:
        return self._releases.get(version)

    def list(self) -> list[Release]:
        return sorted(self._releases.values(), key=lambda r: version_key(r.version), reverse=True)

    def save(self, release: Release) -> None:
        self._releases[release.version] = release


class FakeUploadSigner:
    def sign_upload(self, uri: str, content_type: str) -> str:
        return f"https://upload.example/{uri.removeprefix('gs://')}?type={content_type}"


class FakeUrlSigner:
    def sign(self, uri: str) -> str:
        return f"https://signed.example/{uri.removeprefix('gs://')}"


class FakePlateProposer:
    """Answers with a fixed read, or fails on request. Remembers what it was asked."""

    def __init__(self, read: ProposedRead | None = None, *, fail: bool = False) -> None:
        self.model = "fake-vision"
        self.read = read or ProposedRead(digits="1871", letters="WA", readable=True, confidence=0.9)
        self.fail = fail
        self.asked: list[bytes] = []

    def propose(self, plate_png: bytes) -> ProposedRead:
        self.asked.append(plate_png)
        if self.fail:
            raise ProposalError("the vision model is not answering")
        return self.read
