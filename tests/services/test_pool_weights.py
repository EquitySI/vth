"""The weighted pool of ``services/pool.py`` (PORT-00): equal, inverse-volatility and custom weights.

The equity curves are written here by hand, so every figure is checked against a few lines of
plain Python (``statistics``) that do not call ``pool.py``. Alpha ``cc`` starts three days later
and alpha ``dd`` ends three days earlier than ``aa`` and ``bb``: the union rule weighs each day over
the alphas that have a return that day.
"""

from __future__ import annotations

import json
import math
import statistics
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from vector_trading.errors import ConfigError
from vector_trading.services import pool

START = date(2024, 1, 1)
YEAR = 252
SCHEMA = Path(pool.__file__).resolve().parents[1] / "cli" / "schemas" / "vt.alphas.pool.v1.json"

#: Daily returns of each alpha and the day offset of its first equity point.
RETURNS: dict[str, tuple[int, list[float]]] = {
    "aa": (0, [0.01, -0.02, 0.03, 0.00, 0.01, -0.01, 0.02, 0.01]),
    "bb": (0, [0.02, 0.01, -0.01, 0.02, -0.02, 0.01, 0.00, 0.01]),
    "cc": (3, [0.03, -0.01, 0.02, -0.02, 0.01]),  # starts later
    "dd": (0, [-0.01, 0.02, 0.01, -0.01, 0.02]),  # ends earlier
    "ee": (0, [0.005, 0.005, -0.01, 0.0, 0.01, 0.0, -0.005, 0.01]),  # outside the pool
}


def _equity(offset: int, returns: list[float]) -> dict[str, list[Any]]:
    values = [100.0]
    for r in returns:
        values.append(values[-1] * (1 + r))
    days = [START + timedelta(days=offset + k) for k in range(len(values))]
    return {"datetime": [f"{d.isoformat()}T23:59:59Z" for d in days], "equity": values}


class FakeStore:
    """The two calls the pool makes: the latest backtests and an equity series."""

    def __init__(self, returns: dict[str, tuple[int, list[float]]]) -> None:
        self.series = {f"run_{n}": _equity(*v) for n, v in returns.items()}
        self.names = list(returns)

    def backtest_summaries(self) -> list[dict[str, Any]]:
        return [
            {"id": f"run_{n}", "alpha": n, "state": "succeeded", "metrics": {"sharpe_ratio": 1.0}}
            for n in self.names
        ]

    def get_series(self, run_id: str, what: str) -> dict[str, list[Any]] | None:
        assert what == "equity"
        return self.series.get(run_id)


class Wiped(FakeStore):
    """``bb``'s equity falls to 0 on 2024-01-03 and comes back: returns -1, NaN, inf after it."""

    def get_series(self, run_id: str, what: str) -> dict[str, list[Any]] | None:
        if run_id == "run_bb":
            days = [f"2024-01-{d:02d}T23:59:59Z" for d in range(1, 8)]
            return {"datetime": days, "equity": [100.0, 110.0, 0.0, 0.0, 50.0, 55.0, 60.0]}
        return super().get_series(run_id, what)


def _build(names: list[str], returns: Any = None, **kw: Any) -> dict[str, Any]:
    store: Any = FakeStore(returns or RETURNS)
    return pool.build(store, names, **kw)


# -- independent reference ----------------------------------------------------------------------


def _by_day(name: str, returns: Any = None) -> dict[date, float]:
    offset, rs = (returns or RETURNS)[name]
    return {START + timedelta(days=offset + 1 + k): r for k, r in enumerate(rs)}


def _combined(weights: dict[str, float], returns: Any = None) -> list[tuple[date, float, int]]:
    days = {n: _by_day(n, returns) for n in weights}
    out = []
    for day in sorted({d for v in days.values() for d in v}):
        active = [n for n in weights if day in days[n]]
        total = sum(weights[n] for n in active)
        out.append((day, sum(weights[n] * days[n][day] for n in active) / total, len(active)))
    return out


