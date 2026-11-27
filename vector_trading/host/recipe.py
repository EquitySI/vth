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
"""

from __future__ import annotations

from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.intervals import INTERVAL_SECONDS

INTERVALS = INTERVAL_SECONDS
KEYS = ("instruments", "interval", "read_at", "align_to", "tolerance_hours", "start", "end")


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
