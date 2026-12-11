"""The in-memory fakes must satisfy the same contracts as the real adapters."""

from anpr_core.contracts import (
    check_agent_record_repository,
    check_camera_control_repository,
    check_command_repository,
    check_edge_device_repository,
    check_edge_event_repository,
    check_job_repository,
    check_model_repository,
    check_object_store,
    check_record_repository,
    check_release_repository,
    check_software_version_repository,
    check_update_target_repository,
)
from anpr_core.fakes import (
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


def test_object_store_fake() -> None:
    check_object_store(MemoryObjectStore(), "gs://bucket/t/")


def test_record_repository_fake() -> None:
    check_record_repository(MemoryRecordRepository())


def test_model_repository_fake() -> None:
    check_model_repository(MemoryModelRepository())


def test_job_repository_fake() -> None:
    check_job_repository(MemoryJobRepository())


def test_edge_device_repository_fake() -> None:
    check_edge_device_repository(MemoryEdgeDeviceRepository())


def test_camera_control_repository_fake() -> None:
    check_camera_control_repository(MemoryCameraControlRepository())


def test_agent_record_repository_fake_meets_the_contract() -> None:
    check_agent_record_repository(MemoryAgentRecordRepository())


def test_edge_event_repository_fake() -> None:
    check_edge_event_repository(MemoryEdgeEventRepository())


def test_release_repository_fake() -> None:
    check_release_repository(MemoryReleaseRepository())


def test_software_version_repository_fake() -> None:
    check_software_version_repository(MemorySoftwareVersionRepository())


def test_update_target_repository_fake() -> None:
    check_update_target_repository(MemoryUpdateTargetRepository())


def test_command_repository_fake() -> None:
    check_command_repository(MemoryCommandRepository())
