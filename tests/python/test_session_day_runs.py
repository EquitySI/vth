"""``ta.session_start`` follows the trading day of the run's profile in real runs.

An alpha that returns ``ta.session_start(df["close"])`` runs on hourly 24/7 bars in every place an
alpha runs with a profile: a backtest, a comparison, an optimization, a paper session, ``vth
signal`` (and ``vth live run``, which decides through it), the paper start's check, a book, a
strategy fit, a strategy version's decisions and paper start, and ``vth check``. With the profile
``all_day_hcm`` (Asia/Ho_Chi_Minh, +7 h) a session starts at the bars that end 17:00 UTC, the
profile's midnight; with no profile, or the UTC profile ``binance_spot``, it starts at the bars that
end at UTC midnight and the panel is the one a run without a profile reads (day offset 0, the
``VTPANEL1`` bytes). A bar that ends exactly at midnight starts the new day's session.
"""

from __future__ import annotations

import importlib
import shutil
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import vector_trading
from vector_trading import _core
from vector_trading.errors import BannedMethodError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import book_run, paper, paper_gate, session_day
from vector_trading.services import check as check_service
from vector_trading.services import compare as compare_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import decide, members
from vector_trading.services.strategies import panel as strategies_panel
from vector_trading.services.strategy_run import VersionRun
from vector_trading.ta import clear_custom

evaluate_module = importlib.import_module("vector_trading.host.evaluate")

HOUR = 3_600_000_000_000
DAY = 24 * HOUR
DATASET = "hourly"
ALPHA = "session_flag"
PLUS7 = "all_day_hcm"
SOURCE = """from vector_trading import register_alpha, ta


@register_alpha(name="session_flag", lookback=2)
def session_flag(df, scale: float = 1.0):
    return ta.session_start(df["close"]) * scale
"""
PROFILE = f"extends: binance_spot\nmarket_id: {PLUS7}\ntimezone: Asia/Ho_Chi_Minh\n"
SHIPPED = Path(vector_trading.__file__).resolve().parent / "profiles"
#: The day offset of each case: no profile, the UTC profile and the +7 h profile.
OFFSETS = {None: 0, "binance_spot": 0, PLUS7: 7 * HOUR}


