"""Create real Google Cloud clients. The only module that imports the Google libraries."""

from __future__ import annotations

import importlib
from collections.abc import Callable

from anpr_gcp.firestore import (
    FieldFilterFactory,
    FirestoreAgentRecordRepository,
    FirestoreCameraControlRepository,
    FirestoreCommandRepository,
    FirestoreEdgeDeviceRepository,
    FirestoreEdgeEventRepository,
    FirestoreJobRepository,
    FirestoreModelRepository,
    FirestoreRecordRepository,
    FirestoreReleaseRepository,
    FirestoreSoftwareVersionRepository,
    FirestoreUpdateTargetRepository,
)
from anpr_gcp.gcs import GcsObjectStore
from anpr_gcp.signing import GcsUrlSigner


def create_object_store(project: str, credentials: object | None = None) -> GcsObjectStore:
    """`credentials` is optional; without it the machine's default credentials are used."""
    storage = importlib.import_module("google.cloud.storage")
    return GcsObjectStore(storage.Client(project=project, credentials=credentials))


def create_url_signer(
    project: str,
    service_account_email: str,
    access_token: Callable[[], str],
    stable: bool = False,
) -> GcsUrlSigner:
    storage = importlib.import_module("google.cloud.storage")
    return GcsUrlSigner(
        storage.Client(project=project), service_account_email, access_token, stable=stable
    )


def _field_filter() -> FieldFilterFactory:
    query = importlib.import_module("google.cloud.firestore_v1.base_query")

    def build(field: str, operator: str, value: str) -> object:
        return query.FieldFilter(field, operator, value)

    return build


def create_repositories(
    project: str, database: str, credentials: object | None = None
) -> tuple[FirestoreRecordRepository, FirestoreModelRepository, FirestoreJobRepository]:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    field_filter = _field_filter()
    return (
        FirestoreRecordRepository(client, field_filter),
        FirestoreModelRepository(client, field_filter),
        FirestoreJobRepository(client, field_filter),
    )


def create_release_repository(
    project: str, database: str, credentials: object | None = None
) -> FirestoreReleaseRepository:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    return FirestoreReleaseRepository(client, _field_filter())


def create_agent_record_repository(
    project: str, database: str, credentials: object | None = None
) -> FirestoreAgentRecordRepository:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    return FirestoreAgentRecordRepository(client, _field_filter())


def create_software_version_repository(
    project: str, database: str, credentials: object | None = None
) -> FirestoreSoftwareVersionRepository:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    return FirestoreSoftwareVersionRepository(client, _field_filter())


def create_update_target_repository(
    project: str, database: str, credentials: object | None = None
) -> FirestoreUpdateTargetRepository:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    return FirestoreUpdateTargetRepository(client, _field_filter())


def create_command_repository(
    project: str, database: str, credentials: object | None = None
) -> FirestoreCommandRepository:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    return FirestoreCommandRepository(client, _field_filter())


def create_camera_control_repository(
    project: str, database: str, credentials: object | None = None
) -> FirestoreCameraControlRepository:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    return FirestoreCameraControlRepository(client, _field_filter())


def create_edge_repositories(
    project: str, database: str, credentials: object | None = None
) -> tuple[FirestoreEdgeDeviceRepository, FirestoreEdgeEventRepository]:
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=project, database=database, credentials=credentials)
    field_filter = _field_filter()
    return (
        FirestoreEdgeDeviceRepository(client, field_filter),
        FirestoreEdgeEventRepository(client, field_filter),
    )
