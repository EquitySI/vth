"""Market profiles engine parameterizing market microstructures, settlement rules, and custom profile validation."""

import os
import re
import json
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict, Any, Union
import yaml


class ProfileValidationError(ValueError):
    """Raised when a custom market profile violates the required setup schema."""

    pass


@dataclass(frozen=True)
class MarketProfile:
    market_id: str  # Unique identifier (e.g. "VN_STOCK_HSX")
    allow_short: bool  # Can the account hold negative shares?
    settlement_days: float  # Delay before purchased shares can be sold (T+2.5, T+1, T+0)
    board_lot: int  # Order rounding unit (e.g. 100 shares in VN, 1 in US)
    price_band_pct: Optional[float]  # Price ceiling/floor band (+/- 7% HSX, +/- 10% HNX)
    tax_on_sell_bps: float  # Withholding transaction tax on sales (e.g. 10 bps for VN)
    maker_fee_bps: float  # Exchange/broker commission for passive limit orders
    taker_fee_bps: float  # Exchange/broker commission for aggressive market orders
    initial_margin_pct: float = 1.0  # Margin requirement (1.0 for cash equity, 0.17 for VN30F)
    trading_sessions: List[str] = field(default_factory=lambda: ["09:00-11:30", "13:00-14:45"])
    position_mode: str = (
        "long_short"  # "long_only", "short_only", "long_short", "long_short_balanced"
    )
    source: str = "built-in"  # "built-in" or path to custom profile file

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# Built-in Profiles
VN_STOCK_HSX = MarketProfile(
    market_id="VN_STOCK_HSX",
    allow_short=False,
    settlement_days=2.5,
    board_lot=100,
    price_band_pct=0.07,
    tax_on_sell_bps=10.0,
    maker_fee_bps=15.0,
    taker_fee_bps=15.0,
    initial_margin_pct=1.0,
    trading_sessions=["09:00-11:30", "13:00-14:45"],
    position_mode="long_only",
    source="built-in",
)

VN_FUTURES_VN30 = MarketProfile(
    market_id="VN_FUTURES_VN30",
    allow_short=True,
    settlement_days=0.0,
    board_lot=1,
    price_band_pct=0.07,
    tax_on_sell_bps=0.0,
    maker_fee_bps=5.0,
    taker_fee_bps=5.0,
    initial_margin_pct=0.17,
    trading_sessions=["08:45-11:30", "13:00-14:45"],
    position_mode="long_short",
    source="built-in",
)

CRYPTO_PERP = MarketProfile(
    market_id="CRYPTO_PERP",
    allow_short=True,
    settlement_days=0.0,
    board_lot=1,
    price_band_pct=None,
    tax_on_sell_bps=0.0,
    maker_fee_bps=2.0,
    taker_fee_bps=5.0,
    initial_margin_pct=0.05,
    trading_sessions=["00:00-24:00"],
    position_mode="long_short",
    source="built-in",
)

US_EQUITY = MarketProfile(
    market_id="US_EQUITY",
    allow_short=True,
    settlement_days=1.0,
    board_lot=1,
    price_band_pct=None,
    tax_on_sell_bps=0.0,
    maker_fee_bps=0.0,
    taker_fee_bps=1.0,
    initial_margin_pct=0.5,
    trading_sessions=["09:30-16:00"],
    position_mode="long_short",
    source="built-in",
)

PROFILES: Dict[str, MarketProfile] = {
    "vn_stock_hsx": VN_STOCK_HSX,
    "VN_STOCK_HSX": VN_STOCK_HSX,
    "vn_futures_vn30": VN_FUTURES_VN30,
    "VN_FUTURES_VN30": VN_FUTURES_VN30,
    "crypto_perp": CRYPTO_PERP,
    "CRYPTO_PERP": CRYPTO_PERP,
    "us_equity": US_EQUITY,
    "US_EQUITY": US_EQUITY,
}


