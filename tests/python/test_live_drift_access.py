"""Who may run ``live drift`` (issue 250): the access of the live read commands, and no more.

``connectors fills`` is the live read command it matches: the gateway and the paired phone may run
it with one account target, the Father may run it, and a bot's platform read rules do not list it.
``--db`` names a file, so on top of that only a person at the terminal may pass it: the phone rule
has no ``--db``, the Father may not set it, and the gateway refuses it before the file is opened.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.services import paper
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.scopes import (
    FATHER_ALLOWED,
    FATHER_CONFIRM,
    FATHER_DENY,
    PLATFORM_READ,
    REMOTE_ALLOWED,
    check_father,
)
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, REFUSED, check
from vector_trading.services.settings import load_settings

ALLOWLIST = Path(__file__).resolve().parents[2] / "apps/desktop/src-tauri/allowlist.json"
PATH = "live drift"
PEER = "connectors fills"


def _settings(home: Path) -> Any:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _gateway(home: Path, argv: list[str]) -> dict[str, Any]:
    shared = runner.Shared(_settings(home))
    return runner.run_in_process(root_command(), argv, shared=shared, stdin="")


def test_the_tables_classify_it_as_its_live_read_peer() -> None:
    root_command()
    assert runner.REGISTRY[PATH].gateway is runner.REGISTRY[PEER].gateway is True
    assert (PATH in MOBILE, PATH in REFUSED) == (PEER in MOBILE, PEER in REFUSED) == (True, False)
    assert (PATH in FATHER_ALLOWED) is (PEER in FATHER_ALLOWED) is True
    assert PATH not in FATHER_CONFIRM | FATHER_DENY
    assert (PATH in REMOTE_ALLOWED) is (PEER in REMOTE_ALLOWED) is True
    assert (PATH in PLATFORM_READ) is (PEER in PLATFORM_READ) is False
    rule = MOBILE[PATH]
    assert (rule.min_positionals, rule.max_positionals) == (1, 1)
    assert "--db" not in rule.options


def test_the_desktop_allowlist_lists_it_as_it_lists_its_peer() -> None:
    rows = {row["name"]: row for row in json.loads(ALLOWLIST.read_text())}
    assert rows[PATH] == {"name": PATH, "stream": False}
    assert rows[PEER] == {"name": PEER, "stream": False}


def test_the_phone_runs_it_on_one_account_and_never_with_a_file() -> None:
    assert check(["live", "drift", "fake:a"]) == PATH
    assert check(["live", "drift", "fake:a", "--threshold-bps", "10", "--limit", "5"]) == PATH
    for argv in (
        ["live", "drift"],
        ["live", "drift", "fake:a", "fake:b"],
        ["live", "drift", "fake:a", "--db", "/etc/passwd"],
        ["live", "drift", "fake:a", "--db=/etc/passwd"],
        ["live", "drift", "fake:a", "--home", "elsewhere"],
    ):
        with pytest.raises(CommandForbidden):
            check(argv)


def test_the_father_runs_it_but_never_names_the_file() -> None:
    assert check_father(["live", "drift", "fake:a"]) == PATH
    assert check_father(["live", "drift", "fake:a"], origin="remote") == PATH
    for argv in (
        ["live", "drift", "fake:a", "--db", "x.sqlite3"],
        ["live", "drift", "fake:a", "--db=x.sqlite3"],
        ["live", "drift", "fake:a", "--home", "elsewhere"],
    ):
        with pytest.raises(BotForbidden):
            check_father(argv)


def test_the_gateway_runs_it_and_refuses_db_before_the_file_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok = _gateway(tmp_path, ["live", "drift", "fake:main", "--json"])
    assert ok["ok"] is True and ok["schema"] == "vt.live.drift.v1"
    target = tmp_path / "elsewhere.sqlite3"
    argv = ["live", "drift", "fake:main", "--db", str(target), "--json"]
    # Even with this process typed on its terminal, a gateway call is not a person's.
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    refused = _gateway(tmp_path, argv)
    assert refused["ok"] is False
    assert "--db names a file only" in refused["error"]["message"]
    assert not target.exists()


def test_a_person_at_the_terminal_may_name_the_paper_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from vector_trading.cli.main import app

    other = tmp_path / "other" / "paper.sqlite3"
    with paper.connect(other):
        pass
    argv = ["live", "drift", "fake:main", "--db", str(other), "--json"]
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    result = CliRunner().invoke(app, [*argv, "--home", str(tmp_path)])
    document = json.loads(result.stdout)
    assert document["ok"] is True, result.stdout
    assert document["data"]["paper_found"] is True
    monkeypatch.setenv("VT_BOT_ID", "father")
    result = CliRunner().invoke(app, [*argv, "--home", str(tmp_path)])
    assert json.loads(result.stdout)["ok"] is False


def test_the_http_route_is_local_only_and_takes_no_path(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with TestClient(create_app(settings, scheduler=False)) as client:
        response = client.get("/api/v1/live/drift", params={"account": "fake:main"})
        assert response.status_code == 200, response.text
        assert response.json()["fills"]["reason"] == "unknown: fills not stored"
        bad = client.get("/api/v1/live/drift", params={"account": "../x"})
        assert bad.status_code == 422
        # An extra query parameter cannot point the route at another file.
        other = client.get(
            "/api/v1/live/drift", params={"account": "fake:main", "db": "/etc/passwd"}
        )
        assert other.json()["paper_found"] is False
    remote = create_app(
        settings, scheduler=False, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765)
    )
    with TestClient(remote) as client:
        response = client.get("/api/v1/live/drift", params={"account": "fake:main"})
        assert response.status_code in (401, 403, 404)
