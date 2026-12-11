"""Bench run of the agent replacing its own file, with the real agent file and real processes.

Run it by hand: `uv run python tools/bench_agent_selfupdate.py` (about 3 minutes). It builds the
agent as the hub does, then builds changed copies: a good new version, one that fails its own
`--check`, one that passes it but crashes on every start, and one that runs but cannot reach the
hub. A small local hub serves them and asks the agent to update. A loop restarts the agent each
time it exits, the way systemd does. No Docker is needed: without it the agent just reports no
container. It does not prove anything about systemd or a Jetson.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_agent import SOURCE, build

PORT = 5056


class Hub:
    """What the agent talks to: it queues one command at a time and keeps what the agent sends."""

    def __init__(self, published: Path) -> None:
        self.published = published
        self.versions: list[str] = []
        self.results: list[tuple[str, int, str]] = []
        self.notes: list[str] = []
        self.queue: list[dict[str, str]] = []
        self.lock = threading.Lock()

    def push(self, command_id: str, action: str) -> None:
        with self.lock:
            self.queue.append({"id": command_id, "kind": "action", "text": action})


def make_handler(hub: Hub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path.endswith(".sha256"):
                digest = hashlib.sha256(hub.published.read_bytes()).hexdigest()
                self._send(f"{digest}  anpr-agent.pyz\n".encode())
            else:
                self._send(hub.published.read_bytes())

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/agent/report":
                hub.versions.append(body["agent_version"])
                if body.get("agent_note"):
                    hub.notes.append(body["agent_note"])
                ack: dict[str, object] = {
                    "ok": True,
                    "poll_seconds": 2,
                    "server_time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                with hub.lock:
                    if hub.queue:
                        ack["command"] = hub.queue.pop(0)
                self._send(json.dumps(ack).encode())
            elif self.path.endswith("/result"):
                command_id = self.path.split("/")[-2]
                hub.results.append((command_id, body["exit_code"], body["output"]))
                self._send(b"{}")
            else:
                self.send_error(404)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


class Supervisor:
    """Runs the agent and starts it again when it exits, like `Restart=always`."""

    def __init__(self, agent: Path, install: Path) -> None:
        self.agent, self.install = agent, install
        self.starts = 0
        self.stop = False
        self.process: subprocess.Popen[bytes] | None = None
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self.stop:
            self.starts += 1
            self.process = subprocess.Popen(
                [sys.executable, str(self.agent), "--install-dir", str(self.install)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.process.wait()
            time.sleep(1)

    def close(self) -> None:
        self.stop = True
        if self.process and self.process.poll() is None:
            self.process.kill()


def variant(work: Path, name: str, version: str, patches: list[tuple[str, str]]) -> Path:
    """The agent built from a changed copy of its source."""
    source = work / f"src-{name}"
    shutil.copytree(SOURCE, source, ignore=shutil.ignore_patterns("__pycache__"))
    init = source / "__init__.py"
    init.write_text(
        re.sub(r'__version__ = "[^"]*"', f'__version__ = "{version}"', init.read_text())
    )
    for old, new in patches:
        cli = source / "cli.py"
        text = cli.read_text()
        assert text.count(old) == 1, old
        cli.write_text(text.replace(old, new))
    return build(work / f"out-{name}", source)


def wait(what: str, test: Callable[[], object], seconds: float = 200) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return
        time.sleep(0.5)
    raise SystemExit(f"FAILED: {what}")


Check = Callable[[Hub, Supervisor, Path, str, str], None]


def run_case(work: Path, name: str, published: Path, expect: str, check: Check) -> None:
    case = work / f"case-{name}"
    (case / "state").mkdir(parents=True)
    hub = Hub(published)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(hub))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (case / "config.json").write_text(
        json.dumps(
            {
                "hub_url": f"http://127.0.0.1:{PORT}",
                "device_id": "bench",
                "cameras": [],
                "spool_dir": str(case / "state" / "spool"),
            }
        )
    )
    (case / "edge.env").write_text("ANPR_EDGE_TOKEN=bench\n")
    (case / "compose.yml").write_text("services: {}\n")
    agent = case / "anpr-agent.pyz"
    shutil.copy2(work / "out-base" / "anpr-agent.pyz", agent)
    original = hashlib.sha256(agent.read_bytes()).hexdigest()
    supervisor = Supervisor(agent, case)
    supervisor.thread.start()
    try:
        wait("the agent reports", lambda: hub.versions)
        hub.push("c1", "update_agent")
        wait("the update command is answered", lambda: hub.results)
        check(hub, supervisor, agent, original, expect)
        print(f"ok  {name}")
    finally:
        supervisor.close()
        server.shutdown()
        server.server_close()


def good(hub: Hub, supervisor: Supervisor, agent: Path, original: str, expect: str) -> None:
    assert hub.results[0][1] == 0, hub.results
    wait("the new version reports", lambda: hub.versions[-1] == expect)
    wait("the old file is dropped", lambda: not agent.with_name(agent.name + ".previous").exists())
    assert hashlib.sha256(agent.read_bytes()).hexdigest() != original
    assert not hub.notes


def refused_by_its_own_test(
    hub: Hub, supervisor: Supervisor, agent: Path, original: str, expect: str
) -> None:
    assert hub.results[0][1] == 1, hub.results
    assert "failed its own test" in hub.results[0][2]
    time.sleep(5)
    assert hashlib.sha256(agent.read_bytes()).hexdigest() == original
    assert hub.versions[-1] == expect
    assert supervisor.starts == 1  # it never even restarted


def put_back(hub: Hub, supervisor: Supervisor, agent: Path, original: str, expect: str) -> None:
    assert hub.results[0][1] == 0, hub.results
    wait(
        "the old file is put back",
        lambda: hashlib.sha256(agent.read_bytes()).hexdigest() == original,
    )
    wait("the old agent reports its note", lambda: hub.versions[-1] == expect and hub.notes)
    print("    note:", hub.notes[-1])


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work / "out-base")
        current = re.search(r'__version__ = "([^"]*)"', (SOURCE / "__init__.py").read_text())
        assert current
        base = current.group(1)
        new = variant(work, "good", "9.9.9", [])
        run_case(work, "a good new version replaces the old one", new, "9.9.9", good)
        bad_check = variant(
            work,
            "badcheck",
            "9.9.8",
            [
                (
                    "        collector.collect()\n        sys.stdout.write",
                    "        raise SystemExit(3)\n        sys.stdout.write",
                )
            ],
        )
        run_case(
            work,
            "a version that fails its own check is refused",
            bad_check,
            base,
            refused_by_its_own_test,
        )
        crash = variant(
            work,
            "crash",
            "9.9.7",
            [
                (
                    "    commands = build_commands(",
                    '    raise RuntimeError("boom")\n    commands = build_commands(',
                )
            ],
        )
        run_case(work, "a version that crashes on every start is undone", crash, base, put_back)
        deaf = variant(
            work,
            "deaf",
            "9.9.6",
            [
                (
                    "hub = HttpHub(config.hub_url, config.token)\n    if args.once",
                    'hub = HttpHub(config.hub_url + "/nowhere", config.token)\n    if args.once',
                )
            ],
        )
        run_case(
            work,
            "a version that cannot reach the hub is undone after two minutes",
            deaf,
            base,
            put_back,
        )
    print("all cases passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
