"""An address holding a NUL or another control character answers a 404, never a 500 (NEXT-86).

The web UI fallback maps an address to a file under the built UI. A NUL in the address made that
mapping raise, and the error handler answered ``500`` with raw JSON for ``/bots/%00`` and
``/datasets/%00``. The id routes of the API are asked the same way.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
INDEX = "<!doctype html><html><body>the app</body></html>"
BODY_KEYS = {"kind", "message", "details", "problems", "request_id"}
CONTROL = ["%00", "%01", "%08", "%09", "%0d", "%1b", "%1f", "%7f"]


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> FastAPI:
    root = tmp_path_factory.mktemp("nul_path")
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX)
    settings = load_settings({"VT_HOME": str(root / "home")}).ensure()
    return create_app(settings, web_dist=dist)


@pytest.fixture(scope="module")
def client(app: FastAPI) -> Iterator[TestClient]:
    # A server error is the answer under test: return it, do not re-raise it into the test.
    with TestClient(app, raise_server_exceptions=False, headers=HEADERS) as c:
        yield c


def _is_not_found(response: httpx.Response) -> None:
    assert response.status_code == 404, response.text
    error = response.json()["error"]
    assert set(error) == BODY_KEYS
    assert error["kind"] == "NOT_FOUND"
    assert error["request_id"].startswith("q_")


@pytest.mark.parametrize("route", ["bots", "datasets", "runs", "alphas", "strategies", "optimize"])
def test_ui_address_with_an_encoded_nul_is_a_404(client: TestClient, route: str) -> None:
    _is_not_found(client.get(f"/{route}/%00"))


@pytest.mark.parametrize("char", CONTROL)
def test_ui_address_with_a_control_character_is_a_404(client: TestClient, char: str) -> None:
    _is_not_found(client.get(f"/bots/x{char}y"))
    _is_not_found(client.get(f"/datasets/ab{char}cd"))
    # A control character that ends the address is the same fault; it must not be a 500.
    assert client.get(f"/bots/{char}").status_code in {200, 404}


def test_ui_address_with_a_newline_is_a_404(client: TestClient) -> None:
    """The route pattern of the fallback does not match a newline, so the router answers."""
    assert client.get("/bots/x%0ay").status_code == 404
    assert client.get("/bots/%0a").status_code in {200, 404}


def test_ui_address_that_is_only_a_nul_is_a_404(client: TestClient) -> None:
    _is_not_found(client.get("/%00"))


@pytest.mark.parametrize("path", ["/no-such-page", "/%", "/runs/%E0%A4%A", "/bots/nope"])
def test_other_unknown_addresses_still_open_the_app(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert response.text == INDEX


def test_a_real_id_still_opens_the_app(client: TestClient) -> None:
    response = client.get("/datasets/sample%20panel")
    assert response.status_code == 200
    assert response.text == INDEX


def _id_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Every documented route with a path parameter, as ``(method, path with each one %00)``."""
    found = []
    for path, operations in app.openapi()["paths"].items():
        if "{" not in path:
            continue
        for method in operations:
            if method.upper() in {"GET", "POST", "PUT", "DELETE"}:
                found.append((method.upper(), re.sub(r"\{[^}]*\}", "%00", path)))
    return sorted(found)


def test_every_id_route_is_found(app: FastAPI) -> None:
    routes = _id_routes(app)
    assert ("GET", "/api/v1/datasets/%00") in routes
    assert ("GET", "/api/v1/runs/%00") in routes
    assert ("GET", "/api/v1/alphas/%00") in routes
    assert len(routes) > 30


def test_no_id_route_answers_a_server_error_for_an_encoded_nul(
    app: FastAPI, client: TestClient
) -> None:
    failed = []
    for method, path in _id_routes(app):
        body = {} if method in {"POST", "PUT"} else None
        response = client.request(method, path, json=body)
        if response.status_code >= 500:
            failed.append(f"{method} {path} -> {response.status_code}")
    assert failed == []


@pytest.mark.parametrize("char", CONTROL)
def test_id_routes_with_a_control_character_answer_a_client_error(
    client: TestClient, char: str
) -> None:
    for path in (
        f"/api/v1/datasets/{char}",
        f"/api/v1/runs/{char}",
        f"/api/v1/alphas/{char}",
        f"/api/v1/jobs/{char}",
        f"/api/v1/optimizations/{char}",
    ):
        response = client.get(path)
        assert 400 <= response.status_code < 500, f"{path}: {response.status_code}"


def test_assets_path_with_a_nul_is_not_a_server_error(client: TestClient) -> None:
    assert client.get("/assets/%00").status_code < 500


def test_api_ids_answer_a_client_error_when_no_ui_is_built(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    app = create_app(settings, web_dist=tmp_path / "no_ui")
    with TestClient(app, raise_server_exceptions=False, headers=HEADERS) as c:
        assert 400 <= c.get("/api/v1/runs/%00").status_code < 500
