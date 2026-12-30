"""Readiness of a worker: datasets with fingerprints, plugin versions, sending a dataset (DIST-05).

The two-home cases run over loopback; run them with ``ulimit -v 4000000``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.services.two_homes import TwoHomes, clean_env, cli, ok
from vector_trading.errors import ConfigError
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch import client, readiness, rules
from vector_trading.services.remote import node_client
from vector_trading.services.settings import load_settings

RUN = ("backtest", "-a", "sample_momentum", "-d", "sample_panel")


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TwoHomes]:
    made = TwoHomes(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.stop()


# -- the fingerprint and the report ---------------------------------------------------------------


def test_the_fingerprint_is_the_recorded_one_and_follows_the_content(tmp_path: Path) -> None:
    path = tmp_path / "d.csv"
    path.write_text("datetime,symbol,close\n2026-01-01T00:00:00Z,A,1\n")
    first = data_fingerprint.fingerprint(path)
    assert first.startswith("vt1:") and first == data_fingerprint.fingerprint(path)
    path.write_text("datetime,symbol,close\n2026-01-01T00:00:00Z,A,2\n")
    assert data_fingerprint.fingerprint(path) != first
    assert len(data_fingerprint.content_sha256(path)) == 64


def test_nodes_ready_lists_datasets_plugins_and_the_jobs_it_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean_env(monkeypatch, tmp_path)
    home = tmp_path / "w"
    (home / "alphas").mkdir(parents=True)
    run = cli(home)
    ok(run("data", "sample", "--bars", "50", "--json"))
    monkeypatch.setattr(
        readiness,
        "installed_plugins",
        lambda: [{"name": "vth-src-demo", "version": "0.3.1", "kind": "source"}],
    )
    data = ok(run("nodes", "ready", "--json"))
    (dataset,) = data["datasets"]
    assert dataset["id"] == "sample_panel" and dataset["fingerprint"].startswith("vt1:")
    file = home / "data" / dataset["file"]
    assert dataset["fingerprint"] == data_fingerprint.fingerprint(file)
    assert data["plugins"] == [
        {
            "name": "vth-src-demo", "version": "0.3.1", "kind": "source",
            "display": "vth-src-demo", "display_name": "vth-src-demo", "tier": "community",
        }
    ]  # fmt: skip
    assert data["accepts"] == ["alphas setup", "backtest", "data download", "optimize"]
    monkeypatch.delenv("VT_NODE")
    assert ok(run("nodes", "ready", "--json"))["accepts"] == []


# -- the verdict ----------------------------------------------------------------------------------


def _spec(**extra: Any) -> dict[str, Any]:
    return {
        "kind": "backtest",
        "datasets": [{"id": "d", "fingerprint": "vt1:aa", "size_bytes": 10}],
        "plugins": [{"name": "vth-x", "version": "1.0"}],
        **extra,
    }


def _report(**extra: Any) -> dict[str, Any]:
    return {
        "reasons": [],
        "accepts": ["backtest"],
        "datasets": [{"id": "d", "fingerprint": "vt1:aa"}],
        "plugins": [{"name": "VTH-X", "version": "1.0"}],
        **extra,
    }


def test_a_ready_worker_needs_nothing_sent() -> None:
    assert readiness.verdict(_spec(), _report()) == {
        "ok": True,
        "send": [],
        "reasons": [],
        "missing_dataset": None,
        "missing_plugin": None,
    }


def test_a_missing_or_changed_dataset_is_sent() -> None:
    changed = readiness.verdict(_spec(), _report(datasets=[{"id": "d", "fingerprint": "vt1:bb"}]))
    assert changed["ok"] and [d["id"] for d in changed["send"]] == ["d"]
    assert readiness.verdict(_spec(), _report(datasets=[]))["send"][0]["id"] == "d"


def test_a_missing_dataset_is_named_and_says_whether_the_main_sends_it() -> None:
    wanted = {"id": "d", "fingerprint": "vt1:aa", "size_bytes": 10}
    within = readiness.verdict(_spec(), _report(datasets=[]))
    assert within["ok"] is True
    assert within["missing_dataset"] == {**wanted, "sent": True}
    # the worker's own limit counts too, and so does another content under the same id
    for report in (
        _report(datasets=[], max_dataset_bytes=9),
        _report(datasets=[{"id": "d", "fingerprint": "vt1:bb"}], max_dataset_bytes=9),
    ):
        over = readiness.verdict(_spec(), report)
        assert over["ok"] is False and over["send"] == []
        assert over["missing_dataset"] == {**wanted, "sent": False}
    big = _spec(datasets=[{**wanted, "size_bytes": readiness.MAX_DATASET_BYTES + 1}])
    assert readiness.verdict(big, _report(datasets=[]))["missing_dataset"]["sent"] is False


def test_a_missing_plugin_is_named_with_the_version_found_there() -> None:
    absent = readiness.verdict(_spec(), _report(plugins=[]))
    assert absent["ok"] is False and absent["missing_dataset"] is None
    assert absent["missing_plugin"] == {"name": "vth-x", "version": "1.0", "has": None}
    other = readiness.verdict(_spec(), _report(plugins=[{"name": "VTH-X", "version": "0.9"}]))
    assert other["missing_plugin"] == {"name": "vth-x", "version": "1.0", "has": "0.9"}


def test_only_the_first_lack_of_a_kind_is_named_and_a_path_never_is() -> None:
    datasets = [
        {"id": n, "fingerprint": "vt1:aa", "size_bytes": 1, "file": f"{n}.parquet"} for n in "ab"
    ]
    plugins = [{"name": n, "version": "1.0"} for n in ("vth-a", "vth-b")]
    found = readiness.verdict(
        _spec(datasets=datasets, plugins=plugins), _report(datasets=[], plugins=[])
    )
    assert found["missing_dataset"] == {
        "id": "a", "fingerprint": "vt1:aa", "size_bytes": 1, "sent": True
    }  # fmt: skip
    assert found["missing_plugin"]["name"] == "vth-a"
    assert len(found["reasons"]) == 2


def test_a_worker_with_no_report_is_not_said_to_lack_anything() -> None:
    none = readiness.verdict(_spec(), None)
    assert (none["missing_dataset"], none["missing_plugin"]) == (None, None)


def test_what_a_worker_lacks_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    wrong = readiness.verdict(_spec(), _report(plugins=[{"name": "vth-x", "version": "0.9"}]))
    assert wrong["reasons"] == [
        "plugin vth-x is 0.9 on the worker and 1.0 on the main; install 1.0 at the worker"
    ]
    absent = readiness.verdict(_spec(), _report(plugins=[]))
    assert "not installed on the worker" in absent["reasons"][0]
    idle = readiness.verdict(_spec(), _report(accepts=[]))
    assert "start it with vth serve --node" in idle["reasons"][0]
    big = _spec(datasets=[{"id": "d", "fingerprint": "vt1:cc", "size_bytes": 5 << 30}])
    assert "over the 4096 MiB a main sends" in readiness.verdict(big, _report())["reasons"][0]
    keys = readiness.verdict(_spec(), _report(reasons=["this home holds venue credentials"]))
    assert not keys["ok"] and keys["send"] == []
    assert not readiness.verdict(_spec(), None)["ok"]


# -- sending a dataset over loopback --------------------------------------------------------------


def test_a_dataset_is_sent_whole_and_a_cut_transfer_resumes(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(readiness, "CHUNK_BYTES", 4096)
    item = {"id": "sample_panel"}
    calls: list[tuple[str, dict[str, Any]]] = []
    real = client.Link.json

    def flaky(self: client.Link, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        calls.append((method, dict(kwargs.get("params") or {})))
        if method == "PUT" and len([c for c in calls if c[0] == "PUT"]) == 3:
            raise node_client.NodeUnreachable("cut")
        return real(self, method, path, **kwargs)

    monkeypatch.setattr(client.Link, "json", flaky)
    with pytest.raises(node_client.NodeUnreachable):
        readiness.send_dataset(homes.main_home, homes.node, homes.main_settings, item)
    calls.clear()
    monkeypatch.setattr(client.Link, "json", real)
    offsets: list[int] = []
    sent = readiness.send_dataset(
        homes.main_home,
        homes.node,
        homes.main_settings,
        item,
        lambda have, _t: offsets.append(have),
    )
    assert offsets[0] == 3 * 4096  # two whole pieces before the cut, then the third
    main_file = homes.main_home / "data" / "sample_panel.parquet"
    assert sent["fingerprint"] == data_fingerprint.fingerprint(main_file)
    worker_file = homes.worker_home / "data" / "sample_panel.parquet"
    assert worker_file.read_bytes() == main_file.read_bytes()
    assert list((homes.worker_home / "node" / "incoming").iterdir()) == []
    shown = ok(homes.worker("data", "show", "sample_panel", "--json"))
    assert shown["fingerprint"] == sent["fingerprint"]


def test_a_worker_keeps_only_what_matches_its_hash_and_cap(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    incoming = readiness.Incoming(tmp_path, settings, limit=100)
    with pytest.raises(ConfigError, match="at most"):
        incoming.offset("a" * 64, 101)
    assert incoming.write("a" * 64, 10, 0, b"12345") == 5
    with pytest.raises(ConfigError, match="starts at 0, but 5 bytes are here"):
        incoming.write("a" * 64, 10, 0, b"12345")
    with pytest.raises(ConfigError, match="past the announced size"):
        incoming.write("a" * 64, 10, 5, b"1234567")
    incoming.write("a" * 64, 10, 5, b"67890")
    with pytest.raises(ConfigError, match="SHA-256 does not match"):
        incoming.commit("d", "a" * 64, 10, "d.csv", None)
    assert not (tmp_path / "node" / "incoming" / f"{'a' * 64}.part").exists()
    with pytest.raises(ConfigError, match="not the file of dataset"):
        incoming.commit("d", "a" * 64, 10, "../evil.csv", None)


def test_placement_refuses_a_worker_that_lacks_a_plugin_and_says_why(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    needed = [{"name": "vth-ta-extra", "version": "1.2.0"}]
    monkeypatch.setattr(rules, "plugin_versions", lambda sources: needed)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert out.code == 1
    error = out.json()["error"]
    assert "plugin vth-ta-extra 1.2.0 is not installed on the worker" in error["message"]
    assert error["details"]["reasons"] == {homes.node["id"]: error["message"].split(": ", 1)[1]}
    auto = homes.main(*RUN, "--on", "auto", "--json")  # no worker ready: the main runs it
    assert auto.code == 0, auto.stderr
    assert auto.json()["data"]["dispatch"]["where"] == "main"
    assert auto.json()["data"]["dispatch"]["placement"].startswith("main: no worker ready")
