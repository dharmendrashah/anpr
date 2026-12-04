import pytest
from anpr_gcp.compute import (
    TIMEOUT_SECONDS,
    LaunchError,
    VmLauncher,
    VmSpec,
    build_instance_body,
    startup_script,
)


def _spec(**changes: object) -> VmSpec:
    values: dict[str, object] = {
        "name": "anpr-job-abc",
        "project": "lh-jss",
        "zone": "asia-south1-b",
        "machine_type": "g2-standard-4",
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
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code, self.text = status_code, text


class FakeSession:
    def __init__(self, status_code: int, text: str = "") -> None:
        self._response = FakeResponse(status_code, text)
        self.calls: list[tuple[str, dict[str, object], float]] = []

    def post(self, url: str, *, json: dict[str, object], timeout: float) -> FakeResponse:
        self.calls.append((url, json, timeout))
        return self._response


def test_launching_posts_to_the_zone_with_a_timeout() -> None:
    session = FakeSession(200)
    VmLauncher(session).launch(_spec())
    [(url, body, timeout)] = session.calls
    assert url == (
        "https://compute.googleapis.com/compute/v1/projects/lh-jss/zones/asia-south1-b/instances"
    )
    assert body["name"] == "anpr-job-abc"
    assert timeout == TIMEOUT_SECONDS


def test_launching_an_existing_vm_is_not_an_error() -> None:
    VmLauncher(FakeSession(409, "already exists")).launch(_spec())


@pytest.mark.parametrize("status", [400, 403, 500])
def test_launch_failures_carry_the_reason(status: int) -> None:
    with pytest.raises(LaunchError, match=f"HTTP {status}.*quota"):
        VmLauncher(FakeSession(status, "quota exceeded")).launch(_spec())
