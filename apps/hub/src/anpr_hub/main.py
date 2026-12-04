"""Cloud Functions entry point (`--entry-point app`)."""

from __future__ import annotations

from anpr_hub.wiring import create_app_from_environment
from flask import Flask

app: Flask = create_app_from_environment()  # type: ignore[assignment]  # a Flask app by construction
