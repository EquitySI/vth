"""``pbt serve --allow-host`` and ``--allow-origin`` (Spec 26 section 4.7). No server starts."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli.commands import serve as serve_mod


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace the server start; record what the app factory would read."""
    calls: list[dict[str, Any]] = []

    def run(env: Any, host: str, port: int, reload: bool) -> None:
        calls.append(
            {
                "host": host,
                "port": port,
                "hosts": os.environ.get("VT_ALLOWED_HOSTS"),
                "origins": os.environ.get("VT_ALLOWED_ORIGINS"),
            }
        )

    monkeypatch.setattr(serve_mod, "_run_server", run)
    # ``serve`` writes VT_SCHEDULER; setting it here makes monkeypatch restore it.
    monkeypatch.setenv("VT_SCHEDULER", "0")
    return calls


def test_merges_and_writes_the_variables(
    pbt: Callable[..., Any], started: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "zeta.lan, ,")
    monkeypatch.setenv("VT_ALLOWED_ORIGINS", "https://dash.example:443")
    res = pbt(
        "serve",
        "--allow-host",
        "MyPC",
        "--allow-host",
        "127.0.0.1",
        "--allow-host",
        "alpha.lan.",
        "--allow-origin",
        "http://mypc:8080",
    )
    assert res.code == 0, res.stderr
    assert started == [
        {
            "host": "127.0.0.1",
            "port": 8000,
            "hosts": "alpha.lan,mypc,zeta.lan",
            "origins": "http://mypc:8080,https://dash.example",
        }
    ]
    assert (
        "  answers to: localhost, any IP address, alpha.lan, mypc, zeta.lan; "
        "web pages: same origin, Vite dev, http://mypc:8080, https://dash.example; "
        "cross-site reads of /api/ refused"
    ) in res.stderr.splitlines()


def test_startup_line_without_options(pbt: Callable[..., Any], started: list[Any]) -> None:
    res = pbt("serve")
    assert res.code == 0, res.stderr
    assert started[0]["hosts"] == "" and started[0]["origins"] == ""
    lines = res.stderr.splitlines()
    banner = next(
        i for i, line in enumerate(lines) if line.startswith("Vector Trading Harness on ")
    )
    assert lines[banner + 1] == (
        "  answers to: localhost, any IP address; web pages: same origin, Vite dev; "
        "cross-site reads of /api/ refused"
    )


@pytest.mark.parametrize(
    "args",
    [
        ("--allow-host", "*.lan"),
        ("--allow-host", "a;b"),
        ("--allow-host", "http://x"),
        ("--allow-host", "x:8000"),
        ("--allow-origin", "http://x/"),
        ("--allow-origin", "http://x/path"),
        ("--allow-origin", "null"),
        ("--allow-origin", "x.lan"),
    ],
)
def test_bad_entry_stops_before_the_server(
    pbt: Callable[..., Any], started: list[Any], args: tuple[str, str]
) -> None:
    res = pbt("serve", *args)
    assert res.code == 1
    assert repr(args[1]) in res.stderr + res.stdout
    assert started == []


def test_bad_variable_stops_before_the_server(
    pbt: Callable[..., Any], started: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_ALLOWED_HOSTS", "*.lan")
    res = pbt("serve")
    assert res.code == 1
    assert "'*.lan' is not an allowed host" in res.stderr + res.stdout
    assert started == []


@pytest.mark.parametrize("args", [("--allow-host", "mypc"), ("--allow-origin", "http://mypc:8080")])
def test_remote_refuses_both_options(
    pbt: Callable[..., Any], started: list[Any], home: Path, args: tuple[str, str]
) -> None:
    res = pbt("serve", "--remote", "--host", "127.0.0.1", *args)
    assert res.code == 1
    assert "--allow-host and --allow-origin are only allowed without --remote" in (
        res.stderr + res.stdout
    )
    assert started == []
    assert not list(home.rglob("server.json"))