def _curve(rs: list[float]) -> list[float]:
    out, level = [], 1.0
    for r in rs:
        level *= 1 + r
        out.append(level - 1)
    return out


def _drawdown(curve: list[float]) -> list[float]:
    out, peak = [], -math.inf
    for c in curve:
        peak = max(peak, 1 + c)
        out.append((1 + c) / peak - 1)
    return out


def _sharpe(rs: list[float]) -> float:
    return statistics.mean(rs) / statistics.stdev(rs) * math.sqrt(YEAR)


# -- the pool call without the new options is main's ----------------------------------------------


def test_the_call_without_options_returns_what_main_returns(golden: Any) -> None:
    """``pool_main/output.json`` was written by main 9effd6e's ``pool.build`` on this store
    (``--update-golden`` before ``pool.py`` changed), so this pins the old result."""
    golden.check_json("pool_main/output.json", _build(["aa", "bb", "cc", "dd"]))
    golden.check_json("pool_main/no_suggest.json", _build(["aa", "cc"], suggest=False))


def test_the_old_call_keeps_its_errors() -> None:
    with pytest.raises(ConfigError, match="the pool is empty"):
        _build([])
    with pytest.raises(ConfigError, match="at most 40"):
        _build([f"x{k}" for k in range(41)])
    with pytest.raises(ConfigError, match="successful backtest"):
        _build(["nope"])
    assert _build(["aa", "aa"])["alphas"] == ["aa"]  # repeated names are merged, as on main
    assert "portfolio" not in _build(["aa", "bb"])


# -- weights ----------------------------------------------------------------------------------------


def test_equal_weights_over_the_union_of_days() -> None:
    out = _build(["aa", "bb", "cc", "dd"], weights="equal", suggest=False)["portfolio"]
    w = {n: 0.25 for n in ["aa", "bb", "cc", "dd"]}
    assert out["method"] == "equal" and out["weights"] == pytest.approx(w)
    ref = _combined(w)
    rs = [r for _, r, _ in ref]
    assert out["dates"] == [d.isoformat() for d, _, _ in ref]
    assert out["alphas_per_day"] == [n for _, _, n in ref] == [3, 3, 3, 4, 4, 3, 3, 3]
    assert out["equity"] == pytest.approx(_curve(rs))
    assert out["drawdown"] == pytest.approx(_drawdown(_curve(rs)))
    stats = out["stats"]
    assert stats["days"] == 8 and stats["alphas"] == 4 and stats["overlap_days"] == 2
    assert stats["sharpe"] == pytest.approx(_sharpe(rs))
    assert stats["total_return"] == pytest.approx(_curve(rs)[-1])
    assert stats["mdd"] == pytest.approx(min(_drawdown(_curve(rs))))
    assert stats["vol"] == pytest.approx(statistics.stdev(rs) * math.sqrt(YEAR))
    assert stats["start"] == "2024-01-02" and stats["end"] == "2024-01-09"


def test_a_day_is_weighted_over_the_alphas_that_traded_it() -> None:
    """Day 1 has aa, bb and dd: with equal weights it is their mean; cc joins on day 4."""
    out = _build(["aa", "bb", "cc", "dd"], weights="equal", suggest=False)["portfolio"]
    first = (1 + (0.01 + 0.02 - 0.01) / 3) - 1
    assert out["equity"][0] == pytest.approx(first)
    day4 = (0.00 + 0.02 + 0.03 - 0.01) / 4
    assert out["equity"][3] == pytest.approx((1 + out["equity"][2]) * (1 + day4) - 1)


