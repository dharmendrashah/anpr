import pytest
from anpr_gcp.compute import (
    TIMEOUT_SECONDS,
    WAIT_TIMEOUT_SECONDS,
    LaunchError,
    VmLauncher,
    VmSpec,
    build_instance_body,
    startup_script,
    vm_exists,
)


def _spec(**changes: object) -> VmSpec:
    values: dict[str, object] = {
        "name": "anpr-job-abc",
        "project": "lh-jss",
        "zone": "asia-south1-b",
        "machine_type": "g2-standard-4",
        "accelerator": None,
        "image": "projects/p/global/images/family/f",
        "disk_gb": 100,
        "service_account": "anpr-trainer@lh-jss.iam.gserviceaccount.com",
        "startup_script": "#!/bin/bash\necho hi",
        "max_run_hours": 4.0,
        "labels": {"anpr-job": "abc"},
    }
    return VmSpec(**{**values, **changes})  # type: ignore[arg-type]


def test_the_vm_is_spot_deleted_on_stop_and_killed_after_the_maximum_time() -> None:
    scheduling = build_instance_body(_spec(max_run_hours=2.5))["scheduling"]
    assert scheduling == {
        "provisioningModel": "SPOT",
        "instanceTerminationAction": "DELETE",
        "onHostMaintenance": "TERMINATE",
        "automaticRestart": False,
        "maxRunDuration": {"seconds": "9000"},
    }


def test_an_accelerator_is_attached_only_when_asked_for() -> None:
    assert build_instance_body(_spec())["guestAccelerators"] == []
    body = build_instance_body(_spec(accelerator="nvidia-tesla-t4"))
    assert body["guestAccelerators"] == [
        {
            "acceleratorType": "zones/asia-south1-b/acceleratorTypes/nvidia-tesla-t4",
            "acceleratorCount": 1,
        }
    ]


def test_the_body_uses_the_zone_machine_image_account_and_labels() -> None:
    body = build_instance_body(_spec())
    assert body["machineType"] == "zones/asia-south1-b/machineTypes/g2-standard-4"
    assert body["labels"] == {"anpr-job": "abc", "purpose": "anpr-hub"}
    assert body["serviceAccounts"] == [
        {
            "email": "anpr-trainer@lh-jss.iam.gserviceaccount.com",
            "scopes": ["https://www.googleapis.com/auth/cloud-platform"],
        }
    ]
    items = body["metadata"]["items"]  # type: ignore[index]
    assert {"key": "install-nvidia-driver", "value": "True"} in items
    assert items[0]["key"] == "startup-script"


@pytest.mark.parametrize("name", ["h-mdm", "job-1", "anpr", ""])
def test_vm_names_must_carry_the_anpr_prefix(name: str) -> None:
    with pytest.raises(ValueError, match="start with"):
        _spec(name=name)


@pytest.mark.parametrize("hours", [0, -1, 13])
def test_the_maximum_run_time_is_bounded(hours: float) -> None:
    with pytest.raises(ValueError, match="max_run_hours"):
        _spec(max_run_hours=hours)


def test_the_startup_script_always_deletes_the_vm_and_runs_the_job() -> None:
    script = startup_script(
        job_id="abc",
        project="lh-jss",
        database="anpr-hub",
        bucket="hub",
        release="r1",
        zone="asia-south1-b",
    )
    assert "trap cleanup EXIT" in script
    assert "gcloud compute instances delete" in script
    assert "run-job --job-id abc" in script
    assert "gs://hub/releases/r1/*.whl" in script
    assert "gs://hub/runs/abc/vm.log" in script


def test_the_startup_script_quotes_its_values_against_injection() -> None:
    script = startup_script(
        job_id="x; rm -rf /",
        project="lh-jss",
        database="d",
        bucket="b",
        release="r",
        zone="z",
    )
    assert "'x; rm -rf /'" in script
    assert "run-job --job-id x; rm" not in script


class FakeResponse:
    def __init__(
        self, status_code: int, body: dict[str, object] | None = None, text: str = ""
    ) -> None:
        self.status_code, self._body, self.text = status_code, body or {}, text

    def json(self) -> dict[str, object]:
        return self._body


class FakeSession:
    """Answers each post with the next scripted response and records the calls."""

    def __init__(self, *responses: FakeResponse) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, dict[str, object], float]] = []

    def post(self, url: str, *, json: dict[str, object], timeout: float) -> FakeResponse:
        self.calls.append((url, json, timeout))
        return self._responses.pop(0)

    def get(self, url: str, *, timeout: float) -> FakeResponse:
        self.calls.append((url, {}, timeout))
        return self._responses.pop(0)


