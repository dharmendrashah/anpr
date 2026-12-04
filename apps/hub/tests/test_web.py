from pathlib import Path

import pytest
from anpr_hub.web import MAX_BODY_BYTES, create_app, make_handler
from flask import Flask
from flask import Response as FlaskResponse
from flask import request as flask_request
from flask.testing import FlaskClient
from hub_support import TOKEN, build_hub

AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(tmp_path: Path) -> FlaskClient:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>app</html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("outside")
    return create_app(build_hub().hub, tmp_path).test_client()


def test_api_calls_reach_the_hub_and_are_never_cached(client: FlaskClient) -> None:
    response = client.get("/api/health")
    assert (response.status_code, response.get_json()) == (200, {"ok": True})
    assert response.headers["Cache-Control"] == "no-store"


def test_the_token_is_read_from_the_authorization_header(client: FlaskClient) -> None:
    assert client.get("/api/stats").status_code == 401
    assert client.get("/api/stats", headers=AUTH).status_code == 200


def test_query_strings_and_json_bodies_are_passed_on(client: FlaskClient) -> None:
    assert client.get("/api/images?limit=0", headers=AUTH).status_code == 422
    assert client.post("/api/jobs", json={"kind": "mine"}, headers=AUTH).status_code == 422


def test_malformed_json_is_a_clean_422_not_a_crash(client: FlaskClient) -> None:
    response = client.post(
        "/api/jobs", data="{not json", content_type="application/json", headers=AUTH
    )
    assert response.status_code == 422


def test_oversized_bodies_are_refused(client: FlaskClient) -> None:
    response = client.post("/api/jobs", data="x" * (MAX_BODY_BYTES + 1), headers=AUTH)
    assert response.status_code == 413


def test_the_dashboard_is_served_from_the_same_address(client: FlaskClient) -> None:
    assert b"app" in client.get("/").data
    assert client.get("/assets/app.js").data == b"console.log(1)"


def test_unknown_pages_fall_back_to_the_app_and_cannot_escape_the_folder(
    client: FlaskClient,
) -> None:
    assert b"app" in client.get("/review/42").data
    assert b"outside" not in client.get("/..%2fsecret.txt").data
    assert b"outside" not in client.get("/../secret.txt").data


def test_unknown_api_paths_are_json_404s_not_the_app(client: FlaskClient) -> None:
    response = client.get("/api/nothing", headers=AUTH)
    assert response.status_code == 404
    assert response.get_json() == {"error": "not found"}


def test_without_a_static_folder_only_the_api_exists(tmp_path: Path) -> None:
    api_only = create_app(build_hub().hub).test_client()
    assert api_only.get("/").status_code == 404
    assert api_only.get("/api/health").status_code == 200


def test_the_functions_framework_handler_serves_the_same_app(tmp_path: Path) -> None:
    """Regression: Functions Framework refused a Flask app as the entry point (L15)."""
    (tmp_path / "index.html").write_text("<html>app</html>")
    handler = make_handler(create_app(build_hub().hub, tmp_path))
    outer = Flask("functions-framework")  # what Functions Framework does with the function

    @outer.route("/", defaults={"path": ""})
    @outer.route("/<path:path>")
    def view(path: str) -> FlaskResponse:
        reply: FlaskResponse = handler(flask_request)
        return reply

    client = outer.test_client()
    assert client.get("/api/health").get_json() == {"ok": True}
    assert b"app" in client.get("/").data
    assert client.get("/api/stats").status_code == 401
    assert callable(handler)
