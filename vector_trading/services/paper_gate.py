"""The refusals of a paper start for an alpha (Spec 15 section 9).

Before a session opens its state file, the alpha runs the look-ahead check of ``vth check`` on the
feed's dataset: it must pass the prefix test, and its lookback must be known, measured or
declared (an unbounded alpha declares ``lookback=``). The bars that lookback needs must be in the
dataset and fit in the session's buffer.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vector_trading.errors import ConfigError, LookaheadBiasError
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings


def lookback_of(report: check_service.CheckReport) -> int | None:
    """The bars of history the alpha needs (Spec 06 section 4.2): the larger of its measured and
    its declared lookback. With no measured one (an unbounded alpha, or a panel too short to
    measure) it is the declared one, unless the check found that one too small. ``None`` when
    no lookback is known."""
    declared = report.lookback_declared
    if report.lookback_measured is not None:
        return max(int(report.lookback_measured), int(declared or 0))
    if declared is None or report.lookback_status == "DECLARED_TOO_SMALL":
        return None
    return int(declared)


def ready(
    settings: Settings,
    alpha: str,
    dataset: str,
    params: Mapping[str, Any] | None,
    symbols: list[str] | None,
    buffer_bars: int,
    cancel: Any = None,
    profile: Any = None,
) -> int:
    """Run the check of ``alpha`` on ``dataset``, on the trading day of the session's
    ``profile``, and refuse the start when it fails. Returns the bars the session needs before
    it decides: the lookback and two more."""
    request: dict[str, Any] = {"alpha": alpha, "dataset": dataset, "params": dict(params or {})}
    if symbols:
        request["range"] = {"symbols": list(symbols)}
    panel, _ = window_service.load_window(settings, dataset, request, profile)
    fingerprint = data_service.dataset_info(settings, dataset)["fingerprint"]
    with check_service.loaded_window(panel, fingerprint):
        report = check_service.run_check(settings, request, cancel)
    if report.prefix_status == "FAIL":
        raise LookaheadBiasError(f"paper start refuses {report.alpha}: {report.message}")
    if report.prefix_status != "PASS":
        raise ConfigError(
            f"paper start refuses {report.alpha}: it does not pass the prefix test on "
            f"'{dataset}' ({report.prefix_status}). Give the feed more history."
        )
    lookback = lookback_of(report)
    if lookback is None:
        hint = ""
        if report.lookback_status == "SKIP":
            hint = " Declare lookback= on the alpha, or give the feed more history."
        raise ConfigError(
            f"paper start refuses {report.alpha}: its lookback is not known. {report.message}{hint}"
        )
    needed = lookback + 2
    bars = len(set(panel["datetime"].to_list()))
    if needed > bars:
        raise ConfigError(
            f"{report.alpha} needs {needed} bars of history and '{dataset}' has {bars}."
        )
    if needed > buffer_bars:
        raise ConfigError(f"{report.alpha} needs {needed} bars: raise --buffer-bars.")
    return needed
