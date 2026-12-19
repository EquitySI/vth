"""The checks of an alpha's run setup (``alphas setup``): every refusal the engine can verify
before a run, and the flags a run carries.

A ``refused`` check keeps the run from starting; a ``flagged`` one runs and says what is left
out. Each check is ``{id, kind, severity, text}``; the kinds are those of the Setup tab. Look-ahead
is not judged here: every backtest of the matrix runs the prefix check first
(``services/check.py``), and a bar's value is stamped and read at its close.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.services.alpha_setup import HARD_CAP, SOFT_CAP, first_start, plan


def _date(text: Any) -> datetime | None:
    try:
        return datetime.strptime(str(text), "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return None


def _fmt(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


class _Checks:
    def __init__(self) -> None:
        self.out: list[dict[str, str]] = []

    def refuse(self, check_id: str, kind: str, text: str, reason: str | None = None) -> None:
        check = {"id": check_id, "kind": kind, "severity": "refused", "text": text}
        if reason is not None:
            check["reason"] = reason
        self.out.append(check)

    def flag(self, check_id: str, kind: str, text: str) -> None:
        self.out.append({"id": check_id, "kind": kind, "severity": "flagged", "text": text})


def _data(spec: dict[str, Any], found: _Checks) -> None:
    if not spec["datasets"]:
        found.refuse(
            "data",
            "data",
            "The alpha declares no data (data=...) and no dataset was named. Give --dataset.",
        )
    for dataset in spec["datasets"]:
        if not dataset["installed"]:
            found.refuse(
                f"installed:{dataset['name']}",
                "installed",
                f"{dataset['name']} is not on this computer. Download it before a run.",
            )
    held = {s for d in spec["datasets"] for s in d["symbols"]}
    for target in spec["targets"]:
        if target["status"] == "unsupported":
            found.refuse(
                f"unsupported:{target['id']}",
                "unsupported",
                f"Target {target['symbol']}: venue {target['venue']} is not supported.",
            )
        reads = target["data_symbol"] or target["symbol"]
        if target["data_symbol"] and not target["declared"]:
            found.refuse(
                f"symbol:{target['id']}",
                "symbol",
                f"Target {target['symbol']} reads the data of {target['data_symbol']}: the code "
                "does not declare that the two differ (data_symbol=).",
            )
        elif held and reads not in held:
            found.refuse(
                f"symbol:{target['id']}",
                "symbol",
                f"Target {target['symbol']} reads {reads}, which is not in the data.",
            )
        if target["funding_not_modelled"] and not spec["legs"]:
            found.flag(
                f"futures:{target['id']}",
                "futures",
                f"{target['symbol']} is a perpetual on {target['venue']}: funding not modelled, "
                "so the backtest leaves it out. Live is not available yet.",
            )


def _coarser(size: Any, bar: str) -> bool:
    return INTERVAL_SECONDS.get(size, 0) > INTERVAL_SECONDS.get(bar, 0) > 0


def _bar(spec: dict[str, Any], setup: dict[str, Any], found: _Checks) -> None:
    bar, bars = setup["bar"], spec["time"]["bars"]
    if bar not in bars:
        found.refuse(
            "bar", "bar", f"Bar {bar} is not one this data can run at. Bars: {', '.join(bars)}."
        )
        return
    for dataset in spec["datasets"]:
        if dataset["alignment"] is None and _coarser(dataset["bar"], bar):
            found.refuse(
                f"alignment:{dataset['name']}",
                "alignment",
                f"{dataset['name']} has no alignment rule for the {bar} bars: "
                f"{dataset['dropped_bars']} bars would be dropped, never filled forward. "
                "Declare a clock (align_to) in the code.",
            )


def _dates(spec: dict[str, Any], setup: dict[str, Any], found: _Checks) -> None:
    time = spec["time"]
    if setup["start"] is None and setup["end"] is None and not spec["datasets"]:
        return  # no data: the data check says so
    start, end = _date(setup["start"]), _date(setup["end"])
    if start is None or end is None:
        found.refuse("dates", "dates", "A date is not written as YYYY-MM-DD.")
        return
    if end < start:
        found.refuse(
            "dates",
            "dates",
            f"The period ends on {setup['end']}, before it starts on {setup['start']}.",
        )
        return
    if time["data_end"] and end > (_date(time["data_end"]) or end):
        found.refuse(
            "dates",
            "dates",
            f"The period ends on {setup['end']}, after the data ends on {time['data_end']}.",
        )
        return
    if time["data_start"]:
        first = first_start(time["data_start"], time["warmup_bars"], setup["bar"])
        if setup["start"] < first:
            found.refuse(
                "warmup",
                "warmup",
                f"Start {setup['start']} is inside the warmup of {time['warmup_bars']} bars. "
                f"The first start with every lookback filled is {first}.",
            )


def _profiles(spec: dict[str, Any], setup: dict[str, Any], found: _Checks) -> None:
    by_name = {p["name"]: p for p in spec["profiles"]}
    targets = {t["id"]: t for t in spec["targets"]}
    chosen = {leg["id"]: leg for leg in setup["legs"]}
    for declared in spec["legs"]:
        leg = {**declared, **chosen.get(declared["id"], {})}
        target = targets[leg["target"]]
        if target["kind"] == "perp" and leg["funding"] is None:
            found.refuse(
                f"funding:{leg['id']}",
                "funding",
                f"Leg {target['symbol']} trades a perpetual with no funding series: funding not "
                "modelled. Add a funding dataset in the code or make the leg spot.",
            )
        profile = by_name.get(leg["profile"])
        if profile is None:
            found.refuse(
                f"profile:{leg['id']}",
                "profile",
                f"Leg {leg['id']}: profile {leg['profile']} is unknown.",
            )
        elif profile["leverage_cap"] is not None and leg["leverage"] > profile["leverage_cap"]:
            found.refuse(
                f"leverage:{leg['id']}",
                "leverage",
                f"Leverage {_fmt(leg['leverage'])}x on {leg['side']} {target['symbol']} is above "
                f"the {_fmt(profile['leverage_cap'])}x cap of profile {profile['name']}.",
                "above_cap",
            )
    if spec["legs"]:
        return
    if not setup["profiles"]:
        found.refuse("profile", "profile", "No profile: a run needs at least one.")
    for name in setup["profiles"]:
        profile = by_name.get(name)
        if profile is None:
            found.refuse(
                f"profile:{name}",
                "profile",
                f"Profile {name} is not one a backtest of this alpha takes. "
                f"Profiles: {', '.join(by_name) or 'none'}.",
            )
        elif profile["perp"]:
            found.flag(
                f"funding:{name}",
                "funding",
                f"Profile {name} trades perpetuals: funding not modelled, so the backtest leaves "
                "it out (it is never counted as zero).",
            )


def _bounds(spec: dict[str, Any], setup: dict[str, Any], found: _Checks) -> None:
    for param in spec["params"]:
        low, high, name = param["min"], param["max"], param["name"]
        if low is None or high is None:
            continue
        value = setup["values"][name]
        if not low <= value <= high:
            found.refuse(
                f"bounds:{name}",
                "bounds",
                f"{name} is {_fmt(value)} but the code allows {_fmt(low)} to {_fmt(high)}.",
            )
        if name in setup["grid"]:
            start, stop = setup["grid"][name]
            if start > stop or start < low or stop > high:
                found.refuse(
                    f"grid:{name}",
                    "bounds",
                    f"The grid of {name} runs {_fmt(start)} to {_fmt(stop)} but the code allows "
                    f"{_fmt(low)} to {_fmt(high)}, the start not above the end.",
                )


def checks(spec: dict[str, Any], setup: dict[str, Any], mode: str) -> list[dict[str, str]]:
    """Every refusal and flag of ``setup``, in the order the Setup tab lists them."""
    found = _Checks()
    _data(spec, found)
    _bar(spec, setup, found)
    _dates(spec, setup, found)
    _profiles(spec, setup, found)
    _bounds(spec, setup, found)
    unknown = [s for s in setup["symbols"] if s not in spec["symbols"]]
    if unknown:
        found.refuse(
            "symbols",
            "symbol",
            f"{', '.join(unknown)} is not a symbol of the matrix: {', '.join(spec['symbols'])}.",
        )
    size = plan(spec, setup, mode)["trials"]
    if size > HARD_CAP:
        found.refuse(
            "cap",
            "cap",
            f"{size} trials is above the cap of {HARD_CAP} for one run. Narrow a range or "
            "take a grid off.",
        )
    return found.out


def refusal(spec: dict[str, Any], setup: dict[str, Any], mode: str, confirm: bool) -> None:
    """Raise the ``ConfigError`` that keeps a run from starting: the refused checks, or a run
    above :data:`SOFT_CAP` trials without ``confirm`` (its message shows the number)."""
    refused = [c for c in checks(spec, setup, mode) if c["severity"] == "refused"]
    size = plan(spec, setup, mode)["trials"]
    if refused:
        error = ConfigError(
            f"the setup of '{spec['name']}' is refused: " + " ".join(c["text"] for c in refused)
        )
        error.details = {"checks": refused, "trials": size}
        raise error
    if size > SOFT_CAP and not confirm:
        error = ConfigError(
            f"the run has {size} trials, above {SOFT_CAP}. Run it again with --confirm "
            f"to start all {size}."
        )
        error.details = {"trials": size, "needs_confirm": True}
        raise error
