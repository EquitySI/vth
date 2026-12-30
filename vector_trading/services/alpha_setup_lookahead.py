"""The look-ahead check of an alpha's setup before a run (``alphas setup NAME --lookahead``).

It asks :func:`vector_trading.services.check.run_check` for each cell of the matrix, one after
the other, with the values of the setup, the data the cell's backtest reads and the samples of
the backtest's own pre-check, and stops at the first cell whose alpha uses future data. The alpha
runs only where ``run_check`` runs it: each evaluation in its own process
(``services/check_process.py``), with that module's time limit and the command's cancel token.
Nothing is stored. An alpha that fails to run is the error of the command, never an answer.

The check every backtest makes itself stays: this one only says it before a run starts.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from vector_trading.errors import AlphaImportError, ConfigError
from vector_trading.host import listing, registry
from vector_trading.services import alpha_setup, alpha_setup_run, check
from vector_trading.services.settings import Settings

#: The bars sampled in each cell, besides the last one.
SAMPLES = 5


def _requests(
    spec: dict[str, Any],
    setup: dict[str, Any],
    cell: dict[str, str],
    params: dict[str, Any],
    dataset: str | None,
) -> list[dict[str, Any]]:
    """The check requests of one cell: its backtest's data, or each leg's (a book reads the whole
    dataset of a leg)."""
    base = {
        "alpha": spec["name"],
        "params": params,
        "check": {"samples": SAMPLES, "lookback": False},
    }
    if not spec["legs"]:
        window = {
            "from": setup["start"],
            "to": setup["end"],
            "symbols": alpha_setup_run._reads(spec, cell["symbol"]),
        }
        return [{**base, "dataset": dataset, "profile": cell["profile"], "range": window}]
    profiles = {leg["id"]: leg["profile"] for leg in setup["legs"]}
    return [
        {**base, "dataset": leg["dataset"] or dataset, "profile": profiles[leg["id"]]}
        for leg in spec["legs"]
    ]


def _load(settings: Settings, spec: dict[str, Any]) -> None:
    """Register the alpha from its file as it is now, so the code that is checked is the code the
    setup was read from (a long-lived server may hold an earlier one)."""
    errors = listing.rediscover(settings.alphas_dir)
    if spec["file"] in errors:
        raise AlphaImportError(errors[spec["file"]])
    held = registry.ALPHAS.get(spec["name"])
    if held is None or held.source_hash != spec["source_hash"]:
        raise ConfigError(f"{spec['file']} changed while the setup was read. Ask again.")


def _weights(full: float | None, prefix: float | None) -> tuple[str, str]:
    """The two weights as text, with as many digits as it takes to tell them apart."""

    def text(value: float | None, digits: int) -> str:
        return "nothing" if value is None else f"{value:.{digits}g}"

    short = text(full, 6), text(prefix, 6)
    return short if short[0] != short[1] else (text(full, 17), text(prefix, 17))


def run(
    settings: Settings,
    spec: dict[str, Any],
    setup: dict[str, Any],
    checks: list[dict[str, str]],
    *,
    cancel: Any,
    progress: Callable[[str, float, str], None],
) -> tuple[dict[str, Any], dict[str, str] | None]:
    """``(lookahead, row)``: the answer ``{status, cells_checked, bars_tested, seconds, text}`` and,
    when a cell uses future data, the refused check to add to ``checks``. A setup that ``checks``
    already refuses is not tested: no run could start from it."""
    started = time.monotonic()
    cells_checked = bars_tested = short = 0

    def answer(status: str, text: str) -> dict[str, Any]:
        return {
            "status": status,
            "cells_checked": cells_checked,
            "bars_tested": bars_tested,
            "seconds": round(time.monotonic() - started, 3),
            "text": text,
        }

    if any(c["severity"] == "refused" for c in checks):
        return answer("skipped", "Look-ahead: not tested, because the setup is refused."), None
    _load(settings, spec)
    params = alpha_setup.trials(spec, setup, "one")[0]
    dataset = alpha_setup_run._dataset(settings, spec, setup)
    cells = alpha_setup.cells(spec, setup)
    for cell in cells:
        progress("lookahead", 100.0 * cells_checked / len(cells), cell["key"])
        cells_checked += 1
        tested = 0
        for request in _requests(spec, setup, cell, params, dataset):
            cancel.check()
            report = check.run_check(settings, request, cancel=cancel)
            tested += report.prefix_bars_tested
            if report.prefix_status == "FAIL":
                bars_tested += tested
                bad = report.prefix_mismatches[0]
                full, prefix = _weights(bad.full_value, bad.prefix_value)
                text = (
                    f"Look-ahead: the weight of {bad.symbol} at {bad.datetime} is {full} with the "
                    f"later bars and {prefix} without them. The alpha uses future data."
                )
                row = {
                    "id": f"lookahead:{cell['key']}",
                    "kind": "lookahead",
                    "severity": "refused",
                    "text": text,
                }
                return answer("refused", text), row
        bars_tested += tested
        short += tested == 0
    if short == cells_checked:
        text = "Look-ahead: not tested, because the data has fewer than two bars."
        return answer("skipped", text), None
    text = (
        f"Look-ahead: passed. Cells checked: {cells_checked - short}. Bars tested: {bars_tested}."
    )
    left = f" Cells with fewer than two bars, not tested: {short}." if short else ""
    return answer("passed", text + left), None
