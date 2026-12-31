"""A backtest started with ``unsafe_imports`` is never reused (Spec 12 section 5.2).

The modules an alpha imports with ``--unsafe-imports`` are not part of ``config_hash``, so such
a run stores the never-reuse mark (``diagnostics.reuse``), as a run whose custom operators
changed does, and says why in ``not_reused``. A later run with the same config runs again, with
or without the flag, and a run with the flag never takes a stored result. Runs without the flag
keep reusing each other as before. A book, a blend (``--combine``) and a strategy version take
no ``--unsafe-imports``: they are refused.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.examples import book as example_book
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import strategy_run
from vector_trading.services.run_reuse import UNSAFE_IMPORTS, never_reuse, unsafe_run
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"
DATASET = "reuse_panel"

PLAIN = """from vector_trading import register_alpha


@register_alpha(name="plain")
def plain(df, lookback: int = 10):
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""

#: An alpha that imports a module outside the alpha API: it loads only with the check off.
IMPORTS = """import json

from vector_trading import register_alpha


@register_alpha(name="imports")
def imports(df, lookback: int = 10):
    lookback = json.loads(json.dumps(lookback))
    return (df["close"].pct_change(lookback) > 0.0) * 1.0
"""


# ---- the rule ------------------------------------------------------------------------------------


def test_only_a_request_with_unsafe_imports_true_is_unsafe() -> None:
    assert unsafe_run({"alpha": "a", "unsafe_imports": True}) == UNSAFE_IMPORTS
    assert "--unsafe-imports" in UNSAFE_IMPORTS
    for request in ({"alpha": "a"}, {"unsafe_imports": False}, {"unsafe_imports": None}, None):
        assert unsafe_run(request) is None


def test_never_reuse_reads_the_mark_and_the_diagnostics() -> None:
    clean = {"diagnostics": {"bars": 3}, "request": {"alpha": "a"}}
    assert never_reuse(clean) is False
    assert never_reuse({**clean, "diagnostics": {"reuse": f"never: {UNSAFE_IMPORTS}"}}) is True
    assert never_reuse({**clean, "diagnostics": None}) is True
    assert never_reuse(None) is True


# ---- run_backtest ----------------------------------------------------------------------------------


