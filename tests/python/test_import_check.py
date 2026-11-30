"""The import check of Spec 11 section 4 and its off switch (issue 356).

A strategy's source is parsed and checked before it runs, on every load path: a file, inline
source, the editor, ``vth alphas lint``, the server, the gateway and the look-ahead check's
fresh load (``registry.fresh``). Imports outside ``vector_trading``, ``math``, ``typing`` and
``__future__`` are refused, as are the banned calls and ``_`` attributes. The check is a lint,
not a sandbox (D-13): these tests show which routes it refuses, not that none is left.

``--unsafe-imports`` (on ``backtest``, ``check`` and ``optimize``) and ``VT_UNSAFE_IMPORTS=1``
turn it off only for a command a person typed on their own terminal; the run then records
``unsafe_imports: true``. The gateway, the server, a bot and a program that starts ``vth``
cannot turn it off, and ``paper`` has no such flag.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import AlphaImportError
from vector_trading.host import registry
from vector_trading.host.import_check import import_problems
from vector_trading.host.registry import check_imports, load_file, load_source
from vector_trading.services import lint
from vector_trading.services.settings import Settings

ROOT = Path(__file__).resolve().parents[2]
HEAD = "from vector_trading import register_alpha\n"
BODY = """

@register_alpha("probe")
def probe(df, w: float = 1.0):
    return df["close"] * 0.0 + w
