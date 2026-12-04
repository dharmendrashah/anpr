"""Run one job and always leave an honest record of how it ended."""

from __future__ import annotations

import logging

from anpr_core.jobs import JobRecord, JobStatus
from pydantic import JsonValue, ValidationError

from anpr_ml.dataset import DatasetError
from anpr_ml.engine import TrainingError
from anpr_ml.handlers import HANDLERS, JobError, Services

logger = logging.getLogger(__name__)

# Failures we expect and can explain to the person who started the job.
EXPECTED_FAILURES = (
    ValidationError,
    JobError,
    DatasetError,
    TrainingError,
    FileNotFoundError,
    KeyError,
    ValueError,
)
_MAX_MESSAGE_CHARS = 500


def run_job(job_id: str, services: Services) -> JobRecord:
    """Run a queued job. A job that is not queued is left alone, so a restart cannot run it twice.

    Expected failures are recorded on the job. Any other error is recorded too and then raised
    again, so it is never swallowed and the process exits with an error.
    """
    job = services.jobs.get(job_id)
    if job is None:
        raise KeyError(f"unknown job {job_id!r}")
    if job.status is not JobStatus.QUEUED:
        logger.info("job %s is already %s, nothing to do", job_id, job.status.value)
        return job

    running = job.model_copy(update={"status": JobStatus.RUNNING, "started_at": services.clock()})
    services.jobs.save(running)
    try:
        result = HANDLERS[running.kind](running, services)
    except EXPECTED_FAILURES as error:
        logger.warning("job %s failed: %s", job_id, error)
        return _finish(services, running, JobStatus.FAILED, message=str(error))
    except Exception as error:
        _finish(
            services,
            running,
            JobStatus.FAILED,
            message=f"unexpected error ({type(error).__name__}): {error}",
        )
        raise
    return _finish(services, running, JobStatus.SUCCEEDED, result=result)


def _finish(
    services: Services,
    job: JobRecord,
    status: JobStatus,
    *,
    message: str = "",
    result: dict[str, JsonValue] | None = None,
) -> JobRecord:
    finished = job.model_copy(
        update={
            "status": status,
            "finished_at": services.clock(),
            "message": message[:_MAX_MESSAGE_CHARS],
            "result": result or {},
        }
    )
    services.jobs.save(finished)
    return finished
