"""Bench run of the agent's software update, with real Docker and a stand-in gate.

Run it by hand on a computer with Docker: `uv run python tools/bench_agent_update.py`. It starts a
local image registry and a small hub, builds stand-in gate images (good, crash loop, no models,
refusing its check), starts a gate from one of them, and runs the real agent against it while the
"owner" asks for each version in turn. It proves the Docker, compose and file handling that unit
tests only fake. It does not prove anything about a Jetson or the NVIDIA runtime.

Two limits are lowered so the run takes minutes (the image name and the 4-minute watch window);
nothing else in the agent is changed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 5055
REPO = f"localhost:{PORT}/anpr-bench"
REGISTRY = "anpr-bench-registry"
WINDOW_S = 60

GATE = """\
import json, os, sys, time, urllib.request
mode, version = os.environ["MODE"], os.environ["VERSION"]
if "--check" in sys.argv:
    sys.exit(1 if mode == "badcheck" else 0)
started = time.time()
while True:
    body = {"version": version, "models": {} if mode == "nomodels" else
            {"plate": "p", "plate_digits": "d", "truck_front": "t"}}
    try:
        urllib.request.urlopen(urllib.request.Request(
            os.environ["HEARTBEAT_URL"], json.dumps(body).encode()), timeout=3)
    except OSError:
        pass
    if mode == "crash" and time.time() - started > 3:
        sys.exit(1)
    time.sleep(2)
"""
DOCKERFILE = """\
FROM python:3.10-slim
ARG VERSION
ARG MODE
ENV VERSION=$VERSION MODE=$MODE
COPY gate.py /gate.py
ENTRYPOINT ["python", "/gate.py"]
"""
COMPOSE = """\
name: anpr-bench
services:
  edge:
    image: ${ANPR_IMAGE:?set in .env}
    restart: unless-stopped
    env_file: ./edge.env
    volumes:
      - ./config.json:/etc/anpr-edge/config.json:ro
