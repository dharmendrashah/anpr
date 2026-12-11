"""The agent's command line. Run with no options it reports to the hub until it is stopped."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from anpr_agent import __version__
from anpr_agent.cleanup import Cleaner
from anpr_agent.collect import Collector, TcpProber
from anpr_agent.commands import CommandRunner
from anpr_agent.config import AgentConfig, ConfigError, load_config
from anpr_agent.docker import ComposeDocker, DockerImages
from anpr_agent.host import LinuxHost
from anpr_agent.hub import HttpHub, HubError
from anpr_agent.loop import Agent
from anpr_agent.selfupdate import SelfUpdater, SwapState
from anpr_agent.shell import SubprocessShell
from anpr_agent.trust import Trust
from anpr_agent.update import IMAGE_REPO, Updater
from anpr_agent.update_files import EnvFileImage, JsonStateStore

DEFAULT_INSTALL_DIR = "/opt/anpr-edge"
log = logging.getLogger("anpr_agent")


def build_collector(config: AgentConfig) -> Collector:
    shell = SubprocessShell()
    return Collector(
        __version__,
        LinuxHost(shell, disk_paths=("/", str(config.state_dir))),
        ComposeDocker(shell, config.compose_file),
        TcpProber(),
        config.targets,
    )


def build_updater(config: AgentConfig) -> Updater:
    return Updater(
        ComposeDocker(SubprocessShell(), config.compose_file),
        EnvFileImage(config.compose_file.with_name(".env"), config.compose_file),
        JsonStateStore(config.state_dir / "agent-update.json"),
        time.monotonic,
    )


def build_cleaner(config: AgentConfig) -> Cleaner:
    current = EnvFileImage(config.compose_file.with_name(".env"), config.compose_file).current
    return Cleaner(DockerImages(SubprocessShell()), current, IMAGE_REPO, time.monotonic)


def build_swap(config: AgentConfig, hub: HttpHub, install_dir: Path) -> SelfUpdater:
    running = Path(sys.argv[0]).resolve()
    return SelfUpdater(
        hub,
        SubprocessShell(),
        running if running.suffix == ".pyz" else None,
        install_dir,
        SwapState(config.state_dir / "agent-swap.json"),
        __version__,
        time.monotonic,
    )


def build_commands(
    config: AgentConfig,
    collector: Collector,
    cleaner: Cleaner,
    updater: Updater,
    swap: SelfUpdater,
    hub: HttpHub,
) -> CommandRunner:
    shell = SubprocessShell()
    gate = ComposeDocker(shell, config.compose_file)
    trust = Trust(config.state_dir, config.device_id, hub, time.monotonic)
    return CommandRunner(
        shell,
        collector,
        gate,
        cleaner,
        swap,
        lambda: not updater.settled(),
        trust,
        config.secrets,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="anpr-agent", description=__doc__)
    parser.add_argument("--install-dir", default=DEFAULT_INSTALL_DIR, type=Path)
    parser.add_argument("--version", action="version", version=__version__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--print", action="store_true", help="show one report, send nothing")
    mode.add_argument("--once", action="store_true", help="send one report and stop")
    mode.add_argument("--check", action="store_true", help="read the machine once and stop")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)

    try:
        config = load_config(args.install_dir)
    except ConfigError as problem:
        log.error("%s", problem)
        return 2
    collector = build_collector(config)
    if args.print:
        sys.stdout.write(json.dumps(collector.collect().to_json(), indent=2) + "\n")
        return 0
    if args.check:  # a new agent file runs this before it replaces the old one
        collector.collect()
        sys.stdout.write(f"ok {__version__}\n")
        return 0
    hub = HttpHub(config.hub_url, config.token)
    if args.once:
        try:
            hub.report(collector.collect().to_json())
        except HubError as problem:
            log.error("%s", problem)
            return 1
        return 0
    log.info("anpr-agent %s reporting to %s", __version__, config.hub_url)
    updater, cleaner = build_updater(config), build_cleaner(config)
    swap = build_swap(config, hub, args.install_dir)
    if not swap.on_start():
        return 0  # the old file was put back; systemd starts it
    commands = build_commands(config, collector, cleaner, updater, swap, hub)
    Agent(collector, hub, time.sleep, updater, cleaner, commands, swap).run()
    return 0
