"""``vth serve`` and ``vth ui`` for the live export (Spec 38 sections 5.3 and 8.1).

The banner names the stream URL, and every start passes ``proxy_headers=False`` so a local
caller cannot choose the failure limiter's address with ``X-Forwarded-For``. No server starts:
``uvicorn.run`` is replaced.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import uvicorn


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace ``uvicorn.run``; record its arguments."""
    calls: list[dict[str, Any]] = []

    def run(app: Any, **options: Any) -> None:
        calls.append({"app": app, **options})

    monkeypatch.setattr(uvicorn, "run", run)
    monkeypatch.setattr("threading.Timer", _NoTimer)
    # ``serve`` writes these; setting them here makes monkeypatch restore them.
    for name in ("VT_SCHEDULER", "VT_HOME", "VT_ALLOWED_HOSTS", "VT_ALLOWED_ORIGINS"):
        monkeypatch.setenv(name, "")
    for name in ("VT_REMOTE", "VT_REMOTE_NAME", "VT_REMOTE_HOST", "VT_REMOTE_PORT"):
        monkeypatch.setenv(name, "")
    return calls


class _NoTimer:
    def __init__(self, *args: Any) -> None:
        pass

    def start(self) -> None:
        pass


def _export_line(url: str) -> str:
    return f"  live export: {url}/api/v1/export/events (create a key: vth export keys create NAME)"


def test_local_serve_prints_the_export_url_and_ignores_forwarded_headers(
    pbt: Callable[..., Any], started: list[dict[str, Any]]
) -> None:
    res = pbt("serve", "--port", "8123", "--no-scheduler")
    assert res.code == 0, res.stderr
    lines = res.stderr.splitlines()
    assert _export_line("http://127.0.0.1:8123") in lines
    banner = next(i for i, line in enumerate(lines) if line.startswith("Vector Trading Harness"))
    assert lines.index(_export_line("http://127.0.0.1:8123")) > banner
    assert len(started) == 1
    assert started[0]["proxy_headers"] is False
    assert (started[0]["host"], started[0]["port"]) == ("127.0.0.1", 8123)
    assert "live export" not in res.stdout


def test_local_serve_on_ipv6_loopback_brackets_the_host(
    pbt: Callable[..., Any], started: list[dict[str, Any]]
) -> None:
    res = pbt("serve", "--host", "::1", "--no-scheduler")
    assert res.code == 0, res.stderr
    assert _export_line("http://[::1]:8000") in res.stderr.splitlines()


def test_ui_ignores_forwarded_headers(
    pbt: Callable[..., Any], started: list[dict[str, Any]]
) -> None:
    res = pbt("ui", "--port", "8124", "--no-open")
    assert res.code == 0, res.stderr
    assert len(started) == 1
    assert started[0]["proxy_headers"] is False


def test_remote_serve_prints_the_export_url_and_ignores_forwarded_headers(
    pbt: Callable[..., Any], started: list[dict[str, Any]], home: Path
) -> None:
    res = pbt("serve", "--remote", "--host", "127.0.0.1", "--port", "8766", "--no-scheduler")
    assert res.code == 0, res.stderr
    lines = res.stderr.splitlines()
    assert _export_line("http://127.0.0.1:8766") in lines
    banner = next(i for i, line in enumerate(lines) if "remote server" in line)
    assert lines.index(_export_line("http://127.0.0.1:8766")) > banner
    assert len(started) == 1
    assert started[0]["proxy_headers"] is False
    assert "live export" not in res.stdout


def test_serve_json_keeps_stdout_an_envelope(
    pbt: Callable[..., Any], started: list[dict[str, Any]]
) -> None:
    res = pbt("serve", "--no-scheduler", "--json")
    assert res.code == 0, res.stderr
    assert res.json()["ok"] is True
    assert "live export" not in res.stdout
    assert _export_line("http://127.0.0.1:8000") in res.stderr.splitlines()
