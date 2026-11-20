"""Bar sizes of the services layer (Spec 27 section 6a): minutes and days only.

A bar size is ``<n>m`` or ``1d``. Hours are written as minutes (``60m``, ``120m``, ``240m``). The
OHLCV store holds exactly two datasets, ``1m`` and ``1d``; every other size is resampled from them.
"""

from __future__ import annotations

from vector_trading.errors import ConfigError

#: Every bar size a panel, a recipe or a download can name, in seconds.
INTERVAL_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "60m": 3600,
    "120m": 7200,
    "240m": 14400,
    "1d": 86400,
}

#: The two bar sizes the OHLCV store keeps: one dataset each.
STORED: tuple[str, ...] = ("1m", "1d")

_HOURS = {"1h": "60m", "2h": "120m", "4h": "240m"}


def seconds(interval: str) -> int:
    """The length of a bar size, or a ``ConfigError`` that says which names exist."""
    try:
        return INTERVAL_SECONDS[interval]
    except (KeyError, TypeError):
        hint = f" Write {_HOURS[interval]} instead." if interval in _HOURS else ""
        raise ConfigError(
            f"bar size '{interval}' is unknown. Use one of {', '.join(INTERVAL_SECONDS)}.{hint}"
        ) from None


def label(length: int) -> str:
    """The name of a bar length in seconds (``3600`` gives ``60m``), or ``<n>s`` for an odd one."""
    for name, size in INTERVAL_SECONDS.items():
        if size == length:
            return name
    return f"{length}s"
