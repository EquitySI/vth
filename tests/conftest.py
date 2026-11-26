"""Fixtures for every test: a loopback base URL for every ``TestClient`` (Spec 26 section 4.7)."""

from __future__ import annotations

from typing import Any

import pytest
from starlette.testclient import TestClient


@pytest.fixture(autouse=True)
def loopback_test_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every ``TestClient`` calls ``http://127.0.0.1`` unless the test gives a ``base_url``.

    A loopback IP literal passes the Host rule and, without Fetch Metadata, the read rule, as
    curl on loopback does. The two list variables start empty; monkeypatch restores them, and
    whatever ``serve`` wrote, after the test.
    """
    original = TestClient.__init__

    def init(self: TestClient, *args: Any, **kwargs: Any) -> None:
        if len(args) < 2:
            kwargs.setdefault("base_url", "http://127.0.0.1")
        original(self, *args, **kwargs)

    monkeypatch.setattr(TestClient, "__init__", init)
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "")
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "")
