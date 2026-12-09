"""`anpr-edge --config /etc/anpr-edge/config.json`: run the gate until stopped."""

from __future__ import annotations

import argparse
import logging
import signal
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from anpr_edge.config import (
    ConfigError,
    EdgeConfig,
    load_config,
    read_backend_token,
    read_token,
)
from anpr_edge.modelstore import UpdateError
from anpr_edge.service import Service

logger = logging.getLogger(__name__)

# Where the container finds its configuration. Arguments given to `docker run` replace the image's
# default command, so `docker run image --check` must work without repeating the path.
DEFAULT_CONFIG = Path("/etc/anpr-edge/config.json")


def main(
    argv: Sequence[str] | None = None,
    *,
    build: Callable[[EdgeConfig, threading.Event], Service] | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="anpr-edge", description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--check", action="store_true", help="only check the configuration and token, then exit"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        config = load_config(args.config)
        read_token(config)
        if config.verification is not None:
            read_backend_token(config.verification)
    except ConfigError as error:
        logger.error("%s", error)
        return 2
    if args.check:
        logger.info("configuration is fine for device %s", config.device_id)
        return 0
    if build is None:
        from anpr_edge.wiring import build_service

        build = build_service
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    logger.info("starting gate %s (software %s)", config.device_id, config.software_version)
    try:
        service = build(config, stop)
    except UpdateError as error:
        logger.error("%s", error)
        return 1
    return service.run()