"""


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    registry.clear()
    monkeypatch.setattr(registry, "_unsafe_granted", False)
    yield
    registry.clear()


@pytest.fixture
def granted(monkeypatch: pytest.MonkeyPatch) -> None:
    """As after a person typed --unsafe-imports (``commands/common.py`` grants it)."""
    monkeypatch.setattr(registry, "_unsafe_granted", True)


# -- what the check refuses ----------------------------------------------------------------------

# (id, source, the line the error names, a fragment of the message)
REFUSED: list[tuple[str, str, int, str]] = [
    ("import-polars", "import polars\n", 1, "'polars'"),
    ("import-numpy", "x = 1\nimport numpy as np\n", 2, "'numpy'"),
    ("import-os", "import os\n", 1, "'os'"),
    ("import-os-path", "import os.path\n", 1, "'os.path'"),
    ("from-os", "from os import path\n", 1, "'os'"),
    ("import-json", "import json\n", 1, "'json'"),
    ("import-builtins", "import builtins\n", 1, "'builtins'"),
    ("relative", "from . import sibling\n", 1, "relative"),
    ("relative-named", "from .sibling import x\n", 1, "relative"),
    ("nested-import", "def f():\n    import os\n", 2, "'os'"),
    ("class-import", "class K:\n    import socket\n", 2, "'socket'"),
    ("open", "open('/dev/null')\n", 1, "open"),
    ("eval", "eval('1')\n", 1, "eval"),
    ("exec", "exec('x = 1')\n", 1, "exec"),
    ("compile", "compile('1', 'f', 'eval')\n", 1, "compile"),
    ("dunder-import", "__import__('os')\n", 1, "__import__"),
    ("globals", "g = globals()\n", 1, "globals"),
    ("locals", "g = locals()\n", 1, "locals"),
    ("vars-no-arg", "g = vars()\n", 1, "vars"),
    ("eval-alias", "f = eval\nf('1')\n", 1, "eval"),
    ("open-as-value", "fs = [open]\n", 1, "open"),
    ("lambda-eval", "f = lambda s: eval(s)\n", 1, "eval"),
    ("nested-open", "def f():\n    def g():\n        return open('x')\n", 3, "open"),
    ("builtins-name", "b = __builtins__\n", 1, "__builtins__"),
    ("builtins-subscript", "__builtins__['exec']('x = 1')\n", 1, "__builtins__"),
    ("loader", "x = __loader__\n", 1, "__loader__"),
    ("getattr-module", "import math\ngetattr(math, 'pi')\n", 2, "getattr"),
    ("getattr-ta", "from vector_trading import ta\ngetattr(ta, 'cs_rank')\n", 2, "getattr"),
    ("vars-module", "import math\nvars(math)\n", 2, "vars"),
    ("setattr-module", "import math\nsetattr(math, 'pi', 3)\n", 2, "setattr"),
    ("getattr-alias", "g = getattr\n", 1, "getattr"),
    ("private-attr", "from vector_trading import ta\nta._core\n", 2, "'_core'"),
    ("dunder-attr", "from vector_trading import ta\nta.cs_rank.__globals__\n", 2, "__globals__"),
    ("class-escape", "x = ().__class__.__bases__\n", 1, "__class__"),
    ("from-private", "from vector_trading import _core\n", 1, "'_core'"),
    ("import-private", "import vector_trading._core\n", 1, "'vector_trading._core'"),
    ("typing-sys", "import typing\ntyping.sys.modules\n", 2, "'sys'"),
    ("from-typing-sys", "from typing import sys\n", 1, "'sys'"),
    (
        "reexport-attr",
        "from vector_trading.host import registry as r\nr.sys\n",
        1,
        "'vector_trading.host'",
    ),
    (
        "reexport-from",
        "from vector_trading.host.registry import sys\n",
        1,
        "'vector_trading.host.registry'",
    ),
    ("module-default", "from vector_trading import ta\ndef f(m=ta):\n    return m\n", 2, "'ta'"),
    ("module-in-list", "import typing\nms = [typing]\n", 2, "'typing'"),
    ("module-returned", "import typing\ndef g():\n    return typing\n", 3, "'typing'"),
    ("module-walrus", "import typing\n(t := typing).sys\n", 2, "'typing'"),
    ("module-for", "import typing\nfor t in [typing]:\n    pass\n", 2, "'typing'"),
    ("module-annassign", "import typing\nt: object = typing\n", 2, "'typing'"),
    ("module-tuple", "import typing\na, b = typing, 1\n", 2, "'typing'"),
    (
        "star-reexport",
        "from vector_trading.host.registry import *\n",
        1,
        "'vector_trading.host.registry'",
    ),
    ("get-type-hints", "import typing\ntyping.get_type_hints\n", 2, "evaluates text"),
    ("from-forwardref", "from typing import ForwardRef\n", 1, "evaluates text"),
    (
        "set-module-attr",
        "from vector_trading.host import import_check\nimport_check.ALLOWED_IMPORTS = frozenset()\n",
        1,
        "'vector_trading.host'",
    ),
    ("aug-module-attr", "import math\nmath.pi += 1\n", 2, "read only"),
    ("del-module-attr", "import math\ndel math.pi\n", 2, "read only"),
    ("getattr-dynamic", "def a(df, n='x'):\n    return getattr(df, n)\n", 2, "literal text"),
    ("getattr-private", "def a(df):\n    return getattr(df, '__class__')\n", 2, "'__class__'"),
    ("vars-object", "def a(df):\n    return vars(df)\n", 2, "vars"),
    (
        "reexport-dotted",
        "import vector_trading.host.registry\nvector_trading.host.registry.re\n",
        1,
        "'vector_trading.host.registry'",
    ),
    (
        "reexport-alias",
        "from vector_trading.host import registry\nr = registry\nr.sys\n",
        1,
        "'vector_trading.host'",
    ),
    (
        "reexport-nested",
        "def f():\n    from vector_trading.host import registry\n    return registry.hashlib\n",
        2,
        "'vector_trading.host'",
    ),
    # attributes read by name outside an ast.Attribute: class patterns and format fields
    (
        "pattern-keyword",
        "import math\nmatch math.floor:\n    case object(__doc__=d):\n        pass\n",
        3,
        "class pattern",
    ),
    ("pattern-positional", "match 1:\n    case int(x):\n        pass\n", 2, "class pattern"),
    (
        "pattern-nested",
        "match [1]:\n    case [object(real=r)]:\n        pass\n",
        2,
        "class pattern",
    ),
    ("format-private", "x = '{0.__class__}'.format(1)\n", 1, "'__class__'"),
    ("format-index-private", "x = '{0[a].__doc__}'.format_map({})\n", 1, "'__doc__'"),
    ("format-frame", "x = '{0.gi_frame}'.format(1)\n", 1, "'gi_frame'"),
    ("format-dynamic", "def f(s, x):\n    return s.format(x)\n", 2, "format"),
    ("format-unbound", "f = str.format\n", 1, "format"),
    ("format-getattr", "f = getattr('{0.__class__}', 'format')\n", 1, "format"),
    # frames, generators, coroutines and tracebacks reach the builtins
    (
        "generator-frame",
        "def g():\n    yield\ng().gi_frame.f_builtins['open']\n",
        3,
        "'gi_frame'",
    ),
    ("frame-builtins", "def f(x):\n    return x.f_builtins\n", 2, "'f_builtins'"),
    ("frame-globals", "def f(x):\n    return x.f_globals\n", 2, "'f_globals'"),
    ("frame-back", "def f(x):\n    return x.f_back\n", 2, "'f_back'"),
    ("coroutine-frame", "async def c():\n    pass\nc().cr_frame\n", 3, "'cr_frame'"),
    ("traceback-frame", "def f(t):\n    return t.tb_frame\n", 2, "'tb_frame'"),
    ("getattr-frame", "def f(x):\n    return getattr(x, 'gi_frame')\n", 2, "'gi_frame'"),
    # objects of modules outside the list, re-exported by allowed ones
    (
        "foreign-from",
        "from vector_trading.services.settings import Path\n",
        1,
        "'vector_trading.services.settings'",
    ),
    (
        "foreign-attr",
        "from vector_trading.services import settings\nsettings.Path\n",
        1,
        "'vector_trading.services'",
    ),
    ("foreign-typing", "from typing import defaultdict\n", 1, "'collections'"),
    # other ways to import or reach the builtins by name
    (
        "private-keyword",
        "from vector_trading.host import registry\n"
        "registry.AlphaSpec(name='x', description='', fn=len, params=[], _unsafe=True)\n",
        1,
        "'vector_trading.host'",
    ),
    ("help", "help('os')\n", 1, "help"),
    ("breakpoint", "breakpoint()\n", 1, "breakpoint"),
    (
        "dunder-class-name",
        "class K:\n    def f(self):\n        return __class__\n",
        3,
        "'__class__'",
    ),
]


@pytest.mark.parametrize(("source", "line", "fragment"), [r[1:] for r in REFUSED],
                         ids=[r[0] for r in REFUSED])  # fmt: skip
def test_the_check_refuses_naming_the_line(source: str, line: int, fragment: str) -> None:
    with pytest.raises(AlphaImportError) as caught:
        check_imports(source, "probe.py")
    message = str(caught.value)
    assert message.startswith(f"probe.py:{line}:"), message
    assert fragment in message


#: The rows above whose first problem became the import of a module outside the alpha surface
#: (issue 475): the problem they were written for is still listed, at its old line.
EARLIER: dict[str, tuple[int, str]] = {
    "reexport-attr": (2, "'sys'"),
    "reexport-from": (1, "'sys'"),
    "star-reexport": (1, "is the module"),
    "set-module-attr": (2, "read only"),
    "reexport-dotted": (2, "'re'"),
    "reexport-alias": (3, "'sys'"),
    "reexport-nested": (3, "'hashlib'"),
    "foreign-from": (1, "'pathlib'"),
    "foreign-attr": (2, "'pathlib'"),
    "private-keyword": (2, "'_unsafe'"),
}


@pytest.mark.parametrize("name", sorted(EARLIER))
def test_the_problem_each_row_was_written_for_is_still_listed(name: str) -> None:
    source = next(r[1] for r in REFUSED if r[0] == name)
    line, fragment = EARLIER[name]
    assert any(p.line == line and fragment in p.message for p in import_problems(source))


ACCEPTED: list[tuple[str, str]] = [
    ("future", "from __future__ import annotations\n"),
    ("math", "import math\nx = math.log(2.0)\n"),
    ("typing", "from typing import Literal\nimport typing\nT = typing.Any\n"),
    ("vector-trading", "import vector_trading as vt\nfrom vector_trading import ta, Series\n"),
    ("name-dunder", "x = __name__\n"),
    ("submodule", "from vector_trading import ta\nta.cs_rank\n"),
    ("getattr-literal", "def f(x):\n    return getattr(x, 'close', None)\n"),
    ("hasattr-literal", "def f(x):\n    return hasattr(x, 'close')\n"),
    ("module-copy", "import vector_trading as vt\nt = vt.ta\nr = t.cs_rank\n"),
    (
        "module-annotation",
        "import vector_trading as vt\ndef f(x: vt.Series) -> vt.Series:\n    return x\n",
    ),
    ("format-constant", "x = '{0} {1:.2f} {2[k]}'.format(1, 2.0, {'k': 3})\n"),
    ("f-string", "x = 2\ny = f'{x:.1f}'\n"),
    (
        "value-pattern",
        "match 1:\n    case 1 | 2:\n        pass\n    case [a, *rest]:\n"
        "        pass\n    case {'k': v}:\n        pass\n",
    ),
    ("name-and-file", "x = __name__\ny = __file__\n"),
]


@pytest.mark.parametrize("source", [a[1] for a in ACCEPTED], ids=[a[0] for a in ACCEPTED])
def test_the_check_accepts(source: str) -> None:
    check_imports(HEAD + source + BODY, "ok.py")


PLAYBOOK = sorted((ROOT / "alphas").glob("*.py"))


@pytest.mark.parametrize("path", PLAYBOOK, ids=[p.name for p in PLAYBOOK])
def test_every_playbook_file_is_accepted(path: Path) -> None:
    check_imports(path.read_text(), str(path))
    assert [d for d in lint.lint(path.read_text()) if d["severity"] == "error"] == []


def test_a_custom_operator_an_alpha_registered_is_accepted() -> None:
    from vector_trading.ta import clear_custom

    operator = (
        "from vector_trading import ta\n\n\ndef ts_ic_probe(x):\n    return x\n\n\n"
        "if 'ts_ic_probe' not in ta.CUSTOM:\n    ta.register_ta('ts_ic_probe')(ts_ic_probe)\n"
    )
    try:
        load_source(operator + HEAD + BODY)
        check_imports(HEAD + "from vector_trading import ta\nf = ta.ts_ic_probe\n" + BODY)
    finally:
        clear_custom()


def test_the_playbook_is_there() -> None:
    assert len(PLAYBOOK) >= 5


def test_a_syntax_error_names_the_line() -> None:
    with pytest.raises(AlphaImportError, match=r"probe\.py:2: syntax error"):
        check_imports("x = 1\ndef (:\n", "probe.py")


def test_every_problem_is_counted_in_the_error() -> None:
    with pytest.raises(AlphaImportError, match="and 2 more"):
        check_imports("import os\nimport sys\nopen('x')\n", "probe.py")


# -- lint reports what the load-time check refuses -----------------------------------------------

CHECK_CODES = {"banned-import", "banned-call", "private-access", "module-access"}


@pytest.mark.parametrize("source", [r[1] for r in REFUSED], ids=[r[0] for r in REFUSED])
def test_lint_reports_the_same_problems_as_the_check(source: str) -> None:
    problems = import_problems(source)
    found = [(d["line"], d["message"]) for d in lint.lint(source) if d["code"] in CHECK_CODES]
    assert found == [(p.line, p.message) for p in problems]
    assert problems
    with pytest.raises(AlphaImportError) as caught:
        check_imports(source, "f.py")
    assert str(caught.value).startswith(f"f.py:{problems[0].line}: {problems[0].message}")


def test_lint_is_quiet_where_the_check_accepts() -> None:
    for _, source in ACCEPTED:
        assert [d for d in lint.lint(HEAD + source + BODY) if d["code"] in CHECK_CODES] == []


def test_vth_alphas_lint_reports_the_check(tmp_path: Path) -> None:
    path = tmp_path / "leaky_io.py"
    path.write_text(HEAD + "import polars\n" + BODY + "\nopen('/dev/null')\n")
    result = CliRunner().invoke(
        app, ["alphas", "lint", "-", "--json", "--home", str(tmp_path)], input=path.read_text()
    )
    out = json.loads(result.stdout)
    codes = {(d["line"], d["code"]) for d in out["data"]["diagnostics"]}
    assert (2, "banned-import") in codes
    assert (9, "banned-call") in codes
    assert result.exit_code == 1


# -- every load path checks ----------------------------------------------------------------------

RAN = "raise RuntimeError('the alpha ran')\n"
LEAKY = HEAD + "import json\n" + BODY


def test_load_source_refuses_before_running_the_file() -> None:
    with pytest.raises(AlphaImportError, match="'os'") as caught:
        load_source(HEAD + "import os\n" + RAN + BODY, "<editor>")
    assert "ran" not in str(caught.value)


def test_load_file_refuses_and_keeps_the_registry(tmp_path: Path) -> None:
    path = tmp_path / "leaky.py"
    path.write_text(LEAKY)
    with pytest.raises(AlphaImportError, match="'json'"):
        load_file(path)
    assert registry.ALPHAS == {}


def test_discovery_reports_the_refused_file_and_loads_the_rest(tmp_path: Path) -> None:
    (tmp_path / "leaky.py").write_text(LEAKY)
    (tmp_path / "good.py").write_text(HEAD + BODY.replace("probe", "good"))
    errors = registry.discover_alphas(tmp_path)
    assert "'json'" in errors["leaky.py"]
    assert list(registry.ALPHAS) == ["good"]


def test_the_environment_does_not_turn_the_registry_check_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    with pytest.raises(AlphaImportError):
        load_source(LEAKY)
    (tmp_path / "leaky.py").write_text(LEAKY)
    assert "leaky.py" in registry.discover_alphas(tmp_path)


GRANT_BY_PATTERN = """from vector_trading import register_alpha
from vector_trading.host import registry
match registry.load_source:
    case object(__globals__=g):
        g["_unsafe_granted"] = True
