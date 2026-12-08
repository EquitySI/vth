"""The warnings of Spec 40 section 5.5, each with its detail."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

YEAR_DAYS = 365.25


def warning(
    code: str, message: str, detail: Mapping[str, Any], info: bool = False
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": "info" if info else "warning",
        "message": message,
        "detail": dict(detail),
    }


def oos_below_half(oos: float | None, inside: float | None, ratio: float) -> dict[str, Any] | None:
    if oos is None or inside is None or not oos < ratio * inside:
        return None
    return warning(
        "oos_below_half",
        f"The out-of-sample Sharpe {oos:.2f} is below {ratio:g} times the in-sample Sharpe "
        f"{inside:.2f}.",
        {"out_of_sample": oos, "in_sample": inside},
    )


def no_better_than_equal(
    method: str, oos: float | None, equal: float | None
) -> dict[str, Any] | None:
    if method == "equal" or oos is None or equal is None or oos > equal:
        return None
    return warning(
        "no_better_than_equal",
        f"{method} did not beat equal weight out of sample (Sharpe {oos:.2f} against {equal:.2f}).",
        {"out_of_sample": oos, "equal_weight": equal},
    )


def short_history(first: date, last: date, min_years: float) -> dict[str, Any] | None:
    years = ((last - first).days + 1) / YEAR_DAYS
    if not years < min_years:
        return None
    return warning(
        "short_history",
        f"The fit's data spans {years:.1f} years, less than {min_years:g}.",
        {"years": years},
    )


def oos_before_design(
    saved: Mapping[str, str], oos: Sequence[date], holdout: Sequence[date]
) -> dict[str, Any] | None:
    """``saved`` is each member's ``first_saved`` time."""
    members: dict[str, dict[str, Any]] = {}
    for name in sorted(saved):
        designed = date.fromisoformat(saved[name][:10])
        before = sum(day < designed for day in oos)
        held = sum(day < designed for day in holdout)
        if before or held:
            members[name] = {
                "first_saved": designed.isoformat(),
                "oos_days": before,
                "holdout_days": held,
            }
    if not members:
        return None
    listed = ", ".join(
        f"{name} ({found['oos_days'] + found['holdout_days']} days)"
        for name, found in members.items()
    )
    return warning(
        "oos_before_design",
        "Members were first saved after days they are judged on, so their author could see "
        f"those days: they test the selection and the weights, not the members. {listed}.",
        {"members": members},
    )


def unstable_weights(steps: Sequence[float], share: float) -> dict[str, Any] | None:
    bound = sum(step < 1.0 for step in steps)
    if not steps or not bound / len(steps) > share:
        return None
    return warning(
        "unstable_weights",
        f"The change cap bound in {bound} of {len(steps)} folds.",
        {"bound": bound, "folds": len(steps)},
    )


def risk_concentration(shares: Mapping[str, float | None], limit: float) -> dict[str, Any] | None:
    over = {n: s for n, s in sorted(shares.items()) if s is not None and s > limit}
    if not over:
        return None
    listed = ", ".join(f"{name} carries {value:.0%}" for name, value in over.items())
    return warning(
        "risk_concentration",
        f"{listed} of the risk of the next weights, more than {limit:.0%}.",
        {"members": over},
    )


def holdout_seen(looks: int) -> dict[str, Any] | None:
    if not looks:
        return None
    return warning(
        "holdout_seen",
        f"This holdout was looked at {looks} time(s) before, so it is no longer clean.",
        {"looks": looks},
    )


def holdout_off(months: int, refit: bool) -> dict[str, Any] | None:
    if months or refit:
        return None
    return warning("holdout_off", "The fit has no holdout.", {})


def holdout_below_half(
    held: float | None, oos: float | None, ratio: float
) -> dict[str, Any] | None:
    if held is None or oos is None or not held < ratio * oos:
        return None
    return warning(
        "holdout_below_half",
        f"The holdout Sharpe {held:.2f} is below {ratio:g} times the out-of-sample Sharpe "
        f"{oos:.2f}.",
        {"holdout": held, "out_of_sample": oos},
    )


def fallback(folds: Sequence[int], next_window: bool) -> dict[str, Any] | None:
    if not folds and not next_window:
        return None
    where = [f"fold {k}" for k in folds] + (["the next weights"] if next_window else [])
    return warning(
        "fallback",
        f"risk_parity fell back to inverse_vol in {', '.join(where)}.",
        {"folds": list(folds), "next": next_window},
        info=True,
    )


def unstable_correlation(correlation: Mapping[str, Any]) -> dict[str, Any] | None:
    unstable, rank_gap = correlation["unstable"], correlation["rank_gap"]
    if not unstable and not rank_gap:
        return None
    order = correlation["alphas"]
    lines = []
    for a, b in unstable:
        i, j = order.index(a), order.index(b)
        lines.append(
            f"{a} and {b}: {correlation['recent'][i][j]:.2f} over the recent window, "
            f"{correlation['full'][i][j]:.2f} over the full history."
        )
    lines += [f"{a} and {b}: Pearson and Spearman differ." for a, b in rank_gap]
    return warning(
        "unstable_correlation",
        " ".join(lines),
        {"unstable": unstable, "rank_gap": rank_gap},
        info=True,
    )


def variants(count: int, dataset: str) -> dict[str, Any]:
    return warning(
        "variants",
        f"{count} fit(s) on {dataset} with a candidate in common, this one included. The best of "
        "several tries looks better than it is.",
        {"variants": count},
        info=True,
    )
