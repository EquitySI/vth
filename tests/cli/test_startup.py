"""Start-up of the command line: nothing heavy loads before a command needs it (Spec 13 §7,
BACK-01, BACK-02).

Every check runs a fresh interpreter in its own temporary home and working folder, so a module
that an earlier test imported cannot hide an eager import.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from typer.core import TyperGroup

from vector_trading.cli.main import root_command
from vector_trading.product import PROG

REPO_ROOT = Path(__file__).resolve().parents[2]

HEAVY_MODULES = (
    "cryptography",
    "duckdb",
    "fastapi",
    "uvicorn",
    "httpx",
    "jedi",
    "polars",
    "pydantic",
)

_VERSION_PROBE = """
import json, sys
import vector_trading.cli.main as cli_main
sys.argv = [{prog!r}, "version"]
code = 0
try:
    cli_main.main()
except SystemExit as stop:
    code = stop.code or 0
heavy = {heavy!r}
loaded = sorted(m for m in heavy if m in sys.modules)
sys.stderr.write("\\nPROBE=" + json.dumps({{"code": code, "loaded": loaded}}))
"""


@pytest.fixture
def child_env(tmp_path: Path) -> dict[str, str]:
    """The environment of a child process: its own HOME and VT_HOME, no alpha or connector dir."""
    home = tmp_path / "home"
    vt_home = tmp_path / "vt-home"
    home.mkdir()
    vt_home.mkdir()
    env = dict(os.environ)
    for name in ("VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_BOT_ID", "VT_BOT_ORIGIN"):
        env.pop(name, None)
    env["HOME"] = str(home)
    env["VT_HOME"] = str(vt_home)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["COLUMNS"] = "200"
    return env


def _work_dir(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return work


def _script(name: str) -> Path:
    script = Path(sys.executable).parent / name
    if not script.exists():
        pytest.fail(f"the console script {name} is not installed next to {sys.executable}")
    return script


def test_version_loads_no_heavy_module(tmp_path: Path, child_env: dict[str, str]) -> None:
    """Importing the command line and running ``version`` loads none of the heavy modules."""
    probe = _VERSION_PROBE.format(prog=PROG, heavy=HEAVY_MODULES)
    res = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=_work_dir(tmp_path),
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    marker = [line for line in res.stderr.splitlines() if line.startswith("PROBE=")]
    assert marker, f"the probe did not report: {res.stderr!r}"
    report = json.loads(marker[-1].removeprefix("PROBE="))
    assert report["code"] == 0, res.stdout + res.stderr
    assert report["loaded"] == [], f"version loaded heavy modules: {report['loaded']}"


def test_help_lists_every_command(tmp_path: Path, child_env: dict[str, str]) -> None:
    """``--help`` of the installed script names every visible command of the command tree."""
    root = root_command()
    assert isinstance(root, TyperGroup)
    ctx = root.context_class(root)
    expected = []
    for name in root.list_commands(ctx):
        command = root.get_command(ctx, name)
        if command is not None and not command.hidden:
            expected.append(name)
    assert len(expected) > 10, expected

    res = subprocess.run(
        [str(_script(PROG)), "--help"],
        cwd=_work_dir(tmp_path),
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    missing = [
        name for name in expected if not re.search(rf"(?m)^\W*{re.escape(name)}\s", res.stdout)
    ]
    assert missing == [], f"--help does not list {missing}:\n{res.stdout}"


def test_version_json_exits_zero(tmp_path: Path, child_env: dict[str, str]) -> None:
    """``version --json`` through the installed script exits 0 and prints its envelope."""
    res = subprocess.run(
        [str(_script(PROG)), "version", "--json"],
        cwd=_work_dir(tmp_path),
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    envelope = json.loads(res.stdout)
    assert envelope["ok"] is True, envelope


#: Every library a cheap command must not load (BACK-02).
LIBRARIES = (
    "cryptography",
    "duckdb",
    "fastapi",
    "httpx",
    "jedi",
    "polars",
    "psutil",
    "pydantic",
    "uvicorn",
    "yaml",
)

#: Command -> the libraries of ``LIBRARIES`` it may load (its own work needs them).
MAY_LOAD: dict[str, frozenset[str]] = {
    "version": frozenset(),
    "runs list": frozenset(),
    "jobs list": frozenset(),
    "alerts list": frozenset(),
    "alphas list": frozenset(),
    "bots list": frozenset(),
    "profiles list": frozenset({"yaml"}),
    "data list": frozenset({"polars"}),
    "connectors list": frozenset({"httpx"}),
}

_COMMAND_PROBE = """
import json, sys
import vector_trading.cli.main as cli_main
sys.argv = [{prog!r}, *sys.argv[1:]]
code = 0
try:
    cli_main.main()
