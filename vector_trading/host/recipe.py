"""The data recipe of an alpha: which bars its ``df`` is built from (Spec 27 section 6a).

An alpha may declare ``data={...}`` in ``@register_alpha``. The recipe is plain data (no code runs
and nothing is read here); the application builds ``df`` from the OHLCV store when the alpha is
run without a chosen dataset. Keys:

``instruments``   panel names to read, for example ``["VN30F1M", "VN30", "BTCUSDT.PERP"]``
``interval``      the panel's bar size: ``1m 5m 15m 30m 1h 4h 1d``
``read_at``       instrument to the stored bar size to read it at (finer data is resampled up)
``align_to``      the instrument whose bar ends are the clock; the others are stamped on it
``tolerance_hours``  the oldest a stamped bar may be
``start``, ``end``   the period, ``YYYY-MM-DD``
"""

from __future__ import annotations

from typing import Any

from vector_trading.errors import ConfigError

INTERVALS: dict[str, int] = {
    "1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400,
}  # fmt: skip
KEYS = ("instruments", "interval", "read_at", "align_to", "tolerance_hours", "start", "end")


def validate(data: Any) -> dict[str, Any]:
    """The recipe in its canonical form, or a ``ConfigError`` that says what to fix."""
    if not isinstance(data, dict):
        raise ConfigError(
            "data= must be a dict such as {'instruments': ['VN30F1M'], 'interval': '1d'}."
        )
    unknown = sorted(set(data) - set(KEYS))
    if unknown:
        raise ConfigError(f"data= has unknown key(s) {', '.join(unknown)}. Use: {', '.join(KEYS)}.")
    names = data.get("instruments")
    if (
        not isinstance(names, (list, tuple))
        or not names
        or not all(isinstance(n, str) for n in names)
    ):
        raise ConfigError("data['instruments'] must be a non-empty list of instrument names.")
    out: dict[str, Any] = {"instruments": list(dict.fromkeys(n.strip().upper() for n in names))}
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
        fixed = {str(k).strip().upper(): v for k, v in read_at.items()}
        for name, size in fixed.items():
            if name not in out["instruments"]:
                raise ConfigError(f"data['read_at'] names {name}, which is not in the instruments.")
            if size not in INTERVALS:
                raise ConfigError(
                    f"data['read_at'] {name}: '{size}' is unknown. "
                    f"Use one of {', '.join(INTERVALS)}."
                )
        out["read_at"] = fixed
    clock = data.get("align_to")
    if clock:
        clock = str(clock).strip().upper()
        if clock not in out["instruments"]:
            raise ConfigError(f"data['align_to'] {clock} is not in the instruments.")
        out["align_to"] = clock
    tolerance = data.get("tolerance_hours")
    if tolerance is not None:
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or tolerance <= 0:
            raise ConfigError("data['tolerance_hours'] must be a positive number.")
        out["tolerance_hours"] = float(tolerance)
    for key in ("start", "end"):
        if data.get(key):
            out[key] = str(data[key])
    return out
