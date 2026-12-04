"""Decide how a job's worker VM looks. The cloud call itself lives in anpr_gcp.compute."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from anpr_gcp.compute import NAME_PREFIX, VmSpec, startup_script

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
    zone: str = "asia-south1-b"
    machine_type: str = "g2-standard-4"  # one L4 GPU
    disk_gb: int = 100
    max_run_hours: float = 4.0
    image: str = DEFAULT_IMAGE


def vm_name_for(job_id: str) -> str:
    if not _JOB_ID.match(job_id):
        raise ValueError(f"job id {job_id!r} cannot be used in a VM name")
    return f"{NAME_PREFIX}job-{job_id}"


def build_spec(job_id: str, config: WorkerConfig) -> VmSpec:
    return VmSpec(
        name=vm_name_for(job_id),
        project=config.project,
        zone=config.zone,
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
            zone=config.zone,
        ),
        max_run_hours=config.max_run_hours,
        labels={"anpr-job": job_id},
    )
