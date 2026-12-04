import pytest
from anpr_core.jobs import JobKind
from anpr_gcp.compute import LaunchError, VmSpec
from anpr_gcp.launch import (
    CPU_MACHINE_TYPE,
    WorkerConfig,
    build_spec,
    launch_with_fallback,
    vm_name_for,
    worker_for,
)

CONFIG = WorkerConfig(project="lh-jss", database="anpr-hub", bucket="hub", release="r1")
EXHAUSTED = LaunchError("ZONE_RESOURCE_POOL_EXHAUSTED: full", "ZONE_RESOURCE_POOL_EXHAUSTED")


def test_the_worker_vm_is_named_after_its_job_with_the_anpr_prefix() -> None:
    assert vm_name_for("abc123") == "anpr-job-abc123"


@pytest.mark.parametrize("job_id", ["", "ABC", "a_b", "-x", "a b", "x" * 41, "a;rm"])
def test_job_ids_that_cannot_be_vm_names_are_rejected(job_id: str) -> None:
    with pytest.raises(ValueError, match="cannot be used"):
        vm_name_for(job_id)


def test_the_spec_runs_as_the_trainer_account_with_a_bounded_lifetime() -> None:
    spec = build_spec("abc123", CONFIG, "asia-south1-b")
    assert spec.service_account == "anpr-trainer@lh-jss.iam.gserviceaccount.com"
    assert (spec.zone, spec.max_run_hours, spec.machine_type) == (
        "asia-south1-b",
        4.0,
        "g2-standard-4",
    )
    assert spec.labels == {"anpr-job": "abc123"}
    assert "run-job --job-id abc123" in spec.startup_script


def test_data_only_jobs_use_a_cpu_machine_and_gpu_jobs_keep_the_gpu() -> None:
    ingest = worker_for(JobKind.INGEST, CONFIG)
    assert (ingest.machine_type, ingest.gpu) == (CPU_MACHINE_TYPE, False)
    assert "nvidia-smi" not in build_spec("j", ingest, "asia-south1-b").startup_script
    for kind in (JobKind.PRELABEL, JobKind.TRAIN):
        assert worker_for(kind, CONFIG) == CONFIG


class ScriptedLauncher:
    """Fails with the given error for the zones listed, succeeds elsewhere."""

    def __init__(self, failures: dict[str, LaunchError]) -> None:
        self._failures = failures
        self.tried: list[str] = []

    def launch(self, spec: VmSpec) -> None:
        self.tried.append(spec.zone)
        if spec.zone in self._failures:
            raise self._failures[spec.zone]


def test_the_first_zone_with_room_is_used() -> None:
    launcher = ScriptedLauncher({})
    assert launch_with_fallback(launcher, "j", CONFIG) == "asia-south1-b"
    assert launcher.tried == ["asia-south1-b"]


def test_a_full_zone_falls_back_to_the_next_one() -> None:
    launcher = ScriptedLauncher({"asia-south1-b": EXHAUSTED})
    assert launch_with_fallback(launcher, "j", CONFIG) == "asia-south1-a"
    assert launcher.tried == ["asia-south1-b", "asia-south1-a"]


def test_other_errors_are_not_retried_in_another_zone() -> None:
    quota = LaunchError("QUOTA_EXCEEDED: no", "QUOTA_EXCEEDED")
    launcher = ScriptedLauncher({"asia-south1-b": quota})
    with pytest.raises(LaunchError, match="QUOTA_EXCEEDED"):
        launch_with_fallback(launcher, "j", CONFIG)
    assert launcher.tried == ["asia-south1-b"]


def test_when_every_zone_is_full_the_reasons_are_listed() -> None:
    launcher = ScriptedLauncher({"asia-south1-b": EXHAUSTED, "asia-south1-a": EXHAUSTED})
    with pytest.raises(LaunchError, match=r"no zone has capacity.*asia-south1-b.*asia-south1-a"):
        launch_with_fallback(launcher, "j", CONFIG)