def _restart() -> None:
    """What a new process starts with: no alpha, no custom operator, no load recorded."""
    registry.clear()
    clear_custom()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    _restart()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "plain.py").write_text(PLAIN)
    (tmp_path / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", tmp_path / "profiles" / "binance_spot.yaml")
    loaded = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(loaded, DATASET, symbols=3, bars_per_symbol=200)
    monkeypatch.setattr(registry, "_unsafe_granted", True)  # as after a person typed the flag
    yield loaded
    _restart()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _backtest(
    settings: Settings, store: Store, alpha: str = "plain", unsafe: bool = False
) -> dict[str, Any]:
    request: dict[str, Any] = {"alpha": alpha, "dataset": DATASET}
    if unsafe:
        request["unsafe_imports"] = True
    return backtest_service.run_backtest(settings, store, request, reuse=True)


def _row(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
    finally:
        conn.close()


def _ran(out: dict[str, Any], *before: dict[str, Any]) -> None:
    assert "reused" not in out
    assert out["run_id"] not in {b["run_id"] for b in before}


def test_a_run_with_unsafe_imports_stores_the_mark_and_runs_again(
    settings: Settings, store: Store
) -> None:
    first = _backtest(settings, store, unsafe=True)
    row = _row(settings, first["run_id"])
    assert row["state"] == "succeeded"
    assert json.loads(row["request_json"])["unsafe_imports"] is True
    mark = json.loads(row["diagnostics_json"])["reuse"]
    assert mark == f"never: {UNSAFE_IMPORTS}"
    assert first["diagnostics"]["reuse"] == mark
    assert first["not_reused"] == UNSAFE_IMPORTS
    second = _backtest(settings, store, unsafe=True)
    _ran(second, first)
    assert _row(settings, second["run_id"])["config_hash"] == row["config_hash"]
    assert second["metrics"] == first["metrics"]


def test_a_run_without_the_flag_runs_again_after_an_unsafe_one_then_reuses(
    settings: Settings, store: Store
) -> None:
    unsafe = _backtest(settings, store, unsafe=True)
    safe = _backtest(settings, store)
    _ran(safe, unsafe)
    assert "not_reused" not in safe
    assert "reuse" not in json.loads(_row(settings, safe["run_id"])["diagnostics_json"])
    again = _backtest(settings, store)
    assert again["reused"] is True and again["run_id"] == safe["run_id"]


def test_a_run_with_the_flag_never_takes_a_stored_result(settings: Settings, store: Store) -> None:
    safe = _backtest(settings, store)
    assert _backtest(settings, store)["run_id"] == safe["run_id"]  # reuse works without the flag
    unsafe = _backtest(settings, store, unsafe=True)
    _ran(unsafe, safe)
    assert "reused" not in unsafe and unsafe["not_reused"] == UNSAFE_IMPORTS


def test_an_alpha_that_imports_a_module_is_never_reused(settings: Settings, store: Store) -> None:
    (Path(settings.alphas_dir) / "imports.py").write_text(IMPORTS)
    first = _backtest(settings, store, "imports", unsafe=True)
    assert first["not_reused"] == UNSAFE_IMPORTS
    _restart()  # a new process loads the file again
    second = _backtest(settings, store, "imports", unsafe=True)
    _ran(second, first)


# ---- the end of the period in the key --------------------------------------------------------------

#: A day inside the 200 hourly bars of the sample, and the instant at which it ends.
DAY, MIDNIGHT = "2024-01-04", "2024-01-05T00:00:00Z"


def _until(settings: Settings, store: Store, end: str | None) -> dict[str, Any]:
    request = {"alpha": "plain", "dataset": DATASET, "range": {"to": end}}
    return backtest_service.run_backtest(settings, store, request, reuse=True)


def _as_before(settings: Settings, store: Store, run_id: str, end: str | None) -> None:
    """The run as an earlier version stored it: the text of the end is in its key."""
    inputs = {**(store.run_inputs(run_id) or {}), "to": end}
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "UPDATE runs SET config_hash=?, config_json=? WHERE id=?",
        (*backtest_service.config_key(inputs), run_id),
    )
    conn.commit()
    conn.close()


@pytest.mark.parametrize("end", [DAY, "2024-01-05T00:00:00", "2024-01-05T07:00:00+07:00"])
def test_a_run_stored_with_the_text_of_its_end_is_never_given_back(
    settings: Settings, store: Store, end: str
) -> None:
    old = _until(settings, store, end)
    _as_before(settings, store, old["run_id"], end)
    row = _row(settings, old["run_id"])
    new = _until(settings, store, end)
    _ran(new, old)
    inputs = json.loads(_row(settings, new["run_id"])["config_json"])
    assert inputs["to"] == MIDNIGHT
    assert _row(settings, new["run_id"])["request_json"] == row["request_json"]  # as typed
    assert _row(settings, old["run_id"]) == row
    again = _until(settings, store, end)
    assert (again["run_id"], again["reused"]) == (new["run_id"], True)


@pytest.mark.parametrize("end", [MIDNIGHT, "2024-01-05T00:00:00.000Z", None])
def test_a_run_stored_with_an_instant_or_without_an_end_keeps_its_hash(
    settings: Settings, store: Store, end: str | None
) -> None:
    old = _until(settings, store, end)
    before = _row(settings, old["run_id"])
    _as_before(settings, store, old["run_id"], end)
    assert _row(settings, old["run_id"]) == before
    again = _until(settings, store, end)
    assert (again["run_id"], again["reused"]) == (old["run_id"], True)


def test_two_texts_of_one_instant_are_one_run(settings: Settings, store: Store) -> None:
    first = _until(settings, store, DAY)
    for end in (MIDNIGHT, "2024-01-05T00:00:00", "2024-01-05T07:00:00+07:00"):
        assert _until(settings, store, end)["run_id"] == first["run_id"]
    _ran(_until(settings, store, "2024-01-04T00:00:00Z"), first)


# ---- book, blend and strategy runs take no --unsafe-imports ------------------------------------


def _cli(settings: Settings, *args: str) -> tuple[int, str]:
    result = CliRunner().invoke(app, [*args, "--home", str(settings.home), "--json"])
    return result.exit_code, result.output


def test_a_book_backtest_refuses_unsafe_imports(settings: Settings, tmp_path: Path) -> None:
    path = tmp_path / "book.yaml"
    path.write_text(example_book.BOOK_YAML, encoding="utf-8")
    code, out = _cli(settings, "backtest", "--book", str(path), "--unsafe-imports")
    assert code == 1, out
    assert "--book cannot be used with --unsafe-imports" in json.loads(out)["error"]["message"]


def test_a_combine_backtest_refuses_unsafe_imports(settings: Settings) -> None:
    code, out = _cli(
        settings, "backtest", "--combine", "plain=1", "-d", DATASET, "--unsafe-imports"
    )
    assert code == 1, out
    assert "--combine runs only alphas that pass" in json.loads(out)["error"]["message"]


def test_a_strategy_backtest_refuses_unsafe_imports(
    settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out = _cli(settings, "backtest", "--strategy", "blend@1", "--unsafe-imports")
    assert code == 1, out
    assert "--strategy cannot be used with --unsafe-imports" in json.loads(out)["error"]["message"]
    version = SimpleNamespace(
        name="blend@1", dataset=DATASET, profile_id="binance_spot", risk={}, config={}
    )
    monkeypatch.setattr(strategy_run, "load", lambda _settings, _ref: version)
    request = {"strategy": "blend@1", "unsafe_imports": True}
    with pytest.raises(ConfigError, match="take out: unsafe_imports"):
        backtest_service.run_backtest(settings, store, request, reuse=True)
