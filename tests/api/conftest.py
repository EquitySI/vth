"""Fixtures: an application on a temporary home directory with the sample data."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="mom", description="trend plus rank")
def mom(df, lookback: int = 10, ema_span: int = 20, top_pct: float = 0.5):
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    ranks = ta.cs_rank(df["close"].pct_change(lookback))
    return ((ranks >= (1.0 - top_pct)) & trend) * 1.0
"""


@pytest.fixture
def home(tmp_path: pathlib.Path) -> pathlib.Path:
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "mom.py").write_text(ALPHA)
    return tmp_path


@pytest.fixture
def client(home: pathlib.Path):
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)})
    app = create_app(settings, web_dist=home / "no_ui")
    with TestClient(app) as c:
        yield c
    registry.clear()


@pytest.fixture
def sample(client: TestClient) -> str:
    r = client.post("/api/v1/datasets/sample", json={"symbols": 4, "bars": 400})
    assert r.status_code == 201, r.text
    return r.json()["id"]