def test_inverse_volatility_weights_are_one_over_the_full_period_std() -> None:
    out = _build(["aa", "bb", "cc"], weights="inverse_vol", suggest=False)["portfolio"]
    inv = {n: 1 / statistics.stdev(RETURNS[n][1]) for n in ["aa", "bb", "cc"]}
    w = {n: v / sum(inv.values()) for n, v in inv.items()}
    assert out["method"] == "inverse_vol" and out["weights"] == pytest.approx(w)
    assert sum(out["weights"].values()) == pytest.approx(1.0)
    assert out["in_sample"] is True
    assert any("in-sample" in n for n in out["notes"])
    rs = [r for _, r, _ in _combined(w)]
    assert out["equity"] == pytest.approx(_curve(rs))
    assert out["stats"]["sharpe"] == pytest.approx(_sharpe(rs))


def test_custom_weights_are_normalised() -> None:
    out = _build(["aa", "bb"], custom={"aa": 3, "bb": 1}, suggest=False)["portfolio"]
    assert out["method"] == "custom" and out["weights"] == pytest.approx({"aa": 0.75, "bb": 0.25})
    assert out["in_sample"] is False
    rs = [0.75 * x + 0.25 * y for x, y in zip(RETURNS["aa"][1], RETURNS["bb"][1], strict=True)]
    assert out["equity"] == pytest.approx(_curve(rs))
    same = _build(["aa", "bb"], weights="custom", custom={"aa": 0.3, "bb": 0.1}, suggest=False)
    assert same["portfolio"]["equity"] == pytest.approx(out["equity"])


def test_the_diversification_ratio_uses_the_days_every_alpha_has() -> None:
    out = _build(["aa", "bb"], custom={"aa": 3, "bb": 1}, suggest=False)["portfolio"]
    a, b = RETURNS["aa"][1], RETURNS["bb"][1]
    port = [0.75 * x + 0.25 * y for x, y in zip(a, b, strict=True)]
    avg = 0.75 * statistics.stdev(a) + 0.25 * statistics.stdev(b)
    div = out["diversification"]
    assert div["ratio"] == pytest.approx(avg / statistics.stdev(port))
    assert div["days"] == 8 and div["alphas"] == 2 and div["reason"] is None
    assert div["weighted_vol"] == pytest.approx(avg * math.sqrt(YEAR))
    assert div["portfolio_vol"] == pytest.approx(statistics.stdev(port) * math.sqrt(YEAR))
    later = _build(["aa", "cc"], weights="equal", suggest=False)["portfolio"]["diversification"]
    ov_a, ov_c = RETURNS["aa"][1][3:], RETURNS["cc"][1]
    ov_p = [(x + y) / 2 for x, y in zip(ov_a, ov_c, strict=True)]
    expected = (statistics.stdev(ov_a) + statistics.stdev(ov_c)) / 2 / statistics.stdev(ov_p)
    assert later["days"] == 5 and later["ratio"] == pytest.approx(expected)


def test_the_table_compares_each_alpha_on_its_own_days() -> None:
    out = _build(["aa", "cc", "dd"], weights="equal", suggest=False)["portfolio"]
    rows = {r["alpha"]: r for r in out["table"]}
    assert list(rows) == ["aa", "cc", "dd"]
    c = rows["cc"]
    assert c["days"] == 5 and c["start"] == "2024-01-05" and c["end"] == "2024-01-09"
    assert c["weight"] == pytest.approx(1 / 3)
    assert c["sharpe"] == pytest.approx(_sharpe(RETURNS["cc"][1]))
    assert c["total_return"] == pytest.approx(_curve(RETURNS["cc"][1])[-1])
    assert c["mdd"] == pytest.approx(min(_drawdown(_curve(RETURNS["cc"][1]))))
    assert c["vol"] == pytest.approx(statistics.stdev(RETURNS["cc"][1]) * math.sqrt(YEAR))
    assert rows["dd"]["end"] == "2024-01-06" and rows["dd"]["days"] == 5


def test_turnover_is_not_reported_and_says_why() -> None:
    out = _build(["aa", "bb"], weights="equal", suggest=False)["portfolio"]
    assert out["turnover"]["value"] is None
    assert "netting" in out["turnover"]["reason"]
    text = json.dumps(out).lower()
    assert "out of sample" not in text.replace("not out of sample", "")


