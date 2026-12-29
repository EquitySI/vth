"""The edges of seven checker rules (Spec 41 section 17.5): a built-in profile entry, an entry point
that returns a list (``CON-CONNECTOR``, ``CON-ALGO``), an import only a type checker runs
(``HC-NET``), the relative dates of ``check.json`` (``CON-FRAME``), ``HC-ORDER``, which stays as
strict as it was, the stream replay through ``append_bars`` (``CON-STREAM``) and the read
permissions of a community iframe plugin (``HC-IFRAME-READ``). The fixtures of
``check_fixtures/`` run in ``test_check_rules.py``; these are the
cases a fixture per case would not show as well.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import check, check_contract, check_repo, check_stream, scan, testing
from vector_trading.extensions.contracts import Bar, DownloadRequest, StreamBar
from vector_trading.extensions.entry import check_entry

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
    for name in ("src/main.js", "src/index.html", "src/lib.mjs"):
        assert _hc("plugin", name, f'"use strict";\n{line}\n') == {"HC-ORDER"}, (name, line)


def test_hc_order_still_passes_the_two_browser_timers_only() -> None:
    assert (
        _hc("plugin", "src/main.js", "cancelAnimationFrame(0);\ncancelIdleCallback(1);\n") == set()
    )
    assert _hc("plugin", "src/main.js", "stopTimer(t);\nopenSymbol();\n") == set()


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
    entry = tmp_path / check_repo.FIXTURE_ENTRY[type_]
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
        shutil.rmtree(entry / "src")
    return entry


@pytest.mark.parametrize("static", [False, True])
def test_every_core_profile_checks_as_a_built_in_entry(static: bool, tmp_path: Path) -> None:
    from vector_trading.services.profiles import BUILTIN_DIR

    markets = sorted(p.stem for p in BUILTIN_DIR.glob("*.yaml"))
    assert markets == ["binance_spot"]
    for market in markets:
        entry = _profile(tmp_path, f"profile/equitysi/{market.replace('_', '-')}", copy=False)
        report = check.run("profile", entry, static=static)
        assert report.findings == (), (market, report.text())


def test_an_official_profile_with_a_file_of_its_own_is_no_built_in_entry(tmp_path: Path) -> None:
    entry = _profile(tmp_path, "profile/equitysi/binance-spot", copy=True)
    assert check.run("profile", entry).findings == ()


def test_an_entry_marked_built_in_holds_no_profile_yaml(tmp_path: Path) -> None:
    entry = _profile(tmp_path, "profile/equitysi/binance-spot", copy=True)
    files = {p.relative_to(entry).as_posix(): p.read_bytes() for p in entry.rglob("*.*")}
    assert "src/profile.yaml" in files
    with pytest.raises(ConfigError, match=r"a built-in profile has no profile\.yaml"):
        check_entry("profile", files, ("1.0.0",), built_in=True)


@pytest.mark.parametrize(
    "folder",
    [
        "profile/kimnt93/binance-spot",  # only the official owner has built-ins
        "profile/equitysi/no-such-market",  # not a profile the core ships
        "profile/equitysi/vn-stock-hose",  # it left the core
    ],
)
def test_only_an_official_core_profile_is_a_built_in(folder: str, tmp_path: Path) -> None:
    entry = _profile(tmp_path, folder, copy=False)
    report = check.run("profile", entry)
    assert report.rules() == {"MAN-PARSE"}, report.text()


def test_an_official_profile_with_another_name_is_still_a_copy(tmp_path: Path) -> None:
    entry = _profile(tmp_path, "profile/equitysi/demo-market", copy=True)
    assert check.run("profile", entry).findings == ()


# -------------------------------------------------------------------------- CON-STREAM (BACK-30)


def _request() -> DownloadRequest:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    return DownloadRequest(
        source="kimnt93-demo", market="spot", symbols=["BTCUSD"], interval="1d",
        start=start, end=datetime(2025, 1, 5, tzinfo=UTC),
    )  # fmt: skip


def _frame() -> pl.DataFrame:
    bars = [
        StreamBar("BTCUSD", "1d", Bar(datetime(2025, 1, d, tzinfo=UTC), 100.0, 102, 99, 101, 1))
        for d in (2, 3, 4)
    ]
    return testing.to_frame(bars)


def _u(day: int, close: float = 101.0, **change: Any) -> dict[str, Any]:
    update = {
        "symbol": "BTCUSD", "interval": "1d", "end": f"2025-01-{day:02d}T00:00:00+00:00",
        "open": 100.0, "high": max(102.0, close), "low": min(99.0, close), "close": close,
        "volume": 1.0,
    }  # fmt: skip
    return {**update, **change}


def _replay(stream: Any, *, streams: bool = True) -> list[str]:
    return check_stream.replay_stream(stream, _request(), _frame(), streams=streams)


def test_a_recorded_stream_replays_through_append_bars() -> None:
    assert _replay([[_u(4, 101.5)], [_u(5, 103.0)], [_u(5, 104.0), _u(6, 105.0)]]) == []
    assert _replay([[_u(5)]], streams=False) == []


def test_without_a_stream_only_a_streaming_source_is_refused() -> None:
    assert _replay(None, streams=False) == []
    [problem] = _replay(None)
    assert problem.startswith("streams is True but tests/fixtures/check.json records no stream")


def test_the_later_update_of_a_bar_wins_and_the_result_is_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[pl.DataFrame] = []

    def spy(frame: pl.DataFrame) -> list[str]:
        seen.append(frame)
        return ["has a made-up problem."]

    monkeypatch.setattr(testing, "check_frame", spy)
    problems = _replay([[_u(5, 103.0)], [_u(5, 104.0), _u(6, 105.0)], [_u(4, 101.5)]])
    assert problems == ["after the replay, the dataset has a made-up problem."]
    [after] = seen
    closes = dict(zip(after["datetime"].dt.day().to_list(), after["close"].to_list(), strict=True))
    assert closes == {2: 101.0, 3: 101.0, 4: 101.5, 5: 104.0, 6: 105.0}


def test_a_replay_that_writes_nothing_is_refused() -> None:
    before_first = _u(1)
    non_positive = _u(5, open=0.0)
    [problem] = _replay([[before_first], [non_positive]])
    assert problem.startswith("the replay wrote no row: append_bars dropped every update")


@pytest.mark.parametrize(
    ("stream", "message"),
    [
        ({}, "stream is not a non-empty list of update lists."),
        ([], "stream is not a non-empty list of update lists."),
        ([[]], "stream[0] is not a non-empty list of updates."),
        ([[{"symbol": "BTCUSD"}]], "stream[0][0] is not an object of exactly symbol, interval"),
        ([[_u(5, symbol="ETHUSD")]], "stream[0][0] is for 'ETHUSD', a symbol the request does"),
        ([[_u(5, interval="1h")]], "stream[0][0] has interval '1h'; the request's is 1d."),
        ([[_u(5, end="soon")]], "stream[0][0] has end 'soon', which is not an ISO datetime."),
        ([[_u(5, volume=True)]], "stream[0][0] has a price or volume that is not a number."),
        ([[_u(5, open="105")]], "stream[0][0] has a price or volume that is not a number."),
    ],
)
def test_a_malformed_stream_names_the_update(stream: Any, message: str) -> None:
    problems = _replay(stream)
    assert problems and problems[0].startswith(message), problems


def test_a_naive_end_is_utc() -> None:
    assert _replay([[_u(5, end="2025-01-05T00:00:00")]]) == []


def test_an_append_bars_refusal_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> int:
        raise DataError("the panel validator refuses it")

    monkeypatch.setattr(check_stream, "append_bars", refuse)
    assert _replay([[_u(5)]]) == [
        "append_bars refused stream[0]: DataError: the panel validator refuses it"
    ]


def test_the_replay_writes_only_a_temporary_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = tmp_path / "person"
    person.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setenv("VT_HOME", str(person))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    written: list[Path] = []
    real = check_stream.append_bars

    def spy(dataset_id: str, updates: Any, **kwargs: Any) -> int:
        written.append(kwargs["settings"].data_dir / f"{dataset_id}.parquet")
        return real(dataset_id, updates, **kwargs)

    monkeypatch.setattr(check_stream, "append_bars", spy)
    assert _replay([[_u(5)], [_u(6)]]) == []
    assert len(written) == 2
    assert all(scratch in path.parents for path in written)
    assert list(person.iterdir()) == []
    assert list(scratch.iterdir()) == []  # the temporary home is gone


def _stream_entry(tmp_path: Path, stream_body: str) -> Path:
    entry = check.materialize(FIXTURES / "CON-STREAM" / "good", tmp_path)[1]
    init = entry / "src" / "vth" / "community_kimnt93" / "demo" / "__init__.py"
    text = init.read_text()
    init.write_text(text.replace("        yield from ()\n", stream_body))
    return entry


def test_the_checker_never_calls_the_source_stream(tmp_path: Path) -> None:
    entry = _stream_entry(
        tmp_path, "        raise RuntimeError('the stream ran')\n        yield []\n"
    )
    report = check.run("data", entry)
    assert report.findings == (), report.text()


def test_static_mode_skips_the_replay(tmp_path: Path) -> None:
    entry = check.materialize(FIXTURES / "CON-STREAM" / "bad", tmp_path)[1]
    assert check.run("data", entry, static=True).findings == ()
    assert check.run("data", entry).rules() == {"CON-STREAM"}


def test_a_frame_problem_skips_the_replay(tmp_path: Path) -> None:
    entry = check.materialize(FIXTURES / "CON-STREAM" / "bad", tmp_path)[1]
    fixture = entry / "tests" / "fixtures" / "check.json"
    document = json.loads(fixture.read_text())
    document["responses"][0]["json"][0]["volume"] = float("nan")
    fixture.write_text(json.dumps(document))
    assert check.run("data", entry).rules() == {"CON-FRAME"}


# ---------------------------------------------------------------------- HC-IFRAME-READ (BACK-30)


def _plugin(tmp_path: Path, owner: str, permissions: list[str], **manifest: Any) -> Path:
    folder = tmp_path / "page" / owner / "demo"
    shutil.copytree(FIXTURES / "_base" / "plugin", folder)
    path = folder / "src" / "vth-plugin.json"
    document = json.loads(path.read_text())
    document.update(permissions=["market.read", *permissions], **manifest)
    path.write_text(json.dumps(document))
    return folder


@pytest.mark.parametrize(
    ("permissions", "host_api", "found"),
    [
        (["system.read"], 2, ["system.read"]),
        (["usage.read"], 2, ["usage.read"]),
        (["broker.read"], 3, ["broker.read"]),
        (
            ["system.read", "usage.read", "broker.read"],
            3,
            ["system.read", "usage.read", "broker.read"],
        ),
        ([], 1, []),
    ],
)
@pytest.mark.parametrize("static", [False, True])
def test_a_community_iframe_plugin_may_not_read_local_data(
    permissions: list[str], host_api: int, found: list[str], static: bool, tmp_path: Path
) -> None:
    folder = _plugin(tmp_path, "kimnt93", permissions, host_api=host_api)
    report = check.run("plugin", folder, static=static)
    assert report.rules() == ({"HC-IFRAME-READ"} if found else set()), report.text()
    named = sorted(f.message.split()[1] for f in report.findings)
    assert named == sorted(found)
    assert all(f.path == "src/vth-plugin.json" for f in report.findings)


def test_the_official_owner_may_hold_every_read_permission_in_an_iframe(tmp_path: Path) -> None:
    permissions = ["system.read", "usage.read", "broker.read"]
    folder = _plugin(tmp_path, "equitysi", permissions, host_api=3)
    assert check.run("plugin", folder).findings == ()


def test_a_community_worker_keeps_system_and_usage_read(tmp_path: Path) -> None:
    made = check.materialize(FIXTURES / "HC-WORKER-BROKER" / "good", tmp_path / "made")[1]
    folder = tmp_path / "page" / "kimnt93" / "demo"
    shutil.copytree(made, folder)
    path = folder / "src" / "vth-plugin.json"
    document = json.loads(path.read_text())
    document["permissions"] = ["system.read", "usage.read"]
    path.write_text(json.dumps(document))
    assert check.run("plugin", folder, static=True).findings == ()


def test_the_iframe_message_says_how_to_fix_it(tmp_path: Path) -> None:
    report = check.run("plugin", _plugin(tmp_path / "a", "kimnt93", ["system.read"], host_api=2))
    [finding] = report.findings
    assert finding.text() == (
        "HC-IFRAME-READ src/vth-plugin.json lists system.read in an iframe plugin of kimnt93: "
        "an iframe plugin holds it only when its owner is the official one; make the plugin a "
        "worker (runtime worker, host API 4) or remove it."
    )
    report = check.run("plugin", _plugin(tmp_path / "b", "kimnt93", ["broker.read"], host_api=3))
    [finding] = report.findings
    assert finding.text().endswith("broker.read in an iframe plugin of kimnt93: it is for official "
                                  "plugins only; remove it.")  # fmt: skip
