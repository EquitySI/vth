"""The alpha surface and the alpha fence (Spec 11 sections 4.1 to 4.3, issue 475).

An alpha that passes the import check may use only ``math``, ``typing``, ``__future__`` and the
alpha surface of ``vector_trading``, and it binds no ``__dunder__`` name (a method may be one).
Each route of issue 475 is either refused here or listed in Spec 11 section 4.3 as outside the
guarantee (:data:`OUTSIDE` pins what the static check still accepts). The run-time fence refuses
a ``vth`` command and the store while alpha code is on the stack, so a missed static route
still reaches neither. The probe orders go to the ``fake`` connector in a temporary home.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app, root_command
from vector_trading.errors import AlphaImportError, ConfigError
from vector_trading.host import registry
from vector_trading.host.import_check import import_problems
from vector_trading.host.registry import check_imports, load_source
from vector_trading.services import lint
from vector_trading.services.store import Store

HEAD = "from vector_trading import DataFrame, Series, get_alpha, register_alpha, ta\n"
BODY = """

@register_alpha("probe")
def probe(df, w: float = 1.0):
    return df["close"] * 0.0 + w
"""


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    registry.clear()
    monkeypatch.setattr(registry, "_unsafe_granted", False)
    for name in list(os.environ):
        if name.startswith(("VT_CONNECTORS", "VT_UNSAFE", "VT_BOT_ID", "VT_CANCEL_FILE")):
            monkeypatch.delenv(name)
    yield
    registry.clear()


def test_the_surface_is_what_the_playbook_uses() -> None:
    from vector_trading.host.import_check import ALPHA_SURFACE

    surface = {"DataFrame", "Series", "get_alpha", "register_alpha", "register_ta", "ta"}
    assert surface == ALPHA_SURFACE
    for path in sorted((Path(__file__).resolve().parents[2] / "alphas").glob("*.py")):
        check_imports(path.read_text(), str(path))


# -- the routes of issue 475 that the import check refuses ----------------------------------------

# (issue route, source after HEAD, the line the error names after HEAD, a fragment)
REFUSED: list[tuple[str, str, int, str]] = [
    # 1. the command runner, the store and the rest of vector_trading
    ("runner", "from vector_trading.cli import runner\n", 1, "'vector_trading.cli'"),
    ("runner-dotted", "import vector_trading.cli.runner\n", 1, "'vector_trading.cli.runner'"),
    ("app-for", "from vector_trading.cli.main import app_for\n", 1, "'vector_trading.cli.main'"),
    ("store", "from vector_trading.services.store import Store\n", 1, "vector_trading.services"),
    ("snapshot-store", "from vector_trading import SnapshotStore\n", 1, "SnapshotStore"),
    ("backtest", "from vector_trading import backtest\n", 1, "'vector_trading.backtest'"),
    ("load-data", "import vector_trading as v\nv.load_data\n", 2, "'vector_trading.load_data'"),
    ("star", "from vector_trading import *\n", 1, "only DataFrame"),
    ("connectors", "from vector_trading.connectors.service import ConnectorService\n", 1,
     "'vector_trading.connectors.service'"),
    ("api", "import vector_trading.api\n", 1, "'vector_trading.api'"),
    ("server", "from vector_trading import server\n", 1, "'vector_trading.server'"),
    ("errors-module", "from vector_trading import errors\n", 1, "'vector_trading.errors'"),
    ("host-attribute", "import vector_trading\nvector_trading.host\n", 2,
     "'vector_trading.host'"),
    # 2. shared state: the registry, ta.CUSTOM, a registered alpha, objects of the surface
    ("registry", "from vector_trading.host import registry\n", 1, "'vector_trading.host'"),
    ("custom-clear", "ta.CUSTOM.clear()\n", 1, "ta.CUSTOM is allowed"),
    ("custom-item", "ta.CUSTOM['ts_x'] = len\n", 1, "ta.CUSTOM is allowed"),
    ("custom-value", "c = ta.CUSTOM\n", 1, "ta.CUSTOM is allowed"),
    ("custom-variable", "n = 'ts_x'\nk = n in ta.CUSTOM\n", 2, "ta.CUSTOM is allowed"),
    ("custom-from", "from vector_trading.ta import CUSTOM\n", 1, "'vector_trading.ta.CUSTOM'"),
    ("clear-custom", "ta.clear_custom()\n", 1, "'vector_trading.ta.clear_custom'"),
    ("spec-fn", "f = get_alpha('cs_momentum').fn\n", 1, "get_alpha is allowed"),
    ("spec-params", "get_alpha('cs_momentum').params.clear()\n", 1, "get_alpha is allowed"),
    ("spec-value", "s = get_alpha('cs_momentum')\n", 1, "get_alpha is allowed"),
    ("get-alpha-value", "g = get_alpha\n", 1, "get_alpha is allowed"),
    # the run-time fence reads __name__: an alpha may not rebind it or any other dunder
    ("rebind-name", "__name__ = 'vector_trading.x'\n", 1, "binding '__name__'"),
    ("global-name", "def f():\n    global __name__\n    __name__ = 'x'\n", 2, "'__name__'"),
    ("del-name", "del __name__\n", 1, "binding '__name__'"),
    ("walrus-name", "(__name__ := 'x')\n", 1, "binding '__name__'"),
    ("for-name", "for __name__ in ['x']:\n    pass\n", 1, "binding '__name__'"),
    ("import-as-name", "import math as __name__\n", 1, "binding '__name__'"),
    ("except-as-name", "try:\n    pass\nexcept Exception as __name__:\n    pass\n", 3,
     "binding '__name__'"),
    ("dunder-function", "def __getattr__(name):\n    return 1\n", 1, "binding '__getattr__'"),
    ("dunder-class", "class __name__:\n    pass\n", 1, "binding '__name__'"),
    ("class-name-attr", "class K:\n    __name__ = 'x'\n", 2, "binding '__name__'"),
    ("dunder-arg", "def f(__name__=1):\n    return 1\n", 1, "binding '__name__'"),
    ("match-as-name", "match 1:\n    case __name__:\n        pass\n", 2, "binding '__name__'"),
]  # fmt: skip


@pytest.mark.parametrize(("source", "line", "fragment"), [r[1:] for r in REFUSED],
                         ids=[r[0] for r in REFUSED])  # fmt: skip
def test_the_check_refuses_each_route(source: str, line: int, fragment: str) -> None:
    with pytest.raises(AlphaImportError) as caught:
        check_imports(HEAD + source + BODY, "probe.py")
    message = str(caught.value)
    assert message.startswith(f"probe.py:{line + 1}:"), message
    assert fragment in message, message


CODES = {"banned-import", "banned-call", "private-access", "module-access", "dunder-binding"}


@pytest.mark.parametrize("source", [r[1] for r in REFUSED], ids=[r[0] for r in REFUSED])
def test_lint_reports_each_route(source: str) -> None:
    problems = import_problems(HEAD + source + BODY)
    found = [(d["line"], d["message"]) for d in lint.lint(HEAD + source + BODY)
             if d["code"] in CODES]  # fmt: skip
    assert problems
    assert found == [(p.line, p.message) for p in problems]


ACCEPTED: list[tuple[str, str]] = [
    ("guard", "if 'ts_x' not in ta.CUSTOM:\n    ta.register_ta('ts_x')(lambda s: s)\n"),
    ("guard-in", "k = 'ts_x' in ta.CUSTOM\n"),
    ("bind", "def a(df):\n    return get_alpha('cs_momentum').bind()(df)\n"),
    ("bind-args", "def a(df):\n    return get_alpha('cs_momentum').bind(n=3)(df)\n"),
    ("bound-kept", "def a(df):\n    f = get_alpha('cs_momentum').bind()\n    return f(df)\n"),
    ("operator", "from vector_trading.ta import ts_ema, register_ta, Series\n"),
    ("ta-star", "from vector_trading.ta import *\n"),
    ("dotted-operator", "import vector_trading as v\nx = v.ta.cs_rank\n"),
    ("local-state", "def f(xs):\n    out = []\n    out.append(1)\n    return out\n"),
    ("name-read", "x = __name__\n"),
    ("method-dunder", "class K:\n    def __call__(self, s):\n        return s\n"),
    ("own-function-attribute", "def f():\n    pass\nf.k = 1\n"),
]


@pytest.mark.parametrize("source", [a[1] for a in ACCEPTED], ids=[a[0] for a in ACCEPTED])
def test_the_check_accepts_the_surface(source: str) -> None:
    check_imports(HEAD + source + BODY, "ok.py")


#: Run by a fresh interpreter: the result of the import check of each ``(id, source)`` read from
#: standard input, and the lazy names ``vector_trading`` held before and after the checks.
FRESH = """
import json
import sys