@pytest.fixture
def settings(tmp_path: Path) -> Iterator[Settings]:
    """A home with the alpha, the profiles and three days of hourly bars of two symbols, from
    2024-01-01T01:00:00Z."""
    registry.clear()
    clear_custom()
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    (home / "alphas" / "flag.py").write_text(SOURCE)
    (home / "profiles").mkdir()
    shutil.copy(SHIPPED / "binance_spot.yaml", home / "profiles" / "binance_spot.yaml")
    (home / "profiles" / f"{PLUS7}.yaml").write_text(PROFILE)
    found = load_settings({"VT_HOME": str(home)}).ensure()
    data_service.generate_sample(found, DATASET, symbols=2, bars_per_symbol=72)
    yield found
    registry.clear()
    clear_custom()


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Every evaluation of an alpha in this process: the rows it saw, its panel's day offset and
    the weights it returned."""
    found: list[dict[str, Any]] = []
    real = evaluate_module._check_rows

    def spy(name: str, df: Any, result: Any) -> None:
        found.append(
            {
                "ns": _core._datetime_ns(df),
                "symbols": df["symbol"].to_list(),
                "offset": df._day_offset_ns,
                "bytes": _core._panel_to_bytes(df)[:8],
                "weights": [float(v) for v in result.to_list()],
            }
        )
        real(name, df, result)

    monkeypatch.setattr(evaluate_module, "_check_rows", spy)
    return found


@pytest.fixture
def checked(monkeypatch: pytest.MonkeyPatch) -> list[list[Any]]:
    """The weights of the whole run of every look-ahead check, one value per row of its
    panel."""
    found: list[list[Any]] = []
    real = check_service.run_check

    def spy(
        settings: Settings, request: dict[str, Any], cancel: Any = None, keep: Any = None
    ) -> Any:
        keep = {} if keep is None else keep
        report = real(settings, request, cancel, keep)
        found.append(list(keep["weights"]))
        return report

    monkeypatch.setattr(check_service, "run_check", spy)
    return found


def flags(ns: list[int], symbols: list[str], offset: int) -> list[float]:
    """The session rule: a bar starts a session when it is its symbol's first bar or the day of
    its end, moved by ``offset``, differs from that of the bar before."""
    out = []
    for i, end in enumerate(ns):
        first = i == 0 or symbols[i - 1] != symbols[i]
        out.append(1.0 if first or (end + offset) // DAY != (ns[i - 1] + offset) // DAY else 0.0)
    return out


def dataset_rows(settings: Settings) -> tuple[list[int], list[str]]:
    panel = data_service.load_panel(settings, DATASET)
    return list(_core._datetime_ns(panel)), panel["symbol"].to_list()


def profile_of(settings: Settings, name: str | None) -> Any:
    return None if name is None else profile_service.get_profile(settings, name)


def request(name: str | None, **more: Any) -> dict[str, Any]:
    return {"alpha": ALPHA, "dataset": DATASET, **({"profile": name} if name else {}), **more}


def stored(settings: Settings, run: Callable[[Store], Any]) -> None:
    store = Store(settings.db_path)
    try:
        run(store)
    finally:
        store.close()


def version(settings: Settings, name: str | None) -> VersionRun:
    """A strategy version of the alpha alone, pinning the profile ``name`` (``binance_spot``
    when ``None``)."""
    profile_id = name or "binance_spot"
    source = members.Source(ALPHA, {}, SOURCE, "sha", "2024-01-01T00:00:00Z")
    return VersionRun(
        name="flag@1",
        strategy="flag",
        version=1,
        dataset=DATASET,
        interval="1h",
        profile_id=profile_id,
        profile=profile_of(settings, profile_id),
        config={},
        risk={},
        sources=[source],
        weights={ALPHA: 1.0},
        specs={ALPHA: members.load_pinned(SOURCE, ALPHA)},
        source_hash="sha",
    )


# ---- the places an alpha runs with a profile --------------------------------------------------


def run_backtest(settings: Settings, name: str | None) -> None:
    stored(settings, lambda store: backtest_service.run_backtest(settings, store, request(name)))


def run_compare(settings: Settings, name: str | None) -> None:
    compare_service.compare_backtest(settings, request(name))


def run_optimize(settings: Settings, name: str | None) -> None:
    grid = {"scale": [1.0]}
    stored(
        settings,
        lambda store: optimize_service.run_optimization(settings, store, request(name, grid=grid)),
    )


def run_paper_session(settings: Settings, name: str | None) -> None:
    """A paper session decides each bar with ``_alpha_weights`` on its buffer of bars."""
    frame = data_service.read_frame(settings, DATASET)
    buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]] = {}
    for row in frame.iter_rows(named=True):
        bar = (row["symbol"], row["open"], row["high"], row["low"], row["close"], row["volume"])
        buffer.setdefault(row["datetime"].astimezone(UTC), []).append(bar)
    spec = backtest_service.resolve_alpha(settings, {"alpha": ALPHA})
    paper._alpha_weights(spec, buffer, max(buffer), {}, "1h", profile_of(settings, name))


def run_signal(settings: Settings, name: str | None) -> None:
    """``vth signal`` and ``vth live run`` decide one bar with ``signal_bar``."""
    paper.signal_bar(settings, alpha=ALPHA, dataset=DATASET, profile=name or "binance_spot")


def run_paper_gate(settings: Settings, name: str | None) -> None:
    paper_gate.ready(settings, ALPHA, DATASET, {}, None, 500, None, profile_of(settings, name))


def run_fit(settings: Settings, name: str | None) -> None:
    """A strategy fit reads its panel with ``strategies.panel.load`` and runs each candidate."""
    profile = profile_of(settings, name or "binance_spot")
    bars = strategies_panel.load(settings, DATASET, None, None, profile)
    fingerprint = data_service.dataset_info(settings, DATASET)["fingerprint"]
    config = _core.BacktestConfig.from_dict({})
    risk = _core.RiskConfig.from_dict({})
    setup = members.Setup(settings, DATASET, fingerprint, bars, profile, config, risk)
    members.run(setup, version(settings, name).sources[0], 0)


def run_decide(settings: Settings, name: str | None) -> None:
    """A version's decisions (``vth live run`` of an account with a version) and its backtest
    bar by bar."""
    run = version(settings, name)
    decide.signal_version(settings, run, cash=10_000.0, holdings={})
    decide.targets_by_bar(settings, run)


def run_version_start(settings: Settings, name: str | None) -> None:
    """The paper start of a version checks every member on the feed's dataset."""
    version(settings, name).ready(settings, DATASET)


def run_check(settings: Settings, name: str | None) -> None:
    check_service.check_alpha(settings, request(name))


IN_PROCESS = {
    "backtest": run_backtest,
    "compare": run_compare,
    "optimize": run_optimize,
    "paper session": run_paper_session,
    "signal": run_signal,
    "strategy fit": run_fit,
    "decide": run_decide,
}
CHECKED = {
    "backtest": run_backtest,
    "paper gate": run_paper_gate,
    "strategy fit": run_fit,
    "version paper start": run_version_start,
    "check": run_check,
}


