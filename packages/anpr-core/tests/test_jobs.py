import pytest
from anpr_core.fakes import MemoryJobRepository
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from pydantic import ValidationError


def _job(job_id: str, created_at: str) -> JobRecord:
    return JobRecord(id=job_id, kind=JobKind.TRAIN, created_at=created_at)


def test_new_jobs_are_queued_with_empty_results() -> None:
    job = _job("j", "2026-12-04T00:00:00Z")
    assert (job.status, job.params, job.result, job.message) == (JobStatus.QUEUED, {}, {}, "")


def test_params_and_results_hold_plain_json_only() -> None:
    job = JobRecord(
        id="j", kind=JobKind.TRAIN, created_at="t", params={"epochs": 3, "task": "plate"}
    )
    assert job.params["epochs"] == 3
    with pytest.raises(ValidationError):
        JobRecord(id="j", kind=JobKind.TRAIN, created_at="t", params={"bad": object()})


def test_unknown_kinds_are_rejected() -> None:
    with pytest.raises(ValidationError):
        JobRecord(id="j", kind="mine-bitcoin", created_at="t")


def test_jobs_list_newest_first_and_saving_replaces() -> None:
    repo = MemoryJobRepository()
    repo.save(_job("old", "2026-12-01T00:00:00Z"))
    repo.save(_job("new", "2026-12-02T00:00:00Z"))
    assert [j.id for j in repo.list()] == ["new", "old"]
    finished = repo.get("old")
    assert finished is not None
    repo.save(finished.model_copy(update={"status": JobStatus.SUCCEEDED}))
    updated = repo.get("old")
    assert updated is not None
    assert updated.status is JobStatus.SUCCEEDED
    assert repo.get("missing") is None
