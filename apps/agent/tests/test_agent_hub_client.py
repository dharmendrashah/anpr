"""The hub client against a real local web server, so the headers and the body are the real ones."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from anpr_agent.hub import HttpHub, HubError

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
