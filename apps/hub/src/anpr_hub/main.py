"""Cloud Functions entry point (`--entry-point handler`)."""

from __future__ import annotations

from anpr_hub.wiring import create_handler_from_environment

handler = create_handler_from_environment()
