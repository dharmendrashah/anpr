import json
import threading
from pathlib import Path
from typing import Any

import pytest
from anpr_edge.cli import main
from anpr_edge.config import EdgeConfig
from anpr_edge.service import Service

CONFIG: dict[str, Any] = {
    "device_id": "gate-01",
    "hub_url": "https://hub.example",
    "cameras": [{"id": "cam-1", "kind": "directory", "source": "/frames"}],
    "models": {"truck_front": "t.pt", "plate": "p.pt", "plate_digits": "d.pt"},
}


class StubService:
    def __init__(self, code: int) -> None:
        self.code = code

    def run(self) -> int:
        return self.code


def _config(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(CONFIG))
    return path


def test_a_bad_config_or_a_missing_token_exits_with_code_2_before_loading_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANPR_EDGE_TOKEN", raising=False)
    built: list[object] = []

    def build(config: EdgeConfig, stop: threading.Event) -> Service:
        built.append(config)
        raise AssertionError("must not start")

    assert main(["--config", str(tmp_path / "nope.json")], build=build) == 2
    assert main(["--config", str(_config(tmp_path))], build=build) == 2  # no token
    assert built == []


def test_check_only_validates_and_does_not_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANPR_EDGE_TOKEN", "t" * 30)

    def build(config: EdgeConfig, stop: threading.Event) -> Service:
        raise AssertionError("must not start")

    assert main(["--config", str(_config(tmp_path)), "--check"], build=build) == 0


@pytest.mark.parametrize("code", [0, 1])
def test_the_service_exit_code_becomes_the_process_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    monkeypatch.setenv("ANPR_EDGE_TOKEN", "t" * 30)

    def build(config: EdgeConfig, stop: threading.Event) -> Service:
        assert config.device_id == "gate-01"
        return StubService(code)  # type: ignore[return-value]

    assert main(["--config", str(_config(tmp_path))], build=build) == code


def test_a_configured_backend_without_its_token_stops_the_device_before_it_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANPR_EDGE_TOKEN", "t" * 30)
    monkeypatch.delenv("ANPR_BACKEND_TOKEN", raising=False)
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                **CONFIG,
                "verification": {"url": "https://backend.example/v", "weighbridge": "WB01"},
            }
        )
    )

    def build(config: EdgeConfig, stop: threading.Event) -> Service:
        raise AssertionError("must not start")

    assert main(["--config", str(path)], build=build) == 2
    monkeypatch.setenv("ANPR_BACKEND_TOKEN", "b" * 30)
    assert main(["--config", str(path), "--check"], build=build) == 0


def test_a_device_stopped_before_it_had_any_models_exits_with_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from anpr_edge.modelstore import UpdateError

    monkeypatch.setenv("ANPR_EDGE_TOKEN", "t" * 30)

    def build(config: EdgeConfig, stop: threading.Event) -> Service:
        raise UpdateError("stopped before any models were available")

    assert main(["--config", str(_config(tmp_path))], build=build) == 1


def test_the_container_path_is_the_default_so_check_works_on_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression L32: `docker run image --check` replaced the default command, losing --config."""
    from anpr_edge import cli

    monkeypatch.setenv("ANPR_EDGE_TOKEN", "t" * 30)
    monkeypatch.setattr(cli, "DEFAULT_CONFIG", _config(tmp_path))

    def build(config: EdgeConfig, stop: threading.Event) -> Service:
        raise AssertionError("must not start")

    assert main(["--check"], build=build) == 0
