"""The trading day of a run's panel: the day of the run's profile (``ta.session_start``).

A panel starts on the UTC day. :func:`on_profile_day` is the one place a service moves it to
the day of the run's profile; the offset is the core's rule (``_core._profile_day_offset_ns``),
so a run with no profile, or with a profile in UTC, keeps its panel as it is.
"""

from __future__ import annotations

from typing import Any

from vector_trading import _core


def on_profile_day(panel: Any, profile: Any) -> Any:
    """``panel`` on the trading day of ``profile`` (a ``MarketProfile`` or a dict of its
    fields): ``panel`` itself when ``profile`` is ``None`` or its day is the panel's already,
    otherwise a new panel whose ``ta.session_start`` begins at the profile's midnight."""
    if profile is None:
        return panel
    offset = _core._profile_day_offset_ns(profile)
    if offset == panel._day_offset_ns:
        return panel
    return panel._with_day_offset(offset)