"""

# version, mode of the stand-in image
IMAGES = {
    "1.6.0": "good",
    "1.7.0": "good",
    "1.8.0": "crash",
    "1.9.0": "badcheck",
    "1.10.0": "nomodels",
    "1.11.0": "good",
}


def run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    done = subprocess.run(args, capture_output=True, text=True, cwd=cwd, check=False)
    if check and done.returncode != 0:
        raise SystemExit(f"{' '.join(args)} failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


class BenchHub:
    """Remembers what the stand-in gate last said and answers the agent like the real hub."""

    def __init__(self) -> None:
        self.target: str | None = None
        self.heartbeat: dict[str, object] = {}
        self.heartbeat_at = 0.0
        self.reports: list[dict[str, object]] = []
        self.server = ThreadingHTTPServer(("0.0.0.0", 0), self._handler())

    @property
    def port(self) -> int:
        return int(self.server.server_port)

    def start(self) -> None:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _gate_view(self) -> dict[str, object] | None:
        if not self.heartbeat:
            return None
        models = self.heartbeat["models"]
        assert isinstance(models, dict)
        return {
            "software_version": self.heartbeat["version"],
            "last_seen_at": _iso(self.heartbeat_at),
            "models": models,
            "camera_status": {},
            "queue_depth": 0,
        }

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        hub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                answer: dict[str, object] = {"ok": True}
                if self.path == "/heartbeat":
                    hub.heartbeat, hub.heartbeat_at = body, time.time()
                else:
                    hub.reports.append(body)
                    answer = {
                        "ok": True,
                        "server_time": _iso(time.time()),
                        "poll_seconds": 10,
                        "update": None
                        if hub.target is None
                        else {"target": hub.target, "quiet": True},
                        "gate": hub._gate_view(),
                    }
                payload = json.dumps(answer).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, format: str, *args: object) -> None:
                return None

        return Handler


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_images(work: Path) -> None:
    context = work / "image"
    context.mkdir()
    (context / "gate.py").write_text(GATE)
    (context / "Dockerfile").write_text(DOCKERFILE)
    for version, mode in IMAGES.items():
        tag = f"{REPO}:{version}-cpu"
        run(
            "docker", "build", "-q", "--build-arg", f"VERSION={version}",
            "--build-arg", f"MODE={mode}", "-t", tag, str(context),
        )  # fmt: skip
        run("docker", "push", "-q", tag)
    # The gate's running image stays; every other version has to be downloaded for real.
    for version in IMAGES:
        if version != "1.6.0":
            run("docker", "rmi", f"{REPO}:{version}-cpu")


def write_gate(install: Path, hub: BenchHub) -> None:
    install.mkdir(parents=True)
    (install / "compose.yml").write_text(COMPOSE)
    (install / ".env").write_text(f"ANPR_IMAGE={REPO}:1.6.0-cpu\n")
    (install / "edge.env").write_text(
        f"ANPR_EDGE_TOKEN=bench\nHEARTBEAT_URL=http://host.docker.internal:{hub.port}/heartbeat\n"
    )
    config = {"hub_url": f"http://127.0.0.1:{hub.port}", "cameras": []}
    config["spool_dir"] = str(install.parent / "state" / "spool")
    (install / "config.json").write_text(json.dumps(config))


def start_agent(install: Path) -> subprocess.Popen[bytes]:
    log = (install.parent / "agent.log").open("ab")
    return subprocess.Popen(
        [sys.executable, __file__, "--agent", str(install)], stdout=log, stderr=log
    )


@dataclass
class Result:
    name: str
    wanted: str
    state: str
    note: str
    running: str
    seconds: float

    @property
    def passed(self) -> bool:
        return self.state == self.wanted


def wait_for(hub: BenchHub, install: Path, name: str, wanted: str, limit: float) -> Result:
    started = time.time()
    seen_updating = False
    last: dict[str, object] = {}
    state = "no report"
    while time.time() - started < limit:
        time.sleep(1)
        if not hub.reports:
            continue
        last = hub.reports[-1]
        state = str(last.get("update_state"))
        seen_updating = seen_updating or state == "updating"
        if seen_updating and state in ("done", "failed", "rolled_back"):
            break
    else:
        state = f"timeout({state})"
    running = (install / ".env").read_text().strip().rsplit(":", 1)[-1]
    return Result(name, wanted, state, str(last.get("update_note")), running, time.time() - started)


def phase(install: Path) -> str:
    try:
        return str(
            json.loads((install.parent / "state" / "agent-update.json").read_text())["phase"]
        )
    except (OSError, ValueError, KeyError):
        return ""


def bench() -> int:
    work = Path(tempfile.mkdtemp(prefix="anpr-bench-"))
    hub = BenchHub()
    hub.start()
    install = work / "gate"
    results: list[Result] = []
    agent: subprocess.Popen[bytes] | None = None
    run("docker", "rm", "-f", REGISTRY, check=False)
    try:
        run("docker", "run", "-d", "--name", REGISTRY, "-p", f"{PORT}:5000", "registry:2")
        time.sleep(2)
        build_images(work)
        write_gate(install, hub)
        run("docker", "compose", "-f", str(install / "compose.yml"), "up", "-d")
        deadline = time.time() + 30
        while not hub.heartbeat and time.time() < deadline:
            time.sleep(1)
        assert hub.heartbeat, "the stand-in gate never reported"
        agent = start_agent(install)

        for name, target, wanted in [
            ("a good new version", "1.7.0", "done"),
            ("a version that crashes", "1.8.0", "rolled_back"),
            ("a version that refuses its check", "1.9.0", "failed"),
            ("a version that is not in the registry", "2.0.0", "failed"),
            ("a version that loads no models", "1.10.0", "rolled_back"),
        ]:
            hub.target = target
            results.append(wait_for(hub, install, name, wanted, 300))

        hub.target = "1.11.0"
        deadline = time.time() + 120
        while phase(install) != "verifying" and time.time() < deadline:
            time.sleep(0.5)
        assert agent is not None
        agent.send_signal(signal.SIGKILL)
        agent.wait()
        interrupted = phase(install)
        hub.reports.clear()
        agent = start_agent(install)
        result = wait_for(hub, install, f"agent killed while {interrupted}", "done", 300)
        results.append(result)
    finally:
        if agent is not None and agent.poll() is None:
            agent.terminate()
        sys.stdout.write(f"work dir: {work}\n")
        run("docker", "compose", "-f", str(install / "compose.yml"), "down", check=False)
        run("docker", "rm", "-f", REGISTRY, check=False)
        for version in IMAGES:
            run("docker", "rmi", "-f", f"{REPO}:{version}-cpu", check=False)

    for r in results:
        mark = "ok  " if r.passed else "FAIL"
        sys.stdout.write(
            f"{mark} {r.name}: wanted {r.wanted}, got {r.state}, running {r.running}, "
            f"{r.seconds:.0f}s, {r.note}\n"
        )
    shutil.copy(work / "agent.log", work.parent / "anpr-bench-agent.log")
    return 0 if all(r.passed for r in results) else 1


def agent_main(install: Path) -> int:
    """The real agent, with the image repository and the watch window changed for the bench."""
    from anpr_agent import update
    from anpr_agent.cli import main

    update.IMAGE_REPO = REPO
    update._IMAGE = re.compile(re.escape(REPO) + r":(\d+\.\d+\.\d+)(-cpu)?")
    update.VERIFY_WINDOW_S = WINDOW_S
    return main(["--install-dir", str(install)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", type=Path)
    options = parser.parse_args()
    sys.exit(agent_main(options.agent) if options.agent else bench())
