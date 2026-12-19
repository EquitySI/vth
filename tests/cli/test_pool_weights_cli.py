"""``vth alphas pool`` with weights (PORT-00): the options, the text and the scopes that see them.

The command runs in process on a temporary home with the sample panel. The scope checks show the
new options are treated as the pool call is today: refused on the phone and for an ordinary bot,
allowed for the Father, and listed once for the desktop app.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.services.bots import scopes as bot_scopes
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.remote import scopes as remote_scopes
from vector_trading.services.remote.errors import CommandForbidden


@dataclass
class Out:
    code: int
    stdout: str
    stderr: str

    def json(self) -> Any:
        return json.loads(self.stdout)


ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "vector_trading" / "cli" / "schemas" / "vt.alphas.pool.v1.json"
WEIGHTED = ["alphas", "pool", "sample_momentum", "pooled_two", "--weights", "inverse_vol"]
CUSTOM = ["alphas", "pool", "sample_momentum", "pooled_two", "--weight", "sample_momentum=2"]


@pytest.fixture(scope="module")
def two(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Out]]:
    """One home for the module with the sample panel and two backtested alphas."""
    home = tmp_path_factory.mktemp("pool_weights")
    (home / "alphas").mkdir()
    (home / "alphas" / "sample_momentum.py").write_text(
        (ROOT / "alphas" / "sample_momentum.py").read_text("utf-8"), "utf-8"
    )
    runner = CliRunner()

    def run(*args: str) -> Out:
        result = runner.invoke(app, [*args, "--home", str(home)])
        return Out(result.exit_code, result.stdout, result.stderr)

    registry.clear()  # alphas of other modules' homes carry the same names
    for argv in (
        ("data", "sample", "--bars", "400"),
        ("alphas", "new", "pooled_two", "--template", "momentum"),
        ("backtest", "-a", "sample_momentum", "-d", "sample_panel"),
        ("backtest", "-a", "pooled_two", "-d", "sample_panel", "-P", "lookback=30"),
    ):
        assert run(*argv, "--json").code == 0
    yield run
    registry.clear()


def _ok(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    envelope: dict[str, Any] = out.json()
    return envelope


@pytest.mark.parametrize("method", ["equal", "inverse_vol"])
def test_the_methods_validate_against_the_schema(two: Callable[..., Any], method: str) -> None:
    argv = ["alphas", "pool", "sample_momentum", "pooled_two", "--weights", method, "--json"]
    envelope = _ok(two(*argv))
    validator = Draft202012Validator(json.loads(SCHEMA.read_text("utf-8")))
    assert not [e.message for e in validator.iter_errors(envelope)]
    port = envelope["data"]["portfolio"]
    assert port["method"] == method and port["in_sample"] == (method == "inverse_vol")


def test_custom_weights_from_the_command_line(two: Callable[..., Any]) -> None:
    port = _ok(two(*CUSTOM, "--weight", "pooled_two=1", "--json"))["data"]["portfolio"]
    assert port["method"] == "custom"
    assert port["weights"] == pytest.approx({"sample_momentum": 2 / 3, "pooled_two": 1 / 3})
    plain = _ok(two("alphas", "pool", "sample_momentum", "pooled_two", "--json"))["data"]
    assert "portfolio" not in plain


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--weight", "pooled_two=x"], "must be a number"),
        (["--weight", "sample_momentum=1"], "more than once"),
        (["--weight", "pooled_two"], "alpha=weight"),
        (["--weight", "pooled_two=nan"], "finite"),
        (["--weight", "pooled_two=-1"], "positive"),
        (["--weight", "pooled_two=1", "--weights", "equal"], "only with the custom"),
    ],
)
def test_bad_weights_fail_with_an_error_envelope(
    two: Callable[..., Any], extra: list[str], message: str
) -> None:
    out = two(*CUSTOM, *extra, "--json")
    assert out.code != 0
    assert message in out.json()["error"]["message"]


def test_the_text_output_says_what_the_figures_are(two: Callable[..., Any]) -> None:
    out = two(*WEIGHTED)
    assert out.code == 0, out.stderr
    assert "combined (inverse_vol)" in out.stdout and "diversification ratio" in out.stdout
    assert "in-sample, not out of sample" in out.stdout
    assert "Not computed" in out.stdout  # turnover


def test_scopes_treat_the_weighted_call_as_the_pool_call() -> None:
    argv = [*WEIGHTED, "--weight", "pooled_two=1"]
    with pytest.raises(CommandForbidden):
        remote_scopes.check(argv)  # the phone: refused as "alphas pool" is today
    with pytest.raises(CommandForbidden):
        remote_scopes.check(["alphas", "pool", "sample_momentum"])
    assert bot_scopes.check_father(argv) == "alphas pool"
    assert bot_scopes.check_father(["alphas", "pool", "x"]) == "alphas pool"
    for call in (argv, ["alphas", "pool", "x"]):
        with pytest.raises(BotForbidden):
            bot_scopes.check_bot(call, {"id": "analyst", "platform_access": "read"})
    with pytest.raises(BotForbidden):
        bot_scopes.check_father([*argv, "--home", "elsewhere"])
    allow = json.loads((ROOT / "apps/desktop/src-tauri/allowlist.json").read_text("utf-8"))
    assert [e for e in allow if e["name"] == "alphas pool"] == [
        {"name": "alphas pool", "stream": False}
    ]


def _wipe(monkeypatch: pytest.MonkeyPatch, alpha_run: str) -> None:
    """``alpha_run``'s daily returns as if its equity fell to 0 on its third day."""
    import polars as pl

    from vector_trading.services import pool

    real = pool._daily

    def daily(store: Any, run_id: str) -> Any:
        frame = real(store, run_id)
        if run_id != alpha_run or frame is None:
            return frame
        r = frame["r"].to_list()
        r[2:5] = [-1.0, float("nan"), float("inf")]
        return frame.with_columns(pl.Series("r", r))

    monkeypatch.setattr(pool, "_daily", daily)


