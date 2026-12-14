import pytest
from anpr_core.jobs import JobKind
from anpr_gcp.compute import LaunchError, VmSpec
from anpr_gcp.launch import (
    CPU_SHAPES,
    GPU_SHAPES,
    Shape,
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


L4, T4 = GPU_SHAPES
ZONE_B, ZONE_A = CONFIG.zones


def test_the_spec_runs_as_the_trainer_account_with_a_bounded_lifetime() -> None:
    spec = build_spec("abc123", CONFIG, L4, ZONE_B)
    assert spec.service_account == "anpr-trainer@lh-jss.iam.gserviceaccount.com"
    assert (spec.zone, spec.max_run_hours, spec.machine_type) == (ZONE_B, 4.0, "g2-standard-4")
    assert spec.accelerator is None  # the L4 is part of the g2 machine type
    assert spec.labels == {"anpr-job": "abc123"}
    assert "run-job --job-id abc123" in spec.startup_script


def test_the_t4_shape_attaches_a_separate_accelerator() -> None:
    spec = build_spec("j", CONFIG, T4, ZONE_B)
    assert (spec.machine_type, spec.accelerator) == ("n1-standard-8", "nvidia-tesla-t4")
    assert "nvidia-smi" in spec.startup_script


def test_data_only_jobs_use_a_cpu_machine_and_gpu_jobs_keep_the_gpu() -> None:
    ingest = worker_for(JobKind.INGEST, CONFIG)
    assert ingest.shapes == CPU_SHAPES
    assert "nvidia-smi" not in build_spec("j", ingest, CPU_SHAPES[0], ZONE_B).startup_script
    gpu_kinds = (JobKind.PRELABEL, JobKind.TRAIN, JobKind.TRAIN_OCR, JobKind.TRAIN_DIGITS)
    for kind in (*gpu_kinds, JobKind.RESCORE):
        assert worker_for(kind, CONFIG) == CONFIG


class ScriptedLauncher:
    """Fails with the given error for the (machine type, zone) pairs listed, succeeds elsewhere."""

    def __init__(self, failures: dict[tuple[str, str], LaunchError]) -> None:
        self._failures = failures
        self.tried: list[tuple[str, str]] = []

    def launch(self, spec: VmSpec) -> None:
        key = (spec.machine_type, spec.zone)
        self.tried.append(key)
        if key in self._failures:
            raise self._failures[key]


def test_the_first_shape_and_zone_with_room_is_used() -> None:
    launcher = ScriptedLauncher({})
    assert launch_with_fallback(launcher, "j", CONFIG) == f"g2-standard-4 in {ZONE_B}"
    assert launcher.tried == [("g2-standard-4", ZONE_B)]


def test_a_full_zone_falls_back_to_the_next_zone_before_the_next_shape() -> None:
    launcher = ScriptedLauncher({("g2-standard-4", ZONE_B): EXHAUSTED})
    assert launch_with_fallback(launcher, "j", CONFIG) == f"g2-standard-4 in {ZONE_A}"


def test_when_the_l4_is_full_everywhere_the_t4_is_tried() -> None:
    """Regression: spot L4 was unavailable in both zones on the first real run (L12)."""
    launcher = ScriptedLauncher(
        {("g2-standard-4", ZONE_B): EXHAUSTED, ("g2-standard-4", ZONE_A): EXHAUSTED}
    )
    assert launch_with_fallback(launcher, "j", CONFIG) == f"n1-standard-8 in {ZONE_B}"
    assert launcher.tried == [
        ("g2-standard-4", ZONE_B),
        ("g2-standard-4", ZONE_A),
        ("n1-standard-8", ZONE_B),
    ]


def test_other_errors_are_not_retried_elsewhere() -> None:
    quota = LaunchError("QUOTA_EXCEEDED: no", "QUOTA_EXCEEDED")
    launcher = ScriptedLauncher({("g2-standard-4", ZONE_B): quota})
    with pytest.raises(LaunchError, match="QUOTA_EXCEEDED"):
        launch_with_fallback(launcher, "j", CONFIG)
    assert launcher.tried == [("g2-standard-4", ZONE_B)]


def test_when_everything_is_full_the_reasons_are_listed() -> None:
    everything = {(s.machine_type, z): EXHAUSTED for s in GPU_SHAPES for z in CONFIG.zones}
    with pytest.raises(LaunchError, match=r"no capacity anywhere.*g2-standard-4.*n1-standard-8"):
        launch_with_fallback(ScriptedLauncher(everything), "j", CONFIG)


def test_a_custom_shape_list_is_respected() -> None:
    only_cpu = WorkerConfig("p", "d", "b", "r", shapes=(Shape("x"),))
    assert launch_with_fallback(ScriptedLauncher({}), "j", only_cpu) == f"x in {ZONE_B}"