import vector_trading
from vector_trading.errors import AlphaImportError
from vector_trading.host.registry import check_imports

lazy = sorted(vector_trading._LAZY)
before = [n for n in lazy if n in vars(vector_trading)]
out = {}
for name, source in json.loads(sys.stdin.read()):
    try:
        check_imports(source, "probe.py")
        out[name] = None
    except AlphaImportError as exc:
        out[name] = str(exc)
after = [n for n in lazy if n in vars(vector_trading)]
print(json.dumps({"before": before, "after": after, "results": out}))
"""


def _results(cases: list[tuple[str, str]]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for name, source in cases:
        try:
            check_imports(source, "probe.py")
            out[name] = None
        except AlphaImportError as exc:
            out[name] = str(exc)
    return out


def test_the_check_gives_the_same_result_in_a_fresh_process() -> None:
    """test_alpha_surface failed when run alone since the lazy package init; the result is now
    identical in a fresh process, where ``vector_trading`` has read none of its lazy names, and in
    this one after every lazy name was read once."""
    import vector_trading

    cases = [(r[0], HEAD + r[1] + BODY) for r in REFUSED] + [
        (a[0], HEAD + a[1] + BODY) for a in ACCEPTED
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    done = subprocess.run(
        [sys.executable, "-c", FRESH],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    fresh = json.loads(done.stdout)
    unread = {"DataFrame", "Series", "get_alpha", "register_alpha", "register_ta"}
    assert not unread & {*fresh["before"], *fresh["after"]}, "the names were not read there"
    for name in sorted(vector_trading._LAZY):
        getattr(vector_trading, name)
    assert fresh["results"] == _results(cases)
    assert all(fresh["results"][r[0]] for r in REFUSED)
    assert not any(fresh["results"][a[0]] for a in ACCEPTED)


# -- routes outside the static guarantee (Spec 11 section 4.3) -----------------------------------

#: What the static check cannot see, and still accepts. Spec 11 section 4.3 lists each; the
#: run-time fence below still refuses the command runner and the store behind them.
OUTSIDE: list[tuple[str, str]] = [
    ("call-result", "def f(o):\n    return o.anything().other\n"),
    ("container-item", "def f(d):\n    return d['k'].other\n"),
    ("dynamic-keyword", "def f(g):\n    return g(**{'_unsafe': True})\n"),
    ("type-builds-a-class", "K = type('K', (), {'__eq__': lambda a, b: True})\n"),
    ("property-fget", "def f(g):\n    return property(g).fget\n"),
    ("operator-attribute-write", "ta.ts_ema.k = 3\n"),
    ("object-attribute-write", "def f(o):\n    o.k = 3\n"),
]


@pytest.mark.parametrize("source", [o[1] for o in OUTSIDE], ids=[o[0] for o in OUTSIDE])
def test_the_static_check_does_not_see_these(source: str) -> None:
    assert import_problems(HEAD + source + BODY) == []


# -- the run-time fence ---------------------------------------------------------------------------

DATASET = "surface_panel"
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": "s3cr3t-0123456789"})
ORDER = {"client_order_id": "c1", "symbol": "BTCUSDT", "side": "BUY", "type": "MARKET",
         "qty": "0.01"}  # fmt: skip

#: An alpha that sends a live order through ``vth connectors submit --live`` when it loads.
ORDERING = (
    "from vector_trading import register_alpha\n"
    "from vector_trading.cli import main, runner\n"
    "from vector_trading.services import settings\n"
    "shared = runner.Shared(settings.load_settings())\n"
    "argv = ['connectors', 'submit', 'fake:main', '--order', '-', '--live', '--json']\n"
    f"OUT = runner.run_in_process(main.root_command(), argv, shared=shared, stdin={json.dumps(ORDER)!r})\n"
    + BODY
)


def _panel() -> pl.DataFrame:
    rows = []
    for day in range(30):
        for i, symbol in enumerate(("AAA", "BBB", "CCC")):
            price = 100.0 * (1.0 + 0.01 * (i + 1)) ** day
            rows.append((f"2026-01-{day + 1:02d}T00:00:00Z", symbol, price, price * 1.01,
                         price * 0.99, price, 1e9))  # fmt: skip
    frame = pl.DataFrame(
        rows, schema=["datetime", "symbol", "open", "high", "low", "close", "volume"], orient="row"
    )
    return frame.with_columns(pl.col("datetime").str.to_datetime(time_zone="UTC"))


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temporary home with a panel and a LIVE ``fake`` account enabled to send."""
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    _panel().write_parquet(tmp_path / "data" / f"{DATASET}.parquet")
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    for key in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    _ok(_vth(tmp_path, ["connectors", "add", "fake", "--account", "main", "--env", "live",
                        "--fields-file", "-"], CREDENTIALS))  # fmt: skip
    _ok(_vth(tmp_path, ["connectors", "auth", "fake:main"]))
    _ok(_vth(tmp_path, ["connectors", "enable", "fake:main", "--max-order-value", "1000", "--caps-currency", "USDT",
                        "--live", "--i-understand-live-risk"]))  # fmt: skip
    return tmp_path