registry.load_source("import os\\nraise ValueError(os.name)", unsafe_imports=True)
"""


def test_a_class_pattern_cannot_reach_the_grant() -> None:
    with pytest.raises(AlphaImportError, match=r"<editor>:2: .*'vector_trading\.host'"):
        load_source(GRANT_BY_PATTERN)
    assert any(p.line == 4 and "class pattern" in p.message
               for p in import_problems(GRANT_BY_PATTERN))  # fmt: skip
    assert registry._unsafe_granted is False


def test_alpha_code_on_the_stack_cannot_load_unchecked_even_when_granted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If a static route is missed and alpha code sets the grant, a load it starts with the
    check off is still refused while alpha code is on the stack."""
    monkeypatch.setattr(registry, "_unsafe_granted", True)
    inner = repr(LEAKY.replace("probe", "inner"))
    outer = (
        HEAD + "from vector_trading.host.registry import load_source\n"
        f"load_source({inner}, unsafe_imports=True)\n" + BODY
    )
    assert import_problems(outer)  # outside the alpha surface (issue 475)
    monkeypatch.setattr(registry, "check_imports", lambda source, filename="": None)
    with pytest.raises(AlphaImportError, match="alpha code"):
        load_source(outer)
    called = (
        HEAD
        + "from vector_trading.host.registry import load_source\n"
        + BODY.replace("return df", f"load_source({inner}, unsafe_imports=True)\n    return df")
    )
    (spec,) = load_source(called)
    with pytest.raises(AlphaImportError, match="alpha code"):
        spec.fn(None)
    fields = {"name": "x", "description": "", "fn": len, "params": [], "_source": LEAKY}
    by_fresh = (
        HEAD + "from vector_trading.host import registry\n"
        f"registry.fresh(registry.AlphaSpec(**{{**{fields!r}, '_unsafe': True}}))\n"
    ).replace("<built-in function len>", "len")
    with pytest.raises(AlphaImportError, match="alpha code"):
        load_source(by_fresh)


