"""The run store's identity, errors and versioned migrations (Spec 12 section 5, Spec 03 section 9).

Every database here lives in a temporary directory.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app as cli_app
from vector_trading.errors import StoreError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import store as store_module
from vector_trading.services import store_migrate, store_recover
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import db as strategy_db
from vector_trading.ta import clear_custom

#: The columns of version 8 (FINAL-64).
CHOICE = {"run_mode", "symbols_json"}
PROFILE_CHOICE = {"account", "profile", "version", "sha256", "picked_at"}
#: The column of version 10 (FINAL-7615).
ASSIGNED_PROFILE = {"execution_profile_json"}

ROOT = Path(__file__).resolve().parents[2]
NEW_ID = re.compile(r"[0-9a-f]{16}")

# The schema of vector_trading/services/store.py at d75b89f, copied verbatim. The store code at
# d75b89f ran these pragmas and this script on open, then wrote rows with the two statements below.
D75B89F_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    alpha TEXT,
    source_hash TEXT,
    dataset TEXT,
    dataset_fingerprint TEXT,
    profile TEXT,
    state TEXT NOT NULL,
    created TEXT NOT NULL,
    duration_ms INTEGER,
    request_json TEXT NOT NULL,
    metrics_json TEXT,
    diagnostics_json TEXT,
    events_json TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS runs_alpha ON runs(alpha);
CREATE INDEX IF NOT EXISTS runs_created ON runs(created DESC);
CREATE TABLE IF NOT EXISTS run_series (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    payload BLOB NOT NULL,
    PRIMARY KEY (run_id, name)
);
"""
D75B89F_INSERT = (
    "INSERT INTO runs (id, kind, alpha, source_hash, dataset, dataset_fingerprint, "
    "profile, state, created, request_json) VALUES (?,?,?,?,?,?,?,?,?,?)"
)
D75B89F_FINISH = (
    "UPDATE runs SET state=?, duration_ms=?, metrics_json=?, diagnostics_json=?, "
    "events_json=?, error=? WHERE id=?"
)

V1_RUNS = {
    "id",
    "kind",
    "alpha",
    "source_hash",
    "dataset",
    "dataset_fingerprint",
    "profile",
    "state",
    "created",
    "duration_ms",
    "request_json",
    "metrics_json",
    "diagnostics_json",
    "events_json",
    "error",
}

ALPHA = """
from vector_trading import register_alpha, ta

#: The columns of version 8 (FINAL-64).
CHOICE = {"run_mode", "symbols_json"}
PROFILE_CHOICE = {"account", "profile", "version", "sha256", "picked_at"}


@register_alpha(name="mom", description="trend plus rank")
def mom(df, lookback: int = 10, ema_span: int = 20, top_pct: float = 0.5):
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    ranks = ta.cs_rank(df["close"].pct_change(lookback))
    return ((ranks >= (1.0 - top_pct)) & trend) * 1.0
"""


# -- helpers --------------------------------------------------------------------------------------


def make_d75b89f_db(path: Path, runs: int = 3, *, wal: bool = True) -> sqlite3.Connection:
    """A database as the store at d75b89f left it, with finished runs and their series.

    Returns the open connection, so a caller can keep data in the -wal file.
    """
    conn = sqlite3.connect(path)
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(D75B89F_SCHEMA)
    conn.commit()
    for i in range(runs):
        run_id = f"r_{i:04x}c0de"
        conn.execute(
            D75B89F_INSERT,
            (
                run_id,
                "backtest" if i % 2 == 0 else "optimization",
                "mom",
                f"src{i}",
                "sample_panel",
                f"fp{i}",
                "binance_spot",
                "running",
                f"2026-11-2{i % 10}T10:00:00Z",
                json.dumps({"alpha": "mom", "i": i}),
            ),
        )
        conn.execute(
            D75B89F_FINISH,
            (
                "succeeded",
                1000 + i,
                json.dumps({"total_return": 0.1 * i}),
                json.dumps({"warnings": []}),
                json.dumps([{"event": i}]),
                None,
                run_id,
            ),
        )
        payload = zlib.compress(json.dumps({"datetime": ["t"], "equity": [float(i)]}).encode(), 6)
        conn.execute(
            "INSERT OR REPLACE INTO run_series (run_id, name, payload) VALUES (?,?,?)",
            (run_id, "equity", payload),
        )
        conn.commit()
    return conn


