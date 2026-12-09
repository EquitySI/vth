"""The data recipe of an alpha: which bars its ``df`` is built from (Spec 27 section 6a).

An alpha may declare ``data={...}`` in ``@register_alpha``. The recipe is plain data (no code runs
and nothing is read here); the application builds ``df`` from the OHLCV store when the alpha is
run without a chosen dataset. Keys:

``instruments``   panel names to read, for example ``["VN30F1M", "VN30", "kPEPE.PERP"]``; a name
                  keeps its case, and one without capitals or ``:`` is a ticker read in capitals
``interval``      the panel's bar size: ``1m 5m 15m 30m 60m 120m 240m 1d``
``read_at``       instrument to the stored bar size to read it at (finer data is resampled up)
``align_to``      the instrument whose bar ends are the clock; the others are stamped on it
``tolerance_hours``  the oldest a stamped bar may be
``start``, ``end``   the period, ``YYYY-MM-DD``

Or, in place of ``instruments`` and never beside it, a ``universe`` (Spec 27 section 15.7): the
alpha picks its symbols by filtering over the symbol lists of several broker markets at one bar
size. ``bar`` is ``1m`` or ``1d``; ``markets`` are broker market ids; ``filter`` has ``search``,
``categories``, ``top`` and ``min_value``; ``include`` and ``exclude`` are instrument keys
``<market>:<symbol>``. Only the shape is checked here; the markets are checked by
``services.universe``.
"""

from __future__ import annotations

import math
import re
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.intervals import INTERVAL_SECONDS

INTERVALS = INTERVAL_SECONDS
KEYS = (
    "instruments",
    "universe",
    "interval",
    "read_at",
    "align_to",
    "tolerance_hours",
    "start",
    "end",
)
#: The bar sizes of a universe: the sizes a broker market's datasets have (Spec 27 section 15.2).
UNIVERSE_BARS = ("1m", "1d")
UNIVERSE_KEYS = ("bar", "markets", "filter", "include", "exclude")
FILTER_KEYS = ("search", "categories", "top", "min_value")
#: An instrument key ``<market>:<symbol>``.
KEY_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}:[A-Z0-9][A-Z0-9_.-]{0,63}")
MARKET_RE = re.compile(r"[a-z0-9][a-z0-9_]{0,63}")


def _name(text: str) -> str:
    """An instrument name as written (``kPEPE.PERP``, a ``<network>:<pool>`` id such as
    ``eth:0x88e6...``), or, when it has no capital letter and no ``:``, the ticker it names in
    capitals (``btcusdt`` is ``BTCUSDT``)."""
    name = text.strip()
    if ":" in name or any(c.isupper() for c in name):
        return name
    return name.upper()


def _spelled_as(text: str, instruments: list[str]) -> str | None:
    """The instrument ``text`` names: the same name, else the same name in another case."""
    name = _name(text)
    if name in instruments:
        return name
    folded = name.upper()
    return next((i for i in instruments if i.upper() == folded), None)


def _strings(value: Any, what: str, pattern: re.Pattern[str] | None, hint: str) -> list[str]:
    """``value`` as a list of distinct strings in order, each one of ``pattern``."""
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"data['universe']['{what}'] must be a list of text. {hint}")
    bad = next((v for v in value if pattern is not None and not pattern.fullmatch(v)), None)
    if bad is not None:
        raise ConfigError(f"data['universe']['{what}'] has {bad!r}. {hint}")
    return list(dict.fromkeys(value))


def _number(value: Any, what: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"data['universe']['filter']['{what}'] must be a number or null.")
    if not math.isfinite(value) or value < 0:
        raise ConfigError(f"data['universe']['filter']['{what}'] must be 0 or more, or null.")
    return value