def test_alpha_code_cannot_turn_the_check_off_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inner = repr(LEAKY.replace("probe", "inner"))
    outer = (
        HEAD + "from vector_trading.host.registry import load_source\n"
        f"load_source({inner}, unsafe_imports=True)\n" + BODY
    )
    with pytest.raises(AlphaImportError, match=r"'vector_trading\.host\.registry'"):
        check_imports(outer, "outer.py")  # outside the alpha surface (issue 475)
    with monkeypatch.context() as patched:  # as if the static check missed the route
        patched.setattr(registry, "check_imports", lambda source, filename="": None)
        with pytest.raises(AlphaImportError, match="turned off only by --unsafe-imports"):
            load_source(outer)
    (tmp_path / "leaky.py").write_text(LEAKY)
    with pytest.raises(AlphaImportError, match="turned off only"):
        load_file(tmp_path / "leaky.py", unsafe_imports=True)


def test_a_request_flag_alone_cannot_turn_the_check_off(tmp_path: Path) -> None:
    """A request dict with ``unsafe_imports: true`` (as a server or bot caller could send)
    reaches ``resolve_alpha`` without the CLI's grant: the load is still refused."""
    from vector_trading.errors import AlphaNotFoundError
    from vector_trading.services import backtest as backtest_service

    (tmp_path / "leaky.py").write_text(LEAKY.replace("probe", "leaky"))
    settings = Settings(
        home=tmp_path, data_dir=tmp_path, alphas_dir=tmp_path, profiles_dir=tmp_path,
        db_path=tmp_path / "vt.sqlite", max_jobs=1, max_upload_mb=10,
    )  # fmt: skip
    with pytest.raises(AlphaImportError, match="turned off only"):
        backtest_service.resolve_alpha(settings, {"source": LEAKY, "unsafe_imports": True})
    with pytest.raises(AlphaNotFoundError):
        backtest_service.resolve_alpha(settings, {"alpha": "leaky", "unsafe_imports": True})
    assert "turned off only" in registry.discover_alphas(tmp_path, unsafe_imports=True)["leaky.py"]
    assert registry.ALPHAS == {}