# -- edges ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"names": ["aa"], "weights": "equal"}, "at least 2"),
        ({"names": [f"x{k}" for k in range(41)], "weights": "equal"}, "at most 40"),
        ({"names": ["aa", "aa", "bb"], "weights": "equal"}, "more than once: aa"),
        ({"names": ["aa", "bb"], "weights": "median"}, "unknown weight method"),
        ({"names": ["aa", "bb"], "weights": "custom"}, "needs a weight for every alpha"),
        ({"names": ["aa", "bb"], "weights": "equal", "custom": {"aa": 1, "bb": 1}}, "only with"),
        ({"names": ["aa", "bb"], "custom": {"aa": 1}}, "no weight for: bb"),
        ({"names": ["aa", "bb"], "custom": {"aa": 1, "bb": 1, "z": 1}}, "not in the pool: z"),
        ({"names": ["aa", "bb"], "custom": {"aa": -1, "bb": 2}}, "positive"),
        ({"names": ["aa", "bb"], "custom": {"aa": 0, "bb": 0}}, "positive"),
        ({"names": ["aa", "bb"], "custom": {"aa": math.nan, "bb": 1}}, "finite"),
        ({"names": ["aa", "bb"], "custom": {"aa": math.inf, "bb": 1}}, "finite"),
        ({"names": ["aa", "nope"], "custom": {"aa": 1, "nope": 1}}, "no successful backtest: nope"),
        ({"names": ["aa", "nope"], "weights": "equal"}, "at least 2 alphas with a backtest"),
    ],
)
def test_bad_weights_are_refused_with_a_reason(kw: dict[str, Any], message: str) -> None:
    names = kw.pop("names")
    with pytest.raises(ConfigError, match=message):
        _build(names, **kw)


def test_inverse_vol_refuses_a_zero_or_undefined_volatility() -> None:
    flat = {**RETURNS, "z": (0, [0.0, 0.0, 0.0])}
    with pytest.raises(ConfigError, match="volatility of z is zero"):
        _build(["aa", "z"], returns=flat, weights="inverse_vol")
    single = {**RETURNS, "z": (0, [0.01])}
    with pytest.raises(ConfigError, match="volatility of z is undefined"):
        _build(["aa", "z"], returns=single, weights="inverse_vol")
    # equal weights still combine them: the figures that need two days are null with a reason
    out = _build(["aa", "z"], returns=single, weights="equal", suggest=False)["portfolio"]
    assert out["diversification"]["ratio"] is None
    assert "fewer than 2 days" in out["diversification"]["reason"]


def test_alphas_without_a_shared_day_combine_but_have_no_diversification_ratio() -> None:
    apart = {"p": (0, [0.01, -0.02, 0.03]), "q": (5, [0.02, 0.01, -0.01, 0.02])}
    out = _build(["p", "q"], returns=apart, weights="equal")
    port = out["portfolio"]
    assert port["stats"]["overlap_days"] == 0 and port["alphas_per_day"] == [1] * 7
    assert port["diversification"]["ratio"] is None and port["diversification"]["days"] == 0
    rs = [0.01, -0.02, 0.03, 0.02, 0.01, -0.01, 0.02]
    assert port["equity"] == pytest.approx(_curve(rs))
    assert port["stats"]["sharpe"] == pytest.approx(_sharpe(rs))
    assert out["matrix"][0][1] is None and out["counts"][0][1] == 0


def test_one_shared_day_is_counted_and_gives_no_ratio() -> None:
    touch = {"p": (0, [0.01, -0.02, 0.03]), "q": (2, [0.02, 0.01, -0.01])}
    port = _build(["p", "q"], returns=touch, weights="equal", suggest=False)["portfolio"]
    assert port["stats"]["overlap_days"] == 1 and port["alphas_per_day"] == [1, 1, 2, 1, 1]
    assert port["equity"][2] == pytest.approx((1 + 0.01) * (1 - 0.02) * (1 + 0.025) - 1)
    assert port["diversification"]["ratio"] is None


