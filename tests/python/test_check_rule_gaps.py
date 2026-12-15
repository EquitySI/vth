"""The edges of five checker rules (Spec 41 section 17.5): a built-in profile entry, an entry point
that returns a list (``CON-CONNECTOR``, ``CON-ALGO``), an import only a type checker runs
(``HC-NET``), the relative dates of ``check.json`` (``CON-FRAME``), and ``HC-ORDER``, which stays as
strict as it was. The fixtures of ``check_fixtures/`` run in ``test_check_rules.py``; these are the
cases a fixture per case would not show as well.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from vector_trading.extensions import check, check_contract, scan

FIXTURES = check.FIXTURES


def _hc(type_: str, path: str, text: str) -> set[str]:
    findings = scan.hardcode_findings(path, text, scan.Context(type=type_))
    return {f.rule for f in findings}


# ------------------------------------------------------------------------------------ HC-ORDER

#: Every call HC-ORDER refused before PLG-41, and still refuses: the rule applies to plugins only,
#: and a plugin is read only, so a call named like an order call fails whatever object it is on.
STILL_REFUSED = (
    "submit();",
    "cancel(timer);",
    "const cancel = options.clearTimeout; cancel(timer);",
    "form.submit();",
    "reader.cancel();",
    "animation.cancel();",
    "vth.broker.submit({ symbol: 'X' });",
    "vth.broker.cancel('id');",
    "broker.cancelOrder('id');",
    "window.broker.submitOrder({ side: 'buy' });",
    "placeOrder({ side: 'buy' });",
    "orderNow();",
    "submitForm();",
    "cancelAll();",
)


@pytest.mark.parametrize("line", STILL_REFUSED)
def test_hc_order_stays_strict_for_a_plugin(line: str) -> None:
    for name in ("1.0.0/main.js", "1.0.0/index.html", "1.0.0/lib.mjs"):
        assert _hc("plugin", name, f'"use strict";\n{line}\n') == {"HC-ORDER"}, (name, line)


def test_hc_order_still_passes_the_two_browser_timers_only() -> None:
    assert (
        _hc("plugin", "1.0.0/main.js", "cancelAnimationFrame(0);\ncancelIdleCallback(1);\n")
        == set()
    )
    assert _hc("plugin", "1.0.0/main.js", "stopTimer(t);\nopenSymbol();\n") == set()


def test_hc_order_is_a_plugin_rule_only() -> None:
    for type_ in ("data", "execution", "broker"):
        assert "HC-ORDER" not in _hc(type_, "src/a.py", "def f(o):\n    o.submit()\n")


# -------------------------------------------------------------------------------------- HC-NET

_TYPING = "from typing import TYPE_CHECKING\n"


@pytest.mark.parametrize(
    "text",
    [
        _TYPING + "if TYPE_CHECKING:\n    import httpx\n",
        _TYPING + "if TYPE_CHECKING:\n    from httpx import Response\n",
        _TYPING + "if TYPE_CHECKING:\n    if True:\n        import requests\n",
        "import typing\nif typing.TYPE_CHECKING:\n    import aiohttp\n",
        "from typing_extensions import TYPE_CHECKING\nif TYPE_CHECKING:\n    import urllib3\n",
        "from typing import TYPE_CHECKING, Any\nimport typing\nif TYPE_CHECKING:\n    import httpx\n",
    ],
)
def test_hc_net_skips_an_import_only_a_type_checker_runs(text: str) -> None:
    assert _hc("data", "src/vth/community_kimnt93/demo/__init__.py", text) == set()


@pytest.mark.parametrize(
    "text",
    [
        # the else branch runs
        _TYPING + "if TYPE_CHECKING:\n    pass\nelse:\n    import httpx\n",
        _TYPING + "if not TYPE_CHECKING:\n    import httpx\n",
        _TYPING + "if TYPE_CHECKING or True:\n    import httpx\n",
        # the name is not typing's, or is bound again
        "TYPE_CHECKING = True\nif TYPE_CHECKING:\n    import httpx\n",
        _TYPING + "TYPE_CHECKING = True\nif TYPE_CHECKING:\n    import httpx\n",
        _TYPING + "TYPE_CHECKING: bool = True\nif TYPE_CHECKING:\n    import httpx\n",
        _TYPING + "if (TYPE_CHECKING := True):\n    import httpx\n",
        _TYPING + "def f(TYPE_CHECKING=True):\n    if TYPE_CHECKING:\n        import httpx\n",
        _TYPING + "for TYPE_CHECKING in [True]:\n    if TYPE_CHECKING:\n        import httpx\n",
        _TYPING + "from os import sep as TYPE_CHECKING\nif TYPE_CHECKING:\n    import httpx\n",
        "from typing import TYPE_CHECKING as T\nif T:\n    import httpx\n",
        "from mylib import TYPE_CHECKING\nif TYPE_CHECKING:\n    import httpx\n",
        "import typing as typing\nif typing.TYPE_CHECKING:\n    import httpx\n",
        "import os as typing\nif typing.TYPE_CHECKING:\n    import httpx\n",
        "import typing\ntyping = object()\nif typing.TYPE_CHECKING:\n    import httpx\n",
        # the flag is set at run time
        "import typing\ntyping.TYPE_CHECKING = True\nif typing.TYPE_CHECKING:\n    import httpx\n",
        "import typing\nsetattr(typing, 'TYPE_CHECKING', True)\nif typing.TYPE_CHECKING:\n"
        "    import httpx\n",
        _TYPING + "globals()['TYPE_CHECKING'] = True\nif TYPE_CHECKING:\n    import httpx\n",
        # outside any condition
        _TYPING + "import httpx\n",
    ],
)
def test_hc_net_still_counts_an_import_that_can_run(text: str) -> None:
    assert _hc("data", "src/vth/community_kimnt93/demo/__init__.py", text) == {"HC-NET"}, text


_REQUESTS = "if TYPE_CHECKING:\n    import requests\n"


@pytest.mark.parametrize(
    "text",
    [
        # a keyword argument, not a string
        _TYPING + "globals().update(TYPE_CHECKING=True)\n" + _REQUESTS,
        _TYPING + "vars().update(TYPE_CHECKING=True)\n" + _REQUESTS,
        _TYPING + "dict(TYPE_CHECKING=True)\n" + _REQUESTS,
        # a computed name
        _TYPING + "globals().update({'TYPE' + '_CHECKING': True})\n" + _REQUESTS,
        _TYPING + "globals()['TYPE_' + 'CHECKING'] = True\n" + _REQUESTS,
        _TYPING + "locals()['TYPE_' + 'CHECKING'] = True\n" + _REQUESTS,
        "import sys\n"
        + _TYPING
        + "sys.modules[__name__].__dict__.update(TYPE_CHECKING=True)\n"
        + _REQUESTS,
        "import sys\n"
        + _TYPING
        + "sys.modules[__name__].__dict__['TYPE_' + 'CHECKING'] = 1\n"
        + _REQUESTS,
        "import typing\nsetattr(typing, 'TYPE_' + 'CHECKING', True)\nif typing.TYPE_CHECKING:\n"
        "    import requests\n",
        "import typing\ntyping.__setattr__('TYPE_' + 'CHECKING', True)\nif typing.TYPE_CHECKING:\n"
        "    import requests\n",
        "import typing\nset_it = setattr\nset_it(typing, 'TYPE_' + 'CHECKING', True)\n"
        "if typing.TYPE_CHECKING:\n    import requests\n",
        _TYPING + "import builtins\nbuiltins.globals()['TYPE_' + 'CHECKING'] = 1\n" + _REQUESTS,
        "import typing\ndelattr(typing, 'TYPE_' + 'CHECKING')\nif typing.TYPE_CHECKING:\n"
        "    import requests\n",
        _TYPING + "__builtins__\n" + _REQUESTS,
    ],
)
def test_hc_net_skips_nothing_in_a_file_that_can_set_a_name_at_run_time(text: str) -> None:
    assert _hc("data", "src/vth/community_kimnt93/demo/__init__.py", text) == {"HC-NET"}, text


@pytest.mark.parametrize(
    "line",
    [
        "exec('TYPE_' + 'CHECKING = True')\n",
        "eval(compile('1', 'x', 'eval'))\n",
    ],
)
def test_hc_net_skips_nothing_beside_exec_or_eval(line: str) -> None:
    found = _hc("data", "src/vth/community_kimnt93/demo/__init__.py", _TYPING + line + _REQUESTS)
    assert found == {"HC-NET", "HC-PROC"}, line


def test_type_checking_skips_only_hc_net() -> None:
    text = _TYPING + "if TYPE_CHECKING:\n    import pandas\n    import subprocess\n"
    found = _hc("data", "src/vth/community_kimnt93/demo/__init__.py", text)
    assert found == {"HC-PANDAS", "HC-PROC"}


# ----------------------------------------------------------------------------- check.json dates

TODAY = date(2026, 12, 15)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("today", datetime(2026, 12, 15, tzinfo=UTC)),
        (" today ", datetime(2026, 12, 15, tzinfo=UTC)),
        ("-1d", datetime(2026, 12, 14, tzinfo=UTC)),
        ("-30d", datetime(2026, 11, 15, tzinfo=UTC)),
        ("-3650d", datetime(2016, 12, 17, tzinfo=UTC)),
        ("2025-01-01", datetime(2025, 1, 1, tzinfo=UTC)),
        ("2025-01-01T00:00:00+00:00", datetime(2025, 1, 1, tzinfo=UTC)),
        ("2025-01-01T07:00:00+07:00", datetime(2025, 1, 1, tzinfo=UTC)),
    ],
)
def test_check_json_takes_iso_and_relative_dates(text: str, expected: datetime) -> None:
    assert check_contract.fixture_time(text, TODAY) == expected


@pytest.mark.parametrize(
    "text", ["-0d", "-3651d", "-30x", "+3d", "-3 d", "today-3d", "yesterday", "now", "-30D", ""]
)
def test_check_json_refuses_another_date_form(text: str) -> None:
    with pytest.raises(ValueError, match=r"is not a date|-<N>d"):
        check_contract.fixture_time(text, TODAY)


def test_a_relative_check_json_reaches_the_source_as_dates(tmp_path: Path) -> None:
    type_, entry, _ = check.materialize(FIXTURES / "CON-FRAME" / "good-relative-dates", tmp_path)
    document = json.loads((entry / "tests/fixtures/check.json").read_text())
    assert (document["request"]["start"], document["request"]["end"]) == ("-30d", "today")
    assert check.run(type_, entry).findings == ()


# --------------------------------------------------------------------- entry points that list


def _package(type_: str, tmp_path: Path, init: str, target: str) -> check.Report:
    entry = tmp_path / check._FIXTURE_ENTRY[type_]
    shutil.copytree(FIXTURES / "_base" / type_, entry)
    module = entry / "src/vth/community_kimnt93/demo/__init__.py"
    module.write_text(module.read_text() + init)
    project = entry / "pyproject.toml"
    old = ":DemoConnector" if type_ == "broker" else ":DemoSlicer"
    project.write_text(project.read_text().replace(old, f":{target}"))
    return check.run(type_, entry, only="contract")


@pytest.mark.parametrize(
    ("init", "target"),
    [
        ("\n\ndef connectors():\n    return (DemoConnector,)\n", "connectors"),
        ("\n\ndef connectors():\n    return {DemoConnector}\n", "connectors"),
        ("\n\ndef connectors():\n    return DemoConnector\n", "connectors"),
        ("\n\nCONNECTORS = [DemoConnector]\n", "CONNECTORS"),
    ],
)
def test_a_connector_entry_point_may_name_or_return_a_collection(
    init: str, target: str, tmp_path: Path
) -> None:
    assert _package("broker", tmp_path, init, target).findings == ()


@pytest.mark.parametrize(
    ("init", "target", "message"),
    [
        ("\n\ndef connectors():\n    return [DemoConnector, 3]\n", "connectors", "not a subclass"),
        ("\n\ndef connectors():\n    raise RuntimeError('boom')\n", "connectors", "boom"),
        ("\n\ndef connectors():\n    return []\n", "connectors", "names no connector"),
    ],
)
def test_a_connector_entry_point_reports_each_bad_item(
    init: str, target: str, message: str, tmp_path: Path
) -> None:
    report = _package("broker", tmp_path, init, target)
    assert report.rules() == {"CON-CONNECTOR"}, report.text()
    assert message in report.text()


@pytest.mark.parametrize(
    ("init", "target"),
    [
        ("\n\ndef algos():\n    return (DemoSlicer,)\n", "algos"),
        ("\n\ndef algos():\n    return [DemoSlicer()]\n", "algos"),
        ("\n\ndef algos():\n    return DemoSlicer\n", "algos"),
    ],
)
def test_an_algorithm_entry_point_may_return_a_list(init: str, target: str, tmp_path: Path) -> None:
    assert _package("execution", tmp_path, init, target).findings == ()


@pytest.mark.parametrize(
    ("init", "message"),
    [
        ("\n\ndef algos():\n    return [DemoSlicer, 3]\n", "among its algorithms"),
        ("\n\ndef algos():\n    return 3\n", "returned a int"),
        ("\n\ndef algos():\n    raise RuntimeError('boom')\n", "boom"),
        ("\n\ndef algos():\n    return []\n", "names no algorithm"),
    ],
)
def test_an_algorithm_entry_point_reports_a_bad_list(
    init: str, message: str, tmp_path: Path
) -> None:
    report = _package("execution", tmp_path, init, "algos")
    assert report.rules() == {"CON-ALGO"}, report.text()
    assert message in report.text()


# -------------------------------------------------------------------------- a built-in profile


def _profile(tmp_path: Path, folder: str, *, copy: bool) -> Path:
    entry = tmp_path / folder
    shutil.copytree(FIXTURES / "_base" / "profile", entry)
    if not copy:
        shutil.rmtree(entry / "1.0.0")
    return entry


@pytest.mark.parametrize("static", [False, True])
def test_every_core_profile_checks_as_a_built_in_entry(static: bool, tmp_path: Path) -> None:
    from vector_trading.services.profiles import BUILTIN_DIR

    markets = sorted(p.stem for p in BUILTIN_DIR.glob("*.yaml"))
    assert len(markets) >= 6
    for market in markets:
        entry = _profile(tmp_path, f"profiles/equitysi/{market.replace('_', '-')}", copy=False)
        report = check.run("profile", entry, static=static)
        assert report.findings == (), (market, report.text())


def test_a_built_in_profile_holds_no_profile_yaml(tmp_path: Path) -> None:
    entry = _profile(tmp_path, "profiles/equitysi/binance-spot", copy=True)
    report = check.run("profile", entry)
    assert report.rules() == {"ENT-FILE"}, report.text()
    assert "a built-in profile has no profile.yaml" in report.text()


@pytest.mark.parametrize(
    "folder",
    [
        "profiles/kimnt93/binance-spot",  # only the official owner has built-ins
        "profiles/equitysi/no-such-market",  # not a profile the core ships
    ],
)
def test_only_an_official_core_profile_is_a_built_in(folder: str, tmp_path: Path) -> None:
    entry = _profile(tmp_path, folder, copy=False)
    report = check.run("profile", entry)
    assert report.rules() == {"MAN-PARSE"}, report.text()


def test_an_official_profile_with_another_name_is_still_a_copy(tmp_path: Path) -> None:
    entry = _profile(tmp_path, "profiles/equitysi/demo-market", copy=True)
    assert check.run("profile", entry).findings == ()
