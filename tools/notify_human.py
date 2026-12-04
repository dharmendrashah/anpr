#!/usr/bin/env python3
"""Send the human an urgent WhatsApp message through the configured template endpoint.

Use it only when a person must look at the session: a blocking decision, the spend cap reached,
a security problem, or a cloud job that did not clean up. Routine progress goes in the status file.

    uv run python tools/notify_human.py "Need a decision: <short reason>"

The endpoint, template id and phone number live in `.creds/notify.json` (never committed). The
message is one line of at most 140 characters and must not contain secrets. To stop the session
spamming, at most one message is sent per interval (30 minutes by default) unless --force is used.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / ".creds" / "notify.json"
DEFAULT_STATE = Path(__file__).resolve().parent.parent / ".data" / "notify-state.json"
MAX_MESSAGE_CHARS = 140
DEFAULT_INTERVAL_SECONDS = 30 * 60
REQUEST_TIMEOUT_SECONDS = 15

Poster = Callable[[str, bytes], int]


class NotifyConfigError(ValueError):
    """The notification config is missing or incomplete."""


@dataclass(frozen=True)
class NotifyConfig:
    url: str
    content_sid: str
    phone_numbers: tuple[str, ...]
    variable: str


def load_config(path: Path) -> NotifyConfig:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise NotifyConfigError(f"notification config not found: {path}") from error
    except json.JSONDecodeError as error:
        raise NotifyConfigError(f"notification config is not valid JSON: {path}") from error
    try:
        numbers = tuple(str(number) for number in raw["phone_numbers"])
        config = NotifyConfig(
            url=str(raw["url"]),
            content_sid=str(raw["content_sid"]),
            phone_numbers=numbers,
            variable=str(raw.get("variable", "1")),
        )
    except KeyError as error:
        raise NotifyConfigError(f"notification config is missing {error}") from error
    if not config.url.startswith("https://") or not config.phone_numbers:
        raise NotifyConfigError("notification config needs an https url and a phone number")
    return config


def clean_message(message: str) -> str:
    """One line, trimmed, at most MAX_MESSAGE_CHARS characters."""
    single_line = " ".join(message.split())
    if not single_line:
        raise ValueError("message must not be empty")
    if len(single_line) <= MAX_MESSAGE_CHARS:
        return single_line
    return single_line[: MAX_MESSAGE_CHARS - 3].rstrip() + "..."


def build_payload(config: NotifyConfig, message: str) -> dict[str, object]:
    return {
        "content_sid": config.content_sid,
        "phone_numbers": list(config.phone_numbers),
        "content_variables": {config.variable: clean_message(message)},
    }


def _read_last_sent(state_path: Path) -> float | None:
    try:
        value = json.loads(state_path.read_text(encoding="utf-8")).get("last_sent_epoch")
    except (FileNotFoundError, json.JSONDecodeError):
        return None
    return float(value) if isinstance(value, int | float) else None


def _write_last_sent(state_path: Path, when: float) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"last_sent_epoch": when}), encoding="utf-8")
    temporary.replace(state_path)


def post_json(url: str, body: bytes) -> int:
    """POST JSON and return the HTTP status code. Network errors raise OSError."""
    request = urllib.request.Request(
        url, data=body, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        return int(error.code)


def send(
    config: NotifyConfig,
    message: str,
    *,
    state_path: Path,
    post: Poster = post_json,
    now: Callable[[], float] = time.time,
    min_interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
    force: bool = False,
) -> str:
    """Send the message. Returns "sent" or "skipped" (rate limited); raises on failure."""
    current = now()
    last = _read_last_sent(state_path)
    if not force and last is not None and current - last < min_interval_seconds:
        return "skipped"
    body = json.dumps(build_payload(config, message)).encode("utf-8")
    status = post(config.url, body)
    if not 200 <= status < 300:
        raise OSError(f"notification endpoint answered HTTP {status}")
    _write_last_sent(state_path, current)
    return "sent"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Send the human an urgent WhatsApp message.")
    parser.add_argument("message", help=f"One line, at most {MAX_MESSAGE_CHARS} characters")
    parser.add_argument("--force", action="store_true", help="Ignore the rate limit")
    args = parser.parse_args(argv)

    config_path = Path(os.environ.get("ANPR_NOTIFY_CONFIG", str(DEFAULT_CONFIG)))
    try:
        config = load_config(config_path)
        outcome = send(config, args.message, state_path=DEFAULT_STATE, force=args.force)
    except (NotifyConfigError, ValueError) as error:
        print(f"not sent: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"not sent: {error}", file=sys.stderr)
        return 1
    print(f"notification {outcome}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
