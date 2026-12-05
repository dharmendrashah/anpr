"""Start a short-lived worker VM for one job, through the Compute Engine REST API."""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

TIMEOUT_SECONDS = 60.0
WAIT_TIMEOUT_SECONDS = 150.0  # Compute holds a wait request for up to two minutes
_COMPUTE = "https://compute.googleapis.com/compute/v1"
NAME_PREFIX = "anpr-"  # the IAM condition only lets our service accounts manage these names
MAX_RUN_HOURS_LIMIT = 12


class LaunchError(RuntimeError):
    """The VM could not be started. `code` is Compute Engine's error code when it gave one."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code

    @property
    def is_capacity_problem(self) -> bool:
        """True when this zone has no room right now, so another zone is worth trying."""
        return bool(self.code and self.code.startswith("ZONE_RESOURCE_POOL_EXHAUSTED"))


class _Response(Protocol):
    @property
    def status_code(self) -> int: ...

    @property
    def text(self) -> str: ...

    def json(self) -> dict[str, object]: ...


class HttpSession(Protocol):
    """The part of an authorised `requests` session this adapter uses."""

    def post(self, url: str, *, json: dict[str, object], timeout: float) -> _Response: ...

    def get(self, url: str, *, timeout: float) -> _Response: ...


@dataclass(frozen=True)
class VmSpec:
    name: str
    project: str
    zone: str
    machine_type: str
    accelerator: str | None  # for example nvidia-tesla-t4; the L4 comes with its machine type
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
    accelerators: list[dict[str, object]] = (
        [{"acceleratorType": f"{zone}/acceleratorTypes/{spec.accelerator}", "acceleratorCount": 1}]
        if spec.accelerator
        else []
    )
    return {
        "name": spec.name,
        "machineType": f"{zone}/machineTypes/{spec.machine_type}",
        "guestAccelerators": accelerators,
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
    *,
    job_id: str,
    project: str,
    database: str,
    bucket: str,
    release: str,
    zone: str,
    wait_for_gpu: bool = True,
) -> str:
    """The script the worker VM runs at boot. It always deletes the VM when it ends."""
    q = shlex.quote
    gpu_wait = (
        "for i in $(seq 1 60); do nvidia-smi >/dev/null 2>&1 && break; sleep 10; done\n"
        if wait_for_gpu
        else ""
    )
    return f"""#!/bin/bash
set -uo pipefail
exec > >(tee /var/log/anpr-job.log) 2>&1
NAME=$(curl -fs -H 'Metadata-Flavor: Google' http://metadata.google.internal/computeMetadata/v1/instance/name)

cleanup() {{
  gcloud storage cp /var/log/anpr-job.log {q(f"gs://{bucket}/runs/{job_id}/vm.log")} || true
  gcloud compute instances delete "$NAME" --zone {q(zone)} --project {q(project)} --quiet
}}
trap cleanup EXIT

{gpu_wait}mkdir -p /tmp/wheels /var/anpr-work
gcloud storage cp {q(f"gs://{bucket}/releases/{release}/*.whl")} /tmp/wheels/
pip install --quiet --find-links /tmp/wheels 'anpr-ml[yolo]' 'anpr-gcp[google]'
# The cloud image has no libGL, which the full OpenCV needs; the headless build does not.
pip uninstall -y -q opencv-python
pip install --quiet --force-reinstall --no-deps opencv-python-headless
anpr-ml --project {q(project)} --database {q(database)} --bucket {q(bucket)} \\
  --work-dir /var/anpr-work run-job --job-id {q(job_id)}
"""


class VmLauncher:
    def __init__(self, session: HttpSession) -> None:
        self._session = session

    def launch(self, spec: VmSpec) -> None:
        """Start the VM and wait for Compute Engine to say whether it worked.

        A VM that already exists is not an error, so a retry is safe. The insert call only
        accepts the request; the real outcome (for example "no capacity in this zone") is in the
        operation, so we read it.
        """
        zone_url = f"{_COMPUTE}/projects/{spec.project}/zones/{spec.zone}"
        response = self._session.post(
            f"{zone_url}/instances", json=build_instance_body(spec), timeout=TIMEOUT_SECONDS
        )
        if response.status_code == 409:
            return
        if not 200 <= response.status_code < 300:
            raise LaunchError(f"HTTP {response.status_code}: {response.text[:300]}")
        operation = str(response.json().get("name", ""))
        if not operation:
            raise LaunchError("Compute Engine returned no operation to wait for")
        result = self._session.post(
            f"{zone_url}/operations/{operation}/wait", json={}, timeout=WAIT_TIMEOUT_SECONDS
        )
        if not 200 <= result.status_code < 300:
            raise LaunchError(f"HTTP {result.status_code} while waiting: {result.text[:300]}")
        _raise_if_operation_failed(result.json())


def vm_exists(session: HttpSession, project: str, zones: Sequence[str], name: str) -> bool:
    """True if a worker VM with this name exists in one of the zones.

    A failed check raises LaunchError instead of answering "no": a VM must never be given up on
    because Google did not answer.
    """
    for zone in zones:
        url = f"{_COMPUTE}/projects/{project}/zones/{zone}/instances/{name}"
        response = session.get(url, timeout=TIMEOUT_SECONDS)
        if response.status_code == 200:
            return True
        if response.status_code != 404:
            raise LaunchError(f"HTTP {response.status_code} while looking for {name}")
    return False


def _raise_if_operation_failed(operation: dict[str, object]) -> None:
    error = operation.get("error")
    if not isinstance(error, dict):
        return
    errors = error.get("errors")
    first = errors[0] if isinstance(errors, list) and errors else {}
    code = str(first.get("code", "")) if isinstance(first, dict) else ""
    message = str(first.get("message", "unknown error")) if isinstance(first, dict) else ""
    raise LaunchError(f"{code or 'ERROR'}: {message}", code or None)