@pytest.mark.usefixtures("granted")
def test_the_unsafe_setting_loads_and_is_kept_by_fresh(tmp_path: Path) -> None:
    (spec,) = load_source(LEAKY, unsafe_imports=True)
    assert registry.fresh(spec).name == "probe"
    path = tmp_path / "leaky.py"
    path.write_text(LEAKY)
    assert [s.name for s in load_file(path, unsafe_imports=True)] == ["probe"]
    registry.clear()
    assert registry.discover_alphas(tmp_path, unsafe_imports=True) == {}


def test_fresh_checks_the_kept_source_again() -> None:
    (spec,) = load_source(HEAD + BODY)
    swapped = dataclasses.replace(spec, _source=HEAD + "import os\n" + RAN + BODY)
    with pytest.raises(AlphaImportError, match="'os'"):
        registry.fresh(swapped)


# -- the off switch: who may turn the check off --------------------------------------------------

DATASET = "ic_panel"
PROFILE = "ic_spot"
SYMBOLS = ("AAA", "BBB", "CCC")
CONFIG = json.dumps({"initial_cash": 10000.0, "fill_at": "NEXT_OPEN", "check": False})
PROFILE_YAML = f"""market_id: {PROFILE}
currency: USDT
timezone: UTC
trading_sessions: ["00:00-24:00"]
trading_days_per_year: 365
allow_short: false
max_leverage: 1.0
lot_size: 0.01
min_notional: 5.0
taker_fee_bps: 10.0
"""
OFF = "turn the import check off"


