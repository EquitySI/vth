"""Result bundles: a worker's run and dataset taken into the main's home (DIST-04)."""

from __future__ import annotations

import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from tests.services.two_homes import ALPHAS, clean_env, cli, ok
from vector_trading.errors import ConfigError
from vector_trading.services import data_fingerprint
from vector_trading.services.dispatch import importer
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store


@pytest.fixture
def worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    clean_env(monkeypatch, tmp_path)
    home = tmp_path / "worker"
    (home / "alphas").mkdir(parents=True)
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas")
    ok(cli(home)("data", "sample", "--bars", "200", "--json"))
    return home


def _store(home: Path) -> Store:
    return Store(load_settings({"VT_HOME": str(home)}).ensure().db_path)


def test_a_run_moves_with_its_series_steps_and_source(worker: Path, tmp_path: Path) -> None:
    run = cli(worker)
    data = ok(
        run("optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=10..20:10",
            "--json")
    )  # fmt: skip
    bundle = tmp_path / "run.tar"
    store = _store(worker)
    try:
        importer.export_run(store, data["run_id"], bundle)
    finally:
        store.close()
    assert importer.manifest(bundle) == {"format": 1, "kind": "run", "run_id": data["run_id"]}
    main_home = tmp_path / "main"
    (main_home / "alphas").mkdir(parents=True)
    main = _store(main_home)
    try:
        assert importer.import_run(main, bundle) == {"run_id": data["run_id"], "imported": True}
        assert importer.import_run(main, bundle)["imported"] is False
    finally:
        main.close()
    on_main = ok(cli(main_home)("runs", "show", data["run_id"], "--json"))
    on_worker = ok(run("runs", "show", data["run_id"], "--json"))
    assert on_main == on_worker


def test_a_clashing_run_is_refused(worker: Path, tmp_path: Path) -> None:
    data = ok(cli(worker)("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json"))
    bundle = tmp_path / "run.tar"
    store = _store(worker)
    try:
        importer.export_run(store, data["run_id"], bundle)
    finally:
        store.close()
    main = _store(tmp_path / "main")
    try:
        importer.import_run(main, bundle)
        with main._tx() as conn:
            conn.execute("UPDATE runs SET error = 'changed' WHERE id = ?", (data["run_id"],))
        with pytest.raises(ConfigError, match="already in the main's store with other rows"):
            importer.import_run(main, bundle)
    finally:
        main.close()


def _tar(path: Path, members: dict[str, bytes]) -> None:
    with tarfile.open(path, "w") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def test_a_bundle_holds_only_what_is_expected(tmp_path: Path) -> None:
    manifest = json.dumps({"format": 1, "kind": "run"}).encode()
    bad = tmp_path / "bad.tar"
    _tar(bad, {"manifest.json": manifest, "../../escape": b"x"})
    main = _store(tmp_path / "main")
    try:
        with pytest.raises(ConfigError, match=r"has no run\.json"):
            importer.import_run(main, bad)
        _tar(bad, {"manifest.json": manifest, "run.json": json.dumps({"runs": []}).encode()})
        with pytest.raises(ConfigError, match="holds no run"):
            importer.import_run(main, bad)
        row = {"id": "abcd", "kind": "backtest", "state": "succeeded", "created": "x",
               "request_json": "{}", "evil_column": 1}  # fmt: skip
        _tar(bad, {"manifest.json": manifest, "run.json": json.dumps({"runs": [row]}).encode()})
        with pytest.raises(ConfigError, match="columns this main lacks"):
            importer.import_run(main, bad)
    finally:
        main.close()
    _tar(bad, {"manifest.json": json.dumps({"format": 9}).encode()})
    with pytest.raises(ConfigError, match="another format"):
        importer.manifest(bad)
    assert not (tmp_path / "escape").exists()


def test_a_downloaded_dataset_replaces_the_mains_only_when_unchanged(
    worker: Path, tmp_path: Path
) -> None:
    file = worker / "data" / "sample_panel.parquet"
    sidecar = worker / "data" / "sample_panel.meta.json"
    bundle = tmp_path / "dataset.tar"
    importer.export_dataset(file, sidecar, bundle)
    main_home = tmp_path / "main"
    settings = load_settings({"VT_HOME": str(main_home)}).ensure()
    got = importer.import_dataset(settings, bundle, "sample_panel", None)
    assert got["fingerprint"] == data_fingerprint.fingerprint(file)
    shown = ok(cli(main_home)("data", "show", "sample_panel", "--json"))
    assert shown["fingerprint"] == got["fingerprint"]
    with pytest.raises(ConfigError, match="changed on the main while the worker downloaded"):
        importer.import_dataset(settings, bundle, "sample_panel", "vt1:" + "0" * 64)
    with pytest.raises(ConfigError, match="not dataset 'other'"):
        importer.import_dataset(settings, bundle, "other", None)
