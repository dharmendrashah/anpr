import json
from pathlib import Path

import pytest
from anpr_agent.config import ConfigError, load_config

CONFIG = {
    "device_id": "gate-01",
    "hub_url": "https://hub.example/",
    "cameras": [
        {"id": "left", "kind": "rtsp", "source": "rtsp://admin:s3cret@172.19.22.10:554/stream"},
        {"id": "bench", "kind": "video", "source": "/clips/a.mp4"},
        {"id": "right", "kind": "rtsp", "source": "rtsp://172.19.22.11/stream"},
    ],
    "spool_dir": "/var/lib/anpr-edge/spool",
    "verification": {"url": "https://backend.example/api/x", "weighbridge": "WB1"},
}


def _install(
    tmp_path: Path, config: object = CONFIG, env: str = "ANPR_EDGE_TOKEN=tok-123\n"
) -> Path:
    (tmp_path / "config.json").write_text(json.dumps(config))
    (tmp_path / "edge.env").write_text(env)
    return tmp_path


def test_the_gates_own_files_give_the_hub_the_token_and_where_to_probe(tmp_path: Path) -> None:
    config = load_config(_install(tmp_path))
    assert (config.hub_url, config.token) == ("https://hub.example", "tok-123")
    assert config.compose_file == tmp_path / "compose.yml"
    assert str(config.state_dir) == "/var/lib/anpr-edge"
    assert config.targets == {
        "hub": ("hub.example", 443),
        "camera-left": ("172.19.22.10", 554),
        "camera-right": ("172.19.22.11", 554),
        "backend": ("backend.example", 443),
    }


def test_the_cameras_password_does_not_leave_the_config(tmp_path: Path) -> None:
    assert "s3cret" not in repr(load_config(_install(tmp_path)))


def test_the_env_file_may_have_comments_quotes_and_other_variables(tmp_path: Path) -> None:
    env = '# the token\nANPR_BACKEND_TOKEN=other\nANPR_EDGE_TOKEN="quoted-tok"\n'
    assert load_config(_install(tmp_path, env=env)).token == "quoted-tok"


@pytest.mark.parametrize(
    ("config", "env", "message"),
    [
        (CONFIG, "", "ANPR_EDGE_TOKEN is missing"),
        ({**CONFIG, "hub_url": "nonsense"}, "ANPR_EDGE_TOKEN=t\n", "not what the gate writes"),
        (
            {k: v for k, v in CONFIG.items() if k != "hub_url"},
            "ANPR_EDGE_TOKEN=t\n",
            "not what the gate writes",
        ),
        ([1, 2], "ANPR_EDGE_TOKEN=t\n", "not what the gate writes"),
    ],
)
def test_unusable_files_say_what_is_wrong(
    tmp_path: Path, config: object, env: str, message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        load_config(_install(tmp_path, config, env))


def test_missing_files_are_named(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"config\.json"):
        load_config(tmp_path)
    (tmp_path / "config.json").write_text(json.dumps(CONFIG))
    with pytest.raises(ConfigError, match=r"edge\.env"):
        load_config(tmp_path)


def test_the_gates_name_is_kept_for_checking_who_a_command_is_for(tmp_path: Path) -> None:
    assert load_config(_install(tmp_path)).device_id == "gate-01"
    assert load_config(_install(tmp_path, {**CONFIG, "device_id": None})).device_id == "None"
    without = {k: v for k, v in CONFIG.items() if k != "device_id"}
    assert load_config(_install(tmp_path, without)).device_id == ""


def test_secret_values_are_collected_for_hiding_and_stay_out_of_the_text_form(
    tmp_path: Path,
) -> None:
    env = "ANPR_EDGE_TOKEN=tok-123\nANPR_BACKEND_TOKEN=back-456\nHOME_DIR=/root\nX_PASS=ab\n"
    config = load_config(_install(tmp_path, env=env))
    assert set(config.secrets) == {"tok-123", "back-456", "s3cret"}  # "ab" is too short to hide
    assert "back-456" not in repr(config)


def test_a_camera_password_with_escapes_is_hidden_in_both_forms(tmp_path: Path) -> None:
    cameras = [{"id": "a", "kind": "rtsp", "source": "rtsp://admin:p%40ss%21@10.0.0.2/x"}]
    secrets = load_config(_install(tmp_path, {**CONFIG, "cameras": cameras})).secrets
    assert {"p@ss!", "p%40ss%21"} <= set(secrets)