@pytest.mark.parametrize("name", [PLUS7, None, "binance_spot"])
@pytest.mark.parametrize("site", sorted(IN_PROCESS))
def test_the_alpha_sees_the_session_of_the_profile_day(
    settings: Settings, seen: list[dict[str, Any]], site: str, name: str | None
) -> None:
    IN_PROCESS[site](settings, name)

    assert seen, f"{site} evaluated no alpha"
    offset = OFFSETS[name]
    for one in seen:
        assert one["offset"] == offset
        assert one["bytes"] == (b"VTPANEL2" if offset else b"VTPANEL1")
        assert one["weights"] == flags(one["ns"], one["symbols"], offset)
    starts = {
        (end // HOUR) % 24
        for one in seen
        for i, (end, flag) in enumerate(zip(one["ns"], one["weights"], strict=True))
        if flag and i > 0 and one["symbols"][i - 1] == one["symbols"][i]
    }
    assert starts == ({17} if offset else {0})


@pytest.mark.parametrize("name", [PLUS7, None])
@pytest.mark.parametrize("site", sorted(CHECKED))
def test_the_look_ahead_check_sees_the_session_of_the_profile_day(
    settings: Settings, checked: list[list[Any]], site: str, name: str | None
) -> None:
    """The check evaluates the alpha in child processes, which get the panel as bytes."""
    CHECKED[site](settings, name)

    ns, symbols = dataset_rows(settings)
    assert checked, f"{site} ran no check"
    for weights in checked:
        assert [float(v) for v in weights] == flags(ns, symbols, OFFSETS[name])


@pytest.mark.parametrize("name", [PLUS7, None])
def test_a_book_leg_runs_on_the_day_of_its_profile(
    settings: Settings, seen: list[dict[str, Any]], name: str | None
) -> None:
    """A book takes daily bars, one per day, so every bar starts a session on either day; the
    leg's panel carries its profile's day all the same."""
    data_service.generate_sample(settings, "daily", symbols=2, bars_per_symbol=30, interval="1d")
    book = {
        "name": "flag_book",
        "currency": "USDT",
        "initial_cash": 10_000.0,
        "interval": "1d",
        "start": "2024-01-02",
        "end": "2024-01-29",
        "legs": [
            {
                "id": "flag",
                "profile": name or "binance_spot",
                "dataset": "daily",
                "alpha": ALPHA,
                "weight": 1.0,
            }
        ],
    }

    stored(settings, lambda store: book_run.run_book(settings, store, book, save=False))

    assert seen
    for one in seen:
        assert one["offset"] == OFFSETS[name]
        assert one["bytes"] == (b"VTPANEL2" if name else b"VTPANEL1")
        assert one["weights"] == flags(one["ns"], one["symbols"], OFFSETS[name])


def test_a_profile_gives_the_offset_of_its_zone_and_none_keeps_the_panel(
    settings: Settings,
) -> None:
    panel = data_service.load_panel(settings, DATASET)
    plus7 = profile_of(settings, PLUS7)
    new_york = {**plus7.to_dict(), "timezone": "America/New_York"}

    assert _core._profile_day_offset_ns(plus7) == 7 * HOUR
    assert _core._profile_day_offset_ns(new_york) == -5 * HOUR
    assert _core._profile_day_offset_ns(profile_of(settings, "binance_spot")) == 0
    assert session_day.on_profile_day(panel, None) is panel
    assert session_day.on_profile_day(panel, profile_of(settings, "binance_spot")) is panel
    moved = session_day.on_profile_day(panel, plus7)
    assert moved._day_offset_ns == 7 * HOUR
    assert panel._day_offset_ns == 0
    assert session_day.on_profile_day(moved, plus7) is moved
    assert moved.slice_time(None, moved.end)._day_offset_ns == 7 * HOUR
    assert moved.last_n_bars(3)._day_offset_ns == 7 * HOUR


def test_the_check_reads_the_profile_its_request_names(settings: Settings) -> None:
    keep: dict[str, Any] = {}
    check_service.run_check(settings, request(PLUS7), keep=keep)

    ns, symbols = dataset_rows(settings)
    assert [float(v) for v in keep["weights"]] == flags(ns, symbols, 7 * HOUR)


def test_an_alpha_cannot_move_its_own_day(settings: Settings) -> None:
    panel = data_service.load_panel(settings, DATASET)

    with _core._alpha_eval(), pytest.raises(BannedMethodError, match="_with_day_offset"):
        panel._with_day_offset(7 * HOUR)


def test_a_bar_that_ends_at_the_profile_midnight_starts_the_new_session(
    settings: Settings,
) -> None:
    panel = data_service.load_panel(settings, DATASET, profile=profile_of(settings, PLUS7))
    ns = list(_core._datetime_ns(panel))
    start = vector_trading.ta.session_start(panel["close"]).to_list()

    at = [i for i, end in enumerate(ns) if (end + 7 * HOUR) % DAY == 0]
    assert at
    assert all(start[i] for i in at)
    assert not any(start[i + 1] for i in at if i + 1 < len(ns) and ns[i + 1] > ns[i])
