"""Custom operator source in the reuse identity (Spec 12 section 5.2).

Every custom operator present when a run starts goes into ``config_hash`` as its name and the
digest of the source text that was executed to create it. A change to that source gives a new
run; an operator whose source cannot be identified makes the run unique, so it runs again every
time. A fresh CLI process is simulated by forgetting the registry and the custom operators.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading import ta
from vector_trading.cli.main import app
from vector_trading.errors import AlphaError, AlphaImportError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import backtest as backtest_service
from vector_trading.services import compare as compare_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"
DATASET = "opid_panel"

USES_OP = """from vector_trading import register_alpha, ta


@register_alpha(name="uses_op")
def uses_op(df, lookback: int = 10):
    return ta.cs_rank(ta.ts_k(df["close"].pct_change(lookback)))
"""

BUILTIN = """from vector_trading import register_alpha, ta


@register_alpha(name="plain")
def plain(df, lookback: int = 10):
    return ta.cs_rank(df["close"].pct_change(lookback))
"""

HEAD = "from vector_trading import ta\n\n"

#: One operator file per way its behaviour can change without the alpha file changing.
IDENTIFIED: dict[str, str] = {
    "module constant": "K = {v}\n\n@ta.register_ta('ts_k')\ndef ts_k(s):\n    return s * K - s * s * K\n",
    "default argument": "@ta.register_ta('ts_k')\ndef ts_k(s, k={v}):\n    return s * k - s * s * k\n",
    "closure factory": (
        "def make(k):\n    def op(s):\n        return s * k - s * s * k\n    return op\n\n"
        "ta.register_ta('ts_k')(make({v}))\n"
    ),
    "lambda": "ta.register_ta('ts_k')(lambda s: s * {v} - s * s * {v})\n",
    "helper function": (
        "def helper(s):\n    return s * {v} - s * s * {v}\n\n"
        "@ta.register_ta('ts_k')\ndef ts_k(s):\n    return helper(s)\n"
    ),
}

CALLABLE = "class Op:\n    def __call__(self, s):\n        return s * {v} - s * s * {v}\n\nta.register_ta('ts_k')(Op())\n"


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    _restart()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "uses_op.py").write_text(USES_OP)
    (tmp_path / "alphas" / "plain.py").write_text(BUILTIN)
    (tmp_path / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", tmp_path / "profiles" / "binance_spot.yaml")
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=4, bars_per_symbol=400)
    yield tmp_path
    _restart()


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _restart() -> None:
    """What a new process starts with: no alpha, no custom operator, no load recorded."""
    registry.clear()
    clear_custom()


def _ops(home: Path, text: str, v: float) -> None:
    (home / "alphas" / "ops.py").write_text(HEAD + text.format(v=v))


def _backtest(
    settings: Settings, store: Store, alpha: str = "uses_op", **kw: Any
) -> dict[str, Any]:
    request = {"alpha": alpha, "dataset": DATASET, **kw}
    return backtest_service.run_backtest(settings, store, request, reuse=True)


def _row(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
    finally:
        conn.close()


def _set_diagnostics(settings: Settings, run_id: str, text: str) -> None:
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.execute("UPDATE runs SET diagnostics_json=? WHERE id=?", (text, run_id))
        conn.commit()
    finally:
        conn.close()


def _operators(settings: Settings, run_id: str) -> Any:
    return json.loads(_row(settings, run_id)["config_json"])["operators"]


# ---- what keeps reusing -------------------------------------------------------------------------


def test_an_alpha_with_only_built_in_operators_still_reuses(
    settings: Settings, store: Store
) -> None:
    first = _backtest(settings, store, "plain")
    _restart()
    second = _backtest(settings, store, "plain")
    assert second["reused"] is True and second["run_id"] == first["run_id"]
    assert _operators(settings, first["run_id"]) == []
    assert "not_reused" not in first


@pytest.mark.parametrize("kind", list(IDENTIFIED))
def test_an_unchanged_operator_in_another_file_reuses(
    kind: str, home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED[kind], 2.0)
    first = _backtest(settings, store)
    _restart()
    second = _backtest(settings, store)
    assert second["reused"] is True and second["run_id"] == first["run_id"]
    digest = registry.source_hash(HEAD + IDENTIFIED[kind].format(v=2.0))
    assert _operators(settings, first["run_id"]) == [["ts_k", digest]]


GUARDED = (
    "K = 2.0\n\n\ndef ts_k(s):\n    return s * K - s * s * K\n\n\n"
    "if 'ts_k' not in ta.CUSTOM:\n    ta.register_ta('ts_k')(ts_k)\n"
)


def test_an_operator_kept_when_only_the_alphas_are_cleared_still_reuses(
    home: Path, settings: Settings, store: Store
) -> None:
    (home / "alphas" / "ops.py").write_text(HEAD + GUARDED)
    first = _backtest(settings, store)
    registry.clear()  # alphas forgotten, ts_k still registered: as a fixture that keeps operators
    second = _backtest(settings, store)
    assert second["reused"] is True and second["run_id"] == first["run_id"], second
    assert _operators(settings, first["run_id"]) == [["ts_k", registry.source_hash(HEAD + GUARDED)]]


# ---- a changed operator source never reuses -----------------------------------------------------


@pytest.mark.parametrize("kind", list(IDENTIFIED))
def test_a_changed_operator_in_another_file_gives_a_new_run(
    kind: str, home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED[kind], 2.0)
    first = _backtest(settings, store)
    _restart()
    _ops(home, IDENTIFIED[kind], -3.0)
    second = _backtest(settings, store)
    assert "reused" not in second and second["run_id"] != first["run_id"]
    assert second["metrics"]["total_return"] != first["metrics"]["total_return"]
    _restart()
    assert _backtest(settings, store)["run_id"] == second["run_id"]


def test_a_changed_operator_gives_a_new_optimization(
    home: Path, settings: Settings, store: Store
) -> None:
    request = {"alpha": "uses_op", "dataset": DATASET, "grid": {"lookback": [5, 10]}}
    _ops(home, IDENTIFIED["module constant"], 2.0)
    first = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    _restart()
    again = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    assert again["reused"] is True and again["run_id"] == first["run_id"]
    _restart()
    _ops(home, IDENTIFIED["module constant"], -3.0)
    second = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    assert "reused" not in second and second["run_id"] != first["run_id"]
    steps = [store.get_series(r["run_id"], "steps") or [] for r in (first, second)]
    assert [s["train_metrics"]["total_return"] for s in steps[0]] != [
        s["train_metrics"]["total_return"] for s in steps[1]
    ]


def test_backtest_optimize_and_compare_record_the_same_operator_identity(
    home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED["lambda"], 2.0)
    request = {"alpha": "uses_op", "dataset": DATASET}
    a = _backtest(settings, store)["run_id"]
    b = optimize_service.run_optimization(
        settings, store, {**request, "grid": {"lookback": [5, 10]}}, reuse=True
    )["run_id"]
    c = compare_service.compare_backtest(settings, dict(request), store=store)["run_id"]
    found = [_operators(settings, r) for r in (a, b, c)]
    assert found[0] == found[1] == found[2] and found[0][0][0] == "ts_k"


# ---- a long-running process -----------------------------------------------------------------------


def test_a_file_changed_after_loading_is_not_the_identity_of_what_ran(
    home: Path, settings: Settings, store: Store
) -> None:
    old = HEAD + IDENTIFIED["module constant"].format(v=2.0)
    _ops(home, IDENTIFIED["module constant"], 2.0)
    first = _backtest(settings, store)
    _ops(home, IDENTIFIED["module constant"], -3.0)  # on disk only: this process keeps the old code
    same = _backtest(settings, store)
    assert same["reused"] is True and same["run_id"] == first["run_id"]
    assert _operators(settings, first["run_id"]) == [["ts_k", registry.source_hash(old)]]
    _restart()  # a new process loads the new file
    new = _backtest(settings, store)
    assert (
        "reused" not in new and new["metrics"]["total_return"] != first["metrics"]["total_return"]
    )


def test_a_name_registered_from_two_sources_in_one_process_is_unidentified(
    home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED["lambda"], 2.0)
    registry.discover_alphas(home / "alphas")
    clear_custom()  # what alpha code or a fixture can do; the loads stay recorded
    registry.load_source(HEAD + IDENTIFIED["lambda"].format(v=-3.0), "other.py")
    first, second = _backtest(settings, store), _backtest(settings, store)
    assert first["run_id"] != second["run_id"] and "reused" not in second
    assert "two" in second["not_reused"]


# ---- operators whose source cannot be identified run again every time ---------------------------


def _twice_unidentified(
    settings: Settings, store: Store, **kw: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    first, second = _backtest(settings, store, **kw), _backtest(settings, store, **kw)
    assert "reused" not in second and second["run_id"] != first["run_id"]
    assert first["not_reused"] and second["not_reused"]
    a, b = _row(settings, first["run_id"]), _row(settings, second["run_id"])
    assert a["config_hash"] != b["config_hash"]
    assert first["run_id"] in json.dumps(_operators(settings, first["run_id"]))
    return first, second


def test_an_operator_registered_outside_a_checked_load_runs_again(
    settings: Settings, store: Store
) -> None:
    registry.discover_alphas(settings.alphas_dir)
    ta.register_ta("ts_k")(lambda s: s * 2.0 - s * s * 2.0)  # a REPL, a script or a package
    # without the pre-check: its reload would refuse an operator from a module outside the list
    first, _ = _twice_unidentified(settings, store, config={"check": False})
    assert "ts_k" in first["not_reused"]


def test_a_callable_object_operator_runs_again(
    home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, CALLABLE, 2.0)
    _twice_unidentified(settings, store)


def test_an_operator_loaded_with_unsafe_imports_runs_again(
    home: Path, settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry, "_unsafe_granted", True)
    registry.load_file(home / "alphas" / "uses_op.py")
    registry.load_source(HEAD + IDENTIFIED["lambda"].format(v=2.0), "ops.py", unsafe_imports=True)
    first, _ = _twice_unidentified(settings, store)
    assert "unsafe" in first["not_reused"]


#: Ways a source can reach more than the alpha API; each makes the operators unidentifiable.
BYPASSES: dict[str, str] = {
    "module attribute": "import vector_trading\nX = vector_trading.host\n",
    "module alias": "import vector_trading as v\nX = v.ta.CUSTOM\n",
    "module as value": "import vector_trading\nX = [vector_trading]\n",
    "from import as": "from vector_trading import host as h\n",
    "star import": "from vector_trading import *\n",
    "ta star import": "from vector_trading.ta import *\n",
    "submodule": "from vector_trading.host import registry\n",
    "import in a function": "def f():\n    from vector_trading.services import data\n    return data.load\n",
    "submodule import": "import vector_trading.services.data\n",
    "ta submodule alias": "import vector_trading.ta as T\nX = T.CUSTOM\n",
    "ta internal": "X = ta.CUSTOM\n",
    "ta internal item": "X = ta.CUSTOM['ts_ema']\n",
    "ta internal length": "X = len(ta.CUSTOM)\n",
    "ta internal membership of a variable": "n = 'ts_x'\nX = n in ta.CUSTOM\n",
    "ta function": "X = ta.clear_custom\n",
    "ta internal from import": "from vector_trading.ta import CUSTOM\n",
    "operator as value": "X = ta.ts_ema\n",
    "operator attribute write": "ta.ts_ema.k = 3\n",
    "ta rebound": "ta = 1\n",
    "getattr": "X = getattr(ta, 'ts_ema')\n",
    "relative import": "from . import x\n",
    "other module": "import polars\n",
    "syntax error": "def (:\n",
}


@pytest.mark.parametrize("name", list(BYPASSES))
def test_the_source_walk_refuses_each_way_past_the_alpha_api(name: str) -> None:
    assert backtest_service.operator_source_problem(HEAD + BYPASSES[name])


def test_the_source_walk_accepts_the_alpha_api() -> None:
    clean = [USES_OP, BUILTIN, *(HEAD + t.format(v=1.0) for t in IDENTIFIED.values())]
    clean.append("import math\nfrom vector_trading import DataFrame, Series, register_ta\n")
    clean.append(HEAD + "if 'ts_k' not in ta.CUSTOM:\n    ta.register_ta('ts_k')(lambda s: s)\n")
    clean.append("from vector_trading.ta import ts_ema, register_ta\nX = ts_ema(Series)\n")
    for source in clean:
        assert backtest_service.operator_source_problem(source) is None, source


#: Lines that reach internals: the import check refuses each.
INTERNALS = [
    "X = ta.CUSTOM\n", "def f():\n    from vector_trading.services import data\n    return data.load\n",
    "import vector_trading\nX = vector_trading.host\n",
]  # fmt: skip


@pytest.mark.parametrize("line", INTERNALS)
def test_an_operator_file_that_reaches_internals_runs_again(
    line: str, home: Path, settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.host.import_check import import_problems

    assert import_problems(HEAD + line)  # the import check refuses it (Spec 11 section 4.1)
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    _ops(home, IDENTIFIED["lambda"] + line, 2.0)
    _twice_unidentified(settings, store, config={"check": False})


@pytest.mark.parametrize("line", INTERNALS)
def test_an_operator_file_that_reaches_internals_is_refused_with_the_check_on(
    line: str, home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED["lambda"] + line, 2.0)

    refused = registry.discover_alphas(home / "alphas")
    assert "allowed in an alpha" in refused["ops.py"]  # the import check refuses the file
    for _ in range(2):  # a second request is refused again: nothing passed is reused
        with pytest.raises(AlphaError, match=r"ts_k"):  # the refused file registered no ts_k
            _backtest(settings, store)

    assert [r["state"] for r in store.list_runs()[1] if r["state"] != "failed"] == []


@pytest.mark.parametrize("line", INTERNALS)
def test_the_fresh_check_process_refuses_an_operator_file_loaded_past_the_import_check(
    line: str, home: Path, settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    _ops(home, IDENTIFIED["lambda"] + line, 2.0)

    for _ in range(2):  # the child runs the real import check; nothing passed is reused
        with pytest.raises(AlphaImportError, match=r"ops\.py"):
            _backtest(settings, store)

    states = [r["state"] for r in store.list_runs()[1]]
    assert states == ["failed", "failed"]


def test_another_file_that_writes_to_an_operator_makes_every_operator_unidentified(
    home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED["lambda"], 2.0)
    (home / "alphas" / "tweak.py").write_text(HEAD + "ta.ts_k.k = 3\n")
    first, _ = _twice_unidentified(settings, store)
    assert "tweak.py" in first["not_reused"] or "may change" in first["not_reused"]


def test_a_stray_operator_name_on_ta_is_unidentified(
    home: Path, settings: Settings, store: Store
) -> None:
    _ops(home, IDENTIFIED["lambda"], 2.0)
    registry.discover_alphas(home / "alphas")
    vars(ta)["ts_stray"] = lambda s: s
    try:
        _twice_unidentified(settings, store)
    finally:
        vars(ta).pop("ts_stray", None)


def test_an_error_while_building_the_identity_runs_again(
    home: Path, settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ops(home, IDENTIFIED["lambda"], 2.0)
    _backtest(settings, store)

    def broken() -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(registry, "operator_sources", broken)
    first, _ = _twice_unidentified(settings, store)
    assert "RuntimeError" in first["not_reused"]


# ---- an operator set that changes while the run runs ---------------------------------------------

LAZY = """from vector_trading import register_alpha, ta


