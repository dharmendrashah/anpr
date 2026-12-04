"""Command line for the hub: register a baseline model, queue a job, run a job."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.models import ModelStatus
from anpr_core.registry import register_model
from anpr_core.tasks import get_task
from anpr_gcp.compute import LaunchError
from anpr_gcp.launch import Launcher, WorkerConfig, launch_with_fallback, worker_for
from pydantic import JsonValue, TypeAdapter, ValidationError

from anpr_ml.handlers import Services
from anpr_ml.runner import run_job
from anpr_ml.wiring import CloudConfig, build_cloud_launcher, build_cloud_services

logger = logging.getLogger("anpr_ml")

ServicesFactory = Callable[[CloudConfig], Services]
LauncherFactory = Callable[[], Launcher]
_JSON_OBJECT: TypeAdapter[dict[str, JsonValue]] = TypeAdapter(dict[str, JsonValue])


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="anpr-ml", description="ANPR training hub jobs")
    parser.add_argument("--project", default=CloudConfig.project)
    parser.add_argument("--database", default=CloudConfig.database)
    parser.add_argument("--bucket", default=CloudConfig.bucket)
    parser.add_argument("--work-dir", type=Path, default=CloudConfig.work_dir)
    commands = parser.add_subparsers(dest="command", required=True)

    baseline = commands.add_parser(
        "register-baseline", help="register an existing model as champion"
    )
    baseline.add_argument("--task", required=True)
    baseline.add_argument("--weights", type=Path, required=True)

    enqueue = commands.add_parser("enqueue", help="queue a job and print its id")
    enqueue.add_argument("--kind", required=True, choices=[kind.value for kind in JobKind])
    enqueue.add_argument("--params", default="{}", help="JSON object of job settings")
    enqueue.add_argument("--job-id", help="default: a random id")

    run = commands.add_parser("run-job", help="run a queued job")
    run.add_argument("--job-id", required=True)

    launch = commands.add_parser("launch", help="start a worker VM for a queued job")
    launch.add_argument("--job-id", required=True)
    launch.add_argument("--release", required=True, help="folder under gs://<bucket>/releases/")
    launch.add_argument("--zone", action="append", help="repeat to give a fallback order")
    launch.add_argument("--max-hours", type=float, default=WorkerConfig.max_run_hours)
    return parser


def main(
    argv: Sequence[str] | None = None,
    services_factory: ServicesFactory = build_cloud_services,
    launcher_factory: LauncherFactory = build_cloud_launcher,
) -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    args = _parser().parse_args(argv)
    config = CloudConfig(args.project, args.database, args.bucket, args.work_dir)
    services = services_factory(config)
    try:
        if args.command == "register-baseline":
            return _register_baseline(services, args.task, args.weights)
        if args.command == "enqueue":
            return _enqueue(services, args.kind, args.params, args.job_id)
        if args.command == "launch":
            zones = tuple(args.zone) if args.zone else WorkerConfig.zones
            worker = WorkerConfig(
                config.project,
                config.database,
                config.bucket,
                args.release,
                zones=zones,
                max_run_hours=args.max_hours,
            )
            return _launch(services, launcher_factory(), worker, args.job_id)
        return _run(services, args.job_id)
    except (ValidationError, ValueError, KeyError, FileNotFoundError, LaunchError) as error:
        logger.error("%s", error)
        return 2


def _register_baseline(services: Services, task_name: str, weights: Path) -> int:
    task = get_task(task_name)
    record = register_model(
        services.models,
        services.store,
        task=task,
        weights=weights.read_bytes(),
        models_prefix=services.models_prefix,
        created_at=services.clock(),
        status=ModelStatus.CHAMPION,
    )
    sys.stdout.write(f"{record.id}\n")
    return 0


def _enqueue(services: Services, kind: str, params_json: str, job_id: str | None) -> int:
    try:
        params = _JSON_OBJECT.validate_json(params_json)
    except ValidationError as error:
        raise ValueError(f"--params must be a JSON object: {error}") from error
    job = JobRecord(
        id=job_id or uuid.uuid4().hex[:12],
        kind=JobKind(kind),
        params=params,
        created_at=services.clock(),
    )
    if services.jobs.get(job.id) is not None:
        raise ValueError(f"job {job.id!r} already exists")
    services.jobs.save(job)
    sys.stdout.write(f"{job.id}\n")
    return 0


def _run(services: Services, job_id: str) -> int:
    finished = run_job(job_id, services)
    sys.stdout.write(
        json.dumps(
            {
                "id": finished.id,
                "status": finished.status.value,
                "message": finished.message,
                "result": finished.result,
            }
        )
        + "\n"
    )
    return 0 if finished.status is JobStatus.SUCCEEDED else 1


def _launch(services: Services, launcher: Launcher, worker: WorkerConfig, job_id: str) -> int:
    job = services.jobs.get(job_id)
    if job is None:
        raise KeyError(f"unknown job {job_id!r}")
    if job.status is not JobStatus.QUEUED:
        raise ValueError(f"job {job_id!r} is {job.status.value}; only queued jobs can be launched")
    where = launch_with_fallback(launcher, job_id, worker_for(job.kind, worker))
    sys.stdout.write(f"launched anpr-job-{job_id} on {where}\n")
    return 0