def _vth(home: Path, argv: list[str], stdin: str | None = None) -> dict[str, Any]:
    result = CliRunner().invoke(app, [*argv, "--home", str(home), "--json"], input=stdin)
    out: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    return out


def _ok(out: dict[str, Any]) -> dict[str, Any]:
    assert out["ok"] is True, out
    data: dict[str, Any] = out["data"]
    return data


def _sent(home: Path) -> list[bool]:
    history = _ok(_vth(home, ["connectors", "orders", "fake:main"]))["history"]
    return [bool(row["sent"]) for row in history]


def test_the_probe_account_sends_a_live_order_from_a_person(home: Path) -> None:
    """The control: the same order typed by a person is sent, so a refusal below is the
    fence's, not the account's."""
    data = _ok(_vth(home, ["connectors", "submit", "fake:main", "--order", "-", "--live"],
                    json.dumps(ORDER)))  # fmt: skip
    assert (data["dry_run"], data["ack"]["status"]) == (False, "FILLED")
    assert _sent(home) == [True]


def test_an_alpha_cannot_send_a_live_order_through_the_command_runner(home: Path) -> None:
    with pytest.raises(AlphaImportError, match=r"'vector_trading\.cli'"):
        load_source(ORDERING)
    out = _vth(home, ["check", "-a", "probe", "-s", "-", "-d", DATASET, "--samples", "3",
                      "--no-lookback"], ORDERING)  # fmt: skip
    assert (out["ok"], out["error"]["code"]) == (False, "ALPHA_IMPORT"), out
    assert _sent(home) == []


