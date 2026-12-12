"""Releases: put together a bundle of models, release it, and offer it to the gate devices.

Anyone holding the dashboard token may release or withdraw (decided by the client). The safety is
in the rules instead: only *champion* models, the ones that passed the promotion gate, can be
bundled, a release must have a higher version than every earlier one, and a draft whose models
were replaced by a newer champion since can no longer be released.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from anpr_core.edge import EdgeDevice
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ports import ModelRepository, ObjectStore, ReleaseRepository, UrlSigner
from anpr_core.releases import (
    BUNDLE_TASKS,
    VERSION_PATTERN,
    OfferedModel,
    OfferResponse,
    Release,
    ReleasedModel,
    ReleaseOffer,
    ReleaseStatus,
    current_release,
    newest_version,
    release_for,
    version_key,
)
from anpr_hub.http import HttpError, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

logger = logging.getLogger(__name__)

_Route = tuple[str, re.Pattern[str], Callable[..., Response], str]
_ModelId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,80}$")]
_DeviceId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,80}$")]
PILOT_TASK = "truck_front"  # the only model a pilot may take as a candidate


class ReleaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=VERSION_PATTERN)
    notes: str = Field(default="", max_length=1000)
    models: dict[str, _ModelId]  # task -> model id; one for each of the bundle's tasks
    # One device id makes this a pilot for that gate: its front finder may then be a candidate
    # that passed the exam. Empty means every gate, and then every model must be a champion.
    pinned_to: list[_DeviceId] = Field(default_factory=list, max_length=1)


class ReleaseModelView(BaseModel):
    model_id: str
    sha256: str
    size_bytes: int
    status: ModelStatus | None  # None when the model record has gone


class ReleaseView(BaseModel):
    version: str
    notes: str
    status: ReleaseStatus
    created_at: str
    released_at: str | None
    withdrawn_at: str | None
    pinned_to: list[str]  # the pilot gate, or empty for the whole fleet
    is_current: bool  # the one the fleet is asked to run (a pilot is never it)
    models: dict[str, ReleaseModelView]


class ReleasePage(BaseModel):
    items: list[ReleaseView]


@dataclass(frozen=True)
class ReleaseService:
    releases: ReleaseRepository
    models: ModelRepository
    store: ObjectStore
    download_signer: UrlSigner
    clock: Callable[[], str]
    device_ids: Callable[[], set[str]] | None = None  # the known gates, to check a pilot's pin

    def routes(self) -> list[_Route]:
        version = r"(?P<version>[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4})"
        return [
            ("GET", re.compile(r"/api/releases"), self._list, "admin"),
            ("POST", re.compile(r"/api/releases"), self._create, "admin"),
            ("POST", re.compile(rf"/api/releases/{version}/release"), self._release, "admin"),
            ("POST", re.compile(rf"/api/releases/{version}/withdraw"), self._withdraw, "admin"),
            ("GET", re.compile(r"/api/edge/release"), self._offer, "device"),
        ]

    # --- dashboard ----------------------------------------------------------------------

    def _list(self, request: Request) -> Response:
        everything = self.releases.list()
        current = current_release(everything)
        page = ReleasePage(items=[self._view(r, current) for r in everything])
        return Response(200, page.model_dump(mode="json"))

    def _create(self, request: Request) -> Response:
        body = ReleaseCreate.model_validate(request.body)
        if set(body.models) != set(BUNDLE_TASKS):
            raise HttpError(422, f"give one model for each of {list(BUNDLE_TASKS)}")
        existing = self.releases.list()
        newest = newest_version(existing)
        if newest is not None and version_key(body.version) <= version_key(newest):
            raise HttpError(409, f"the version must be higher than the newest one ({newest})")
        self._check_pin(body.pinned_to)
        files: dict[str, ReleasedModel] = {}
        for task, model_id in body.models.items():
            record = self._usable(task, model_id, pilot=bool(body.pinned_to))
            files[task] = self._describe(record)
        release = Release(
            version=body.version,
            notes=body.notes,
            models=files,
            pinned_to=body.pinned_to,
            created_at=self.clock(),
        )
        self.releases.save(release)
        logger.info("release %s drafted", release.version)
        return Response(201, self._view(release, current_release(existing)).model_dump(mode="json"))

    def _release(self, request: Request, version: str) -> Response:
        release = self._get(version)
        if release.status is not ReleaseStatus.DRAFT:
            raise HttpError(409, f"release {version} is {release.status.value}, not a draft")
        for task, file in release.models.items():
            record = self._usable(task, file.model_id, pilot=bool(release.pinned_to))
            if record.weights_uri != file.weights_uri:
                raise HttpError(409, f"the weights of {file.model_id} have moved")
        released = release.model_copy(
            update={"status": ReleaseStatus.RELEASED, "released_at": self.clock()}
        )
        self.releases.save(released)
        logger.info("release %s released", version)
        return self._respond(released)

    def _withdraw(self, request: Request, version: str) -> Response:
        release = self._get(version)
        if release.status is ReleaseStatus.WITHDRAWN:
            raise HttpError(409, f"release {version} is already withdrawn")
        withdrawn = release.model_copy(
            update={"status": ReleaseStatus.WITHDRAWN, "withdrawn_at": self.clock()}
        )
        self.releases.save(withdrawn)
        logger.info("release %s withdrawn", version)
        return self._respond(withdrawn)

    # --- device -------------------------------------------------------------------------

    def _offer(self, request: Request, device: EdgeDevice) -> Response:
        current = release_for(self.releases.list(), device.id)
        if current is None:
            return Response(200, OfferResponse(release=None).model_dump(mode="json"))
        offer = ReleaseOffer(
            version=current.version,
            notes=current.notes,
            models={
                task: OfferedModel(
                    model_id=file.model_id,
                    sha256=file.sha256,
                    size_bytes=file.size_bytes,
                    url=self.download_signer.sign(file.weights_uri),
                )
                for task, file in current.models.items()
            },
        )
        return Response(200, OfferResponse(release=offer).model_dump(mode="json"))

    # --- helpers ------------------------------------------------------------------------

    def _get(self, version: str) -> Release:
        release = self.releases.get(version)
        if release is None:
            raise HttpError(404, f"unknown release {version!r}")
        return release

    def _check_pin(self, pinned_to: list[str]) -> None:
        """A pilot must name a gate the hub knows; a typo would pilot nowhere."""
        if not pinned_to:
            return
        if self.device_ids is None:
            raise HttpError(409, "the hub cannot list its gates, so it cannot check the pilot gate")
        unknown = [name for name in pinned_to if name not in self.device_ids()]
        if unknown:
            raise HttpError(409, f"{unknown[0]!r} is not a gate this hub knows")

    def _usable(self, task: str, model_id: str, *, pilot: bool) -> ModelRecord:
        """The model record if it may go in this release: a champion, or for a pilot's front
        finder a candidate whose exam score says it passed."""
        record = self.models.get(model_id)
        if record is None:
            raise HttpError(404, f"unknown model {model_id!r}")
        if record.task != task:
            raise HttpError(422, f"{model_id} is a {record.task} model, not a {task} model")
        if record.status is ModelStatus.CHAMPION:
            return record
        if pilot and task == PILOT_TASK and record.status is ModelStatus.CANDIDATE:
            if record.front_exam is None or not record.front_exam.passed:
                raise HttpError(
                    409, f"{model_id} has not passed the front exam, so it cannot pilot"
                )
            return record
        if record.status is ModelStatus.RETIRED:
            raise HttpError(
                409,
                f"{model_id} was replaced: only a chosen model can be released. "
                "Put it back in use on its model page, or use the chosen one.",
            )
        raise HttpError(
            409,
            f"{model_id} is a candidate: only a chosen model can be released. "
            "Promote it on its model page first.",
        )

    def _describe(self, record: ModelRecord) -> ReleasedModel:
        try:
            weights = self.store.read_bytes(record.weights_uri)
        except FileNotFoundError as error:
            raise HttpError(409, f"the weights of {record.id} are missing from storage") from error
        return ReleasedModel(
            model_id=record.id,
            weights_uri=record.weights_uri,
            sha256=hashlib.sha256(weights).hexdigest(),
            size_bytes=len(weights),
        )

    def _view(self, release: Release, current: Release | None) -> ReleaseView:
        models = {}
        for task, file in release.models.items():
            record = self.models.get(file.model_id)
            models[task] = ReleaseModelView(
                model_id=file.model_id,
                sha256=file.sha256,
                size_bytes=file.size_bytes,
                status=record.status if record else None,
            )
        return ReleaseView(
            version=release.version,
            notes=release.notes,
            status=release.status,
            created_at=release.created_at,
            released_at=release.released_at,
            withdrawn_at=release.withdrawn_at,
            pinned_to=release.pinned_to,
            is_current=not release.pinned_to
            and current is not None
            and current.version == release.version,
            models=models,
        )

    def _respond(self, release: Release) -> Response:
        current = current_release(self.releases.list())
        return Response(200, self._view(release, current).model_dump(mode="json"))
