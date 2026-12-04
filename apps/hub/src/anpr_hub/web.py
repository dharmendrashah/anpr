"""Flask glue: turn a Flask request into the hub's own Request, and serve the dashboard files."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from anpr_hub.api import Hub
from anpr_hub.http import Request
from flask import Flask, jsonify, request, send_from_directory
from flask import Request as FlaskRequest
from flask import Response as FlaskResponse

MAX_BODY_BYTES = 1_000_000  # a review body is a few boxes; anything larger is a mistake


def create_app(hub: Hub, static_dir: Path | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES

    @app.route("/api/<path:rest>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def api(rest: str) -> FlaskResponse:
        body = request.get_json(silent=True) if request.data else None
        hub_request = Request(
            method=request.method,
            path=f"/api/{rest}",
            query=request.args.to_dict(),
            body=body,
            headers={key.lower(): value for key, value in request.headers.items()},
        )
        response = hub.handle(hub_request)
        reply = jsonify(response.body)
        reply.status_code = response.status
        reply.headers["Cache-Control"] = "no-store"
        return reply

    @app.errorhandler(413)
    def too_large(_: object) -> FlaskResponse:
        reply = jsonify({"error": "request body too large"})
        reply.status_code = 413
        return reply

    if static_dir is not None:
        root = static_dir.resolve()

        @app.route("/", defaults={"name": "index.html"})
        @app.route("/<path:name>")
        def static_file(name: str) -> FlaskResponse:
            wanted = (root / name).resolve()
            # unknown paths fall back to the single-page app; send_from_directory blocks escapes
            target = name if wanted.is_file() and root in wanted.parents else "index.html"
            reply = send_from_directory(root, target)
            if target == "index.html":
                reply.headers["Cache-Control"] = "no-cache"
            return reply

    return app


def make_handler(app: Flask) -> Callable[[FlaskRequest], FlaskResponse]:
    """Adapt the Flask app to Functions Framework, which wants a plain function of the request."""

    def handler(incoming: FlaskRequest) -> FlaskResponse:
        with app.request_context(incoming.environ):
            response: FlaskResponse = app.full_dispatch_request()
        return response

    return handler
