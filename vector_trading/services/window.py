"""The trading period of a run request (Spec 10 section 3).

``range.from`` acts like ``BacktestConfig.start``: the panel keeps every earlier bar, so the
alpha's indicators are warm when the account starts trading. ``range.to`` cuts the panel, so no
bar after it reaches the alpha.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from vector_trading.services import data as data_service
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings


def _iso_utc(value: Any) -> str:
    """``value`` as ``YYYY-MM-DDTHH:MM:SSZ``; a time without a zone is UTC. Text that is not ISO
    is kept, so the config check names it."""
    text = str(value)
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def trading_config(request: dict[str, Any]) -> dict[str, Any]:
    """The request's backtest config with ``range.from`` as its ``start``, unless the config
    already sets one."""
    config = dict(request.get("config") or {})
    start = (request.get("range") or {}).get("from")
    if start is not None and config.get("start") is None:
        config["start"] = _iso_utc(start)
    return config


def load_window(
    settings: Settings, dataset_id: str, request: dict[str, Any], profile: Any = None
) -> tuple[Any, dict[str, Any]]:
    """The panel up to ``range.to`` (every earlier bar kept), with the bar interval ``interval``
    when the request gives one, and the config of :func:`trading_config`. The panel is on the
    trading day of ``profile``, or of the profile the request names when ``profile`` is
    ``None``; with neither it is on the UTC day."""
    window = request.get("range") or {}
    if profile is None and request.get("profile"):
        profile = profile_service.get_profile(
            settings, str(request["profile"]), kinds=profile_service.KINDS
        )
    df = data_service.load_panel(
        settings,
        dataset_id,
        window.get("symbols"),
        None,
        window.get("to"),
        request.get("interval"),
        profile,
    )
    return df, trading_config(request)
