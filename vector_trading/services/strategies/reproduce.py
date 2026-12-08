"""Reproduce and refit a version from its pins (Spec 40 section 8.3)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from vector_trading.services.settings import Settings
from vector_trading.services.store import Store
from vector_trading.services.strategies import fit, pinned, versions
from vector_trading.services.strategies.errors import invalid

Progress = Callable[[str, float, str], None]


def reproduce(
    settings: Settings,
    store: Store,
    ref: str,
    cancel: Any = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Run the fit of ``NAME@V`` again from its pins on today's engine. The document's
    ``reproduced`` says whether the rows, every weight and the out-of-sample metrics are the
    pinned ones, and lists each difference."""
    pins = versions.row_of(settings, ref)["pins"]

    def compare(document: dict[str, Any]) -> None:
        found = differences(pins, document)
        document["reproduced"] = {"ok": not found, "differences": found}

    job = pinned.job(
        pins["data"],
        pins["candidates"],
        pins["settings"],
        pins,
        reproduce_of=ref,
        finish=compare,
    )
    return fit.run_fit(settings, store, job, cancel, progress)


def refit(
    settings: Settings,
    store: Store,
    ref: str,
    end: str,
    cancel: Any = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """The same candidates, sources, parameters, profile content and settings with data up to
    ``end`` and no holdout."""
    try:
        date.fromisoformat(end)
    except ValueError as exc:
        raise invalid([("end", f"'{end}' is not a day. Write it as YYYY-MM-DD.")]) from exc
    pins = versions.row_of(settings, ref)["pins"]
    job = pinned.job(
        pins["data"],
        pins["candidates"],
        {**pins["settings"], "holdout_months": 0},
        pins,
        end=end,
        from_version=ref,
    )
    return fit.run_fit(settings, store, job, cancel, progress)


def _weights(folds: list[Mapping[str, Any]], upcoming: Mapping[str, Any]) -> dict[str, float]:
    out = {
        f"fold {fold['fold']} {member['alpha']}": member["weight"]
        for fold in folds
        for member in fold["members"]
    }
    out.update({f"next {m['alpha']}": m["weight"] for m in upcoming["members"]})
    return out


def differences(pins: Mapping[str, Any], document: Mapping[str, Any]) -> list[str]:
    """What a new run of a version's fit gives that is not what the version pinned."""
    out = []
    then, now = pins["data"]["rows_fingerprint"], document["data"]["rows_fingerprint"]
    if then != now:
        out.append(f"rows_fingerprint: pinned {then}, now {now}")
    before = _weights(pins["folds"], pins["next"])
    after = _weights(document["folds"], document["next"])
    for key in sorted({*before, *after}):
        if before.get(key) != after.get(key):
            out.append(f"{key}: pinned {before.get(key)}, now {after.get(key)}")
    metrics = pins["metrics"]["out_of_sample"]
    for key, value in metrics.items():
        found = document["metrics"]["out_of_sample"].get(key)
        if value != found:
            out.append(f"out_of_sample.{key}: pinned {value}, now {found}")
    return out
