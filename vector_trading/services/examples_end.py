"""How a setup of the example fund ended: whether a step failed, and its one alert (Spec 18 section
8.7). An account that was left out because its plugin is not installed never counts as done."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from vector_trading.services import examples
from vector_trading.services import examples_manifest as manifests

if TYPE_CHECKING:
    from vector_trading.services.examples_fund import Fund

__all__ = ["alert", "failed"]


def failed(state: Mapping[str, Any]) -> bool:
    """Whether a step of the job failed."""
    return any(step["state"] == "failed" for step in state["steps"])


def alert(fund: Fund) -> None:
    """The one ``examples_done`` alert of a setup that made something or failed at something."""
    from vector_trading.services import examples_fund

    steps = fund.state["steps"]
    broken = [step for step in steps if step["state"] == "failed"]
    skipped = [
        step
        for step in steps
        if step["reason"] == examples_fund.DEPENDENT
        or (step["index"] == manifests.ACCOUNT_STEP and fund.left_out and step not in broken)
    ]
    if fund.changed or broken:
        examples._record_alert(
            fund.settings,
            fund.clock,
            {
                "done": len(steps) - len(broken) - len(skipped),
                "failed": len(broken),
                "skipped": len(skipped),
                "steps": steps,
            },
        )