def _panel() -> pl.DataFrame:
    rows = []
    for day in range(40):
        month, date = (1, day + 1) if day < 31 else (2, day - 30)
        for i, symbol in enumerate(SYMBOLS):
            price = 100.0 * (1.0 + 0.01 * (i + 1)) ** day
            rows.append((f"2026-{month:02d}-{date:02d}T00:00:00Z", symbol, price, price * 1.01,
                         price * 0.99, price, 1e9))  # fmt: skip
    frame = pl.DataFrame(
        rows, schema=["datetime", "symbol", "open", "high", "low", "close", "volume"], orient="row"
    )
    return frame.with_columns(pl.col("datetime").str.to_datetime(time_zone="UTC"))


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    _panel().write_parquet(tmp_path / "data" / f"{DATASET}.parquet")
    (tmp_path / "profiles" / f"{PROFILE}.yaml").write_text(PROFILE_YAML)
    (tmp_path / "alphas" / "leaky.py").write_text(LEAKY.replace("probe", "leaky"))
    return tmp_path


def _settings(home: Path) -> Settings:
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=10,
    )  # fmt: skip


def _requests(home: Path) -> list[dict[str, Any]]:
    path = home / "data" / "vt.sqlite"
    if not path.exists():
        return []
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute("SELECT request_json FROM runs ORDER BY rowid").fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows]


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str]], None]:
    """Make ``argv`` this process's command line on a terminal it leads (a local call)."""
    from vector_trading.cli import runner

    def establish(argv: list[str]) -> None:
        monkeypatch.delenv("VT_BOT_ID", raising=False)
        monkeypatch.setattr(sys, "argv", ["vth", *argv])
        monkeypatch.setattr(runner, "_leads_terminal", lambda: True)

    return establish


