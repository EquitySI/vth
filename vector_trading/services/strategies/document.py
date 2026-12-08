"""The parts of a fit's document and series (Spec 40 sections 9.1 and 11.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db, flags, panel, windows
from vector_trading.services.strategies.members import Member, Setup


@dataclass(frozen=True)
class Window:
    train: list[date]
    selection: windows.Selection
    weights: windows.Weights


def data_of(request: Mapping[str, Any], setup: Setup, info: Mapping[str, Any]) -> dict[str, Any]:
    source, market = info.get("source"), info.get("market")
    return {
        "dataset": request["dataset"],
        "venue": {"source": source, "market": market} if source and market else None,
        "interval": setup.bars.interval,
        "profile": request["profile"],
        "fingerprint": info["fingerprint"],
        "rows_fingerprint": panel.rows_fingerprint(setup.bars),
        "start": setup.bars.days[0].isoformat(),
        "as_of": setup.bars.days[-1].isoformat(),
        "days": len(setup.bars.days),
    }


def candidate_of(
    member: Member,
    days: Sequence[date],
    selection: windows.Selection,
    upcoming: Window | None,
    trained: Sequence[Window],
) -> dict[str, Any]:
    name = member.source.alpha
    reason, of = selection.dropped.get(name, ("member", None))
    if upcoming is not None:
        if name in upcoming.weights.traded:
            reason, of = "member", None
        elif name in upcoming.weights.below_floor:
            reason = "below_floor"
    first = member.first_day
    return {
        "alpha": name,
        "source_hash": member.source.source_hash,
        "params": member.source.params,
        "first_saved": member.source.first_saved,
        "first_day": None if first is None else first.isoformat(),
        "days": 0 if first is None else sum(d >= first for d in days),
        "next": reason,
        "duplicate_of": of,
        "train_sharpe": selection.sharpes[name],
        "folds_selected": sum(name in w.weights.target for w in trained),
    }


def member_weights(found: Window) -> list[dict[str, Any]]:
    """Each member of a window with its target and the weight it trades."""
    return [
        {
            "alpha": name,
            "target": found.weights.target.get(name, 0.0),
            "weight": found.weights.traded.get(name, 0.0),
        }
        for name in sorted({*found.weights.target, *found.weights.traded})
    ]


def dropped_of(found: Window) -> list[dict[str, Any]]:
    out = [
        {"alpha": name, "reason": reason, "of": of}
        for name, (reason, of) in found.selection.dropped.items()
    ]
    out += [
        {"alpha": name, "reason": "below_floor", "of": None} for name in found.weights.below_floor
    ]
    return sorted(out, key=lambda item: item["alpha"])


def weights_table(spans: Sequence[Mapping[str, Any]]) -> dict[str, list[Any]]:
    """The ``weights`` series: one row per fold and member."""
    out: dict[str, list[Any]] = {
        name: [] for name in ("fold", "first_day", "member", "target", "weight")
    }
    for span in spans:
        for member in span["members"]:
            out["fold"].append(span["fold"])
            out["first_day"].append(span["test"]["start"])
            out["member"].append(member["alpha"])
            out["target"].append(member["target"])
            out["weight"].append(member["weight"])
    return out


def members_table(members: Mapping[str, Member], days: Sequence[date]) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {"datetime": [d.isoformat() for d in days]}
    for name in sorted(members):
        out[name] = [members[name].returns.get(d) for d in days]
    return out


def warn(
    settings: Settings,
    setup: Setup,
    document: dict[str, Any],
    members: Mapping[str, Member],
    extra: Mapping[str, Any],
    held: Sequence[date],
) -> None:
    request = document["request"]
    warn = request["warn"]
    dataset = request["dataset"]
    names = {c["alpha"] for c in request["candidates"]}
    with db.connect(settings) as conn:
        document["variants"] = db.variants(conn, dataset, names) + 1
        if held:
            document["holdout_looks"] = db.looks_at(
                conn, dataset, held[0].isoformat(), held[-1].isoformat()
            )
    found: list[dict[str, Any] | None] = []
    metrics = document["metrics"]
    if metrics is not None:
        oos = metrics["out_of_sample"]["sharpe_ratio"]
        found.append(
            flags.oos_below_half(oos, metrics["in_sample"]["sharpe_ratio"], warn["oos_ratio"])
        )
        found.append(
            flags.no_better_than_equal(
                request["weights"]["method"], oos, metrics["equal_weight"]["sharpe_ratio"]
            )
        )
    days = setup.bars.days
    found.append(flags.short_history(days[0], days[-1], warn["min_years"]))
    if extra:
        upcoming, trained = extra["upcoming"], extra["trained"]
        saved = {n: members[n].source.first_saved for n in upcoming.weights.traded}
        found.append(flags.oos_before_design(saved, extra["oos"], held))
        found.append(
            flags.unstable_weights([w.weights.step for w in trained], warn["unstable_share"])
        )
        found.append(flags.risk_concentration(extra["risk"], warn["risk_share"]))
    found.append(flags.holdout_seen(document["holdout_looks"]))
    found.append(flags.holdout_off(request["holdout_months"], document["from_version"] is not None))
    if extra:
        method = request["weights"]["method"]
        fell = [k for k, w in enumerate(extra["trained"]) if w.weights.method_used != method]
        found.append(flags.fallback(fell, extra["upcoming"].weights.method_used != method))
    found.append(flags.unstable_correlation(document["correlation"]))
    found.append(flags.variants(document["variants"], dataset))
    document["warnings"] = [item for item in found if item is not None]