INSERT_OK = FakeResponse(200, {"name": "operation-1"})
DONE = FakeResponse(200, {"status": "DONE"})
EXHAUSTED = FakeResponse(
    200,
    {
        "status": "DONE",
        "error": {
            "errors": [
                {
                    "code": "ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS",
                    "message": "not enough resources",
                }
            ]
        },
    },
)


def test_launching_inserts_then_waits_for_the_operation() -> None:
    session = FakeSession(INSERT_OK, DONE)
    VmLauncher(session).launch(_spec())
    (insert_url, body, insert_timeout), (wait_url, _, wait_timeout) = session.calls
    zone_url = "https://compute.googleapis.com/compute/v1/projects/lh-jss/zones/asia-south1-b"
    assert insert_url == f"{zone_url}/instances"
    assert body["name"] == "anpr-job-abc"
    assert wait_url == f"{zone_url}/operations/operation-1/wait"
    assert insert_timeout == TIMEOUT_SECONDS
    assert wait_timeout == WAIT_TIMEOUT_SECONDS


def test_an_accepted_request_that_then_fails_is_reported_as_a_failure() -> None:
    """Regression: the first real launch was accepted, then failed for lack of capacity."""
    with pytest.raises(LaunchError, match="ZONE_RESOURCE_POOL_EXHAUSTED") as raised:
        VmLauncher(FakeSession(INSERT_OK, EXHAUSTED)).launch(_spec())
    assert raised.value.is_capacity_problem


def test_other_operation_errors_are_not_capacity_problems() -> None:
    quota = FakeResponse(
        200, {"error": {"errors": [{"code": "QUOTA_EXCEEDED", "message": "L4 quota"}]}}
    )
    with pytest.raises(LaunchError, match="QUOTA_EXCEEDED") as raised:
        VmLauncher(FakeSession(INSERT_OK, quota)).launch(_spec())
    assert not raised.value.is_capacity_problem


def test_launching_an_existing_vm_is_not_an_error_and_does_not_wait() -> None:
    session = FakeSession(FakeResponse(409, text="already exists"))
    VmLauncher(session).launch(_spec())
    assert len(session.calls) == 1


@pytest.mark.parametrize("status", [400, 403, 500])
def test_insert_failures_carry_the_reason(status: int) -> None:
    with pytest.raises(LaunchError, match=f"HTTP {status}.*quota"):
        VmLauncher(FakeSession(FakeResponse(status, text="quota exceeded"))).launch(_spec())


def test_a_failing_wait_call_is_reported() -> None:
    with pytest.raises(LaunchError, match="HTTP 503 while waiting"):
        VmLauncher(FakeSession(INSERT_OK, FakeResponse(503, text="try later"))).launch(_spec())


def test_a_response_without_an_operation_is_reported() -> None:
    with pytest.raises(LaunchError, match="no operation"):
        VmLauncher(FakeSession(FakeResponse(200, {}))).launch(_spec())


def _script(*, wait_for_gpu: bool) -> str:
    return startup_script(
        job_id="abc",
        project="p",
        database="d",
        bucket="b",
        release="r",
        zone="z",
        wait_for_gpu=wait_for_gpu,
    )


def test_a_cpu_job_does_not_wait_for_a_gpu_driver() -> None:
    assert "nvidia-smi" in _script(wait_for_gpu=True)
    assert "nvidia-smi" not in _script(wait_for_gpu=False)


def test_the_script_swaps_opencv_for_the_headless_build() -> None:
    """Regression: the GPU job failed with "libGL.so.1: cannot open shared object file" (L13)."""
    script = _script(wait_for_gpu=True)
    assert script.index("pip install --quiet --find-links") < script.index("pip uninstall")
    assert script.index("pip uninstall") < script.index("opencv-python-headless")
    assert "venv" not in script


def test_a_machine_is_found_in_the_zone_it_runs_in() -> None:
    session = FakeSession(FakeResponse(404), FakeResponse(200))
    assert vm_exists(session, "lh-jss", ["asia-south1-b", "asia-south1-a"], "anpr-job-x")
    assert session.calls[1][0].endswith("/zones/asia-south1-a/instances/anpr-job-x")


def test_a_machine_that_is_in_no_zone_does_not_exist() -> None:
    session = FakeSession(FakeResponse(404), FakeResponse(404))
    assert not vm_exists(session, "lh-jss", ["asia-south1-b", "asia-south1-a"], "anpr-job-x")


@pytest.mark.parametrize("status", [403, 500, 503])
def test_an_unclear_answer_is_an_error_not_a_no(status: int) -> None:
    with pytest.raises(LaunchError, match=f"HTTP {status}"):
        vm_exists(FakeSession(FakeResponse(status)), "lh-jss", ["asia-south1-b"], "anpr-job-x")
