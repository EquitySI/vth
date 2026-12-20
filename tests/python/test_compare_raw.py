"""``compare()``: the raw variant ignores every protective field of the user's config (Spec 09).

Spec 09 section 7: the raw variant keeps only ``position_mode`` and ``max_gross_leverage`` from
the user's ``RiskConfig``. The data is the made-up ``tests/golden/backtest_stops`` panel, on
which every protective field changes the managed result.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.services import backtest as backtest_service
from vector_trading.services import compare as compare_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

pytestmark = pytest.mark.integration

SCENARIO = Path(__file__).resolve().parents[1] / "golden" / "backtest_stops"
DATASET = "compare_stops"

ALPHA_SOURCE = """
from vector_trading import register_alpha


@register_alpha(name="golden_weight")
def golden_weight(df):
    return df["weight"] * 1.0
"""

#: One value per protective field of ``RiskConfig`` (every key but the mandate), each of which
#: changes the managed backtest of this panel on its own or with the stop it modifies.
PROTECTIVE: dict[str, dict[str, Any]] = {
    "max_asset_weight": {"max_asset_weight": 0.5},
    "max_sector_weight": {"max_sector_weight": 0.5},
    "stop_loss_pct": {"stop_loss_pct": 0.02},
    "take_profit_pct": {"take_profit_pct": 0.01},
    "trailing_stop_pct": {"trailing_stop_pct": 0.02},
    "atr_stop_mult": {"atr_stop_mult": 0.5, "atr_stop_period": 2},
    "atr_stop_period": {"atr_stop_mult": 0.5, "atr_stop_period": 2},
    "max_holding_bars": {"max_holding_bars": 2},
    "stop_cooldown_bars": {"stop_loss_pct": 0.05, "stop_cooldown_bars": 5},
    "stop_execution": {"stop_loss_pct": 0.05, "stop_execution": "NEXT_BAR"},
    "max_portfolio_dd_pct": {"max_portfolio_dd_pct": 0.05},
    "daily_loss_limit_pct": {"daily_loss_limit_pct": 0.05},
}
SECTORS = {"S": "one"}
#: A mandate whose two fields both differ from their defaults, so losing either one shows.
MANDATE: dict[str, Any] = {"position_mode": "LONG_ONLY", "max_gross_leverage": 0.5}


def setup_value(key: str, text: str) -> Any:
    if key == "trading_sessions":
        return [text]
    if text in ("true", "false"):
        return text == "true"
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def profile_and_config() -> tuple[dict[str, Any], dict[str, Any]]:
    profile: dict[str, Any] = {}
    config: dict[str, Any] = {}
    with (SCENARIO / "setup.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            target = {"profile": profile, "config": config}.get(row["section"])
            if target is not None:
                target[row["key"]] = setup_value(row["key"], row["value"])
    return profile, config


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    settings = Settings(
        home=tmp_path,
        data_dir=tmp_path / "data",
        alphas_dir=tmp_path / "alphas",
        profiles_dir=tmp_path / "profiles",
        db_path=tmp_path / "data" / "vt.sqlite",
        max_jobs=1,
        max_upload_mb=10,
    ).ensure()
    shutil.copy(SCENARIO / "panel.csv", settings.data_dir / f"{DATASET}.csv")
    profile, _ = profile_and_config()
    (settings.profiles_dir / f"{profile['market_id']}.yaml").write_text(yaml.safe_dump(profile))
    return settings


def request(risk: dict[str, Any]) -> dict[str, Any]:
    profile, config = profile_and_config()
    return {
        "alpha": "golden_weight",
        "source": ALPHA_SOURCE,
        "dataset": DATASET,
        "profile": profile["market_id"],
        "config": config,
        "risk": risk,
        "sectors": SECTORS,
    }


def variants(settings: Settings, risk: dict[str, Any]) -> dict[str, str]:
    """Raw and managed variants of ``compare``, each as canonical JSON."""
    out = compare_service.compare_backtest(settings, request(risk), benchmark="none")
    assert sorted(out["variants"]) == ["managed", "raw"]
    return {name: json.dumps(v, sort_keys=True) for name, v in out["variants"].items()}


def plain(settings: Settings, risk: dict[str, Any]) -> dict[str, Any]:
    """Metrics of a plain backtest with ``risk``, outside ``compare``."""
    store = Store(settings.db_path)
    body = {**request(risk), "save": False}
    metrics: dict[str, Any] = backtest_service.run_backtest(settings, store, body)["metrics"]
    return metrics


def test_the_protective_fields_are_every_key_but_the_mandate() -> None:
    keys = set(_core.RiskConfig().to_dict())
    assert keys - set(compare_service.MANDATE) == set(PROTECTIVE)


@pytest.mark.parametrize("field", sorted(PROTECTIVE))
def test_the_raw_variant_ignores_a_protective_field(settings: Settings, field: str) -> None:
    baseline = variants(settings, {})
    with_field = variants(settings, PROTECTIVE[field])
    assert with_field["raw"] == baseline["raw"], field
    assert with_field["managed"] != baseline["managed"], f"{field} changes nothing here"


def test_the_raw_variant_ignores_all_protective_fields_at_once(settings: Settings) -> None:
    everything: dict[str, Any] = {}
    for values in PROTECTIVE.values():
        everything.update(values)
    baseline = variants(settings, {})
    together = variants(settings, everything)
    assert together["raw"] == baseline["raw"]
    assert together["managed"] != baseline["managed"]
    assert json.loads(baseline["raw"])["metrics"] == plain(settings, {})


def test_the_raw_variant_keeps_the_mandate(settings: Settings) -> None:
    baseline = variants(settings, {})
    kept = variants(settings, {**MANDATE, "stop_loss_pct": 0.02})
    assert kept["raw"] != baseline["raw"]
    assert json.loads(kept["raw"])["metrics"] == plain(settings, MANDATE)


def test_the_engine_gets_the_mandate_alone_for_the_raw_variant(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The results alone can hide a change of the raw config: a leaked ``atr_stop_mult`` takes
    the default period of 14, which this panel never fills, and ``LONG_ONLY`` changes nothing on
    a long-only profile. So the ``RiskConfig`` of each simulation is compared too."""
    risk = dict(MANDATE)
    for values in PROTECTIVE.values():
        risk.update(values)
    handed: list[dict[str, Any]] = []
    simulate = _core.simulate

    def keep(*args: Any, **kwargs: Any) -> Any:
        handed.append(kwargs["risk"].to_dict())
        return simulate(*args, **kwargs)

    monkeypatch.setattr(_core, "simulate", keep)
    variants(settings, risk)
    raw, managed = (_core.RiskConfig.from_dict(c).to_dict() for c in (MANDATE, risk))
    default = _core.RiskConfig().to_dict()
    assert all(managed[k] != default[k] for k in risk), "a lost or leaked field must show"
    assert handed == [raw, managed]