@register_alpha(name="lazy")
def lazy(df, lookback: int = 10):
    try:
        ta.register_ta("ts_lazy")(lambda s: s * 2.0)
    except Exception:
        pass
    return ta.cs_rank(df["close"].pct_change(lookback))
"""


def test_a_run_whose_operators_change_while_it_runs_succeeds_and_is_never_reused(
    home: Path, settings: Settings, store: Store
) -> None:
    (home / "alphas" / "lazy.py").write_text(LAZY)
    first = _backtest(settings, store, "lazy")
    row = _row(settings, first["run_id"])
    assert row["state"] == "succeeded"
    mark = json.loads(row["diagnostics_json"])["reuse"]
    assert "changed during the run" in mark and "ts_lazy" in mark
    assert "changed during the run" in first["not_reused"]
    assert first["diagnostics"]["reuse"] == mark
    _restart()
    second = _backtest(settings, store, "lazy")
    assert "reused" not in second and second["run_id"] != first["run_id"]
    assert _row(settings, second["run_id"])["state"] == "succeeded"


def test_a_marked_or_unreadable_backtest_is_never_reused(settings: Settings, store: Store) -> None:
    first = _backtest(settings, store, "plain")
    _set_diagnostics(settings, first["run_id"], json.dumps({"reuse": "never: test"}))
    second = _backtest(settings, store, "plain")
    assert "reused" not in second and second["run_id"] != first["run_id"]
    _set_diagnostics(settings, second["run_id"], "{not json")
    third = _backtest(settings, store, "plain")
    assert "reused" not in third and third["run_id"] != second["run_id"]
    assert _backtest(settings, store, "plain")["run_id"] == third["run_id"]


def test_a_marked_or_unreadable_optimization_is_never_reused(
    settings: Settings, store: Store
) -> None:
    request = {"alpha": "plain", "dataset": DATASET, "grid": {"lookback": [5, 10]}}
    first = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    _set_diagnostics(settings, first["run_id"], json.dumps({"reuse": "never: test"}))
    second = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    assert "reused" not in second and second["run_id"] != first["run_id"]
    _set_diagnostics(settings, second["run_id"], "{not json")
    third = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    assert "reused" not in third and third["run_id"] != second["run_id"]


def test_a_run_still_running_or_crashed_is_never_reused(settings: Settings, store: Store) -> None:
    first = _backtest(settings, store, "plain")
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.execute("UPDATE runs SET state='running' WHERE id=?", (first["run_id"],))
        conn.commit()
    finally:
        conn.close()
    assert "reused" not in _backtest(settings, store, "plain")


# ---- the command line and the gateway --------------------------------------------------------------


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, [*args, "--home", str(home)])

    return run


def test_cli_says_why_an_unidentified_run_was_not_reused(
    home: Path, vth: Callable[..., Any]
) -> None:
    _ops(home, CALLABLE, 2.0)
    args = ("backtest", "-a", "uses_op", "-d", DATASET)
    first = vth(*args)
    second = vth(*args)
    assert second.exit_code == 0, second.stdout + second.stderr
    assert "not reused" in second.stderr and "ts_k" in second.stderr
    assert first.stdout.split()[-1] != second.stdout.split()[-1]
    data = json.loads(vth(*args, "--json").stdout)["data"]
    assert "reused" not in data and "ts_k" in data["not_reused"]


def _gateway(client: TestClient, *argv: str) -> dict[str, Any]:
    reply = client.post("/api/v1/cli", json={"argv": [*argv, "--json"], "stdin": None})
    assert reply.status_code == 200, reply.text
    body: dict[str, Any] = reply.json()
    assert body["ok"], body
    data: dict[str, Any] = body["data"]
    return data


def test_the_gateway_reuses_reruns_and_never_reuses_a_changed_operator(home: Path) -> None:
    _ops(home, IDENTIFIED["module constant"], 2.0)
    api = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    args = ("backtest", "-a", "uses_op", "-d", DATASET)
    with TestClient(api) as client:
        first = _gateway(client, *args)
        again = _gateway(client, *args)
        assert again["reused"] is True and again["run_id"] == first["run_id"]
        forced = _gateway(client, *args, "--rerun")
        assert "reused" not in forced and forced["run_id"] != first["run_id"]
    _restart()  # the server restarts and loads the changed operator file
    _ops(home, IDENTIFIED["module constant"], -3.0)
    api = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    with TestClient(api) as client:
        changed = _gateway(client, *args)
    assert "reused" not in changed
    assert changed["metrics"]["total_return"] != first["metrics"]["total_return"]
