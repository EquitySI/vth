"""What may travel to a worker, and where a job is placed (DIST-04)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services import dataset_meta, sources
from vector_trading.services.dispatch import placement, rules
from vector_trading.services.dispatch.placement import Candidate, PlacementRefused
from vector_trading.services.settings import load_settings
from vector_trading.services.sources.synthetic import SyntheticSource

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"


def _given(**values: Any) -> dict[str, Any]:
    return values


# -- the allow-list and the argv ------------------------------------------------------------------


def test_only_the_named_compute_commands_are_dispatchable() -> None:
    compute = {"backtest", "optimize", "data download", "alphas setup"}
    assert set(rules.DISPATCHABLE) == compute | {"bots command"}  # the last has no argv (FINAL-09)
    assert rules.DISPATCHABLE["alphas setup"] == "vt.alphas.setup.v1"
    for kind in ("live run", "connectors submit", "paper start", "bots schedules add", "check"):
        with pytest.raises(ConfigError, match=r"main only|not a dispatchable"):
            rules.options(kind)
        with pytest.raises(ConfigError):
            rules.parse_argv(kind, kind.split())


def test_an_argv_is_rebuilt_from_the_parsed_options() -> None:
    argv = rules.build_argv(
        "backtest",
        _given(alpha="mom", dataset="d1", param=["lookback=10", "k=2"], no_check=True, on="w1"),
    )
    assert argv[0] == "backtest"
    pairs = list(zip(argv[1::2], argv[2::2], strict=False))
    assert ("--alpha", "mom") in pairs and ("--dataset", "d1") in pairs
    assert argv.count("--param") == 2 and "--no-check" in argv
    assert "--on" not in argv and "--json" not in argv and "--home" not in argv
    assert rules.parse_argv("backtest", argv)["--param"] == ["lookback=10", "k=2"]


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"source": "alpha.py"}, "--source cannot be used with --on"),
        ({"strategy": "s@1"}, "--strategy cannot be used with --on"),
        ({"book": "book.yaml"}, "--book cannot be used with --on"),
        ({"instruments": "i.csv"}, "--instruments cannot be used"),
        ({"unsafe_imports": True}, "--unsafe-imports cannot be used"),
        ({"config": "@cfg.json"}, "reads a file or standard input"),
        ({"config": "-"}, "reads a file or standard input"),
        ({"risk": "risk.yaml"}, "names a file on the main"),
        ({"sectors": "@s.json"}, "reads a file"),
    ],
)
def test_what_names_a_file_or_the_main_never_travels(given: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        rules.build_argv("backtest", {"alpha": "a", "dataset": "d", **given})


def test_inline_json_travels() -> None:
    argv = rules.build_argv("backtest", {"alpha": "a", "dataset": "d", "config": '{"fee": 1}'})
    assert argv[-2:] == ["--config", '{"fee": 1}']


def test_a_worker_refuses_an_option_outside_the_allow_list() -> None:
    for argv in (
        ["backtest", "--alpha", "a", "--source", "x.py"],
        ["backtest", "--alpha", "a", "--home", "/elsewhere"],
        ["backtest", "--alpha", "a", "--alpha", "b"],
        ["backtest", "--alpha"],
        ["optimize", "--experiment", "-"],
        ["data", "download", "--id", "x", "--legs", "@legs.json"],
    ):
        kind = "data download" if argv[0] == "data" else argv[0]
        with pytest.raises(ConfigError):
            rules.check_argv(kind, argv)


def test_a_download_travels_only_from_a_source_with_no_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    free = ("binance", "yahoo")  # installed, with a manifest that names no credential
    monkeypatch.setattr(sources, "needs_login", lambda name: name not in free)
    ok = ["data", "download", "--id", "btc", "--source", "binance", "--market", "spot"]
    assert rules.check_argv("data download", ok)["--source"] == ["binance"]
    with pytest.raises(ConfigError, match="may need a login"):
        rules.check_argv("data download", [*ok[:5], "my_broker_plugin"])
    legs = json.dumps([{"source": "yahoo"}, {"source": "secret_vendor"}])
    with pytest.raises(ConfigError, match="secret_vendor"):
        rules.check_argv("data download", ["data", "download", "--id", "x", "--legs", legs])
    with pytest.raises(ConfigError, match="broker market"):
        rules.check_argv("data download", ["data", "download", "--id", "binance_spot_1d"])


class _Installed(SyntheticSource):
    """A source of an installed package, with an id of its own."""

    id = "installed-feed"


def test_a_download_travels_from_an_installed_source_whose_manifest_needs_no_credential(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    len(sources.SOURCES)
    monkeypatch.setitem(sources.SOURCES, "installed-feed", _Installed)
    monkeypatch.setattr(
        sources, "package_of", lambda name: "acme.feed" if name == "installed-feed" else None
    )
    monkeypatch.setattr(rules.metadata, "version", lambda name: "1.2.0")
    argv = ["data", "download", "--id", "x", "--source", "installed-feed"]
    # no manifest: it stays on the main
    with pytest.raises(ConfigError, match="'installed-feed' is not installed here or may need"):
        rules.check_argv("data download", argv)
    monkeypatch.setattr(
        sources, "needs_login", lambda name: name not in ("installed-feed", "synthetic")
    )
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    spec = rules.job_spec(settings, "data download", argv)
    assert spec["plugins"] == [{"name": "acme.feed", "version": "1.2.0"}]
    # a source of the core needs no package on the worker
    argv[-1] = "synthetic"
    assert rules.job_spec(settings, "data download", argv)["plugins"] == []


def test_a_dataset_says_whether_its_download_may_need_a_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    legs = {"free": ["binance"], "mixed": ["yahoo", "secret_vendor"], "imported": []}
    for name in legs:
        (settings.data_dir / f"{name}.csv").write_text("datetime,symbol,close\n")
    monkeypatch.setattr(
        dataset_meta,
        "recipe",
        lambda path: {"legs": [{"source": s} for s in legs[path.name.split(".")[0]]]},
    )
    monkeypatch.setattr(sources, "needs_login", lambda name: name not in ("binance", "yahoo"))
    assert rules.recorded_sources(settings, "mixed") == ["secret_vendor", "yahoo"]
    asked = {name: rules.download_needs_login(settings, name) for name in (*legs, "not_here")}
    # a source nobody knows stays on the main, as one that is not installed does
    assert asked == {"free": False, "mixed": True, "imported": True, "not_here": True}
    # a broker market has its broker as the source, with or without a file
    assert rules.download_needs_login(settings, "binance_spot_1d") is False
    monkeypatch.setattr(sources, "needs_login", lambda name: True)
    assert rules.download_needs_login(settings, "binance_spot_1d") is True


# -- the job spec ---------------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "main"
    (home / "alphas").mkdir(parents=True)
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    (home / "data").mkdir()
    (home / "data" / "d1.csv").write_text("datetime,symbol,close\n")
    return home


def test_a_spec_holds_the_alpha_file_the_dataset_fingerprint_and_no_credential(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    (home / "connectors").mkdir()
    (home / "connectors" / "key").write_text("SECRET-KEY-BYTES")
    (home / "connectors" / "acme-main.enc").write_text("SECRET-ACCOUNT")
    argv = ["backtest", "--alpha", "sample_momentum", "--dataset", "d1"]
    spec = rules.job_spec(settings, "backtest", argv)
    assert list(spec["files"]) == ["sample_momentum.py"]
    assert (
        spec["files"]["sample_momentum.py"] == (home / "alphas" / "sample_momentum.py").read_text()
    )
    (dataset,) = spec["datasets"]
    assert dataset["id"] == "d1" and dataset["fingerprint"].startswith("vt1:")
    text = json.dumps(spec)
    assert "SECRET" not in text and "connectors" not in text
    assert rules.check_spec(spec)["argv"] == argv


def test_a_spec_needs_a_named_dataset_and_alpha(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with pytest.raises(ConfigError, match="name a dataset with --dataset"):
        rules.job_spec(settings, "backtest", ["backtest", "--alpha", "sample_momentum"])
    with pytest.raises(ConfigError, match="not on the main"):
        rules.job_spec(
            settings, "backtest", ["backtest", "--alpha", "sample_momentum", "--dataset", "nope"]
        )


def test_the_plugins_an_alpha_imports_are_named_with_their_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vector_trading.services.dispatch import readiness

    monkeypatch.setattr(
        readiness,
        "installed_plugins",
        lambda: [{"name": "vth-ta-extra", "version": "1.2.0", "kind": "source"}],
    )
    monkeypatch.setattr(
        rules.metadata,
        "packages_distributions",
        lambda: {"vth_ta_extra": ["vth-ta-extra"], "polars": ["polars"]},
    )
    source = "import polars\nfrom vth_ta_extra.ops import fast\nfrom . import local\n"
    assert rules.plugin_versions([source]) == [{"name": "vth-ta-extra", "version": "1.2.0"}]
    assert rules.plugin_versions(["import polars\n"]) == []


def test_a_worker_checks_the_spec_it_gets() -> None:
    good = {"kind": "backtest", "argv": ["backtest", "--alpha", "a"], "files": {}}
    assert rules.check_spec(good)["kind"] == "backtest"
    for bad in (
        {**good, "kind": "live run", "argv": ["live", "run"]},
        {**good, "files": {"../evil.py": "x"}},
        {**good, "files": {"a.py": "x" * (rules.MAX_FILE_BYTES + 1)}},
        {**good, "argv": "backtest --alpha a"},
    ):
        with pytest.raises(ConfigError):
            rules.check_spec(bad)


# -- an alpha's setup on a worker (UX11-27) --------------------------------------------------------


def _setup(**values: Any) -> dict[str, Any]:
    return {"name": "sample_momentum", "dataset": "d1", "run": True, "on": "w1", **values}


def test_a_setup_travels_with_its_name_first_and_its_whole_matrix() -> None:
    given = _setup(
        grid=["lookback=10..12"],
        profile=["binance_spot", "vn_stock"],
        mode="grid",
        confirm=True,
        bar="1d",
        start="2024-01-01",
        leg_leverage=["t1=2"],
    )
    argv = rules.build_argv("alphas setup", given)
    assert argv[:3] == ["alphas", "setup", "sample_momentum"]
    pairs = list(zip(argv[3::2], argv[4::2], strict=False))
    assert ("--grid", "lookback=10..12") in pairs and ("--mode", "grid") in pairs
    assert argv.count("--profile") == 2 and ("--from", "2024-01-01") in pairs
    assert "--run" in argv and "--confirm" in argv
    for never in ("--on", "--json", "--home", "--source"):
        assert never not in argv
    found = rules.check_argv("alphas setup", argv)
    assert found["name"] == ["sample_momentum"] and found["--profile"] == [
        "binance_spot",
        "vn_stock",
    ]


def test_a_setup_without_run_or_with_a_bad_name_does_not_travel() -> None:
    with pytest.raises(ConfigError, match="only with --run"):
        rules.build_argv("alphas setup", _setup(run=False))
    for argv in (
        ["alphas", "setup"],
        ["alphas", "setup", "--run"],
        ["alphas", "setup", "../evil", "--run"],
        ["alphas", "setup", "Sample", "--run"],
        ["alphas", "setup", "a", "b", "--run"],
        ["alphas", "setup", "a", "--run", "--home", "/elsewhere"],
        ["alphas", "setup", "a", "--run", "--source", "x.py"],
        ["alphas", "setup", "a", "--run", "--on", "w1"],
    ):
        with pytest.raises(ConfigError):
            rules.check_argv("alphas setup", argv)
    with pytest.raises(ConfigError, match="takes the alpha's name first"):
        rules.build_argv("alphas setup", _setup(name="../x"))


def test_a_setup_spec_holds_the_alpha_file_and_the_dataset_and_no_credential(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    (home / "connectors").mkdir()
    (home / "connectors" / "key").write_text("SECRET-KEY-BYTES")
    argv = rules.build_argv("alphas setup", _setup(grid=["lookback=10..12"], mode="grid"))
    spec = rules.job_spec(settings, "alphas setup", argv)
    assert spec["kind"] == "alphas setup" and list(spec["files"]) == ["sample_momentum.py"]
    assert [d["id"] for d in spec["datasets"]] == ["d1"]
    assert "SECRET" not in json.dumps(spec) and "connectors" not in json.dumps(spec)
    assert rules.check_spec(spec)["argv"] == argv
    with pytest.raises(ConfigError, match="name a dataset with --dataset"):
        rules.job_spec(settings, "alphas setup", ["alphas", "setup", "sample_momentum", "--run"])
    with pytest.raises(ConfigError, match="not in a file of the main's alphas folder"):
        rules.job_spec(
            settings, "alphas setup", ["alphas", "setup", "ghost", "--dataset", "d1", "--run"]
        )


# -- placement ------------------------------------------------------------------------------------


def _node(node_id: str, name: str, revoked: bool = False) -> dict[str, Any]:
    return {"id": node_id, "name": name, "revoked": revoked}


def _ready(node: dict[str, Any]) -> Candidate:
    return Candidate(node, "connected", None, {"ok": True, "send": [], "reasons": []})


def _missing(node: dict[str, Any]) -> Candidate:
    verdict = {"ok": False, "send": [], "reasons": ["plugin p 1.0 is not installed"]}
    return Candidate(node, "connected", None, verdict)


def _silent(node: dict[str, Any]) -> Candidate:
    return Candidate(node, "unverifiable", "did not answer")


def test_a_named_worker_wins_and_is_never_swapped() -> None:
    a, b = _node("n_a", "alpha"), _node("n_b", "beta")
    chosen = placement.place("backtest", "beta", [a, b], _ready)
    assert (chosen.target, chosen.reason) == ("n_b", "named by you: beta")
    with pytest.raises(PlacementRefused, match=r"plugin p 1\.0 is not installed") as refused:
        placement.place("backtest", "n_b", [a, b], lambda n: _ready(n) if n is a else _missing(n))
    assert refused.value.details["reasons"] == {"n_b": "plugin p 1.0 is not installed"}


def test_an_unanswering_worker_is_unchecked_not_missing() -> None:
    with pytest.raises(PlacementRefused, match="unverifiable: did not answer; it was not checked"):
        placement.place("backtest", "alpha", [_node("n_a", "alpha")], _silent)


def test_auto_takes_the_only_ready_worker_else_the_main_and_asks_with_several() -> None:
    a, b = _node("n_a", "alpha"), _node("n_b", "beta")
    only = placement.place(
        "optimize", "auto", [a, b], lambda n: _ready(n) if n is b else _silent(n)
    )
    assert (only.target, only.reason) == ("n_b", "only ready worker: beta")
    main = placement.place("optimize", "auto", [a, b], _missing)
    assert main.target == "main" and main.reason.startswith("main: no worker ready (n_a: plugin")
    with pytest.raises(PlacementRefused, match=r"several workers are ready.*name one with --on"):
        placement.place("optimize", "auto", [a, b], _ready)
    assert placement.place("optimize", "auto", [], _ready).reason == "main: no worker added"
    assert placement.place("optimize", "main", [a], _ready).target == "main"


def test_unknown_revoked_and_ambiguous_names_are_refused() -> None:
    a, b = _node("n_a", "box"), _node("n_b", "box")
    with pytest.raises(PlacementRefused, match="no worker 'ghost'"):
        placement.place("backtest", "ghost", [a], _ready)
    with pytest.raises(PlacementRefused, match="several workers are named 'box'"):
        placement.place("backtest", "box", [a, b], _ready)
    with pytest.raises(PlacementRefused, match="revoked"):
        placement.place("backtest", "n_c", [_node("n_c", "c", revoked=True)], _ready)
