"""Tests for the thin FastAPI server endpoints."""

import pytest

pytest.importorskip("starlette", reason="the server extra is not installed")

from starlette.testclient import TestClient  # noqa: E402
from vector_trading.server.app import app  # noqa: E402


@pytest.fixture
def client():
    return TestClient(app)


def test_health_endpoint(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["engine"] == "VectorTrading"


def test_alphas_endpoint(client):
    response = client.get("/api/v1/alphas")
    assert response.status_code == 200
    data = response.json()
    assert "alphas" in data
    assert isinstance(data["alphas"], list)


def test_profiles_endpoints(client):
    # List all profiles
    response = client.get("/api/v1/profiles")
    assert response.status_code == 200
    data = response.json()
    assert "profiles" in data
    assert data["total"] >= 4

    # Single profile lookup
    response = client.get("/api/v1/profiles/vn_stock_hsx")
    assert response.status_code == 200
    single = response.json()["profile"]
    assert single["market_id"] == "VN_STOCK_HSX"
    assert single["board_lot"] == 100

    # Unknown profile lookup
    response = client.get("/api/v1/profiles/UNKNOWN_PROFILE_XYZ")
    assert response.status_code == 404


def test_runs_endpoint(client):
    # Query runs list
    response = client.get("/api/v1/runs?page=1&page_size=5")
    assert response.status_code == 200
    data = response.json()
    assert "total" in data
    assert "runs" in data
    assert data["page"] == 1
    assert data["page_size"] == 5

    # If runs exist in test db, test single run lookup
    if data["total"] > 0:
        first_run_id = data["runs"][0]["id"]
        res_single = client.get(f"/api/v1/runs/{first_run_id}?page=1&page_size=5")
        assert res_single.status_code == 200
        run_data = res_single.json()
        assert run_data["run"]["id"] == first_run_id
        assert "steps" in run_data

    # Unknown run lookup
    res_bad = client.get("/api/v1/runs/nonexistent_run_id")
    assert res_bad.status_code == 404
