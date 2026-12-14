"""Decide how a job's worker VM looks. The cloud call itself lives in compute.py."""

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
class Shape:
    """A machine type, with a separate accelerator when the type does not include the GPU."""

    machine_type: str
    accelerator: str | None = None


# Spot GPUs run out. These are tried in order, in every zone: L4 first, then T4.
GPU_SHAPES = (
    Shape("g2-standard-4"),
    Shape("n1-standard-8", "nvidia-tesla-t4"),
)
CPU_SHAPES = (Shape("e2-standard-4"),)


@dataclass(frozen=True)
class WorkerConfig:
    project: str
    database: str
    bucket: str
    release: str
    zones: tuple[str, ...] = ("asia-south1-b", "asia-south1-a")  # tried in order
    shapes: tuple[Shape, ...] = GPU_SHAPES
    disk_gb: int = 100
    max_run_hours: float = 4.0
    image: str = DEFAULT_IMAGE


_NEEDS_GPU = {
    JobKind.PRELABEL,
    JobKind.TRAIN,
    JobKind.TRAIN_OCR,
    JobKind.TRAIN_DIGITS,
    JobKind.RESCORE,
}


def worker_for(kind: JobKind, base: WorkerConfig) -> WorkerConfig:
    """Jobs that only move data (ingest) run on a cheap CPU VM; the rest need the GPU."""
    if kind in _NEEDS_GPU:
        return base
    return replace(base, shapes=CPU_SHAPES)


def vm_name_for(job_id: str) -> str:
    if not _JOB_ID.match(job_id):
        raise ValueError(f"job id {job_id!r} cannot be used in a VM name")
    return f"{NAME_PREFIX}job-{job_id}"


def build_spec(job_id: str, config: WorkerConfig, shape: Shape, zone: str) -> VmSpec:
    return VmSpec(
        name=vm_name_for(job_id),
        project=config.project,
        zone=zone,
        machine_type=shape.machine_type,
        accelerator=shape.accelerator,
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
            wait_for_gpu=shape.machine_type != CPU_SHAPES[0].machine_type,
        ),
        max_run_hours=config.max_run_hours,
        labels={"anpr-job": job_id},
    )


def launch_with_fallback(launcher: Launcher, job_id: str, config: WorkerConfig) -> str:
    """Start the worker on the first machine shape and zone that has room. Returns "shape zone"."""
    reasons: list[str] = []
    for shape in config.shapes:
        for zone in config.zones:
            try:
                launcher.launch(build_spec(job_id, config, shape, zone))
            except LaunchError as error:
                if not error.is_capacity_problem:
                    raise
                reasons.append(f"{shape.machine_type} in {zone}: {error}")
                continue
            return f"{shape.machine_type} in {zone}"
    raise LaunchError("no capacity anywhere: " + "; ".join(reasons))
