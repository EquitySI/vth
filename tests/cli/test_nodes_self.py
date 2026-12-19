"""``vth nodes self``: this home as a node (UX11-01, Spec 28 section 3.2)."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from tests.cli.conftest import Out
from vector_trading.cli.main import app as cli_app
from vector_trading.services.remote import nodes, remote_dir
from vector_trading.services.remote.store import RemoteStore
from vector_trading.version import __version__


def _run(home: Path, *args: str) -> Out:
    result = CliRunner().invoke(cli_app, [*args, "--home", str(home)])
    return Out(result.exit_code, result.stdout, result.stderr)


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    return home


def test_a_fresh_home_is_a_main_with_no_workers(tmp_path: Path) -> None:
    home = _home(tmp_path)
    out = _run(home, "nodes", "self", "--json")
    assert out.code == 0, out.stdout
    envelope = out.json()
    assert envelope["schema"] == "vt.nodes.self.v1"
    assert envelope["data"] == {
        "role": "main",
        "node_id": nodes.identity(home).node_id,
        "name": nodes.node_name(),
        "version": __version__,
        "protocol": nodes.PROTOCOL,
        "protocol_range": {"min": nodes.MIN_PROTOCOL, "max": nodes.MAX_PROTOCOL},
        "os": nodes.os_name(),
        "capacity": 1,
        "workers": 0,
        "mains": 0,
    }
    text = _run(home, "nodes", "self").stdout
    assert "Role" in text and nodes.identity(home).node_id in text


def test_a_home_a_main_paired_with_is_a_worker(tmp_path: Path) -> None:
    home = _home(tmp_path)
    store = RemoteStore(remote_dir(home) / "remote.sqlite3")
    code = store.create_code(ttl_seconds=300, scope="worker")
    found = store.redeem(code.code, "main", "worker", "10.0.0.2", node_id="n_0123456789abcdef")
    assert found is not None
    phone = store.create_code(ttl_seconds=300)
    assert store.redeem(phone.code, "Phone", "ios", "10.0.0.3") is not None
    data = _run(home, "nodes", "self", "--json").json()["data"]
    assert (data["role"], data["mains"], data["workers"]) == ("worker", 1, 0)
    store.revoke(found[0].id)
    data = _run(home, "nodes", "self", "--json").json()["data"]
    assert (data["role"], data["mains"]) == ("main", 0)


def test_a_main_counts_its_active_workers(tmp_path: Path) -> None:
    home = _home(tmp_path)
    store = nodes.node_store(home)
    for index in range(2):
        node = {
            "id": f"n_000000000000000{index}",
            "name": f"box{index}",
            "url": f"http://127.0.0.1:{9000 + index}",
            "fingerprint": None,
            "public_key": "k",
            "device_id": f"d_{index}",
            "version": "1.0",
            "protocol": 1,
        }
        store.add(node, "t" * 43)
    store.revoke("n_0000000000000001")
    data = _run(home, "nodes", "self", "--json").json()["data"]
    assert (data["role"], data["workers"]) == ("main", 1)