def _floats(value: Any) -> list[float]:
    if isinstance(value, float):
        return [value]
    if isinstance(value, dict):
        return [f for v in value.values() for f in _floats(v)]
    if isinstance(value, list):
        return [f for v in value for f in _floats(v)]
    return []


@pytest.mark.parametrize("returns", [RETURNS, {"p": (0, [0.01]), "q": (3, [0.02])}])
def test_no_nan_or_infinity_reaches_the_output(returns: Any) -> None:
    out = _build(list(returns)[:2], returns=returns, weights="equal")
    assert all(math.isfinite(f) for f in _floats(out))
    json.dumps(out, allow_nan=False)


# -- the JSON schema --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kw",
    [
        {"weights": "equal"},
        {"weights": "inverse_vol"},
        {"custom": {"aa": 2, "bb": 1, "cc": 1}},
        {},
    ],
)
def test_the_weighted_output_validates_against_the_pool_schema(kw: dict[str, Any]) -> None:
    data = json.loads(json.dumps(_build(["aa", "bb", "cc"], **kw), allow_nan=False))
    envelope = {"ok": True, "schema": "vt.alphas.pool.v1", "data": data}
    validator = Draft202012Validator(json.loads(SCHEMA.read_text("utf-8")))
    problems = [e.message for e in validator.iter_errors(envelope)]
    assert not problems, problems
    if kw:
        assert "portfolio" in data


# -- non-finite and rounding-noise edges (review of 1ed0cda) ---------------------------------------


def _finite_json(out: Any) -> None:
    assert all(math.isfinite(f) for f in _floats(out))
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize(
    ("custom", "expected"),
    [
        ({"aa": 1e308, "bb": 1e308}, {"aa": 0.5, "bb": 0.5}),  # the plain sum overflows
        ({"aa": 5e-324, "bb": 5e-324}, {"aa": 0.5, "bb": 0.5}),  # subnormal
        ({"aa": 3e300, "bb": 1e300}, {"aa": 0.75, "bb": 0.25}),
        ({"aa": 1.0, "bb": 1e-12}, {"aa": 1 / (1 + 1e-12), "bb": 1e-12 / (1 + 1e-12)}),
    ],
)
def test_extreme_custom_weights_normalise_without_overflow(
    custom: dict[str, float], expected: dict[str, float]
) -> None:
    out = _build(["aa", "bb"], custom=custom, suggest=False)
    port = out["portfolio"]
    assert port["weights"] == pytest.approx(expected, rel=1e-12)
    assert all(w > 0 for w in port["weights"].values())
    _finite_json(out)


@pytest.mark.parametrize("custom", [{"aa": 1e300, "bb": 1e-300}, {"aa": 1.0, "bb": 1e-13}])
def test_weights_too_far_apart_are_refused(custom: dict[str, float]) -> None:
    with pytest.raises(ConfigError, match="bb is less than 1e-12 of the largest"):
        _build(["aa", "bb"], custom=custom)


@pytest.mark.parametrize("kw", [{"weights": "equal"}, {"weights": "inverse_vol"},
                                {"custom": {"aa": 1, "bb": 1}}])  # fmt: skip
def test_an_equity_that_reaches_zero_is_refused_with_its_date(kw: dict[str, Any]) -> None:
    store: Any = Wiped(RETURNS)
    with pytest.raises(ConfigError, match="equity of bb falls to 0 or below on 2024-01-03"):
        pool.build(store, ["aa", "bb"], **kw)


def test_the_old_call_on_an_equity_that_reaches_zero_cleans_the_member_s_total_return() -> None:
    """Main gave NaN as ``members[1].total_return``; it is now null, like every other figure that
    is not defined. The rest is main's: the golden was written by main 9effd6e's ``pool.py`` and is
    compared as JSON text."""
    store: Any = Wiped(RETURNS)
    path = Path(__file__).resolve().parents[1] / "golden" / "pool_main" / "wiped.json"
    expected = json.loads(path.read_text("utf-8"))
    assert math.isnan(expected["members"][1]["total_return"])
    expected["members"][1]["total_return"] = None
    actual = pool.build(store, ["aa", "bb"])
    assert json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)
    assert actual["members"][0]["total_return"] == pytest.approx(
        math.prod(1 + r for r in RETURNS["aa"][1]) - 1
    )