def validate_profile_dict(data: Dict[str, Any], source: str = "custom") -> MarketProfile:
    """Validate a custom profile dictionary against strict schema rules.

    Raises:
        ProfileValidationError: If any required field is missing, invalid type, or out of bounds.
    """
    if not isinstance(data, dict):
        raise ProfileValidationError(
            f"Profile configuration must be a dictionary/mapping, got {type(data)}."
        )

    errors: List[str] = []

    # 1. market_id
    market_id = data.get("market_id")
    if not market_id or not isinstance(market_id, str):
        errors.append("Field 'market_id' is required and must be a non-empty string.")
    elif not re.match(r"^[A-Za-z0-9_-]+$", market_id):
        errors.append(
            f"Field 'market_id' ('{market_id}') must contain only alphanumeric characters, underscores, or hyphens."
        )

    # 2. allow_short
    allow_short = data.get("allow_short")
    if allow_short is None or not isinstance(allow_short, bool):
        errors.append("Field 'allow_short' is required and must be a boolean (true/false).")

    # 3. settlement_days
    settlement_days = data.get("settlement_days")
    if settlement_days is None or not isinstance(settlement_days, (int, float)):
        errors.append("Field 'settlement_days' is required and must be a numeric value >= 0.0.")
    elif settlement_days < 0.0:
        errors.append(f"Field 'settlement_days' must be >= 0.0, got {settlement_days}.")

    # 4. board_lot
    board_lot = data.get("board_lot")
    if board_lot is None or not isinstance(board_lot, int):
        errors.append("Field 'board_lot' is required and must be an integer >= 1.")
    elif board_lot < 1:
        errors.append(f"Field 'board_lot' must be >= 1, got {board_lot}.")

    # 5. price_band_pct
    price_band_pct = data.get("price_band_pct")
    if price_band_pct is not None:
        if not isinstance(price_band_pct, (int, float)):
            errors.append(
                "Field 'price_band_pct' must be null or a numeric percentage between 0.01 and 1.0."
            )
        elif not (0.01 <= float(price_band_pct) <= 1.0):
            errors.append(
                f"Field 'price_band_pct' must be in range [0.01, 1.0] (e.g. 0.07 for 7%), got {price_band_pct}."
            )

    # 6. tax_on_sell_bps
    tax_on_sell_bps = data.get("tax_on_sell_bps")
    if tax_on_sell_bps is None or not isinstance(tax_on_sell_bps, (int, float)):
        errors.append("Field 'tax_on_sell_bps' is required and must be a numeric value >= 0.0.")
    elif tax_on_sell_bps < 0.0:
        errors.append(f"Field 'tax_on_sell_bps' must be >= 0.0, got {tax_on_sell_bps}.")

    # 7. maker_fee_bps & taker_fee_bps
    maker_fee_bps = data.get("maker_fee_bps", 0.0)
    taker_fee_bps = data.get("taker_fee_bps")
    if taker_fee_bps is None or not isinstance(taker_fee_bps, (int, float)):
        errors.append("Field 'taker_fee_bps' is required and must be a numeric value >= 0.0.")
    elif taker_fee_bps < 0.0:
        errors.append(f"Field 'taker_fee_bps' must be >= 0.0, got {taker_fee_bps}.")

    if not isinstance(maker_fee_bps, (int, float)) or maker_fee_bps < 0.0:
        errors.append(f"Field 'maker_fee_bps' must be numeric >= 0.0, got {maker_fee_bps}.")

    # 8. initial_margin_pct
    initial_margin_pct = data.get("initial_margin_pct", 1.0)
    if not isinstance(initial_margin_pct, (int, float)) or not (
        0.0 < float(initial_margin_pct) <= 1.0
    ):
        errors.append(
            f"Field 'initial_margin_pct' must be in range (0.0, 1.0] (e.g. 1.0 for 100% cash, 0.17 for 17% margin), got {initial_margin_pct}."
        )

    # 9. trading_sessions
    trading_sessions = data.get("trading_sessions")
    if (
        trading_sessions is None
        or not isinstance(trading_sessions, list)
        or len(trading_sessions) == 0
    ):
        errors.append(
            "Field 'trading_sessions' is required and must be a non-empty list of session strings (e.g. ['09:00-11:30'])."
        )
    else:
        for s in trading_sessions:
            if not isinstance(s, str) or not re.match(r"^\d{2}:\d{2}-\d{2}:\d{2}$", s):
                errors.append(
                    f"Invalid trading session format: '{s}'. Expected 'HH:MM-HH:MM' (e.g. '09:00-11:30')."
                )

    # 10. position_mode (long_only, short_only, long_short, long_short_balanced)
    position_mode = data.get("position_mode")
    valid_modes = {"long_only", "short_only", "long_short", "long_short_balanced"}
    if position_mode is None:
        position_mode = "long_only" if not allow_short else "long_short"
    elif not isinstance(position_mode, str) or position_mode.lower() not in valid_modes:
        errors.append(
            f"Field 'position_mode' must be one of {sorted(list(valid_modes))}, got '{position_mode}'."
        )
    else:
        position_mode = position_mode.lower()
        if allow_short is False and position_mode != "long_only":
            errors.append(
                f"Market with allow_short=False cannot use position_mode '{position_mode}'. Only 'long_only' is permitted."
            )

    if errors:
        bullet_points = "\n  - " + "\n  - ".join(errors)
        raise ProfileValidationError(f"Custom market profile validation failed:{bullet_points}")

    return MarketProfile(
        market_id=str(market_id),
        allow_short=bool(allow_short),
        settlement_days=float(settlement_days),
        board_lot=int(board_lot),
        price_band_pct=float(price_band_pct) if price_band_pct is not None else None,
        tax_on_sell_bps=float(tax_on_sell_bps),
        maker_fee_bps=float(maker_fee_bps),
        taker_fee_bps=float(taker_fee_bps),
        initial_margin_pct=float(initial_margin_pct),
        trading_sessions=list(trading_sessions),
        position_mode=str(position_mode),
        source=source,
    )