except SystemExit as stop:
    code = stop.code or 0
loaded = sorted(m for m in {libraries!r} if m in sys.modules)
sys.stderr.write("\\nPROBE=" + json.dumps({{"code": code, "loaded": loaded}}))
"""


@pytest.mark.parametrize("mode", [[], ["--json"]], ids=["text", "json"])
@pytest.mark.parametrize("command", list(MAY_LOAD))
def test_a_cheap_command_loads_only_the_libraries_it_needs(
    command: str, mode: list[str], tmp_path: Path, child_env: dict[str, str]
) -> None:
    """Each command, in a new interpreter with the sample alphas in its home, exits 0 and loads
    none of ``LIBRARIES`` but those ``MAY_LOAD`` names for it."""
    shutil.copytree(REPO_ROOT / "alphas", Path(child_env["VT_HOME"]) / "alphas")
    probe = _COMMAND_PROBE.format(prog=PROG, libraries=LIBRARIES)
    res = subprocess.run(
        [sys.executable, "-c", probe, *command.split(), *mode],
        cwd=_work_dir(tmp_path),
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    marker = [line for line in res.stderr.splitlines() if line.startswith("PROBE=")]
    assert marker, f"the probe did not report: {res.stderr!r}"
    report = json.loads(marker[-1].removeprefix("PROBE="))
    assert report["code"] == 0, res.stdout + res.stderr
    extra = set(report["loaded"]) - MAY_LOAD[command]
    assert extra == set(), f"{command} loaded {sorted(extra)}"


#: Command -> the modules it must not load (BUILD-07): each one cost it a part of its start-up
#: budget (``tests/python/test_perf.py``) and it needs none of them with no plugin installed.
MUST_NOT_LOAD: dict[str, tuple[str, ...]] = {
    "profiles list": (
        "http.client",
        "tomllib",
        "vector_trading.connectors",
        "vector_trading.services.plugin_manager",
        "vector_trading.services.plugin_sources.raw_source",
        "vector_trading.services.sources",
    ),
    "connectors list": (
        "tomllib",
        "vector_trading.extensions.catalog",
        "vector_trading.extensions.contracts",
        "vector_trading.services.plugin_manager",
        "vector_trading.services.plugin_packages",
        "vector_trading.services.sources",
    ),
}


@pytest.mark.parametrize("command", list(MUST_NOT_LOAD))
def test_a_list_loads_no_module_of_the_plugins_or_the_data_sources(
    command: str, tmp_path: Path, child_env: dict[str, str]
) -> None:
    probe = _COMMAND_PROBE.format(prog=PROG, libraries=MUST_NOT_LOAD[command])
    res = subprocess.run(
        [sys.executable, "-c", probe, *command.split()],
        cwd=_work_dir(tmp_path),
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    marker = [line for line in res.stderr.splitlines() if line.startswith("PROBE=")]
    assert marker, f"the probe did not report: {res.stderr!r}"
    assert json.loads(marker[-1].removeprefix("PROBE=")) == {"code": 0, "loaded": []}, res.stderr


# -- the helper that loads a library on first use (vector_trading/lazy.py) -------------------------

_LAZY_PROBE = """
import json, sys
from vector_trading.lazy import httpx, lazy, polars, yaml
before = [m for m in ("httpx", "polars", "yaml", "json") if m in sys.modules and m != "json"]
proxy = lazy("json")
dumped = proxy.dumps([1])
print(json.dumps({"before": before, "dumped": dumped, "yaml": "yaml" in sys.modules,
                  "repr": repr(polars)}))
"""


def test_the_lazy_helper_imports_nothing_until_a_name_is_read(
    tmp_path: Path, child_env: dict[str, str]
) -> None:
    res = subprocess.run(
        [sys.executable, "-c", _LAZY_PROBE],
        cwd=_work_dir(tmp_path),
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    report = json.loads(res.stdout)
    assert report == {
        "before": [],
        "dumped": "[1]",
        "yaml": False,
        "repr": "<lazy module 'polars'>",
    }


def test_the_lazy_helper_answers_with_the_library_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    import string

    from vector_trading.lazy import LazyModule, lazy

    proxy = lazy("string")
    assert isinstance(proxy, LazyModule)
    assert proxy.ascii_lowercase == string.ascii_lowercase
    monkeypatch.setattr(string, "capwords", lambda text: "patched")
    assert proxy.capwords("a b") == "patched"
    assert "Template" in dir(proxy)
    with pytest.raises(AttributeError):
        proxy.no_such_name  # noqa: B018 - the lookup is the test
    with pytest.raises(AttributeError):
        proxy.__wrapped__  # noqa: B018 - dunder probes never import