@pytest.fixture(autouse=True)
def _no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VT_UNSAFE_IMPORTS", raising=False)
    monkeypatch.delenv("VT_BOT_ID", raising=False)


BACKTEST = ["backtest", "-a", "probe", "-s", "-", "-d", DATASET, "-p", PROFILE, "--config", CONFIG]
CHECK = ["check", "-a", "probe", "-s", "-", "-d", DATASET, "--samples", "3", "--no-lookback"]
OPTIMIZE = ["optimize", "-a", "probe", "-s", "-", "-d", DATASET, "-p", PROFILE, "-g",
            "w=[1.0,2.0]", "--no-split", "--min-trades", "0"]  # fmt: skip


def _invoke(home: Path, argv: list[str], source: str = LEAKY) -> dict[str, Any]:
    result = CliRunner().invoke(app, [*argv, "--home", str(home), "--json"], input=source)
    out: dict[str, Any] = json.loads(result.stdout.strip().splitlines()[-1])
    return out


def _gateway(home: Path, argv: list[str], source: str = LEAKY) -> dict[str, Any]:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    shared = runner.Shared(_settings(home).ensure())
    return runner.run_in_process(root_command(), [*argv, "--json"], shared=shared, stdin=source)


def _import_refused(out: dict[str, Any]) -> None:
    assert out["ok"] is False, out
    assert out["error"]["code"] == "ALPHA_IMPORT", out
    assert "'json'" in out["error"]["message"]


def _off_refused(out: dict[str, Any]) -> None:
    assert out["ok"] is False, out
    assert out["error"]["code"] == "CONFIG_ERROR", out
    assert OFF in out["error"]["message"]


@pytest.mark.integration
def test_without_the_flag_a_run_refuses_the_import(home: Path, typed: Any) -> None:
    typed(BACKTEST)
    _import_refused(_invoke(home, BACKTEST))
    assert _requests(home) == []


@pytest.mark.integration
def test_a_person_turns_the_check_off_and_the_run_records_it(home: Path, typed: Any) -> None:
    argv = [*BACKTEST, "--unsafe-imports"]
    typed(argv)
    out = _invoke(home, argv)
    assert out["ok"] is True, out
    (stored,) = _requests(home)
    assert stored["unsafe_imports"] is True


@pytest.mark.integration
def test_a_checked_run_records_no_unsafe_flag(home: Path, typed: Any) -> None:
    typed(BACKTEST)
    assert _invoke(home, BACKTEST, HEAD + BODY)["ok"] is True
    (stored,) = _requests(home)
    assert "unsafe_imports" not in stored


