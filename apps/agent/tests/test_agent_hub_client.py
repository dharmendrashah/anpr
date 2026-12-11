"""The hub client against a real local web server, so the headers and the body are the real ones."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from anpr_agent.hub import CommandOrder, HttpHub, HubError, _ack
from anpr_agent.hub import GateSeen as AgentGateSeen
from anpr_agent.hub import UpdateOrder as AgentUpdateOrder
from anpr_hub.agent_api import AgentAck, GateSeen, UpdateOrder

seen: dict[str, object] = {}
reply: dict[str, object] = {"status": 200, "body": b'{"ok": true, "poll_seconds": 30}'}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        seen.update(
            path=self.path,
            auth=self.headers["Authorization"],
            kind=self.headers["Content-Type"],
            body=json.loads(self.rfile.read(length)),
        )
        self.send_response(int(str(reply["status"])))
        self.end_headers()
        body = reply["body"]
        assert isinstance(body, bytes)
        self.wfile.write(body)

    def do_GET(self) -> None:
        seen.update(path=self.path, auth=self.headers["Authorization"])
        self.send_response(int(str(reply["status"])))
        self.end_headers()
        body = reply["body"]
        assert isinstance(body, bytes)
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def base_url() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    reply.update(status=200, body=b'{"ok": true, "poll_seconds": 30}')
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_a_report_is_posted_with_the_device_token(base_url: str) -> None:
    ack = HttpHub(base_url + "/", "secret-token").report({"agent_version": "0.1.0"})
    assert ack.poll_seconds == 30
    assert seen == {
        "path": "/api/agent/report",
        "auth": "Bearer secret-token",
        "kind": "application/json",
        "body": {"agent_version": "0.1.0"},
    }


@pytest.mark.parametrize("status", [401, 403, 422, 500])
def test_a_refusal_is_an_error_that_names_the_status(base_url: str, status: int) -> None:
    reply.update(status=status, body=b"{}")
    with pytest.raises(HubError, match=str(status)):
        HttpHub(base_url, "t").report({})


def test_an_answer_that_is_not_json_is_an_error(base_url: str) -> None:
    reply.update(body=b"<html>")
    with pytest.raises(HubError):
        HttpHub(base_url, "t").report({})


def test_nothing_listening_is_an_error_not_a_crash() -> None:
    with pytest.raises(HubError, match="could not reach"):
        HttpHub("http://127.0.0.1:9", "t", timeout=1.0).report({})


def test_the_hubs_own_answer_is_read_in_full() -> None:
    ack = _ack(
        AgentAck(
            ok=True,
            server_time="2026-12-11T10:00:00Z",
            poll_seconds=30,
            update=UpdateOrder(target="1.7.0", quiet=True),
            gate=GateSeen(
                software_version="1.6.0",
                last_seen_at="2026-12-11T09:59:50Z",
                models={"plate": "plate-1", "plate_digits": "d-1"},
                camera_status={"cam-1": "ok"},
                queue_depth=2,
            ),
        ).model_dump(mode="json")
    )
    assert ack.server_time == "2026-12-11T10:00:00Z"
    assert ack.update == AgentUpdateOrder("1.7.0", True)
    assert ack.gate == AgentGateSeen(
        "1.6.0", "2026-12-11T09:59:50Z", ("plate", "plate_digits"), {"cam-1": "ok"}, 2
    )


def test_an_answer_without_an_order_is_no_order() -> None:
    ack = _ack({"ok": True, "poll_seconds": 30, "server_time": "t", "update": None, "gate": None})
    assert (ack.update, ack.gate) == (None, None)


@pytest.mark.parametrize(
    "update",
    [{"target": 7, "quiet": True}, {"target": "1.7.0"}, {"target": "1.7.0", "quiet": "yes"}, "x"],
)
def test_an_odd_order_is_no_order_not_a_guess(update: object) -> None:
    assert _ack({"poll_seconds": 30, "update": update}).update is None


def test_a_public_file_is_fetched_without_the_token(base_url: str) -> None:
    reply.update(body=b"FILE")
    assert HttpHub(base_url, "secret-token").fetch("/anpr-agent.pyz") == b"FILE"
    assert (seen["path"], seen["auth"]) == ("/anpr-agent.pyz", None)


def test_a_file_the_hub_does_not_have_is_an_os_error(base_url: str) -> None:
    reply.update(status=404, body=b"")
    with pytest.raises(OSError, match="404"):
        HttpHub(base_url, "t").fetch("/anpr-agent.pyz")


def test_a_file_over_the_size_limit_is_refused(
    base_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("anpr_agent.hub.DOWNLOAD_LIMIT", 3)
    reply.update(body=b"FOUR")
    with pytest.raises(OSError, match="larger"):
        HttpHub(base_url, "t").fetch("/anpr-agent.pyz")


def test_the_hubs_command_key_is_read_with_the_token(base_url: str) -> None:
    reply.update(status=200, body=b'{"public_key": "PEM"}')
    assert HttpHub(base_url, "secret-token").command_key() == "PEM"
    assert (seen["path"], seen["auth"]) == ("/api/agent/command-key", "Bearer secret-token")


def test_a_hub_that_does_not_sign_has_no_command_key(base_url: str) -> None:
    reply.update(status=404, body=b"{}")
    assert HttpHub(base_url, "t").command_key() is None


def test_a_hub_that_fails_is_an_error_not_a_missing_key(base_url: str) -> None:
    reply.update(status=500, body=b"{}")
    with pytest.raises(HubError, match="500"):
        HttpHub(base_url, "t").command_key()


def test_a_signed_order_is_read_with_its_signature() -> None:
    ack = _ack(
        {
            "ok": True,
            "poll_seconds": 2,
            "command": {
                "id": "c1",
                "device_id": "gate-01",
                "kind": "shell",
                "text": "ls",
                "not_after": "2026-12-11T10:10:00Z",
                "signature": "c2ln",
            },
        }
    )
    assert ack.command == CommandOrder(
        "c1", "shell", "ls", "gate-01", "2026-12-11T10:10:00Z", "c2ln"
    )


def test_an_order_without_signing_fields_is_still_read() -> None:
    ack = _ack({"poll_seconds": 2, "command": {"id": "c1", "kind": "run", "text": "df -h"}})
    assert ack.command == CommandOrder("c1", "run", "df -h")
