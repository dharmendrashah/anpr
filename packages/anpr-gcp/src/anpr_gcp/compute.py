"""Start a short-lived worker VM for one job, through the Compute Engine REST API."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Protocol

TIMEOUT_SECONDS = 60.0
_COMPUTE = "https://compute.googleapis.com/compute/v1"
NAME_PREFIX = "anpr-"  # the IAM condition only lets our service accounts manage these names
MAX_RUN_HOURS_LIMIT = 12


class LaunchError(RuntimeError):
    """The VM could not be started."""


class _Response(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...


class HttpSession(Protocol):
    """The part of an authorised `requests` session this adapter uses."""

    def post(self, url: str, *, json: dict[str, object], timeout: float) -> _Response: ...


@dataclass(frozen=True)
class VmSpec:
    name: str
    project: str
    zone: str
    machine_type: str
    image: str  # for example projects/deeplearning-platform-release/global/images/family/...
    disk_gb: int
    service_account: str
    startup_script: str
    max_run_hours: float
    labels: dict[str, str]

    def __post_init__(self) -> None:
        if not self.name.startswith(NAME_PREFIX):
            raise ValueError(f"worker VM names must start with {NAME_PREFIX!r}")
        if not 0 < self.max_run_hours <= MAX_RUN_HOURS_LIMIT:
            raise ValueError(f"max_run_hours must be in (0, {MAX_RUN_HOURS_LIMIT}]")


def build_instance_body(spec: VmSpec) -> dict[str, object]:
    """The request body: spot, deleted when it stops, killed after `max_run_hours` at the latest."""
    zone = f"zones/{spec.zone}"
    return {
        "name": spec.name,
        "machineType": f"{zone}/machineTypes/{spec.machine_type}",
        "disks": [
            {
                "boot": True,
                "autoDelete": True,
                "initializeParams": {
                    "sourceImage": spec.image,
                    "diskSizeGb": str(spec.disk_gb),
                    "diskType": f"{zone}/diskTypes/pd-balanced",
                },
            }
        ],
        "networkInterfaces": [
            {
                "network": "global/networks/default",
                "accessConfigs": [{"type": "ONE_TO_ONE_NAT", "name": "External NAT"}],
            }
        ],
        "serviceAccounts": [
            {
                "email": spec.service_account,
                "scopes": ["https://www.googleapis.com/auth/cloud-platform"],
            }
        ],
        "scheduling": {
            "provisioningModel": "SPOT",
            "instanceTerminationAction": "DELETE",
            "onHostMaintenance": "TERMINATE",
            "automaticRestart": False,
            "maxRunDuration": {"seconds": str(int(spec.max_run_hours * 3600))},
        },
        "metadata": {
            "items": [
                {"key": "startup-script", "value": spec.startup_script},
                {"key": "install-nvidia-driver", "value": "True"},
            ]
        },
        "labels": {**spec.labels, "purpose": "anpr-hub"},
    }


def startup_script(
    *, job_id: str, project: str, database: str, bucket: str, release: str, zone: str
) -> str:
    """The script the worker VM runs at boot. It always deletes the VM when it ends."""
    q = shlex.quote
    return f"""#!/bin/bash
set -uo pipefail
exec > >(tee /var/log/anpr-job.log) 2>&1
NAME=$(curl -fs -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/name)

cleanup() {{
  gcloud storage cp /var/log/anpr-job.log {q(f"gs://{bucket}/runs/{job_id}/vm.log")} || true
  gcloud compute instances delete "$NAME" --zone {q(zone)} --project {q(project)} --quiet
}}
trap cleanup EXIT

for i in $(seq 1 60); do nvidia-smi >/dev/null 2>&1 && break; sleep 10; done
python3 -m venv --system-site-packages /opt/anpr && . /opt/anpr/bin/activate
mkdir -p /tmp/wheels /var/anpr-work
gcloud storage cp {q(f"gs://{bucket}/releases/{release}/*.whl")} /tmp/wheels/
pip install --quiet --find-links /tmp/wheels 'anpr-ml[yolo]' 'anpr-gcp[google]'
anpr-ml --project {q(project)} --database {q(database)} --bucket {q(bucket)} \\
  --work-dir /var/anpr-work run-job --job-id {q(job_id)}
"""


class VmLauncher:
    def __init__(self, session: HttpSession) -> None:
        self._session = session

    def launch(self, spec: VmSpec) -> None:
        """Start the VM. Starting a VM that already exists is not an error, so retries are safe."""
        url = f"{_COMPUTE}/projects/{spec.project}/zones/{spec.zone}/instances"
        response = self._session.post(url, json=build_instance_body(spec), timeout=TIMEOUT_SECONDS)
        if response.status_code == 409:
            return
        if not 200 <= response.status_code < 300:
            raise LaunchError(f"HTTP {response.status_code}: {response.text[:300]}")