# -- a callable alpha in the Python API (Spec 10 section 2) ---------------------------------------


@pytest.fixture
def api_home(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """``settings`` as the ``VT_HOME`` of the Python API."""
    import os

    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(settings.home))
    return settings


def stored(settings: Settings) -> list[Path]:
    """Every file of the home but the data cache's status file of this process."""
    found = settings.home.rglob("*")
    return sorted(p for p in found if p.is_file() and ".cache" not in p.parts)


def golden_weight(df: Any) -> Any:
    return df["weight"] * 1.0


def test_compare_runs_a_callable_unchecked_and_stores_nothing(api_home: Settings) -> None:
    import vector_trading as vt
    from vector_trading.services import data as data_service

    df = data_service.load_panel(api_home, DATASET)
    profile, config = profile_and_config()
    risk = {**MANDATE, **PROTECTIVE["stop_loss_pct"]}
    files = stored(api_home)
    found = vt.compare(
        df,
        golden_weight,
        benchmark="none",
        profile=api_home.profiles_dir / f"{profile['market_id']}.yaml",
        config=config,
        risk=risk,
    )
    assert stored(api_home) == files
    assert found.benchmark is None
    service = compare_service.compare_backtest(
        api_home, {**request(risk), "sectors": None}, benchmark="none"
    )
    assert found.raw.metrics == service["variants"]["raw"]["metrics"]
    assert found.managed.metrics == service["variants"]["managed"]["metrics"]


def test_compare_refuses_a_callable_with_the_check_on(api_home: Settings) -> None:
    import vector_trading as vt
    from vector_trading.errors import ConfigError
    from vector_trading.services import data as data_service

    df = data_service.load_panel(api_home, DATASET)
    with pytest.raises(ConfigError, match=r"check=False"):
        vt.compare(df, golden_weight, benchmark="none")
