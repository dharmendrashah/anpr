import pytest
from anpr_ml.launch import WorkerConfig, build_spec, vm_name_for

CONFIG = WorkerConfig(project="lh-jss", database="anpr-hub", bucket="hub", release="r1")


def test_the_worker_vm_is_named_after_its_job_with_the_anpr_prefix() -> None:
    assert vm_name_for("abc123") == "anpr-job-abc123"


@pytest.mark.parametrize("job_id", ["", "ABC", "a_b", "-x", "a b", "x" * 41, "a;rm"])
def test_job_ids_that_cannot_be_vm_names_are_rejected(job_id: str) -> None:
    with pytest.raises(ValueError, match="cannot be used"):
        vm_name_for(job_id)


def test_the_spec_runs_as_the_trainer_account_with_a_bounded_lifetime() -> None:
    spec = build_spec("abc123", CONFIG)
    assert spec.service_account == "anpr-trainer@lh-jss.iam.gserviceaccount.com"
    assert spec.max_run_hours == 4.0
    assert spec.machine_type == "g2-standard-4"
    assert spec.labels == {"anpr-job": "abc123"}
    assert "run-job --job-id abc123" in spec.startup_script
