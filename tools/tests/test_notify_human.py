import json
from pathlib import Path

import notify_human as nh
import pytest


@pytest.fixture
def config() -> nh.NotifyConfig:
    return nh.NotifyConfig(
        url="https://example.test/send",
        content_sid="HXabc",
        phone_numbers=("+910000000000",),
        variable="1",
    )


class RecordingPoster:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __call__(self, url: str, body: bytes) -> int:
        self.calls.append((url, json.loads(body)))
        return self.status


def test_payload_matches_the_template_contract(config: nh.NotifyConfig) -> None:
    assert nh.build_payload(config, "needs a decision") == {
        "content_sid": "HXabc",
        "phone_numbers": ["+910000000000"],
        "content_variables": {"1": "needs a decision"},
    }


def test_messages_become_one_trimmed_line() -> None:
    assert nh.clean_message("  line one\n\nline   two  ") == "line one line two"


def test_long_messages_are_cut_to_the_limit() -> None:
    cleaned = nh.clean_message("x" * 500)
    assert len(cleaned) == nh.MAX_MESSAGE_CHARS
    assert cleaned.endswith("...")


@pytest.mark.parametrize("message", ["", "   ", "\n\t"])
def test_empty_messages_are_rejected(message: str) -> None:
    with pytest.raises(ValueError, match="empty"):
        nh.clean_message(message)


def test_a_message_is_sent_once_and_the_time_is_remembered(
    config: nh.NotifyConfig, tmp_path: Path
) -> None:
    post, state = RecordingPoster(), tmp_path / "state.json"
    assert nh.send(config, "first", state_path=state, post=post, now=lambda: 1000.0) == "sent"
    assert len(post.calls) == 1
    assert json.loads(state.read_text())["last_sent_epoch"] == 1000.0


def test_a_second_message_inside_the_interval_is_skipped(
    config: nh.NotifyConfig, tmp_path: Path
) -> None:
    post, state = RecordingPoster(), tmp_path / "state.json"
    nh.send(config, "first", state_path=state, post=post, now=lambda: 1000.0)
    outcome = nh.send(
        config,
        "second",
        state_path=state,
        post=post,
        now=lambda: 1000.0 + 60,
        min_interval_seconds=1800,
    )
    assert outcome == "skipped"
    assert len(post.calls) == 1


def test_a_message_after_the_interval_is_sent(config: nh.NotifyConfig, tmp_path: Path) -> None:
    post, state = RecordingPoster(), tmp_path / "state.json"
    nh.send(config, "first", state_path=state, post=post, now=lambda: 1000.0)
    outcome = nh.send(
        config,
        "later",
        state_path=state,
        post=post,
        now=lambda: 1000.0 + 1801,
        min_interval_seconds=1800,
    )
    assert (outcome, len(post.calls)) == ("sent", 2)


def test_force_ignores_the_rate_limit(config: nh.NotifyConfig, tmp_path: Path) -> None:
    post, state = RecordingPoster(), tmp_path / "state.json"
    nh.send(config, "first", state_path=state, post=post, now=lambda: 1000.0)
    outcome = nh.send(config, "urgent", state_path=state, post=post, now=lambda: 1001.0, force=True)
    assert outcome == "sent"


def test_a_failed_send_raises_and_does_not_start_the_cooldown(
    config: nh.NotifyConfig, tmp_path: Path
) -> None:
    state = tmp_path / "state.json"
    with pytest.raises(OSError, match="HTTP 500"):
        nh.send(config, "x", state_path=state, post=RecordingPoster(status=500))
    assert not state.exists()


def test_a_broken_state_file_does_not_block_sending(
    config: nh.NotifyConfig, tmp_path: Path
) -> None:
    state = tmp_path / "state.json"
    state.write_text("not json")
    assert nh.send(config, "x", state_path=state, post=RecordingPoster()) == "sent"


def test_config_is_loaded_and_validated(tmp_path: Path) -> None:
    good = tmp_path / "n.json"
    good.write_text(
        json.dumps({"url": "https://a.test/x", "content_sid": "HX", "phone_numbers": ["+91"]})
    )
    assert nh.load_config(good).variable == "1"


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        json.dumps({"url": "https://a.test/x"}),  # missing fields
        json.dumps({"url": "http://insecure.test", "content_sid": "HX", "phone_numbers": ["+91"]}),
        json.dumps({"url": "https://a.test/x", "content_sid": "HX", "phone_numbers": []}),
    ],
)
def test_bad_config_is_rejected(content: str, tmp_path: Path) -> None:
    path = tmp_path / "n.json"
    path.write_text(content)
    with pytest.raises(nh.NotifyConfigError):
        nh.load_config(path)


def test_missing_config_is_reported(tmp_path: Path) -> None:
    with pytest.raises(nh.NotifyConfigError, match="not found"):
        nh.load_config(tmp_path / "absent.json")


def test_cli_reports_a_missing_config_without_sending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANPR_NOTIFY_CONFIG", str(tmp_path / "absent.json"))
    assert nh.main(["hello"]) == 2
    assert "not sent" in capsys.readouterr().err
