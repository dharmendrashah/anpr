"""Build the hub from its environment. Covered by the real deployment, not unit tests."""

from __future__ import annotations

import importlib
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from anpr_core.auto_train import AutoTrainRule
from anpr_core.jobs import JobRecord
from anpr_gcp.clients import (
    create_agent_record_repository,
    create_camera_control_repository,
    create_command_repository,
    create_edge_repositories,
    create_object_store,
    create_release_repository,
    create_repositories,
    create_software_version_repository,
    create_update_target_repository,
    create_url_signer,
)
from anpr_gcp.compute import VmLauncher, vm_exists
from anpr_gcp.gemini import DEFAULT_MODEL, GeminiProposer
from anpr_gcp.launch import WorkerConfig, launch_with_fallback, vm_name_for, worker_for
from anpr_hub.agent_api import AgentService
from anpr_hub.api import Hub, HubDeps
from anpr_hub.cached_events import wrap_events
from anpr_hub.cached_records import wrap_records
from anpr_hub.cached_signer import CachedUrlSigner
from anpr_hub.camera_api import CameraService
from anpr_hub.command_api import CommandService
from anpr_hub.edge_api import EdgeService
from anpr_hub.releases_api import ReleaseService
from anpr_hub.signing import RsaSigner
from anpr_hub.software_api import SoftwareService
from anpr_hub.video_api import VideoService
from anpr_hub.web import create_app, make_handler
from flask import Request as FlaskRequest
from flask import Response as FlaskResponse

_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
RECORD_CACHE_SECONDS = 10  # lists and counts may be this far behind another writer
AUTO_TRAIN_MIN = 100  # checked pictures that start a run by itself; 0 switches it off
AUTO_TRAIN_COOLDOWN_HOURS = 24
LINK_CACHE_SECONDS = 15 * 60  # image links last 30 minutes, so a reused one has 15 left


def create_handler_from_environment() -> Callable[[FlaskRequest], FlaskResponse]:
    # Without this, Functions Framework drops our warnings and nothing reaches Cloud Logging.
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", force=True
    )
    project = os.environ["ANPR_PROJECT"]
    database = os.environ.get("ANPR_DATABASE", "anpr-hub")
    bucket = os.environ.get("ANPR_BUCKET", f"anpr-hub-{project}")
    worker = WorkerConfig(
        project=project, database=database, bucket=bucket, release=os.environ["ANPR_RELEASE"]
    )

    signing_key = os.environ.get("ANPR_COMMAND_SIGNING_KEY", "").strip()
    command_signer = RsaSigner(signing_key) if signing_key else None  # no key: commands go unsigned

    auth = importlib.import_module("google.auth")
    transport = importlib.import_module("google.auth.transport.requests")
    credentials, _ = auth.default(scopes=[_SCOPE])
    refresher = transport.Request()

    def access_token() -> str:
        if not credentials.valid:
            credentials.refresh(refresher)
        return str(credentials.token)

    launcher = VmLauncher(transport.AuthorizedSession(credentials))
    store_records, models, jobs = create_repositories(project, database)
    records, fresh_records = wrap_records(
        store_records, RECORD_CACHE_SECONDS, time.monotonic, store_records.changed_since
    )
    account = os.environ.get("ANPR_SERVICE_ACCOUNT") or str(credentials.service_account_email)

    session = transport.AuthorizedSession(credentials)

    def worker_vm_exists(job: JobRecord) -> bool:
        return vm_exists(session, project, worker.zones, vm_name_for(job.id))

    def launch(job: JobRecord) -> str:
        return launch_with_fallback(launcher, job.id, worker_for(job.kind, worker))

    signer = create_url_signer(project, account, access_token)
    links = CachedUrlSigner(signer, LINK_CACHE_SECONDS, time.monotonic)
    devices, store_events = create_edge_repositories(project, database)
    events = wrap_events(
        store_events, store_events.changed_since, RECORD_CACHE_SECONDS, time.monotonic
    )
    releases = create_release_repository(project, database)
    store = create_object_store(project)
    controls = create_camera_control_repository(project, database)
    agents = create_agent_record_repository(project, database)
    versions = create_software_version_repository(project, database)
    targets = create_update_target_repository(project, database)
    commands = create_command_repository(project, database)
    clock = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    auto_train = AutoTrainRule(
        min_waiting=int(os.environ.get("ANPR_AUTO_TRAIN_MIN", AUTO_TRAIN_MIN)),
        cooldown=timedelta(
            hours=float(os.environ.get("ANPR_AUTO_TRAIN_COOLDOWN_HOURS", AUTO_TRAIN_COOLDOWN_HOURS))
        ),
    )
    edge = EdgeService(
        devices=devices,
        events=events,
        store=store,
        upload_signer=signer,
        url_signer=links,
        bucket=bucket,
        clock=clock,
        releases=releases,
        records=records,
        jobs=jobs,
        proposer=GeminiProposer(session, project, os.environ.get("ANPR_VLM_MODEL", DEFAULT_MODEL)),
        auto_train_min=auto_train.min_waiting or None,
    )
    release_service = ReleaseService(
        releases=releases,
        models=models,
        store=store,
        download_signer=signer,
        clock=clock,
        device_ids=lambda: {device.id for device in devices.list()},
    )
    hub = Hub(
        HubDeps(
            records=records,
            fresh_records=fresh_records,
            models=models,
            jobs=jobs,
            signer=links,
            launch=launch,
            vm_exists=worker_vm_exists,
            clock=clock,
            new_id=lambda: uuid.uuid4().hex[:12],
            token=os.environ["ANPR_API_TOKEN"],
            edge=edge,
            auto_train=auto_train,
            auto_promote=os.environ.get("ANPR_AUTO_PROMOTE", "0") == "1",
            releases=release_service,
            agent=AgentService(
                devices=devices,
                agents=agents,
                clock=clock,
                events=events,
                versions=versions,
                targets=targets,
                commands=commands,
            ),
            command_service=CommandService(
                devices=devices,
                commands=commands,
                agents=agents,
                clock=clock,
                new_id=lambda: uuid.uuid4().hex[:12],
                signer=command_signer,
            ),
            software=SoftwareService(
                devices=devices, versions=versions, targets=targets, agents=agents, clock=clock
            ),
            cameras=CameraService(
                devices=devices,
                controls=controls,
                clock=clock,
                upload_signer=signer,
                url_signer=links,
                bucket=bucket,
            ),
            video=VideoService(
                devices=devices,
                store=store,
                ranges=store,
                signer=signer,
                root=os.environ.get("ANPR_VIDEO_ROOT", "gs://tmsvideo/recordings/sohar"),
            ),
        )
    )
    # Read the records and the last week of captures now, so the first person to open a page
    # does not wait for it. If the read fails, the thread ends and the first request reads again.
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    threading.Thread(
        target=lambda: (records.list(), events.list_between(week_ago, None)), daemon=True
    ).start()
    static = Path(os.environ.get("ANPR_STATIC_DIR", Path(__file__).parent / "static"))
    return make_handler(create_app(hub, static if static.is_dir() else None))