FLAT = {**RETURNS, "ff": (0, [0.001] * 8)}  # constant non-zero: its std is rounding noise
HEDGE = {**RETURNS, "nn": (0, [-r for r in RETURNS["aa"][1]])}  # aa's exact opposite


def test_constant_returns_have_zero_volatility_for_inverse_vol() -> None:
    with pytest.raises(ConfigError, match="volatility of ff is zero"):
        _build(["aa", "ff"], returns=FLAT, weights="inverse_vol")


def test_rounding_noise_gives_no_sharpe_or_vol_in_the_table() -> None:
    port = _build(["aa", "ff"], returns=FLAT, weights="equal", suggest=False)["portfolio"]
    ff = next(r for r in port["table"] if r["alpha"] == "ff")
    assert ff["sharpe"] is None and ff["vol"] == 0.0
    aa = next(r for r in port["table"] if r["alpha"] == "aa")
    assert aa["sharpe"] == pytest.approx(_sharpe(RETURNS["aa"][1]))
    _finite_json(port)


def test_rounding_noise_gives_no_sharpe_in_the_old_call() -> None:
    """Main reported a Sharpe above 1e6 for ``ff``, whose std is float rounding; a std at most
    ``NOISE`` of the mean absolute return now gives none, for a member and for the pool."""
    old = _build(["aa", "ff"], returns=FLAT, suggest=False)
    members = {m["alpha"]: m for m in old["members"]}
    assert members["ff"]["sharpe"] is None
    assert members["aa"]["sharpe"] == pytest.approx(_sharpe(RETURNS["aa"][1]))
    both = {"f1": FLAT["ff"], "f2": FLAT["ff"]}
    assert _build(["f1", "f2"], returns=both, suggest=False)["pool"]["sharpe"] is None
    low = _build(["lo", "ti"], returns=LOW, suggest=False)
    for member in low["members"]:
        assert member["sharpe"] == pytest.approx(_sharpe(LOW[member["alpha"]][1]), rel=1e-6)


def test_a_perfect_hedge_has_no_ratio_sharpe_or_vol_from_noise() -> None:
    port = _build(["aa", "nn"], returns=HEDGE, weights="equal", suggest=False)["portfolio"]
    div = port["diversification"]
    assert div["ratio"] is None and div["portfolio_vol"] is None
    assert "offset each other" in div["reason"]
    assert port["stats"]["sharpe"] is None and port["stats"]["vol"] == 0.0
    assert all(abs(e) < 1e-12 for e in port["equity"])
    rows = {r["alpha"]: r for r in port["table"]}
    assert rows["nn"]["sharpe"] == pytest.approx(_sharpe([-r for r in RETURNS["aa"][1]]))
    _finite_json(port)


LOW = {
    "lo": (0, [1e-6, 1.1e-6, 0.9e-6, 1.05e-6, 0.95e-6, 1e-6, 1.02e-6, 0.98e-6]),
    "ti": (0, [1e-9, -1e-9, 2e-9, 0.0, 1e-9, -2e-9, 1e-9, 0.5e-9]),
}


def test_ordinary_low_volatility_is_not_taken_for_noise() -> None:
    """The tolerance is 1e-9 of the mean absolute daily return: these series move by 2% to 150%
    of it, far above float rounding (about 1e-16 of it)."""
    out = _build(["lo", "ti"], returns=LOW, weights="inverse_vol", suggest=False)
    port = out["portfolio"]
    inv = {n: 1 / statistics.stdev(LOW[n][1]) for n in LOW}
    assert port["weights"] == pytest.approx({n: v / sum(inv.values()) for n, v in inv.items()})
    for row in port["table"]:
        assert row["sharpe"] == pytest.approx(_sharpe(LOW[row["alpha"]][1]), rel=1e-6)
        assert row["vol"] == pytest.approx(statistics.stdev(LOW[row["alpha"]][1]) * math.sqrt(YEAR))
    assert port["diversification"]["ratio"] is not None
    assert port["stats"]["sharpe"] is not None and port["stats"]["vol"] > 0


