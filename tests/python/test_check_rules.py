"""The rules of the community checker and their fixtures (``vector_trading/extensions/rules.py``,
``check_fixtures/<rule id>/{bad,good}/``, Spec 41 section 17).

Every rule id has a fixture that breaks it and nothing else, and one that passes every rule; a rule
without both, or a fixture that trips another rule, fails here. A rule may have more of each, named
``bad-<case>`` and ``good-<case>``, and every one of them is run the same way.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path

import pytest
from fake_vendor import serve

from vector_trading.extensions import check, check_repo, rules, scan
from vector_trading.extensions.check_contract import own_client_findings

FIXTURES = check.FIXTURES
IDS = [item.id for item in rules.RULES]
_SIDE = re.compile(r"(bad|good)(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?")


@pytest.fixture(autouse=True)
def _vendor(monkeypatch: pytest.MonkeyPatch) -> None:
    """The source plugin of the recipes in ``check_fixtures`` is installed."""
    serve(monkeypatch)


def _sides(prefix: str) -> list[tuple[str, str]]:
    return [
        (rule_id, side.name)
        for rule_id in IDS
        for side in sorted((FIXTURES / rule_id).iterdir())
        if side.is_dir() and _SIDE.fullmatch(side.name) and side.name.startswith(prefix)
    ]


BAD = _sides("bad")
GOOD = _sides("good")


def _report(rule_id: str, side: str, tmp_path: Path) -> check.Report:
    type_, entry, base = check.materialize(FIXTURES / rule_id / side, tmp_path)
    return check.run(type_, entry, base=base)


def test_the_registry_has_unique_ids_of_known_steps_types_and_levels() -> None:
    assert len(set(IDS)) == len(IDS)
    for item in rules.RULES:
        assert re.fullmatch(r"(?:W-)?[A-Z]+-[A-Z]+(?:-[A-Z]+)?", item.id), item.id
        assert item.step in rules.STEPS
        assert item.level in rules.LEVELS
        assert item.types and set(item.types) <= set(rules.TYPES)
        assert item.summary.endswith(".")
        assert (item.level == "warn") == item.id.startswith("W-")
        assert rules.rule(item.id) is item
    steps = [rules.STEPS.index(item.step) for item in rules.RULES]
    assert steps == sorted(steps)
    with pytest.raises(KeyError):
        rules.rule("NO-SUCH")


def test_every_rule_has_a_failing_and_a_passing_fixture_and_no_fixture_lacks_a_rule() -> None:
    folders = {p.name for p in FIXTURES.iterdir() if p.is_dir() and p.name != "_base"}
    assert folders == set(IDS), sorted(folders ^ set(IDS))
    for rule_id in IDS:
        sides = {p.name for p in (FIXTURES / rule_id).iterdir()}
        assert {"bad", "good"} <= sides, rule_id
        for side in sides:
            assert _SIDE.fullmatch(side), (rule_id, side)
            document = json.loads((FIXTURES / rule_id / side / "fixture.json").read_text())
            kind = rules.KIND_OF_FORM[document["type"]]
            assert kind in rules.rule(rule_id).types, (rule_id, side)
    assert {p.name for p in (FIXTURES / "_base").iterdir()} == set(rules.FORMS)


def _needs(rule_id: str) -> None:
    if rule_id == "SYN-JS" and shutil.which("node") is None:
        pytest.skip("node is not installed")
    if rule_id in ("SEC-HISTORY", "ENT-RELEASED") and shutil.which("git") is None:
        pytest.skip("git is not installed")


@pytest.mark.parametrize(("rule_id", "side"), BAD)
def test_the_bad_fixture_trips_only_its_rule(rule_id: str, side: str, tmp_path: Path) -> None:
    _needs(rule_id)
    report = _report(rule_id, side, tmp_path)
    assert report.rules() == {rule_id}, report.text()
    expected = 1 if rules.rule(rule_id).level == "fail" else 0
    assert report.exit_code == expected


@pytest.mark.parametrize(("rule_id", "side"), GOOD)
def test_the_good_fixture_passes_every_rule(rule_id: str, side: str, tmp_path: Path) -> None:
    _needs(rule_id)
    report = _report(rule_id, side, tmp_path)
    assert report.findings == (), report.text()
    assert report.exit_code == 0


@pytest.mark.parametrize("type_", rules.FORMS)
def test_each_base_entry_passes_in_full_and_static_mode(type_: str, tmp_path: Path) -> None:
    entry = tmp_path / check_repo.FIXTURE_ENTRY[type_]
    shutil.copytree(FIXTURES / "_base" / type_, entry)
    for static in (False, True):
        report = check.run(type_, entry, static=static)
        assert report.findings == (), report.text()


def test_a_finding_reads_rule_path_line_message() -> None:
    finding = rules.Finding("src/a.py", 3, "HC-PATH", "holds the absolute path /home/x.")
    assert finding.text() == "HC-PATH src/a.py:3 holds the absolute path /home/x."
    assert rules.Finding("entry.json", 0, "ENT-TAG", "m.").text() == "ENT-TAG entry.json m."


def test_the_two_release_rules_end_the_entry_step_and_make_55() -> None:
    assert len(IDS) == 55
    assert IDS[5:7] == ["ENT-VERSION-FOLDER", "ENT-RELEASED"]
    for rule_id in IDS[5:7]:
        item = rules.rule(rule_id)
        assert (item.step, item.level, item.types) == ("entry", "fail", rules.TYPES)


def test_no_fixture_but_that_of_the_rule_has_a_version_folder() -> None:
    """Every base entry and every other fixture keeps its code in ``src/``."""
    named = re.compile(r"(?:^|/)v?\d+\.\d+\.\d+(?:[-+][^/]*)?/")
    for path in sorted(FIXTURES.rglob("*")):
        rel = path.relative_to(FIXTURES).as_posix()
        assert not named.search(f"{rel}/"), rel
        if path.name == "fixture.json" and not rel.startswith("ENT-VERSION-FOLDER/"):
            document = json.loads(path.read_text())
            for change in (document, *document.get("history", [])):
                files = [
                    *change.get("files", {}),
                    *change.get("remove", []),
                    *change.get("pad", {}),
                ]
                assert not [name for name in files if named.search(name)], rel


def test_the_stream_and_iframe_rules_sit_in_their_steps() -> None:
    stream = rules.rule("CON-STREAM")
    assert (stream.step, stream.level, stream.types) == ("contract", "fail", ("dataset",))
    iframe = rules.rule("HC-IFRAME-READ")
    assert (iframe.step, iframe.level, iframe.types) == ("hardcode", "fail", ("page",))
    order = [item.id for item in rules.RULES]
    assert order.index("CON-STREAM") == order.index("CON-FRAME") + 1
    assert order.index("HC-IFRAME-READ") == order.index("HC-WORKER-BROKER") + 1


@pytest.mark.parametrize(
    ("rule_id", "cases"),
    [
        ("CON-STREAM", {"bad", "bad-dropped", "bad-symbol", "good", "good-polled"}),
        ("HC-IFRAME-READ", {"bad", "bad-usage", "bad-broker", "good", "good-broker"}),
    ],
)
def test_the_stream_and_iframe_rules_have_their_cases(rule_id: str, cases: set[str]) -> None:
    assert {p.name for p in (FIXTURES / rule_id).iterdir()} == cases


def test_the_types_of_the_checker_are_the_seven_kinds_and_the_former_names_map() -> None:
    six = ("profile", "connector", "dataset", "execution", "page", "harness")
    assert (*six, "execution-profile") == rules.TYPES
    assert rules.form_of("execution-profile", package=False) == "execution-profile"
    assert rules.form_of("page", package=False) == "plugin"
    assert rules.form_of("plugin", package=False) == "plugin"
    assert rules.form_of("js", package=False) == "plugin"
    assert rules.form_of("connector", package=True) == "broker"
    assert rules.form_of("broker", package=True) == "broker"
    assert rules.form_of("dataset", package=True) == "data"
    assert rules.form_of("source", package=True) == "data"
    assert rules.form_of("dataset", package=False) == "dataset"
    assert rules.form_of("harness", package=True) == "harness"
    for retired in ("NAT-LOCK", "NAT-DEPS", "NAT-BUILD", "HC-BUILDNET", "HC-NATIVE-NET"):
        with pytest.raises(KeyError):
            rules.rule(retired)
    assert not (Path(check.__file__).parent / "check_native.py").exists()


def test_the_command_takes_a_kind_and_reads_a_dataset_package_by_its_pyproject(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / check_repo.FIXTURE_ENTRY["data"]
    shutil.copytree(FIXTURES / "_base" / "data", entry)
    for kind in ("dataset", "data", "source"):
        assert check.main(["--type", kind, "--entry", str(entry), "--static"]) == 0
    assert "0 failed" in capsys.readouterr().out
    page = tmp_path / check_repo.FIXTURE_ENTRY["plugin"]
    shutil.copytree(FIXTURES / "_base" / "plugin", page)
    assert check.main(["--type", "page", "--entry", str(page), "--static"]) == 0


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("native/Cargo.toml", b"[package]\nname = 'x'\n"),
        ("build.rs", b"fn main() {}\n"),
        ("CMakeLists.txt", b"project(x)\n"),
        ("setup.py", b"from setuptools import setup\n"),
        ("src/fast.c", b"int f(void) { return 1; }\n"),
        ("src/fast.pyx", b"def f(): return 1\n"),
        ("src/_fast.cpython-312-x86_64-linux-gnu.so", b"\x7fELF\x02\x01\x01\x00"),
        ("src/fast.pyd", b"MZ\x90\x00"),
        ("lib/core.so.1", b"\x7fELF\x02\x01\x01\x00"),
        ("src/mod.wasm", b"\0asm\x01\x00\x00\x00"),
        ("src/helper", b"\x7fELF\x02\x01\x01\x00" + b"\0" * 16),
        ("dist/x-1.0-py3-none-any.whl", b"PK\x03\x04"),
    ],
)
def test_python_only_refuses_compiled_code(name: str, data: bytes) -> None:
    found = scan.compiled_findings({name: data, "src/ok.py": b"print(1)\n"})
    assert [(f.path, f.rule) for f in found] == [(name, "PY-ONLY")]


@pytest.mark.parametrize(
    "pyproject",
    [
        '[tool.vth]\nkind = "execution"\nnative = true\nlanguages = ["rust"]\n',
        '[tool.setuptools]\next-modules = [{name = "x", sources = ["x.c"]}]\n',
        '[tool.maturin]\nfeatures = ["pyo3/extension-module"]\n',
        '[build-system]\nrequires = ["maturin>=1"]\nbuild-backend = "maturin"\n',
    ],
)
def test_python_only_refuses_a_pyproject_that_builds_compiled_code(pyproject: str) -> None:
    found = scan.compiled_findings({"pyproject.toml": pyproject.encode()})
    assert {f.rule for f in found} == {"PY-ONLY"}
    plain = (
        '[build-system]\nrequires = ["setuptools>=77"]\nbuild-backend = "setuptools.build_meta"\n'
    )
    assert scan.compiled_findings({"pyproject.toml": plain.encode(), "a.js": b"x"}) == []


def test_the_compiled_code_fixture_is_refused_by_the_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = check.main(["--type", "execution", "--entry", str(FIXTURES / "PY-ONLY" / "bad")])
    out = capsys.readouterr().out
    assert code == 1
    assert "PY-ONLY native/Cargo.toml" in out and "PY-ONLY native/src/lib.rs" in out


def _own_client(code: str, path: str = "src/demo/live.py") -> list[rules.Finding]:
    return own_client_findings(path, ast.parse(code))


@pytest.mark.parametrize(
    "code",
    [
        "import httpx\nc = httpx.AsyncClient()\n",
        "import httpx as h\nc = h.Client()\n",
        "from httpx import AsyncClient as C\nc = C()\n",
        "import httpx\nmake = httpx.AsyncClient\n",
        "import httpx\nclass C(httpx.AsyncClient): ...\n",
        "import httpx\nhttpx.post('x')\n",
        "from httpx import *\n",
        "import requests\n",
        "import urllib.request\n",
        "from urllib import request\n",
        "import http.client\n",
        "import socket\n",
        "import subprocess\n",
        "from ctypes import CDLL\n",
        "import threading\n",
        "from concurrent.futures import ThreadPoolExecutor\n",
        "import multiprocessing.pool\n",
        "import asyncio\nasync def f(): await asyncio.open_connection('x', 443)\n",
        "import asyncio\nasync def f(): await asyncio.to_thread(print)\n",
        "import asyncio\nasyncio.get_running_loop().run_in_executor(None, print)\n",
        "import os\nos.system('x')\n",
        "import os\nos.execv('x', [])\n",
        "import importlib\nimportlib.import_module('socket')\n",
        "__import__('subprocess')\n",
        "from vector_trading.connectors.demo_guard import _CORE_CLASSES\n",
        "from vector_trading import _core\n",
        "from vector_trading.connectors import demo_guard\ndemo_guard._CORE_CLASSES\n",
        "from .testing import client\n",
        "from . import testing\n",
        "from demo.test_live import client\n",
        "def f():\n    import requests\n",
    ],
)
def test_a_connector_opens_nothing_of_its_own(code: str) -> None:
    found = _own_client(code)
    assert {f.rule for f in found} == {"CON-OWN-CLIENT"}, code
    for path in ("src/demo/testing.py", "src/demo/test_live.py", "tests/live.py"):
        assert _own_client(code, path) == []


@pytest.mark.parametrize(
    "code",
    [
        "import httpx\ndef f(http: httpx.AsyncClient) -> httpx.Response | None: ...\n",
        "import httpx\ndef f(x): return isinstance(x, httpx.AsyncClient)\n",
        "import httpx\ntry: ...\nexcept httpx.HTTPError: ...\nt = httpx.Timeout(5)\n",
        "from urllib.parse import urlsplit\n",
        "import asyncio\nlock = asyncio.Lock()\n",
        "from vector_trading.connectors.base import Connector, __doc__\n",
        "from ._wire import _sign\n",
        "class A:\n    def get(self): return self._http.get('/x')\n",
    ],
)
def test_a_connector_may_name_a_client_and_use_the_one_it_gets(code: str) -> None:
    assert _own_client(code) == []
