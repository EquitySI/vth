"""The look-ahead pre-check of each walk-forward fold's chosen set (Spec 12 sections 3.2 and 4).

A walk-forward run tests each fold's choice on that fold's test period, with the panel cut at the
period's last bar. Before that test, the prefix pre-check of Spec 06 runs on the same panel and the
same set, so every set a fold chooses is checked where it trades, not only the first combination
and the last fold's choice.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from vector_trading import _core
from vector_trading.errors import CancelledError, LookaheadBiasError
from vector_trading.services import check as check_service
from vector_trading.services.settings import Settings

Progress = Callable[[str, float, str], None]


def precheck_fold(
    settings: Settings,
    request: Mapping[str, Any],
    config: _core.BacktestConfig,
    fingerprint: str,
    fold: Mapping[str, Any],
    panel: Any,
    done: list[dict[str, Any]],
    cancel: Any,
    report: Progress,
) -> None:
    """Pre-check the set ``fold`` chose on ``panel``, its test period's panel, and record it in
    ``done`` with the fold's number. Nothing runs when the check is off or the fold chose no set.

    A :class:`LookaheadBiasError` ends the run. Any other error is the set's own: the fold's test
    evaluates it next on the same panel and stores that error, so it is not raised here."""
    params = fold.get("params")
    if not config.check or params is None:
        return
    report("check", 100.0, f"look-ahead pre-check of the choice of fold {fold['fold']}")
    try:
        bars = check_service.precheck(
            settings, {**request, "params": params}, config, panel, fingerprint, cancel
        )
    except (LookaheadBiasError, CancelledError):
        raise
    except Exception:  # the fold's test stores this error
        return
    done.append({"index": fold["index"], "params": params, "bars": bars, "fold": fold["fold"]})