# -- the method names (UX-08k) ------------------------------------------------------------------


def test_the_old_spelling_inverse_vol_with_a_hyphen_is_an_alias() -> None:
    """``inverse-vol`` (what the pool took before the names were unified) gives the same
    portfolio, named ``inverse_vol`` as the strategies call it."""
    old = _build(["aa", "bb", "cc"], weights="inverse-vol", suggest=False)["portfolio"]
    new = _build(["aa", "bb", "cc"], weights="inverse_vol", suggest=False)["portfolio"]

    assert old == new
    assert old["method"] == "inverse_vol" and old["in_sample"] is True
    assert pool.METHODS == ("equal", "inverse_vol", "custom")
    assert pool.canonical("inverse-vol") == "inverse_vol" == pool.canonical("inverse_vol")


def test_an_unknown_method_names_the_unified_spellings() -> None:
    with pytest.raises(ConfigError, match="use equal, inverse_vol, custom"):
        _build(["aa", "bb"], weights="inverse vol")


ZERO = {"z1": (0, [0.0] * 8), "z2": (0, [0.0] * 8)}  # neither alpha trades


def test_alphas_that_do_not_trade_are_not_said_to_offset_each_other() -> None:
    port = _build(["z1", "z2"], returns=ZERO, weights="equal", suggest=False)["portfolio"]
    div = port["diversification"]
    assert div["ratio"] is None and div["portfolio_vol"] is None
    assert "offset each other" not in div["reason"]
    assert "no alpha's return varies" in div["reason"] and "trades" in div["reason"]
    assert port["stats"]["sharpe"] is None
    hedged = _build(["aa", "nn"], returns=HEDGE, weights="equal", suggest=False)
    assert "offset each other" in hedged["portfolio"]["diversification"]["reason"]


# -- alpha names that are also the pool's own column names -----------------------------------


@pytest.mark.parametrize("name", ["d", "pool", "r", "name"])
@pytest.mark.parametrize("kw", [{}, {"weights": "equal"}, {"weights": "inverse_vol"}])
def test_an_alpha_may_have_the_name_of_a_column_of_the_pool(name: str, kw: dict[str, Any]) -> None:
    """``d`` was the date column of the pivot and ``pool`` the pool's own column: an alpha of
    either name failed or gave the wrong curve. It now gives what ``aa`` gives under its name."""
    renamed = {name: RETURNS["aa"], "bb": RETURNS["bb"], "ee": RETURNS["ee"]}
    got = _build([name, "bb"], returns=renamed, **kw)
    want = _build(["aa", "bb"], returns={k: RETURNS[k] for k in ("aa", "bb", "ee")}, **kw)

    assert got["alphas"] == [name, "bb"]
    assert got["matrix"] == want["matrix"] and got["dates"] == want["dates"]
    assert got["curves"] == {name: want["curves"]["aa"], "bb": want["curves"]["bb"]}
    assert got["pool"] == want["pool"]
    assert [m["alpha"] for m in got["members"]] == [name, "bb"]
    for g, w in zip(got["members"], want["members"], strict=True):
        assert {**g, "alpha": "", "run": ""} == {**w, "alpha": "", "run": ""}
    assert got["suggestions"] == want["suggestions"]
    if kw:
        port, ref = got["portfolio"], want["portfolio"]
        assert port["weights"] == {name: ref["weights"]["aa"], "bb": ref["weights"]["bb"]}
        assert port["equity"] == ref["equity"] and port["stats"] == ref["stats"]
        assert port["diversification"] == ref["diversification"]
