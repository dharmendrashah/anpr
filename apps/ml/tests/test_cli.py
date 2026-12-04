import json
from pathlib import Path

import pytest
from anpr_core.jobs import JobKind, JobStatus
from anpr_core.models import ModelStatus
from anpr_gcp.compute import VmSpec
from anpr_ml.cli import main
from anpr_ml.handlers import Services
from anpr_ml.wiring import CloudConfig
from support import build_services


class FakeLauncher:
    def __init__(self) -> None:
        self.specs: list[VmSpec] = []

    def launch(self, spec: VmSpec) -> None:
        self.specs.append(spec)


def _run(
    services: Services,
    *argv: str,
    capsys: pytest.CaptureFixture[str],
    launcher: FakeLauncher | None = None,
) -> tuple[int, str]:
    def factory(config: CloudConfig) -> Services:
        return services

    chosen = launcher or FakeLauncher()
    code = main(list(argv), services_factory=factory, launcher_factory=lambda: chosen)
    return code, capsys.readouterr().out.strip()


def test_register_baseline_makes_a_champion(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services = build_services(tmp_path)
    weights = tmp_path / "plate.pt"
    weights.write_bytes(b"previous plate model")
    code, out = _run(
        services, "register-baseline", "--task", "plate", "--weights", str(weights), capsys=capsys
    )
    assert code == 0
    record = services.models.get(out)
    assert record is not None
    assert record.status is ModelStatus.CHAMPION
    assert services.store.read_bytes(record.weights_uri) == b"previous plate model"


def test_enqueue_creates_a_queued_job_and_prints_its_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services = build_services(tmp_path)
    code, job_id = _run(
        services,
        "enqueue",
        "--kind",
        "ingest",
        "--params",
        '{"prefix": "gs://hub/images/"}',
        capsys=capsys,
    )
    job = services.jobs.get(job_id)
    assert code == 0
    assert job is not None
    assert (job.kind, job.status, job.params) == (
        JobKind.INGEST,
        JobStatus.QUEUED,
        {"prefix": "gs://hub/images/"},
    )


def test_enqueue_refuses_to_overwrite_an_existing_job(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services = build_services(tmp_path)
    _run(
        services,
        "enqueue",
        "--kind",
        "ingest",
        "--job-id",
        "j1",
        "--params",
        '{"prefix": "p"}',
        capsys=capsys,
    )
    code, _ = _run(services, "enqueue", "--kind", "ingest", "--job-id", "j1", capsys=capsys)
    assert code == 2


@pytest.mark.parametrize("params", ["not json", "[1, 2]", '"text"'])
def test_enqueue_rejects_params_that_are_not_a_json_object(
    tmp_path: Path, params: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = _run(
        build_services(tmp_path), "enqueue", "--kind", "train", "--params", params, capsys=capsys
    )
    assert code == 2


def test_run_job_reports_success_with_exit_code_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services = build_services(tmp_path)
    _, job_id = _run(
        services,
        "enqueue",
        "--kind",
        "ingest",
        "--params",
        '{"prefix": "gs://hub/none/"}',
        capsys=capsys,
    )
    code, out = _run(services, "run-job", "--job-id", job_id, capsys=capsys)
    assert code == 0
    assert json.loads(out)["status"] == "succeeded"


def test_run_job_exits_with_one_when_the_job_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services = build_services(tmp_path, champions=False)
    _, job_id = _run(services, "enqueue", "--kind", "prelabel", capsys=capsys)
    code, out = _run(services, "run-job", "--job-id", job_id, capsys=capsys)
    assert code == 1
    assert "champion" in json.loads(out)["message"]


def test_an_unknown_job_or_task_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services = build_services(tmp_path)
    assert _run(services, "run-job", "--job-id", "nope", capsys=capsys)[0] == 2
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"x")
    code, _ = _run(
        services, "register-baseline", "--task", "bus", "--weights", str(weights), capsys=capsys
    )
    assert code == 2


def test_launch_starts_a_worker_for_a_queued_job(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services, launcher = build_services(tmp_path), FakeLauncher()
    _run(
        services,
        "enqueue",
        "--kind",
        "ingest",
        "--job-id",
        "j1",
        "--params",
        '{"prefix": "p"}',
        capsys=capsys,
    )
    code, out = _run(
        services,
        "launch",
        "--job-id",
        "j1",
        "--release",
        "abc123",
        "--max-hours",
        "2",
        capsys=capsys,
        launcher=launcher,
    )
    assert code == 0
    assert out == "launched anpr-job-j1 on e2-standard-4 in asia-south1-b"
    [spec] = launcher.specs
    assert spec.name == "anpr-job-j1"
    assert spec.max_run_hours == 2.0
    assert spec.machine_type == "e2-standard-4"  # ingest needs no GPU
    assert "gs://anpr-hub-lh-jss/releases/abc123/*.whl" in spec.startup_script


def test_launch_refuses_jobs_that_are_not_queued_or_do_not_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    services, launcher = build_services(tmp_path), FakeLauncher()
    _run(
        services,
        "enqueue",
        "--kind",
        "ingest",
        "--job-id",
        "j1",
        "--params",
        '{"prefix": "gs://hub/none/"}',
        capsys=capsys,
    )
    _run(services, "run-job", "--job-id", "j1", capsys=capsys)  # now succeeded
    assert (
        _run(
            services, "launch", "--job-id", "j1", "--release", "r", capsys=capsys, launcher=launcher
        )[0]
        == 2
    )
    assert (
        _run(
            services,
            "launch",
            "--job-id",
            "ghost",
            "--release",
            "r",
            capsys=capsys,
            launcher=launcher,
        )[0]
        == 2
    )
    assert launcher.specs == []
