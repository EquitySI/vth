"""Fixtures: an application on a temporary home directory with the sample data."""

from __future__ import annotations

import pathlib
import threading
from collections.abc import Iterator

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


def _live_feeds() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith("vt-j_") and t.is_alive()]


@pytest.fixture(autouse=True)
def no_leaked_background_jobs() -> Iterator[None]:
    """A test must end every dedicated job it started (a live feed runs until cancelled).

    A feed left running keeps rewriting its dataset under a home the next test may share the
    machine with, which is how one test makes another fail. Closing the application cancels
    its jobs and waits for them, so a thread still alive here was leaked by the test."""
    before = set(_live_feeds())
    yield
    leaked = [n for n in _live_feeds() if n not in before]
    assert not leaked, f"background jobs outlived the test: {leaked}"