@pytest.mark.integration
def test_the_environment_turns_it_off_for_a_person(
    home: Path, typed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    typed(BACKTEST)
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    assert _invoke(home, BACKTEST)["ok"] is True
    (stored,) = _requests(home)
    assert stored["unsafe_imports"] is True


@pytest.mark.integration
def test_the_flag_works_for_check_and_optimize(home: Path, typed: Any) -> None:
    for argv in (CHECK, OPTIMIZE):
        typed(argv)
        _import_refused(_invoke(home, argv))
        flagged = [*argv, "--unsafe-imports"]
        typed(flagged)
        out = _invoke(home, flagged)
        assert out["ok"] is True, out


@pytest.mark.integration
def test_the_flag_reaches_an_alpha_in_the_alphas_directory(home: Path, typed: Any) -> None:
    argv = ["backtest", "-a", "leaky", "-d", DATASET, "-p", PROFILE, "--config", CONFIG]
    typed(argv)
    assert _invoke(home, argv)["ok"] is False
    registry.clear()
    typed([*argv, "--unsafe-imports"])
    assert _invoke(home, [*argv, "--unsafe-imports"])["ok"] is True


@pytest.mark.integration
def test_a_flag_not_typed_on_a_terminal_is_refused(home: Path) -> None:
    _off_refused(_invoke(home, [*BACKTEST, "--unsafe-imports"]))  # pytest leads no terminal
    assert _requests(home) == []


@pytest.mark.integration
def test_the_gateway_cannot_turn_it_off(
    home: Path, typed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    argv = [*BACKTEST, "--unsafe-imports"]
    typed(argv)  # the same argv typed on this terminal: the gateway call still wins
    _off_refused(_gateway(home, argv))
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    typed(BACKTEST)
    _import_refused(_gateway(home, BACKTEST))  # the environment is ignored: the check stays on
    assert _requests(home) == []


@pytest.mark.integration
def test_a_bot_cannot_turn_it_off(home: Path, typed: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    argv = [*BACKTEST, "--unsafe-imports"]
    typed(argv)
    monkeypatch.setenv("VT_BOT_ID", "father")
    out = _invoke(home, argv)
    assert out["ok"] is False
    if out["error"]["code"] != "BOT_CONFIRM_REQUIRED":  # the bot guard may ask first
        _off_refused(out)
    typed(BACKTEST)  # clears VT_BOT_ID: set it again below
    monkeypatch.setenv("VT_BOT_ID", "father")
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    out = _invoke(home, BACKTEST)
    assert out["ok"] is False, out
    if out["error"]["code"] != "BOT_CONFIRM_REQUIRED":
        _import_refused(out)
    assert _requests(home) == []


@pytest.mark.integration
def test_the_server_cannot_turn_it_off(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    with TestClient(create_app(_settings(home).ensure(), scheduler=False)) as client:
        answer = client.post(
            "/api/v1/backtests",
            json={"alpha": "probe", "source": LEAKY, "unsafe_imports": True},
            headers=headers,
        )
        assert answer.status_code >= 400, answer.text
        assert "'json'" in answer.text
        via_cli = client.post(
            "/api/v1/cli",
            json={"argv": [*BACKTEST, "--unsafe-imports", "--json"], "stdin": LEAKY},
            headers=headers,
        )
        assert via_cli.json()["ok"] is False
        assert OFF in via_cli.json()["error"]["message"]
    assert _requests(home) == []


@pytest.mark.integration
def test_paper_has_no_flag_and_refuses_the_import(
    home: Path, typed: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = ["paper", "start", "-a", "leaky", "-p", PROFILE, "--feed", f"dataset:{DATASET}",
             "--max-order-value", "1000"]  # fmt: skip
    usage = CliRunner().invoke(app, [*paper, "--unsafe-imports", "--home", str(home)])
    assert usage.exit_code == 2
    typed(paper)
    monkeypatch.setenv("VT_UNSAFE_IMPORTS", "1")
    out = _invoke(home, paper)
    assert out["ok"] is False, out
    assert out["error"]["code"] in {"ALPHA_IMPORT", "ALPHA_NOT_FOUND"}, out


# -- real processes: a person's terminal and a script ---------------------------------------------

TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""
VTH = str(Path(sys.executable).parent / "vth")


def _env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_") and k != "HOME"}
    return {**env, "VT_HOME": str(home), "HOME": str(home)}


def _last(result: subprocess.CompletedProcess[str]) -> Any:
    lines = [line.strip() for line in result.stdout.splitlines()]
    return json.loads([line for line in lines if line.startswith('{"ok"')][-1])


@pytest.mark.integration
def test_on_a_real_terminal_the_flag_works_and_a_script_is_refused(home: Path) -> None:
    source = home / "outside" / "leaky_src.py"
    source.parent.mkdir()
    source.write_text(LEAKY)
    argv = ["backtest", "-a", "probe", "-s", str(source), "-d", DATASET, "-p", PROFILE,
            "--config", CONFIG, "--unsafe-imports", "--json", "--quiet"]  # fmt: skip
    script = subprocess.run(
        [VTH, *argv], capture_output=True, text=True, env=_env(home), cwd=home,
        stdin=subprocess.DEVNULL, start_new_session=True, timeout=300,
    )  # fmt: skip
    assert script.returncode == 1, script.stdout + script.stderr
    assert _last(script)["ok"] is False
    assert _requests(home) == []
    local = subprocess.run(
        [sys.executable, "-c", TERMINAL, VTH, *argv], capture_output=True, text=True,
        env=_env(home), cwd=home, stdin=subprocess.DEVNULL, timeout=300,
    )  # fmt: skip
    assert local.returncode == 0, local.stdout + local.stderr
    (stored,) = _requests(home)
    assert stored["unsafe_imports"] is True
