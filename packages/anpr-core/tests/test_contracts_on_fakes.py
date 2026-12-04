"""The in-memory fakes must satisfy the same contracts as the real adapters."""

from anpr_core.contracts import (
    check_job_repository,
    check_model_repository,
    check_object_store,
    check_record_repository,
)
from anpr_core.fakes import (
    MemoryJobRepository,
    MemoryModelRepository,
    MemoryObjectStore,
    MemoryRecordRepository,
)


def test_object_store_fake() -> None:
    check_object_store(MemoryObjectStore(), "gs://bucket/t/")


def test_record_repository_fake() -> None:
    check_record_repository(MemoryRecordRepository())


def test_model_repository_fake() -> None:
    check_model_repository(MemoryModelRepository())


def test_job_repository_fake() -> None:
    check_job_repository(MemoryJobRepository())