def _filter(raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("data['universe']['filter'] must be a dict.")
    unknown = sorted(set(raw) - set(FILTER_KEYS))
    if unknown:
        raise ConfigError(
            f"data['universe']['filter'] has unknown key(s) {', '.join(map(str, unknown))}. "
            f"Use: {', '.join(FILTER_KEYS)}."
        )
    search = raw.get("search", "")
    if not isinstance(search, str):
        raise ConfigError("data['universe']['filter']['search'] must be text.")
    categories = raw.get("categories", [])
    if not isinstance(categories, (list, tuple)) or not all(isinstance(c, str) for c in categories):
        raise ConfigError("data['universe']['filter']['categories'] must be a list of text.")
    top = raw.get("top")
    if top is not None and (isinstance(top, bool) or not isinstance(top, int) or top < 1):
        raise ConfigError(
            "data['universe']['filter']['top'] must be a whole number of 1 or more, or null."
        )
    return {
        "search": search.strip(),
        "categories": list(dict.fromkeys(categories)),
        "top": top,
        "min_value": _number(raw.get("min_value"), "min_value"),
    }


def _universe(raw: Any) -> dict[str, Any]:
    """The universe in full: every key present, repeats dropped."""
    if not isinstance(raw, dict):
        raise ConfigError("data['universe'] must be a dict with bar, markets and a filter.")
    unknown = sorted(set(raw) - set(UNIVERSE_KEYS))
    if unknown:
        raise ConfigError(
            f"data['universe'] has unknown key(s) {', '.join(map(str, unknown))}. "
            f"Use: {', '.join(UNIVERSE_KEYS)}."
        )
    bar = raw.get("bar")
    if bar not in UNIVERSE_BARS:
        raise ConfigError(f"data['universe']['bar'] must be one of {', '.join(UNIVERSE_BARS)}.")
    market_ids = _strings(
        raw.get("markets"), "markets", MARKET_RE, "Give broker market ids such as 'binance_spot'."
    )
    if not market_ids:
        raise ConfigError("data['universe']['markets'] must name at least one broker market.")
    hint = "Write an instrument key as <market>:<symbol>, such as 'binance_spot:BTCUSDT'."
    return {
        "bar": bar,
        "markets": market_ids,
        "filter": _filter(raw.get("filter")),
        "include": _strings(raw.get("include", []), "include", KEY_RE, hint),
        "exclude": _strings(raw.get("exclude", []), "exclude", KEY_RE, hint),
    }


def validate(data: Any) -> dict[str, Any]:
    """The recipe in its canonical form, or a ``ConfigError`` that says what to fix."""
    if not isinstance(data, dict):
        raise ConfigError(
            "data= must be a dict such as {'instruments': ['VN30F1M'], 'interval': '1d'}."
        )
    unknown = sorted(set(data) - set(KEYS))
    if unknown:
        raise ConfigError(f"data= has unknown key(s) {', '.join(unknown)}. Use: {', '.join(KEYS)}.")
    if "universe" in data:
        if "instruments" in data:
            raise ConfigError("data= holds instruments or a universe, never both.")
        extra = [key for key in data if key != "universe"]
        if extra:
            raise ConfigError(
                f"data= with a universe takes no other key; remove {', '.join(extra)}. "
                "The universe has its own bar size."
            )
        return {"universe": _universe(data["universe"])}
    names = data.get("instruments")
    if (
        not isinstance(names, (list, tuple))
        or not names
        or not all(isinstance(n, str) for n in names)
    ):
        raise ConfigError("data['instruments'] must be a non-empty list of instrument names.")
    out: dict[str, Any] = {"instruments": list(dict.fromkeys(_name(n) for n in names))}
    interval = data.get("interval")
    if interval is not None:
        if interval not in INTERVALS:
            raise ConfigError(
                f"data['interval'] '{interval}' is unknown. Use one of {', '.join(INTERVALS)}."
            )
        out["interval"] = interval
    read_at = data.get("read_at")
    if read_at:
        if not isinstance(read_at, dict):
            raise ConfigError("data['read_at'] must map an instrument to a bar size.")
        fixed: dict[str, Any] = {}
        for key, size in read_at.items():
            name = str(key).strip()
            spelled = _spelled_as(name, out["instruments"])
            if spelled is None:
                raise ConfigError(f"data['read_at'] names {name}, which is not in the instruments.")
            if size not in INTERVALS:
                raise ConfigError(
                    f"data['read_at'] {name}: '{size}' is unknown. "
                    f"Use one of {', '.join(INTERVALS)}."
                )
            fixed[spelled] = size
        out["read_at"] = fixed
    clock = data.get("align_to")
    if clock:
        name = str(clock).strip()
        spelled = _spelled_as(name, out["instruments"])
        if spelled is None:
            raise ConfigError(f"data['align_to'] {name} is not in the instruments.")
        out["align_to"] = spelled
    tolerance = data.get("tolerance_hours")
    if tolerance is not None:
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or tolerance <= 0:
            raise ConfigError("data['tolerance_hours'] must be a positive number.")
        out["tolerance_hours"] = float(tolerance)
    for key in ("start", "end"):
        if data.get(key):
            out[key] = str(data[key])
    return out