def rows(path: Path, table: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(path)
    try:
        columns = sorted(V1_RUNS) if table == "runs" else ["run_id", "name", "payload"]
        order = "id" if table == "runs" else "run_id, name"
        sql = f"SELECT {', '.join(columns)} FROM {table} ORDER BY {order}"  # noqa: S608
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def tables(path: Path) -> dict[str, set[str]]:
    conn = sqlite3.connect(path)
    try:
        names = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {n: {c[1] for c in conn.execute(f'PRAGMA table_info("{n}")')} for n in names}
    finally:
        conn.close()


def versions(path: Path) -> list[int]:
    conn = sqlite3.connect(path)
    try:
        return [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY 1")]
    finally:
        conn.close()


def digest(path: Path) -> dict[str, str | None]:
    """The bytes of the file and its -wal and -shm companions."""
    out: dict[str, str | None] = {}
    for suffix in ("", "-wal", "-shm"):
        p = path.with_name(path.name + suffix)
        out[suffix] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    return out


def dump(path: Path) -> list[str]:
    conn = sqlite3.connect(path)
    try:
        return list(conn.iterdump())
    finally:
        conn.close()


def backup_path(path: Path, version: int = 1) -> Path:
    return path.with_name(f"{path.name}.v{version}.bak")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "vt.sqlite"


# -- the d75b89f database -------------------------------------------------------------------------


def test_the_copied_schema_is_the_store_schema_at_d75b89f() -> None:
    """The schema above is byte for byte the SCHEMA string of store.py at d75b89f."""
    shown = subprocess.run(
        ["git", "show", "d75b89f:vector_trading/services/store.py"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if shown.returncode != 0:
        pytest.skip("git history with d75b89f is not available")
    match = re.search(r'SCHEMA = """(.*?)"""', shown.stdout, re.S)
    assert match is not None
    assert match.group(1) == D75B89F_SCHEMA
    flat = re.sub(r'"\s*\n\s*"', "", shown.stdout)
    assert D75B89F_INSERT in flat and D75B89F_FINISH in flat
    assert "PRAGMA journal_mode=WAL" in shown.stdout and "PRAGMA foreign_keys=ON" in shown.stdout


def test_a_d75b89f_database_opens_is_upgraded_and_keeps_every_run(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db, runs=5).close()
    runs_before, series_before = rows(db, "runs"), rows(db, "run_series")
    dump_before = dump(db)

    store = Store(db)

    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert rows(db, "runs") == runs_before and len(runs_before) == 5
    assert rows(db, "run_series") == series_before
    shape = tables(db)
    assert shape["runs"] > V1_RUNS
    assert shape["runs"] - V1_RUNS == {"config_hash", "config_json", "engine_version"}
    assert {"run_steps", "run_artifacts", "alerts", "schema_migrations"} <= set(shape)
    conn = sqlite3.connect(db)
    assert conn.execute(
        "SELECT COUNT(*) FROM runs WHERE config_hash IS NULL AND config_json IS NULL "
        "AND engine_version IS NULL"
    ).fetchone() == (5,)
    conn.close()
    run = store.get_run("r_0002c0de")
    assert run["metrics"] == {"total_return": 0.2} and run["state"] == "succeeded"
    assert store.get_series("r_0002c0de", "equity") == {"datetime": ["t"], "equity": [2.0]}
    assert dump(backup_path(db)) == dump_before


def test_the_upgraded_file_has_the_shape_of_a_new_file(tmp_path: Path) -> None:
    old, new = tmp_path / "old.sqlite", tmp_path / "new.sqlite"
    make_d75b89f_db(old).close()
    Store(old)
    Store(new)
    assert tables(old) == tables(new)
    assert versions(new) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert not backup_path(new).exists()


def test_a_running_row_is_marked_interrupted_only_after_the_copy(db: Path) -> None:
    db.parent.mkdir()
    conn = make_d75b89f_db(db, runs=1)
    conn.execute(D75B89F_INSERT, ("r_0badc0de", "backtest", "mom", *[None] * 4, "running",
                                  "2026-11-29T00:00:00Z", "{}"))  # fmt: skip
    conn.commit()
    conn.close()
    Store(db)
    saved = sqlite3.connect(backup_path(db))
    assert saved.execute("SELECT state FROM runs WHERE id='r_0badc0de'").fetchone() == ("running",)
    saved.close()
    assert Store(db).get_run("r_0badc0de")["state"] == "running"
    assert store_recover.interrupt_dead_runs(db) == ["r_0badc0de"]
    assert Store(db).get_run("r_0badc0de")["error"] == "interrupted"


# -- the copy before the first migration ----------------------------------------------------------


def test_the_copy_holds_committed_data_still_in_the_wal_file(db: Path) -> None:
    db.parent.mkdir()
    writer = make_d75b89f_db(db, runs=0)
    writer.execute("PRAGMA wal_autocheckpoint=0")
    for i in range(4):
        writer.execute(
            D75B89F_INSERT,
            (f"r_{i:04x}aaaa", "backtest", "mom", None, None, None, None, "succeeded",
             "2026-11-29T00:00:00Z", "{}"),
        )  # fmt: skip
        writer.commit()
    wal = db.with_name(db.name + "-wal")
    assert wal.stat().st_size > 0
    expected = sqlite3.connect(db).execute("SELECT id FROM runs ORDER BY id").fetchall()
    assert len(expected) == 4

    Store(db)

    copy = backup_path(db)
    assert not copy.with_name(copy.name + "-wal").exists()
    saved = sqlite3.connect(copy)
    assert saved.execute("SELECT id FROM runs ORDER BY id").fetchall() == expected
    assert saved.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    saved.close()
    writer.close()


def test_the_copy_is_taken_before_any_change(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    before = tables(db)
    Store(db)
    assert tables(backup_path(db)) == before
    assert "schema_migrations" not in tables(backup_path(db))


def test_an_earlier_copy_is_never_overwritten(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    earlier = backup_path(db)
    earlier.write_bytes(b"an earlier copy")
    Store(db)
    assert earlier.read_bytes() == b"an earlier copy"
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert not list(db.parent.glob("*.partial"))


def test_a_current_file_is_not_copied_again(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    Store(db)
    backup_path(db).unlink()
    Store(db)
    assert not backup_path(db).exists() and not backup_path(db, 2).exists()


def test_opening_a_current_file_writes_nothing(db: Path) -> None:
    store = Store(db)
    store.create_run("0badc0de0badc0de", "backtest", {})
    store.close()
    before = db.read_bytes()
    Store(db).close()
    assert db.read_bytes() == before
    assert Store(db).get_run("0badc0de0badc0de")["state"] == "running"


def test_a_current_file_opens_while_another_connection_holds_the_write_lock(db: Path) -> None:
    Store(db).close()
    writer = sqlite3.connect(db, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        started = time.monotonic()
        store = Store(db)
        assert store.list_runs() == (0, [])
        assert time.monotonic() - started < 30
        store.close()
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_an_upgrade_waits_for_the_write_lock_then_runs(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    writer = sqlite3.connect(db, isolation_level=None, check_same_thread=False)
    writer.execute("BEGIN IMMEDIATE")
    timer = threading.Timer(0.5, lambda: writer.execute("ROLLBACK"))
    timer.start()
    started = time.monotonic()
    try:
        Store(db).close()
    finally:
        timer.join()
        writer.close()
    assert time.monotonic() - started >= 0.4
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]


# -- failures leave the file as it was ------------------------------------------------------------


@pytest.fixture
def failing_migrations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The real migrations plus a 0011 that adds a column, then fails on the stored rows only."""
    directory = tmp_path / "migrations"
    shutil.copytree(store_migrate.MIGRATIONS_DIR, directory)
    (directory / "0011_broken.sql").write_text(
        "ALTER TABLE runs ADD COLUMN half_done TEXT;\nCREATE UNIQUE INDEX one_per_alpha ON runs(alpha);\n"
    )
    monkeypatch.setattr(store_migrate, "MIGRATIONS_DIR", directory)
    return directory


def test_a_failed_migration_leaves_the_file_usable_with_nothing_lost(
    db: Path, failing_migrations: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    before = dump(db)

    with pytest.raises(StoreError, match="UNIQUE"):
        Store(db)

    assert dump(db) == before
    assert "schema_migrations" not in tables(db)
    assert dump(backup_path(db)) == before
    (failing_migrations / "0011_broken.sql").unlink()
    store = Store(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert store.get_run("r_0001c0de")["state"] == "succeeded"


INTERRUPT = """
import os, sqlite3, sys
from pathlib import Path

real_connect = sqlite3.connect

def connect(*args, **kwargs):
    conn = real_connect(*args, **kwargs)
    def trace(sql):
        if "CREATE TABLE run_artifacts" in sql:
            os._exit(9)
    conn.set_trace_callback(trace)
    return conn

sqlite3.connect = connect
from vector_trading.services.store import Store
Store(Path(sys.argv[1]))
"""


def test_an_interrupted_migration_leaves_the_file_usable_with_nothing_lost(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    before = dump(db)

    killed = subprocess.run(
        [sys.executable, "-c", INTERRUPT, str(db)], capture_output=True, text=True, check=False
    )

    assert killed.returncode == 9, killed.stderr
    assert dump(db) == before
    store = Store(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert rows(db, "runs") == rows(backup_path(db), "runs")
    assert store.get_run("r_0000c0de")["state"] == "succeeded"


def test_two_openers_at_once_upgrade_the_file_once(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    before = rows(db, "runs")
    start = threading.Barrier(4)
    errors: list[BaseException] = []

    def open_store() -> None:
        start.wait()
        try:
            Store(db).list_runs()
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=open_store) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert rows(db, "runs") == before
    assert rows(backup_path(db), "runs") == before


def test_two_processes_open_a_d75b89f_file_at_once(db: Path) -> None:
    db.parent.mkdir()
    make_d75b89f_db(db).close()
    before = rows(db, "runs")
    script = (
        "import sys; from pathlib import Path; from vector_trading.services.store import Store; "
    )
    script += "Store(Path(sys.argv[1])).list_runs()"
    procs = [
        subprocess.Popen([sys.executable, "-c", script, str(db)], stderr=subprocess.PIPE)
        for _ in range(3)
    ]
    codes = [(p.wait(timeout=120), p.stderr.read() if p.stderr else b"") for p in procs]
    assert all(code == 0 for code, _ in codes), codes
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert rows(db, "runs") == before


# -- files the store refuses ----------------------------------------------------------------------


def refused(path: Path, match: str) -> None:
    before_bytes, before_dump = digest(path), dump(path)
    with pytest.raises(StoreError, match=match) as info:
        Store(path)
    assert str(path) in str(info.value)
    assert digest(path) == before_bytes
    assert dump(path) == before_dump
    assert not list(path.parent.glob(f"{path.name}.v*.bak"))


def test_a_newer_version_raises_store_error_and_changes_nothing(db: Path) -> None:
    db.parent.mkdir()
    Store(db).close()
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("INSERT INTO schema_migrations VALUES (11, '2027-01-01T00:00:00Z')")
    conn.commit()
    conn.close()
    refused(db, "newer")


def test_a_prototype_database_raises_the_documented_store_error(db: Path) -> None:
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE runs (id TEXT PRIMARY KEY, kind TEXT, created_at TEXT, alpha_name TEXT)"
    )
    conn.execute("INSERT INTO runs VALUES ('abc', 'backtest', '2025-01-01', 'mom')")
    conn.commit()
    conn.close()
    refused(db, "VT_DB_PATH")


def test_a_seed_smoke_database_from_0001_init_raises_store_error(db: Path) -> None:
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.executescript((ROOT / "crates/vt-io/migrations/0001_init.sql").read_text())
    conn.execute("INSERT INTO schema_migrations VALUES (1, '2026-01-01T00:00:00Z')")
    conn.commit()
    conn.close()
    refused(db, "VT_DB_PATH")


@pytest.mark.parametrize(
    "extra",
    [
        "CREATE TABLE notes (x TEXT)",
        "CREATE VIEW v AS SELECT id FROM runs",
        "ALTER TABLE runs ADD COLUMN surprise TEXT",
        "DROP TABLE run_series; CREATE TABLE run_series (run_id TEXT, name TEXT)",
    ],
)
def test_an_unknown_shape_without_versions_raises_store_error(db: Path, extra: str) -> None:
    db.parent.mkdir()
    conn = make_d75b89f_db(db, wal=False)
    conn.executescript(extra)
    conn.commit()
    conn.close()
    refused(db, "move it or set VT_DB_PATH")


def test_a_versioned_file_whose_tables_do_not_match_raises_store_error(db: Path) -> None:
    db.parent.mkdir()
    Store(db).close()
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("DROP TABLE run_artifacts")
    conn.commit()
    conn.close()
    refused(db, "move it or set VT_DB_PATH")


def test_a_wal_file_that_is_refused_keeps_its_content(db: Path) -> None:
    db.parent.mkdir()
    conn = make_d75b89f_db(db)
    conn.execute("CREATE TABLE notes (x TEXT)")
    conn.commit()
    conn.close()
    before = dump(db)
    with pytest.raises(StoreError):
        Store(db)
    assert dump(db) == before


# -- new files and version 1 files ----------------------------------------------------------------


def test_a_new_file_gets_every_migration(db: Path) -> None:
    Store(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert sqlite3.connect(db).execute("PRAGMA journal_mode").fetchone() == ("wal",)


def test_an_empty_file_gets_every_migration(db: Path) -> None:
    db.parent.mkdir()
    db.write_bytes(b"")
    Store(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]


def test_a_version_1_file_without_run_series_is_adopted(db: Path) -> None:
    db.parent.mkdir()
    conn = make_d75b89f_db(db, runs=2)
    conn.execute("DROP TABLE run_series")
    conn.commit()
    conn.close()
    before = rows(db, "runs")
    store = Store(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert rows(db, "runs") == before
    assert "run_series" in tables(db)
    assert store.get_series("r_0000c0de", "equity") is None


def test_the_migrations_ship_inside_the_package() -> None:
    from importlib import resources

    folder = resources.files("vector_trading.services") / "migrations"
    names = sorted(p.name for p in folder.iterdir() if p.name.endswith(".sql"))
    assert names == [
        "0001_baseline.sql",
        "0002_snapshots.sql",
        "0003_series_format.sql",
        "0004_alerts.sql",
        "0005_strategies.sql",
        "0006_agent_events.sql",
        "0007_alpha_owner.sql",
        "0008_assignment_choice.sql",
        "0009_execution_profiles.sql",
        "0010_assignment_profile.sql",
    ]


def test_a_version_3_file_gains_the_alerts_table_and_keeps_its_runs(db: Path) -> None:
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(store_migrate.SCHEMA_MIGRATIONS)
    for version, sql in store_migrate._migrations()[:3]:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-11-01T00:00:00Z')", (version,))
    conn.execute(
        "INSERT INTO runs (id, kind, alpha, state, created, request_json) "
        "VALUES ('r_v3000001', 'backtest', 'mom', 'succeeded', '2026-11-01T00:00:00Z', '{}')"
    )
    conn.commit()
    conn.close()
    before = dump(db)

    store = Store(db)

    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert tables(db)["alerts"] == {
        "seq", "kind", "severity", "object", "ref", "link", "subject", "message", "details",
        "count", "time", "read_at",
    }  # fmt: skip
    assert store.get_run("r_v3000001")["state"] == "succeeded"
    assert dump(backup_path(db, 3)) == before


def test_a_version_4_file_gains_the_strategy_tables_and_keeps_its_runs(db: Path) -> None:
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(store_migrate.SCHEMA_MIGRATIONS)
    for version, sql in store_migrate._migrations()[:4]:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-11-01T00:00:00Z')", (version,))
    conn.execute(
        "INSERT INTO runs (id, kind, alpha, state, created, request_json) "
        "VALUES ('r_v4000001', 'backtest', 'mom', 'succeeded', '2026-11-01T00:00:00Z', '{}')"
    )
    conn.commit()
    conn.close()
    before, old = dump(db), tables(db)

    store = Store(db)

    new = tables(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert {name: new[name] for name in old} == old
    assert set(new) - set(old) - {"sqlite_sequence"} == {
        "alpha_sources", "strategies", "strategy_versions", "strategy_looks",
        "account_assignments", "strategy_decisions", "agent_events", "execution_profile_choices",
    }  # fmt: skip
    assert new["alpha_sources"] == {
        "source_hash", "sha256", "name", "source", "first_saved", "origin", "saved_by",
    }  # fmt: skip
    with closing(sqlite3.connect(db)) as check:
        made = check.execute(
            "SELECT type, name FROM sqlite_master WHERE type IN ('index', 'trigger') "
            "AND sql IS NOT NULL AND (name LIKE 'alpha%' OR name LIKE 'account%' "
            "OR name LIKE 'strategy%') ORDER BY name"
        ).fetchall()
    assert made == [
        ("index", "account_assignments_account"),
        ("index", "alpha_sources_name"),
        ("trigger", "strategy_versions_no_delete"),
        ("trigger", "strategy_versions_no_update"),
    ]
    assert store.get_run("r_v4000001")["state"] == "succeeded"
    assert dump(backup_path(db, 4)) == before


def test_a_version_6_file_gains_the_owner_column_and_its_sources_have_no_owner(db: Path) -> None:
    """Version 7: who saved a source; a row from before it stays unknown (FINAL-47)."""
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(store_migrate.SCHEMA_MIGRATIONS)
    for version, sql in store_migrate._migrations()[:6]:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-01T00:00:00Z')", (version,))
    conn.execute(
        "INSERT INTO alpha_sources (source_hash, sha256, name, source, first_saved, origin) "
        "VALUES ('00000000000000aa', 'aa', 'mom', 'x = 1', '2026-12-01T00:00:00Z', 'save')"
    )
    conn.commit()
    conn.close()
    before, old = dump(db), tables(db)

    Store(db)

    new = tables(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert new.pop("alpha_sources") == old.pop("alpha_sources") | {"saved_by"}
    added = new.pop("account_assignments") - old.pop("account_assignments")
    assert added == CHOICE | ASSIGNED_PROFILE
    assert new.pop("execution_profile_choices") == PROFILE_CHOICE
    assert new == old
    with closing(sqlite3.connect(db)) as check:
        assert check.execute("SELECT * FROM alpha_sources").fetchall() == [
            ("00000000000000aa", "aa", "mom", "x = 1", "2026-12-01T00:00:00Z", "save", None)
        ]
    assert dump(backup_path(db, 6)) == before


def test_a_version_7_file_gains_the_choice_columns_and_its_assignments_have_none(db: Path) -> None:
    """Version 8: the mode and the symbols of an assignment; a row from before it keeps neither, and
    reads as one that has no choice (FINAL-64)."""
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(store_migrate.SCHEMA_MIGRATIONS)
    for version, sql in store_migrate._migrations()[:7]:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-01T00:00:00Z')", (version,))
    stored = ("assign", "core", 1, "2026-12-02T00:00:00Z", "ap_1", "[]", "terminal:t",
              "2026-12-01T09:00:00Z")  # fmt: skip
    conn.execute(
        "INSERT INTO account_assignments (account, action, strategy, version, effective_from, "
        "preview_id, gates_json, by, at) VALUES ('fake:main',?,?,?,?,?,?,?,?)",
        stored,
    )
    conn.commit()
    conn.close()
    before, old = dump(db), tables(db)

    Store(db)

    new = tables(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    added = CHOICE | ASSIGNED_PROFILE
    assert new.pop("account_assignments") == old.pop("account_assignments") | added
    assert new.pop("execution_profile_choices") == PROFILE_CHOICE
    assert new == old
    with closing(sqlite3.connect(db)) as check:
        check.row_factory = sqlite3.Row
        assert [tuple(row) for row in check.execute("SELECT * FROM account_assignments")] == [
            (1, "fake:main", *stored, None, None, None)
        ]
        active = strategy_db.assigned(check, "fake:main", "2026-12-03T00:00:00Z")["active"]
    assert active is not None and (active["run_mode"], active["symbols"]) == (None, None)
    assert active["execution_profile"] is None
    assert dump(backup_path(db, 7)) == before


def test_a_version_8_file_gains_the_execution_profile_choices_and_has_none(db: Path) -> None:
    """Version 9: the execution profile of an account; nobody has chosen one (FINAL-7612)."""
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(store_migrate.SCHEMA_MIGRATIONS)
    for version, sql in store_migrate._migrations()[:8]:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-01T00:00:00Z')", (version,))
    conn.commit()
    conn.close()
    before, old = dump(db), tables(db)

    Store(db)

    new = tables(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert new.pop("execution_profile_choices") == PROFILE_CHOICE
    added = new.pop("account_assignments") - old.pop("account_assignments")
    assert added == ASSIGNED_PROFILE
    assert new == old
    with closing(sqlite3.connect(db)) as check:
        assert check.execute("SELECT COUNT(*) FROM execution_profile_choices").fetchone() == (0,)
    assert dump(backup_path(db, 8)) == before


def test_a_version_9_file_gains_the_profile_of_an_assignment_and_its_rows_have_none(
    db: Path,
) -> None:
    """Version 10: the execution profile chosen with an assignment; a row from before it has none,
    so the account's own choice counts there (FINAL-7615)."""
    db.parent.mkdir()
    conn = sqlite3.connect(db)
    conn.execute(store_migrate.SCHEMA_MIGRATIONS)
    for version, sql in store_migrate._migrations()[:9]:
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-12-01T00:00:00Z')", (version,))
    stored = ("assign", "core", 1, "2026-12-02T00:00:00Z", "ap_1", "[]", "terminal:t",
              "2026-12-01T09:00:00Z", "paper", '["BTCUSDT"]')  # fmt: skip
    conn.execute(
        "INSERT INTO account_assignments (account, action, strategy, version, effective_from, "
        "preview_id, gates_json, by, at, run_mode, symbols_json) "
        "VALUES ('fake:main',?,?,?,?,?,?,?,?,?,?)",
        stored,
    )
    conn.commit()
    conn.close()
    before, old = dump(db), tables(db)

    Store(db)

    new = tables(db)
    assert versions(db) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert new.pop("account_assignments") == old.pop("account_assignments") | ASSIGNED_PROFILE
    assert new == old
    with closing(sqlite3.connect(db)) as check:
        check.row_factory = sqlite3.Row
        assert [tuple(row) for row in check.execute("SELECT * FROM account_assignments")] == [
            (1, "fake:main", *stored, None)
        ]
        active = strategy_db.assigned(check, "fake:main", "2026-12-03T00:00:00Z")["active"]
    assert active is not None and active["execution_profile"] is None
    assert (active["run_mode"], active["symbols"]) == ("paper", ["BTCUSDT"])
    assert dump(backup_path(db, 9)) == before


def test_the_store_module_still_offers_the_migration_steps() -> None:
    assert store_module.migrate is store_migrate.migrate
    assert store_module.MIGRATIONS_DIR == store_migrate.MIGRATIONS_DIR


# -- ids and prefix lookup ------------------------------------------------------------------------


def test_new_ids_are_16_random_hex_characters() -> None:
    ids = {store_module.new_run_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(NEW_ID.fullmatch(i) for i in ids)


def add(store: Store, run_id: str) -> None:
    store.create_run(run_id, "backtest", {}, alpha="mom")
    store.finish_run(run_id, "succeeded", 1, series={"equity": {"datetime": [], "equity": []}})


@pytest.fixture
def store(db: Path) -> Store:
    s = Store(db)
    for run_id in ("3fa2c81e0b7d4a66", "3fa2d0000000aaaa", "9b1c00000000ffff", "r_f8d4540d",
                   "rxf8d4540e"):  # fmt: skip
        add(s, run_id)
    return s


def test_a_unique_4_character_prefix_resolves(store: Store) -> None:
    assert store.get_run("9b1c")["id"] == "9b1c00000000ffff"
    assert store.get_run("3fa2c")["id"] == "3fa2c81e0b7d4a66"
    assert store.find_run("9b1c")["id"] == "9b1c00000000ffff"
    assert store.get_series("9b1c", "equity") == {"datetime": [], "equity": []}


def test_an_old_id_keeps_its_form_and_takes_the_prefix_rule(store: Store) -> None:
    assert store.get_run("r_f8d4540d")["id"] == "r_f8d4540d"
    assert store.get_run("r_f8d4")["id"] == "r_f8d4540d"  # '_' is not a wildcard


def test_an_ambiguous_prefix_raises_store_error(store: Store) -> None:
    for call in (
        lambda: store.get_run("3fa2"),
        lambda: store.find_run("3fa2"),
        lambda: store.get_series("3fa2", "equity"),
        lambda: store.delete_run("3fa2"),
    ):
        with pytest.raises(StoreError, match="more than one run"):
            call()
    assert store.list_runs()[0] == 5


def test_an_unknown_id_raises_store_error(store: Store) -> None:
    for unknown in ("0000", "3fa2c81e0b7d4a66ff", "nope"):
        with pytest.raises(StoreError, match="not found"):
            store.get_run(unknown)
        assert store.find_run(unknown) is None
        assert store.get_series(unknown, "equity") is None
        assert store.delete_run(unknown) is False


def test_a_prefix_shorter_than_4_characters_is_unknown(store: Store) -> None:
    with pytest.raises(StoreError, match="at least 4"):
        store.get_run("9b1")
    assert store.find_run("9b1") is None


def test_delete_by_prefix_removes_the_run_and_its_series(store: Store, db: Path) -> None:
    assert store.delete_run("9b1c") is True
    assert store.find_run("9b1c00000000ffff") is None
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM run_series WHERE run_id LIKE '9b1c%'").fetchone() == (
        0,
    )
    conn.close()


# -- the real callers make ids of the new form ----------------------------------------------------


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "mom.py").write_text(ALPHA)
    return tmp_path


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "no_ui")) as c:
        yield c
    registry.clear()


def wait_job(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(600):
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed", "cancelled"):
            return dict(job)
        threading.Event().wait(0.05)
    raise AssertionError(f"job {job_id} did not finish")


@pytest.fixture
def sample(client: TestClient) -> str:
    r = client.post("/api/v1/datasets/sample", json={"symbols": 4, "bars": 400})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def test_the_api_backtest_route_makes_a_new_form_id(client: TestClient, sample: str) -> None:
    """Covers vector_trading/server/routes/runs.py start_backtest."""
    started = client.post("/api/v1/backtests", json={"alpha": "mom", "dataset": sample})
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    assert NEW_ID.fullmatch(run_id)
    assert wait_job(client, started.json()["job_id"])["state"] == "succeeded"
    assert client.get(f"/api/v1/runs/{run_id[:6]}").json()["id"] == run_id


def test_the_api_optimization_route_makes_a_new_form_id(client: TestClient, sample: str) -> None:
    """Covers vector_trading/server/routes/optimizations.py start."""
    started = client.post(
        "/api/v1/optimizations",
        json={"alpha": "mom", "dataset": sample, "grid": {"lookback": [5, 10]}},
    )
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    assert NEW_ID.fullmatch(run_id)
    assert wait_job(client, started.json()["job_id"])["state"] == "succeeded"
    assert client.get(f"/api/v1/optimizations/{run_id[:6]}").status_code == 200


def test_an_unknown_run_on_the_api_is_still_404(client: TestClient) -> None:
    assert client.get("/api/v1/runs/0000000000000000").status_code == 404
    assert client.get("/api/v1/runs/r_nope").status_code == 404
    assert client.get("/api/v1/optimizations/o_nope").status_code == 404
    assert client.delete("/api/v1/runs/0000000000000000").status_code == 404


def test_the_services_make_a_new_form_id_without_a_caller_id(home: Path) -> None:
    """Covers services/backtest.py run_backtest and services/optimize.py run_optimization."""
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    data_service.generate_sample(settings, bars_per_symbol=400)
    store = Store(settings.db_path)
    registry.clear()
    clear_custom()
    try:
        out = backtest_service.run_backtest(
            settings, store, {"alpha": "mom", "dataset": "sample_panel"}
        )
        assert NEW_ID.fullmatch(out["run_id"])
        out = optimize_service.run_optimization(
            settings,
            store,
            {"alpha": "mom", "dataset": "sample_panel", "grid": {"lookback": [5, 10]}},
        )
        assert NEW_ID.fullmatch(out["run_id"])
    finally:
        registry.clear()


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(cli_app, [*args, "--home", str(home)])

    assert run("data", "sample", "--bars", "400").exit_code == 0
    return run


def test_the_cli_makes_new_form_ids_and_takes_a_prefix(vth: Callable[..., Any]) -> None:
    """Covers cli/commands/backtests.py (backtest through services/backtest.py, and optimize)."""
    bt = vth("backtest", "-a", "mom", "-d", "sample_panel", "--json")
    assert bt.exit_code == 0, bt.stdout + bt.stderr
    run_id = json.loads(bt.stdout)["data"]["run_id"]
    assert NEW_ID.fullmatch(run_id)
    opt = vth("optimize", "-a", "mom", "-d", "sample_panel", "-g", "lookback=5..10:5", "--json")
    assert opt.exit_code == 0, opt.stdout + opt.stderr
    opt_id = json.loads(opt.stdout)["data"]["run_id"]
    assert NEW_ID.fullmatch(opt_id)

    shown = vth("runs", "show", run_id[:4], "--json")
    assert shown.exit_code == 0, shown.stdout + shown.stderr
    assert json.loads(shown.stdout)["data"]["run"]["id"] == run_id
    steps = vth("runs", "steps", opt_id[:5], "--json")
    assert steps.exit_code == 0 and json.loads(steps.stdout)["data"]["total"] == 2


def test_the_cli_reports_an_unknown_run_as_store_error(vth: Callable[..., Any]) -> None:
    for argv in (("runs", "show", "0000"), ("runs", "delete", "0000")):
        out = vth(*argv, "--json")
        assert out.exit_code == 1
        assert json.loads(out.stdout)["error"]["code"] == "STORE_ERROR"
