"""A hub with in-memory storage and a scripted launcher, shared by the hub tests."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from anpr_core.auto_train import AutoTrainRule
from anpr_core.fakes import (
    FakePlateProposer,
    FakeUploadSigner,
    FakeUrlSigner,
    MemoryAgentRecordRepository,
    MemoryCameraControlRepository,
    MemoryCommandRepository,
    MemoryEdgeDeviceRepository,
    MemoryEdgeEventRepository,
    MemoryJobRepository,
    MemoryModelRepository,
    MemoryObjectStore,
    MemoryRecordRepository,
    MemoryReleaseRepository,
    MemorySoftwareVersionRepository,
    MemoryUpdateTargetRepository,
)
from anpr_core.jobs import JobRecord
from anpr_core.ports import RecordRepository
from anpr_hub.agent_api import AgentService
from anpr_hub.api import Hub, HubDeps
from anpr_hub.cached_records import wrap_records
from anpr_hub.camera_api import CameraService
from anpr_hub.command_api import CommandService, Signer
from anpr_hub.edge_api import EdgeService
from anpr_hub.http import Request, Response
from anpr_hub.releases_api import ReleaseService
from anpr_hub.software_api import SoftwareService
from anpr_hub.video_api import VideoService

TOKEN = "t" * 24
NOW = "2026-12-04T20:00:00Z"
VIDEO_ROOT = "gs://tmsvideo/recordings/sohar"


@dataclass
class World:
    hub: Hub
    records: MemoryRecordRepository
    models: MemoryModelRepository
    jobs: MemoryJobRepository
    launched: list[str] = field(default_factory=list)
    launch_error: Exception | None = None
    now: str = NOW
    mono: float = 0.0  # the hub's monotonic clock, in seconds
    devices: MemoryEdgeDeviceRepository = field(default_factory=MemoryEdgeDeviceRepository)
    events: MemoryEdgeEventRepository = field(default_factory=MemoryEdgeEventRepository)
    store: MemoryObjectStore = field(default_factory=MemoryObjectStore)
    releases: MemoryReleaseRepository = field(default_factory=MemoryReleaseRepository)
    controls: MemoryCameraControlRepository = field(default_factory=MemoryCameraControlRepository)
    agents: MemoryAgentRecordRepository = field(default_factory=MemoryAgentRecordRepository)
    versions: MemorySoftwareVersionRepository = field(
        default_factory=MemorySoftwareVersionRepository
    )
    targets: MemoryUpdateTargetRepository = field(default_factory=MemoryUpdateTargetRepository)
    lost: set[str] = field(default_factory=set)  # jobs whose worker machine has disappeared
    check_error: Exception | None = None
    proposer: FakePlateProposer = field(default_factory=FakePlateProposer)
    cached: RecordRepository | None = None  # what the hub lists from; `records` is the raw store

    def call(
        self,
        method: str,
        path: str,
        body: object | None = None,
        *,
        query: dict[str, str] | None = None,
        token: str | None = TOKEN,
    ) -> Response:
        headers = {"authorization": f"Bearer {token}"} if token is not None else {}
        return self.hub.handle(Request(method, path, query or {}, body, headers))


def build_hub(
    token: str = TOKEN,
    *,
    with_proposer: bool = True,
    signer: Signer | None = None,
    cache_ttl: float = 0,
    cache_clock: Callable[[], float] = time.monotonic,
    auto_train: AutoTrainRule | None = None,
    auto_promote: bool = False,
) -> World:
    raw = MemoryRecordRepository()
    records, fresh_records = wrap_records(raw, cache_ttl, cache_clock)
    models, jobs = MemoryModelRepository(), MemoryJobRepository()
    state: dict[str, int] = {"n": 0}

    def new_id() -> str:
        state["n"] += 1
        return f"job{state['n']}"

    holder: dict[str, World] = {}

    def launch(job: JobRecord) -> str:
        current = holder["w"]
        if current.launch_error is not None:
            raise current.launch_error
        current.launched.append(job.id)
        return "g2-standard-4 in asia-south1-b"

    def vm_exists(job: JobRecord) -> bool:
        current = holder["w"]
        if current.check_error is not None:
            raise current.check_error
        return job.id not in current.lost

    devices = MemoryEdgeDeviceRepository()
    events = MemoryEdgeEventRepository()
    store = MemoryObjectStore()
    releases = MemoryReleaseRepository()
    controls = MemoryCameraControlRepository()
    agents = MemoryAgentRecordRepository()
    versions = MemorySoftwareVersionRepository()
    targets = MemoryUpdateTargetRepository()
    commands = MemoryCommandRepository()
    proposer = FakePlateProposer()
    edge = EdgeService(
        devices=devices,
        events=events,
        store=store,
        upload_signer=FakeUploadSigner(),
        url_signer=FakeUrlSigner(),
        bucket="hub",
        clock=lambda: holder["w"].now,
        releases=releases,
        records=records,
        jobs=jobs,
        proposer=proposer if with_proposer else None,
        auto_train_min=(auto_train.min_waiting or None) if auto_train else None,
        pictures=store,
    )
    release_service = ReleaseService(
        releases=releases,
        models=models,
        store=store,
        download_signer=FakeUrlSigner(),
        clock=lambda: holder["w"].now,
        device_ids=lambda: {device.id for device in devices.list()},
    )
    deps = HubDeps(
        records=records,
        fresh_records=fresh_records,
        models=models,
        jobs=jobs,
        signer=FakeUrlSigner(),
        launch=launch,
        vm_exists=vm_exists,
        clock=lambda: holder["w"].now,
        new_id=new_id,
        token=token,
        edge=edge,
        auto_train=auto_train,
        auto_promote=auto_promote,
        monotonic=lambda: holder["w"].mono,
        releases=release_service,
        agent=AgentService(
            devices=devices,
            agents=agents,
            clock=lambda: holder["w"].now,
            events=events,
            versions=versions,
            targets=targets,
            commands=commands,
        ),
        command_service=CommandService(
            devices=devices,
            commands=commands,
            agents=agents,
            clock=lambda: holder["w"].now,
            new_id=lambda: f"cmd{new_id()}",
            signer=signer,
        ),
        software=SoftwareService(
            devices=devices,
            versions=versions,
            targets=targets,
            agents=agents,
            clock=lambda: holder["w"].now,
        ),
        cameras=CameraService(
            devices=devices,
            controls=controls,
            clock=lambda: holder["w"].now,
            upload_signer=FakeUploadSigner(),
            url_signer=FakeUrlSigner(),
            bucket="hub",
        ),
        video=VideoService(
            devices=devices,
            store=store,
            ranges=store,
            signer=FakeUrlSigner(),
            root=VIDEO_ROOT,
        ),
    )
    created = World(
        Hub(deps),
        raw,
        models,
        jobs,
        devices=devices,
        events=events,
        store=store,
        releases=releases,
        controls=controls,
        agents=agents,
        versions=versions,
        targets=targets,
        proposer=proposer,
        cached=records,
    )
    holder["w"] = created
    return created