def test_weights_whose_sum_overflows_normalise(two: Callable[..., Any]) -> None:
    big = ["--weight", "sample_momentum=1e308", "--weight", "pooled_two=1e308"]
    out = two("alphas", "pool", "sample_momentum", "pooled_two", *big, "--json")
    port = _ok(out)["data"]["portfolio"]
    assert port["weights"] == {"sample_momentum": 0.5, "pooled_two": 0.5}
    assert "NaN" not in out.stdout and "Infinity" not in out.stdout
    apart = ["--weight", "sample_momentum=1e300", "--weight", "pooled_two=1e-300"]
    bad = two("alphas", "pool", "sample_momentum", "pooled_two", *apart, "--json")
    assert bad.code != 0 and "less than 1e-12 of the largest" in bad.json()["error"]["message"]


def test_an_equity_at_zero_is_refused_on_the_command_line(
    two: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = _ok(two("alphas", "pool", "pooled_two", "--json"))["data"]["runs"]["pooled_two"]
    _wipe(monkeypatch, run_id)
    out = two("alphas", "pool", "sample_momentum", "pooled_two", "--weights", "equal", "--json")
    assert out.code != 0
    assert "equity of pooled_two falls to 0 or below" in out.json()["error"]["message"]


def test_the_old_spelling_of_inverse_vol_still_works(two: Callable[..., Any]) -> None:
    argv = ["alphas", "pool", "sample_momentum", "pooled_two", "--no-suggest", "--json"]
    old = _ok(two(*argv, "--weights", "inverse-vol"))["data"]["portfolio"]
    new = _ok(two(*argv, "--weights", "inverse_vol"))["data"]["portfolio"]
    assert old["method"] == new["method"] == "inverse_vol"
    assert old["weights"] == new["weights"]


def test_an_alpha_named_d_is_pooled_like_any_other(tmp_path: Path) -> None:
    """``d`` was the name of the pool's date column: ``vth alphas pool`` failed on such an alpha."""
    runner = CliRunner()

    def run(*args: str) -> Out:
        result = runner.invoke(app, [*args, "--home", str(tmp_path)])
        return Out(result.exit_code, result.stdout, result.stderr)

    registry.clear()
    try:
        for argv in (
            ("data", "sample", "--bars", "200"),
            ("alphas", "new", "d", "--template", "momentum"),
            ("alphas", "new", "pool", "--template", "momentum"),
            ("backtest", "-a", "d", "-d", "sample_panel"),
            ("backtest", "-a", "pool", "-d", "sample_panel", "-P", "lookback=30"),
        ):
            assert run(*argv, "--json").code == 0, argv
        validator = Draft202012Validator(json.loads(SCHEMA.read_text("utf-8")))
        for extra in ([], ["--weights", "equal"]):
            envelope = _ok(run("alphas", "pool", "d", "pool", *extra, "--json"))
            assert not [e.message for e in validator.iter_errors(envelope)]
            data = envelope["data"]
            assert data["alphas"] == ["d", "pool"] and data["missing"] == []
            assert set(data["curves"]) == {"d", "pool"}
            assert data["pool"]["curve"] != data["curves"]["pool"]
            assert len(data["dates"]) == len(data["pool"]["curve"]) > 2
        text = run("alphas", "pool", "d", "pool", "--weights", "equal")
        assert text.code == 0, text.stderr
        assert "combined (equal)" in text.stdout
    finally:
        registry.clear()