def load_profile_file(path: Union[str, Path]) -> MarketProfile:
    """Load and validate a custom profile from a YAML or JSON file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Profile configuration file not found: {p}")

    with open(p, "r", encoding="utf-8") as f:
        if p.suffix in (".yaml", ".yml"):
            data = yaml.safe_load(f)
        elif p.suffix == ".json":
            data = json.load(f)
        else:
            try:
                data = yaml.safe_load(f)
            except Exception:
                data = json.load(f)

    profile = validate_profile_dict(data, source=str(p.resolve()))
    register_profile(profile)
    return profile


def register_profile(profile: MarketProfile):
    """Register a market profile into the active catalog."""
    PROFILES[profile.market_id] = profile
    PROFILES[profile.market_id.lower()] = profile


def discover_custom_profiles() -> List[MarketProfile]:
    """Scan search paths for custom profile definitions (.yaml/.json)."""
    search_dirs = [
        Path("profiles"),
        Path.home() / ".vector-trading" / "profiles",
    ]
    discovered = []
    for d in search_dirs:
        if not d.exists() or not d.is_dir():
            continue
        for f in d.glob("*.*"):
            if f.suffix in (".yaml", ".yml", ".json"):
                try:
                    prof = load_profile_file(f)
                    discovered.append(prof)
                except Exception:
                    pass
    return discovered


def get_profile(name_or_path: str) -> MarketProfile:
    """Retrieve market profile by identifier, built-in key, or file path.

    If name_or_path points to an existing file, loads and validates it.
    If not in catalog, scans ./profiles/ and ~/.vector-trading/profiles/.
    """
    path_candidate = Path(name_or_path)
    if path_candidate.exists() and path_candidate.is_file():
        return load_profile_file(path_candidate)

    # Check active registered catalog
    if name_or_path in PROFILES:
        return PROFILES[name_or_path]
    if name_or_path.lower() in PROFILES:
        return PROFILES[name_or_path.lower()]

    # Scan discovery directories
    discover_custom_profiles()
    if name_or_path in PROFILES:
        return PROFILES[name_or_path]
    if name_or_path.lower() in PROFILES:
        return PROFILES[name_or_path.lower()]

    valid = sorted(list({p.market_id for p in PROFILES.values()}))
    raise KeyError(
        f"MarketProfile '{name_or_path}' not found. Available profiles: {valid}. "
        f"You can also pass a path to a custom profile YAML file: --profile my_profile.yaml"
    )


def list_profiles() -> List[MarketProfile]:
    """Return all unique registered profiles (built-in and custom)."""
    discover_custom_profiles()
    unique = {}
    for p in PROFILES.values():
        if p.market_id not in unique:
            unique[p.market_id] = p
    return list(unique.values())
