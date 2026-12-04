"""Decide how a job's worker VM looks. The cloud call itself lives in anpr_gcp.compute."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Protocol

from anpr_core.jobs import JobKind
from anpr_gcp.compute import NAME_PREFIX, LaunchError, VmSpec, startup_script

# The PyTorch Deep Learning VM image already has torch and the NVIDIA driver installer.
DEFAULT_IMAGE = (
    "projects/deeplearning-platform-release/global/images/family/"
    "pytorch-2-9-cu129-ubuntu-2204-nvidia-580"
)
_JOB_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


class Launcher(Protocol):
    def launch(self, spec: VmSpec) -> None: ...


@dataclass(frozen=True)
class WorkerConfig:
    project: str
    database: str
    bucket: str
    release: str
    zones: tuple[str, ...] = ("asia-south1-b", "asia-south1-a")  # tried in order
    machine_type: str = "g2-standard-4"  # one L4 GPU
    gpu: bool = True
    disk_gb: int = 100
    max_run_hours: float = 4.0
    image: str = DEFAULT_IMAGE


CPU_MACHINE_TYPE = "e2-standard-4"
_NEEDS_GPU = {JobKind.PRELABEL, JobKind.TRAIN}


def worker_for(kind: JobKind, base: WorkerConfig) -> WorkerConfig:
    """Jobs that only move data (ingest) run on a cheap CPU VM; the rest need the GPU."""
    if kind in _NEEDS_GPU:
        return base
    return replace(base, machine_type=CPU_MACHINE_TYPE, gpu=False)


def vm_name_for(job_id: str) -> str:
    if not _JOB_ID.match(job_id):
        raise ValueError(f"job id {job_id!r} cannot be used in a VM name")
    return f"{NAME_PREFIX}job-{job_id}"


def build_spec(job_id: str, config: WorkerConfig, zone: str) -> VmSpec:
    return VmSpec(
        name=vm_name_for(job_id),
        project=config.project,
        zone=zone,
        machine_type=config.machine_type,
        image=config.image,
        disk_gb=config.disk_gb,
        service_account=f"anpr-trainer@{config.project}.iam.gserviceaccount.com",
        startup_script=startup_script(
            job_id=job_id,
            project=config.project,
            database=config.database,
            bucket=config.bucket,
            release=config.release,
            zone=zone,
            wait_for_gpu=config.gpu,
        ),
        max_run_hours=config.max_run_hours,
        labels={"anpr-job": job_id},
    )


def launch_with_fallback(launcher: Launcher, job_id: str, config: WorkerConfig) -> str:
    """Start the worker in the first zone that has room. Returns the zone used."""
    reasons: list[str] = []
    for zone in config.zones:
        try:
            launcher.launch(build_spec(job_id, config, zone))
        except LaunchError as error:
            if not error.is_capacity_problem:
                raise
            reasons.append(f"{zone}: {error}")
            continue
        return zone
    raise LaunchError("no zone has capacity: " + "; ".join(reasons))
