"""``vth serve`` reads ``VT_HOST`` and ``VT_PORT`` when ``--host`` and ``--port`` are not given.

The flag wins over the variable, the variable wins over the default (127.0.0.1:8000), and a bad
port is one error. No server starts: ``uvicorn.run`` is replaced.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
import uvicorn


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def run(app: Any, **options: Any) -> None:
        calls.append({"app": app, **options})

    monkeypatch.setattr(uvicorn, "run", run)
    monkeypatch.setattr("threading.Timer", lambda *a, **k: _NoTimer())
    for name in ("VT_SCHEDULER", "VT_HOME", "VT_ALLOWED_HOSTS", "VT_ALLOWED_ORIGINS"):
        monkeypatch.setenv(name, "")
    monkeypatch.delenv("VT_HOST", raising=False)
    monkeypatch.delenv("VT_PORT", raising=False)
    return calls


class _NoTimer:
    def start(self) -> None:
        pass


def test_the_default_stays_local_on_8000(
    pbt: Callable[..., Any], started: list[dict[str, Any]]
) -> None:
    res = pbt("serve", "--no-scheduler")
    assert res.code == 0, res.stderr
    assert (started[0]["host"], started[0]["port"]) == ("127.0.0.1", 8000)


def test_the_variables_set_the_address(
    pbt: Callable[..., Any], started: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOST", "0.0.0.0")  # noqa: S104
    monkeypatch.setenv("VT_PORT", "8976")
    res = pbt("serve", "--no-scheduler", "--allow-remote")
    assert res.code == 0, res.stderr
    assert (started[0]["host"], started[0]["port"]) == ("0.0.0.0", 8976)  # noqa: S104
    assert "http://0.0.0.0:8976" in res.stderr
    # A laptop is pointed at remote mode and its pairing instead of the no-login address.
    assert "warning: --allow-remote serves every command with no login" in res.stderr
    assert "vth remote pair --scope operator" in res.stderr


def test_a_flag_beats_the_variable(
    pbt: Callable[..., Any], started: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOST", "0.0.0.0")  # noqa: S104
    monkeypatch.setenv("VT_PORT", "8976")
    res = pbt("serve", "--no-scheduler", "--host", "127.0.0.1", "--port", "8123")
    assert res.code == 0, res.stderr
    assert (started[0]["host"], started[0]["port"]) == ("127.0.0.1", 8123)


def test_a_non_local_variable_still_needs_allow_remote(
    pbt: Callable[..., Any], started: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOST", "0.0.0.0")  # noqa: S104
    res = pbt("serve", "--no-scheduler")
    assert res.code != 0
    assert "--allow-remote" in res.stderr
    assert started == []


@pytest.mark.parametrize("value", ["abc", "0", "70000", "-1", "80.5"])
def test_a_bad_port_variable_is_one_error(
    pbt: Callable[..., Any],
    started: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("VT_PORT", value)
    res = pbt("serve", "--no-scheduler")
    assert res.code != 0
    assert started == []
    assert "VT_PORT" in res.stderr or "--port" in res.stderr


def test_empty_variables_count_as_unset(
    pbt: Callable[..., Any], started: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOST", "  ")
    monkeypatch.setenv("VT_PORT", "")
    res = pbt("serve", "--no-scheduler")
    assert res.code == 0, res.stderr
    assert (started[0]["host"], started[0]["port"]) == ("127.0.0.1", 8000)


def test_no_scheduler_keeps_the_server_checks(
    pbt: Callable[..., Any], started: list[dict[str, Any]]
) -> None:
    """``--no-scheduler`` writes ``VT_SCHEDULER=0``: the app starts the spool replay, the worker
    check and the sign-in check without the loop. Its help says so."""
    import os

    res = pbt("serve", "--no-scheduler")
    assert res.code == 0, res.stderr
    assert os.environ["VT_SCHEDULER"] == "0"
    res = pbt("serve")
    assert res.code == 0, res.stderr
    assert os.environ["VT_SCHEDULER"] == "1"
    assert len(started) == 2

    help_text = " ".join(pbt("serve", "--help").stdout.replace("\u2502", " ").split())
    assert "the spool replay, the worker check and the sign-in check still run" in help_text
