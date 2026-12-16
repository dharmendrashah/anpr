"""The small interfaces the rest of the code depends on. Cloud and ML libraries implement them."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from anpr_core.agent import AgentRecord
from anpr_core.camera_control import CameraControl
from anpr_core.commands import Command
from anpr_core.edge import EdgeDevice, EdgeEvent, ProposedRead
from anpr_core.jobs import JobRecord
from anpr_core.labels import Annotation
from anpr_core.models import ModelRecord
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.releases import Release
from anpr_core.software import SoftwareVersion, UpdateTarget


class DetectionError(RuntimeError):
    """One image could not be analysed (unreadable file or model failure). The run can go on."""


class ProposalError(RuntimeError):
    """The vision model could not give an answer for this plate."""


class PlateProposer(Protocol):
    """A second pair of eyes on a plate picture. It suggests; a person decides."""

    model: str

    def propose(self, plate_png: bytes) -> ProposedRead: ...


class ObjectStore(Protocol):
    """Files addressed by URI (for example `gs://bucket/path`)."""

    def read_bytes(self, uri: str) -> bytes: ...

    def write_bytes(self, uri: str, data: bytes) -> None: ...

    def list_uris(self, prefix: str) -> list[str]: ...


class PictureCaching(Protocol):
    """Tells the browser how long it may keep a stored file it downloaded."""

    def set_cache_control(self, uri: str, value: str) -> None:
        """Raises `FileNotFoundError` when the file does not exist."""
        ...


class RangeReader(Protocol):
    """Part of a file, so a video's index can be read without fetching the whole video."""

    def read_range(self, uri: str, first: int, last: int) -> bytes:
        """Bytes first to last inclusive; fewer at the end of the file, none past it."""
        ...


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


class EdgeDeviceRepository(Protocol):
    def get(self, device_id: str) -> EdgeDevice | None: ...

    def get_by_token_hash(self, token_hash: str) -> EdgeDevice | None: ...

    def list(self) -> list[EdgeDevice]: ...

    def save(self, device: EdgeDevice) -> None: ...


class AgentRecordRepository(Protocol):
    """The latest report of each device agent. Kept apart from the device so the two never race."""

    def get(self, device_id: str) -> AgentRecord | None: ...

    def list(self) -> list[AgentRecord]: ...

    def save(self, record: AgentRecord) -> None: ...


class SoftwareVersionRepository(Protocol):
    def get(self, version: str) -> SoftwareVersion | None: ...

    def list(self) -> list[SoftwareVersion]: ...

    def save(self, version: SoftwareVersion) -> None: ...


class UpdateTargetRepository(Protocol):
    """What each gate is asked to run. Kept apart from the device, whose heartbeat rewrites it."""

    def get(self, device_id: str) -> UpdateTarget | None: ...

    def list(self) -> list[UpdateTarget]: ...

    def save(self, target: UpdateTarget) -> None: ...


class CommandRepository(Protocol):
    def get(self, command_id: str) -> Command | None: ...

    def list_for_device(self, device_id: str, limit: int) -> list[Command]:
        """The device's newest commands first."""
        ...

    def save(self, command: Command) -> None: ...


class CameraControlRepository(Protocol):
    def get(self, device_id: str, camera_id: str) -> CameraControl | None: ...

    def list_for_device(self, device_id: str) -> list[CameraControl]: ...

    def list(self) -> list[CameraControl]: ...

    def save(self, control: CameraControl) -> None: ...


class EdgeEventRepository(Protocol):
    def get(self, event_id: str) -> EdgeEvent | None: ...

    def save(self, event: EdgeEvent) -> None: ...

    def list_since(self, since: str) -> list[EdgeEvent]:
        """Events captured at or after `since` (ISO 8601), newest first."""
        ...

    def list_between(
        self, start: datetime | None, end: datetime | None, limit: int | None = None
    ) -> list[EdgeEvent]:
        """Events captured in `[start, end)`, newest first. A bound left as None is open.

        Raises `TooManyEvents` when `limit` is set and more events than that are in the window.
        """
        ...


class ReleaseRepository(Protocol):
    def get(self, version: str) -> Release | None: ...

    def list(self) -> list[Release]: ...

    def save(self, release: Release) -> None: ...


class UploadSigner(Protocol):
    """Makes a short-lived link a device can send one file to."""

    def sign_upload(self, uri: str, content_type: str) -> str: ...


class UrlSigner(Protocol):
    """Makes a short-lived link a browser can open to see one stored file."""

    def sign(self, uri: str) -> str: ...


class Detector(Protocol):
    """Finds objects in one image. Boxes use hub class ids and carry a confidence.

    Raises DetectionError when this image cannot be analysed.
    """

    def detect(self, image: bytes) -> list[Annotation]: ...
