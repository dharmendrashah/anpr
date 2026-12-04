"""Run the contracts against the real services. Skipped unless ANPR_CLOUD_TESTS=1.

    ANPR_CLOUD_TESTS=1 ANPR_GCP_TOKEN=$(gcloud auth print-access-token) uv run pytest -m cloud

Writes only under `test-<random>/` in the hub bucket and into `test-` collections of the
`anpr-hub` database, and removes everything it created.
"""

import importlib
import os
import uuid

import pytest
from anpr_core.contracts import (
    check_job_repository,
    check_model_repository,
    check_object_store,
    check_record_repository,
)
from anpr_gcp.clients import create_object_store, create_repositories
from anpr_gcp.firestore import (
    FirestoreJobRepository,
    FirestoreModelRepository,
    FirestoreRecordRepository,
)

pytestmark = [
    pytest.mark.cloud,
    pytest.mark.skipif(os.environ.get("ANPR_CLOUD_TESTS") != "1", reason="set ANPR_CLOUD_TESTS=1"),
]

PROJECT = "lh-jss"
DATABASE = "anpr-hub"
BUCKET = "anpr-hub-lh-jss"


def _credentials() -> object | None:
    token = os.environ.get("ANPR_GCP_TOKEN")
    if not token:
        return None
    module = importlib.import_module("google.oauth2.credentials")
    credentials: object = module.Credentials(token=token)
    return credentials


def test_object_store_contract_on_cloud_storage() -> None:
    store = create_object_store(PROJECT, _credentials())
    prefix = f"gs://{BUCKET}/test-{uuid.uuid4().hex[:8]}/"
    try:
        check_object_store(store, prefix)
    finally:
        client = importlib.import_module("google.cloud.storage").Client(
            project=PROJECT, credentials=_credentials()
        )
        for blob in client.list_blobs(BUCKET, prefix=prefix.removeprefix(f"gs://{BUCKET}/")):
            blob.delete()


def test_repository_contracts_on_firestore() -> None:
    suffix = uuid.uuid4().hex[:8]
    created = create_repositories(PROJECT, DATABASE, _credentials())
    assert [type(r) for r in created] == [
        FirestoreRecordRepository,
        FirestoreModelRepository,
        FirestoreJobRepository,
    ]
    # use throwaway collections so real data is never touched
    firestore = importlib.import_module("google.cloud.firestore")
    client = firestore.Client(project=PROJECT, database=DATABASE, credentials=_credentials())
    field_filter = importlib.import_module("google.cloud.firestore_v1.base_query").FieldFilter
    names = {f"test-images-{suffix}", f"test-models-{suffix}", f"test-jobs-{suffix}"}
    try:
        check_record_repository(
            FirestoreRecordRepository(
                client, lambda f, o, v: field_filter(f, o, v), f"test-images-{suffix}"
            )
        )
        check_model_repository(
            FirestoreModelRepository(
                client, lambda f, o, v: field_filter(f, o, v), f"test-models-{suffix}"
            )
        )
        check_job_repository(
            FirestoreJobRepository(
                client, lambda f, o, v: field_filter(f, o, v), f"test-jobs-{suffix}"
            )
        )
    finally:
        for name in names:
            for doc in client.collection(name).stream():
                doc.reference.delete()