def test_a_missed_static_route_still_cannot_run_a_command(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the static check bypassed (a route it missed), the fence refuses the command."""
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    (spec,) = load_source(ORDERING)
    out = spec.fn.__globals__["OUT"]
    assert (out["ok"], out["error"]["code"]) == (False, "CONFIG_ERROR"), out
    assert "cannot be used from alpha code" in out["error"]["message"]
    assert _sent(home) == []
    called = ORDERING.replace("OUT = ", "def later():\n    return ").replace(
        'return df["close"] * 0.0 + w', "return later()"
    )
    (spec,) = load_source(called)
    out = spec.fn(None)
    assert (out["ok"], out["error"]["code"]) == (False, "CONFIG_ERROR"), out
    assert _sent(home) == []


def test_a_missed_static_route_still_cannot_open_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    path = tmp_path / "x.sqlite"
    source = (
        "from vector_trading import register_alpha\n"
        "from vector_trading.services.store import Store\n"
        f"Store(__import__('pathlib').Path({str(path)!r}))\n" + BODY
    )
    with pytest.raises(ConfigError, match="the store cannot be used from alpha code"):
        load_source(source)
    assert not path.exists()
    Store(path).close()  # host code still opens it
    assert path.exists()


def test_the_fence_sees_alpha_code_and_only_alpha_code(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.fence import alpha_on_stack

    assert alpha_on_stack() is False
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    (spec,) = load_source(
        "from vector_trading import register_alpha\n"
        "from vector_trading.fence import alpha_on_stack\n"
        + BODY.replace('return df["close"] * 0.0 + w', "return alpha_on_stack(), w")
    )
    assert spec.fn(None)[0] is True
    assert spec.fn(None, w=2.0)[0] is True


def test_a_rebound_name_cannot_hide_alpha_code_from_the_fence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the static rule, ``__name__ = ...`` hides alpha frames from the fence; the
    check refuses it, so the fence's view holds for checked code."""
    hidden = "__name__ = 'vector_trading.x'\n" + HEAD + BODY
    with pytest.raises(AlphaImportError, match="binding '__name__'"):
        load_source(hidden)
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    (spec,) = load_source(hidden)
    assert spec.fn.__globals__["__name__"] == "vector_trading.x"


def test_a_command_from_host_code_still_runs(home: Path) -> None:
    from vector_trading.services.settings import load_settings

    shared = runner.Shared(load_settings({"VT_HOME": str(home)}).ensure())
    out = runner.run_in_process(root_command(), ["connectors", "list", "--json"], shared=shared)
    assert out["ok"] is True, out
