"""Books: read the book file, check it, run it through the core and store one run (Spec 10
section 13).

A book is one backtest of one or two legs, each with its own profile and dataset and either an
alpha or a hedge rule. This module reads the mapping (a YAML or JSON file, or the JSON the book
form sends), resolves every leg's profile and dataset, adds the problems the core cannot see
(unknown profiles and datasets, unknown alphas, the sidecar's ``scale``), asks the core for its own
problems (``_core.check_book``), evaluates each alpha leg's weights, runs ``_core.simulate_book``
and stores the run. Every rule of a book is the core's; nothing is recomputed here.
"""

from __future__ import annotations

import json
import struct
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import polars as pl
import yaml

from vector_trading import _core
from vector_trading.errors import ConfigError, VectorTradingError
from vector_trading.host import resolve_params
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import dataset_meta
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store, new_run_id

Progress = Callable[[str, float, str], None]
Problem = dict[str, str]

#: The id of the answer of ``backtest --book --validate``. Its schema is ``$defs/book_check`` of
#: ``vt.backtest.v1.json``.
CHECK_SCHEMA = "vt.backtest.book_check.v1"
#: What the run's ``alpha``, ``dataset`` and ``profile`` join the legs with (Spec 10 section 13.6).
JOINER = " + "
#: The name of a book that has none.
DEFAULT_NAME = "book"
#: The fields of a leg in the book file (Spec 10 section 13.2).
LEG_FIELDS = ("id", "profile", "dataset", "alpha", "params", "hedge", "weight", "risk")
#: The profile kinds a book's legs take.
LEG_KINDS = ("spot", "stock", "future")
#: The book fields that are the simulation settings of every leg (Spec 10 section 13.2).
SETTING_KEYS = (
    "fill_at",
    "slippage_bps",
    "max_volume_pct",
    "rebalance_tolerance_pct",
    "cash_buffer_pct",
    "risk_free_rate",
    "check",
    "check_samples",
)
#: The largest book file read.
MAX_BYTES = 1_000_000


# -- reading the book ------------------------------------------------------------------------


def _plain(value: Any) -> Any:
    """``value`` with dates as ``YYYY-MM-DD`` text (YAML reads ``2024-01-02`` as a date) and
    every mapping key as text, so the file and the JSON of the form give the same mapping."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def _mapping(raw: Any, label: str) -> dict[str, Any]:
    """The book of a parsed document: the mapping itself, or the one under its ``book`` key."""
    if isinstance(raw, Mapping) and set(raw) == {"book"}:
        raw = raw["book"]
    if not isinstance(raw, Mapping):
        raise ConfigError(
            f"{label} must hold a mapping of the book's fields (Spec 10 section 13.2), "
            f"under a 'book' key or not."
        )
    return dict(_plain(raw))


def mapping_of(raw: Any, label: str) -> dict[str, Any]:
    """The book mapping of an already parsed document (what a gateway call or ``--book-json``
    hands over)."""
    return _mapping(raw, label)


def parse_book_text(text: str, label: str = "the book file") -> dict[str, Any]:
    """The book mapping of the YAML (or JSON) text of a book file."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ConfigError(f"{label} is larger than {MAX_BYTES // 1000} KB.")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{label} is not valid YAML: {exc}") from exc
    return _mapping(raw, label)


def parse_book_json(text: str, label: str = "--book-json") -> dict[str, Any]:
    """The book mapping of the JSON text the book form sends."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ConfigError(f"{label} is larger than {MAX_BYTES // 1000} KB.")
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"{label} is not valid JSON: {exc}") from exc
    return _mapping(raw, label)


def book_name(mapping: Mapping[str, Any]) -> str:
    """The label of the book in listings."""
    name = mapping.get("name")
    return name if isinstance(name, str) and name else DEFAULT_NAME


def refuse(problems: list[Problem]) -> ConfigError:
    """The one ``ConfigError`` that lists every problem of a book."""
    lines = "; ".join(
        f"{p['field']}: {p['message']}" if p["field"] else p["message"] for p in problems
    )
    error = ConfigError(
        f"the book has {len(problems)} problem{'s' if len(problems) != 1 else ''}: {lines}"
    )
    error.problems = problems
    return error


# -- the legs ----------------------------------------------------------------------------------


@dataclass
class Leg:
    """One leg of a book, with what was resolved for it."""

    index: int
    raw: dict[str, Any]
    id: str = ""
    profile_id: str = ""
    dataset_id: str = ""
    profile: Any = None
    df: Any = None
    fingerprint: str | None = None
    spec: Any = None
    params: dict[str, Any] = field(default_factory=dict)
    #: False when a field has the wrong type: the core cannot read the leg's mapping.
    typed: bool = True

    @property
    def hedge(self) -> Any:
        return self.raw.get("hedge")

    @property
    def alpha(self) -> str | None:
        found = self.raw.get("alpha")
        return found if isinstance(found, str) else None


@dataclass
class Prepared:
    """A book read and resolved: the mapping, its legs, and every problem found so far."""

    mapping: dict[str, Any]
    legs: list[Leg]
    problems: list[Problem] = field(default_factory=list)

    #: Whether the legs of the file are all mappings (the core counts and numbers them by place).
    complete: bool = True

    @property
    def resolved(self) -> bool:
        """Whether the core can check the book: every leg is a mapping of the right types with
        its profile and its bars."""
        return (
            self.complete
            and bool(self.legs)
            and all(
                leg.typed and leg.profile is not None and leg.df is not None for leg in self.legs
            )
        )


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _add(problems: list[Problem], field_name: str, message: str) -> None:
    problems.append({"field": field_name, "message": message})


def _leg_shape(index: int, raw: Any, problems: list[Problem]) -> Leg | None:
    """The leg for the mapping ``raw``, after the checks of its types; ``None`` when ``raw`` is
    not a mapping."""
    at = f"legs[{index}]"
    if not isinstance(raw, dict):
        _add(problems, at, "must be a mapping of the leg's fields.")
        return None
    leg = Leg(index, raw)
    for key in raw:
        if key not in LEG_FIELDS:
            _add(
                problems,
                f"{at}.{key}",
                f"is not a leg field. The fields are {', '.join(LEG_FIELDS)}.",
            )
    for key in ("id", "profile", "dataset"):
        value = raw.get(key)
        if value is None:
            if key != "id":  # the core says it for the id
                _add(problems, f"{at}.{key}", "is required.")
        elif not isinstance(value, str):
            _add(problems, f"{at}.{key}", "must be text.")
            leg.typed = False
        else:
            setattr(leg, {"id": "id", "profile": "profile_id", "dataset": "dataset_id"}[key], value)
    if raw.get("weight") is not None and not _is_number(raw["weight"]):
        _add(problems, f"{at}.weight", "must be a number.")
        leg.typed = False
    for key in ("params", "hedge", "risk"):
        if raw.get(key) is not None and not isinstance(raw[key], dict):
            _add(problems, f"{at}.{key}", "must be a mapping.")
            leg.typed = False
    if raw.get("alpha") is not None and not isinstance(raw["alpha"], str):
        _add(problems, f"{at}.alpha", "must be text.")
        leg.typed = False
    return leg


def _resolve_profile(settings: Settings, leg: Leg, problems: list[Problem]) -> None:
    at = f"legs[{leg.index}].profile"
    name = leg.profile_id
    if not name:
        return
    if profile_service.is_path(name):
        _add(problems, at, f"must be a profile id, not a file path: '{name}'.")
        return
    try:
        leg.profile = profile_service.get_profile(settings, name, kinds=LEG_KINDS, use="a book")
    except VectorTradingError as exc:
        found = [p for p in getattr(exc, "problems", []) or [] if p]
        if "was not found" in str(exc):
            _add(problems, at, f"Unknown profile '{name}'.")
        elif found:
            for item in found:
                _add(problems, at, item[1] if isinstance(item, tuple) else str(item))
        else:
            _add(problems, at, str(exc))


def _scale_problem(settings: Settings, leg: Leg) -> str | None:
    """The problem of a futures leg whose dataset stores scaled prices (Spec 10 section 13.7)."""
    file = next(
        (
            f
            for f in (
                settings.data_dir / f"{leg.dataset_id}{suffix}" for suffix in (".parquet", ".csv")
            )
            if f.is_file()
        ),
        None,
    )
    if file is None:
        return None
    try:
        meta = dataset_meta.load(file)
    except VectorTradingError:
        return None
    scales = [i.get("scale") for i in meta["instruments"] if i.get("scale") not in (None, 1, 1.0)]
    if not scales:
        return None
    scale = f"{scales[0]:g}"
    return (
        f"Dataset '{leg.dataset_id}' stores prices multiplied by its scale {scale}; a futures "
        "leg reads prices in points and applies the profile's contract_multiplier. Download it "
        "again with scale 1."
    )


def _panel_bytes(frame: pl.DataFrame) -> bytes:
    """``frame`` in the bytes of ``_core._panel_from_bytes`` (Spec 06 section 3.5): the time, the
    text columns (``symbol``, ``contract``) and every number. The panel the data cache gives holds
    numbers only, and a futures leg reads the ``contract`` of each bar."""
    out = bytearray(b"VTPANEL1")
    columns: list[tuple[str, int, list[Any]]] = []
    for name in frame.columns:
        column = frame[name]
        if name == "datetime":
            if isinstance(column.dtype, pl.Datetime) and column.dtype.time_zone is None:
                column = column.dt.replace_time_zone("UTC")
            columns.append((name, 1, column.dt.epoch("ns").to_list()))
        elif column.dtype == pl.String:
            columns.append((name, 5, column.to_list()))
        elif column.dtype.is_numeric():
            columns.append((name, 2, column.cast(pl.Float64).to_list()))
    out += struct.pack("<QI", frame.height, len(columns))
    for name, kind, values in columns:
        raw = name.encode()
        out += struct.pack("<I", len(raw)) + raw + struct.pack("<B", kind)
        out += bytes(0 if v is None else 1 for v in values)
        if kind == 5:
            offsets, blob = [0], b""
            for value in values:
                blob += (value or "").encode()
                offsets.append(len(blob))
            out += b"".join(struct.pack("<Q", o) for o in offsets) + blob
        else:
            out += b"".join(struct.pack("<q" if kind == 1 else "<d", v or 0) for v in values)
    return bytes(out)


def _panel(settings: Settings, leg: Leg) -> Any:
    """The leg's bars. A futures leg keeps its ``contract`` column (Spec 10 section 13.4)."""
    if leg.profile is None or leg.profile.kind != "future":
        return data_service.load_panel(settings, leg.dataset_id)
    frame = data_service.read_frame(settings, leg.dataset_id).sort(["symbol", "datetime"])
    interval = data_service.dataset_info(settings, leg.dataset_id)["interval"]
    return _core._panel_from_bytes(_panel_bytes(frame), interval or "1d")


def _resolve_data(settings: Settings, leg: Leg, problems: list[Problem]) -> None:
    at = f"legs[{leg.index}].dataset"
    name = leg.dataset_id
    if not name:
        return
    try:
        info = data_service.dataset_info(settings, name)
        leg.df = _panel(settings, leg)
    except VectorTradingError as exc:
        text = str(exc)
        _add(problems, at, f"Unknown dataset '{name}'." if "was not found" in text else text)
        return
    leg.fingerprint = info["fingerprint"]
    if leg.profile is not None and leg.profile.kind == "future":
        why = _scale_problem(settings, leg)
        if why:
            _add(problems, at, why)


def _resolve_alpha(settings: Settings, leg: Leg, problems: list[Problem]) -> None:
    name = leg.alpha
    if name is None:
        return
    try:
        leg.spec = backtest_service.resolve_alpha(settings, {"alpha": name})
    except VectorTradingError:
        _add(problems, f"legs[{leg.index}].alpha", f"Unknown alpha '{name}'.")
        return
    try:
        leg.params = resolve_params(leg.spec, leg.raw.get("params"))
    except VectorTradingError as exc:
        _add(problems, f"legs[{leg.index}].params", str(exc))


def prepare(settings: Settings, mapping: Mapping[str, Any]) -> Prepared:
    """Read the legs of ``mapping``: each profile, dataset and alpha, and every problem that
    needs no core. Nothing is evaluated or simulated."""
    book = dict(mapping)
    problems: list[Problem] = []
    raw_legs = book.get("legs")
    legs: list[Leg] = []
    complete = True
    if not isinstance(raw_legs, list) or not raw_legs:
        _add(problems, "legs", "A book has one or two legs in this version.")
    else:
        for index, raw in enumerate(raw_legs):
            leg = _leg_shape(index, raw, problems)
            if leg is None:
                complete = False
                continue
            _resolve_profile(settings, leg, problems)
            _resolve_data(settings, leg, problems)
            _resolve_alpha(settings, leg, problems)
            legs.append(leg)
    return Prepared(book, legs, problems, complete)


def _core_book(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """The book mapping the core reads: the book file without its legs."""
    return {k: v for k, v in mapping.items() if k != "legs"}


def _core_legs(prepared: Prepared, weights: Mapping[int, Any]) -> list[dict[str, Any]]:
    """The leg mappings of ``_core.check_book`` and ``_core.simulate_book``; ``weights`` holds
    each alpha leg's weights by leg index."""
    out = []
    for leg in prepared.legs:
        out.append(
            {
                "id": leg.id or None,
                "profile": leg.profile,
                "data": leg.df,
                "weights": weights.get(leg.index),
                "hedge": leg.hedge,
                "weight": leg.raw.get("weight"),
                "risk": leg.raw.get("risk"),
                "dataset": leg.dataset_id,
                "alpha_name": leg.alpha,
                "params": leg.params if leg.alpha else None,
                "data_fingerprint": leg.fingerprint,
            }
        )
    return out


def _placeholders(prepared: Prepared) -> dict[int, Any]:
    """Weights of zero for each alpha leg, so the core can check a book that nothing evaluated."""
    return {
        leg.index: leg.df["close"] * 0.0
        for leg in prepared.legs
        if leg.alpha and leg.df is not None
    }


def check(settings: Settings, mapping: Mapping[str, Any]) -> tuple[Prepared, list[Problem]]:
    """Every problem of a book, computing nothing: no alpha runs and nothing is simulated.

    The service's problems come first, then the core's. The core reads a book only when every leg
    is a mapping of the right types with its profile and its bars, so when one is not, its own
    problems follow once those are fixed."""
    prepared = prepare(settings, mapping)
    problems = list(prepared.problems)
    if prepared.resolved:
        found = _core.check_book(_core_book(mapping), _core_legs(prepared, _placeholders(prepared)))
        problems += [{"field": p["field"] or "book", "message": p["message"]} for p in found]
    return prepared, problems


# -- the run -----------------------------------------------------------------------------------


def _joined(values: list[str]) -> str:
    return JOINER.join(dict.fromkeys(values))


def _config(mapping: Mapping[str, Any]) -> Any:
    """The simulation settings of every leg, as the pre-check reads them."""
    return _core.BacktestConfig.from_dict({k: mapping[k] for k in SETTING_KEYS if k in mapping})


def _inputs(prepared: Prepared, run_id: str) -> dict[str, Any]:
    """What goes into ``config_hash`` of a book run: the book, each leg's profile (whole), data
    and alpha, the engine and the custom operators."""
    return {
        "kind": "book",
        "book": prepared.mapping,
        "legs": [
            {
                "id": leg.id,
                "profile_id": leg.profile_id,
                "profile": leg.profile.to_dict(),
                "profile_hash": backtest_service.params_hash(leg.profile.to_dict()),
                "dataset": leg.dataset_id,
                "data_fingerprint": leg.fingerprint,
                "alpha": leg.alpha,
                "source_sha": leg.spec.source_hash if leg.spec is not None else None,
                "params": leg.params if leg.alpha else None,
            }
            for leg in prepared.legs
        ],
        "engine_version": backtest_service.engine_version(),
        "operators": backtest_service.operator_identity(run_id)[0],
    }


def _events(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The events of the run: the book's, then each leg's with its ``leg`` named. Each carries the
    keys of a book event (``t``, ``kind``, ``detail``) and the keys of a backtest event
    (``datetime``, ``type``), so both readers find theirs."""
    found: list[dict[str, Any]] = [dict(e) for e in summary.get("events", [])]
    for leg in summary.get("legs", []):
        for event in leg.get("events", []):
            found.append({**event, "detail": {**event.get("detail", {}), "leg": leg["id"]}})
    found.sort(key=lambda e: str(e.get("t")))
    return [{**e, "datetime": e.get("t"), "type": e.get("kind")} for e in found]


def _sum(leg_counts: list[Mapping[str, Any]]) -> dict[str, int]:
    total: dict[str, int] = {}
    for counts in leg_counts:
        for key, value in counts.items():
            total[key] = total.get(key, 0) + int(value)
    return total


def run_book(
    settings: Settings,
    store: Store,
    mapping: Mapping[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    run_id: str | None = None,
    reuse: bool = False,
    save: bool = True,
    results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one book and store it as one run of kind ``backtest``. Returns the answer of
    ``vt.backtest.v1`` with ``book`` set.

    A refused book raises one ``ConfigError`` with every problem and stores nothing. With
    ``reuse`` a stored run with the same inputs is returned with ``reused: True``. A ``results``
    mapping receives the core's ``BookResult`` as ``"book"``.
    """
    report: Progress = progress or (lambda stage, percent, label: None)
    token = cancel or _core.CancelToken()
    run_id = run_id or new_run_id()
    began = time.monotonic()
    report("load", 5.0, book_name(mapping))
    prepared, problems = check(settings, mapping)
    if problems:
        raise refuse(problems)
    name = book_name(mapping)
    legs = prepared.legs
    inputs = _inputs(prepared, run_id)
    key = backtest_service.config_key(inputs)
    if reuse and save:
        found = backtest_service._reused(store, key[0], prepared.mapping)
        if found is not None:
            report("done", 100.0, f"reused run {found['run_id']}")
            return found
    version = backtest_service.engine_version()
    datasets = _joined([leg.dataset_id for leg in legs])
    profiles = _joined([leg.profile_id for leg in legs])
    fingerprints = _joined([leg.fingerprint or "" for leg in legs])
    if save:
        store.create_run(
            run_id,
            "backtest",
            {"book": prepared.mapping, "save": save},
            alpha=name,
            source_hash=None,
            dataset=datasets,
            dataset_fingerprint=fingerprints,
            profile=profiles,
            config_hash=key[0],
            config_json=key[1],
            engine_version=version,
        )
    try:
        token.check()
        config = _config(mapping)
        weights: dict[int, Any] = {}
        checked_bars: list[int] = []
        alpha_ms = 0
        for leg in legs:
            if not leg.alpha:
                continue
            token.check()
            request = {
                "alpha": leg.alpha,
                "dataset": leg.dataset_id,
                "params": leg.params,
                "config": {k: mapping[k] for k in SETTING_KEYS if k in mapping},
            }
            report("check", 15.0, f"look-ahead pre-check of {leg.id}")
            bars, weights[leg.index], took = backtest_service.leg_weights(
                settings, leg.spec, request, config, leg.df, leg.fingerprint or "", leg.params,
                token, report,
            )  # fmt: skip
            alpha_ms += took
            if bars is not None:
                checked_bars.append(bars)
        report("simulate", 55.0, f"alpha evaluated in {alpha_ms} ms")
        token.check()
        result = _core.simulate_book(
            _core_book(mapping), _core_legs(prepared, weights), cancel=token
        )
        if results is not None:
            results["book"] = result
        report("store", 90.0, "")
        summary = {"name": name, **result.summary}
        texts: dict[int, Any] = {}
        equity = backtest_service.iso_table(result.equity, texts)
        series: dict[str, Any] = {"equity": equity}
        leg_diag: list[Mapping[str, Any]] = []
        for leg in legs:
            part = result.leg(leg.id)
            series[f"equity@{leg.id}"] = backtest_service.iso_table(part.equity, texts)
            series[f"trades@{leg.id}"] = backtest_service.iso_table(part.trades, texts)
            series[f"positions@{leg.id}"] = backtest_service.iso_table(part.positions, texts)
            leg_diag.append(part.diagnostics)
        events = _events(summary)
        days = summary["common_days"]
        times = (equity or {}).get("datetime") or []
        diagnostics = {
            "bars": days,
            "check_bars": min(checked_bars) if checked_bars else 0,
            "checked": bool(checked_bars),
            "fill_at": config.fill_at,
            "interval": "1d",
            "rejection_counts": _sum([d.get("rejection_counts", {}) for d in leg_diag]),
            "rule_counts": _sum([d.get("rule_counts", {}) for d in leg_diag]),
            "symbols": sum(int(d.get("symbols", 0)) for d in leg_diag),
            "too_short": any(bool(d.get("too_short")) for d in leg_diag),
            "alpha_ms": alpha_ms,
            "legs": len(legs),
        }
        changed = backtest_service.operators_changed(inputs.get("operators"), run_id)
        if changed:
            diagnostics["reuse"] = f"never: {changed}"
        duration = int((time.monotonic() - began) * 1000)
        out: dict[str, Any] = {
            "run_id": run_id,
            "alpha": name,
            "alpha_name": name,
            "dataset": datasets,
            "profile": profiles,
            "params": {},
            "data_fingerprint": fingerprints,
            "engine_version": version,
            "currency": summary["currency"],
            "period": {
                "start": times[0] if times else None,
                "end": times[-1] if times else None,
                "bars": days,
            },
            "metrics": summary["metrics"],
            "trades_count": sum(int(leg["fills"]) for leg in summary["legs"]),
            "diagnostics": diagnostics,
            "events": events,
            "equity_curve": backtest_service.equity_curve(equity or {}),
            "assumptions": summary["assumptions"],
            "duration_ms": duration,
            "saved": bool(save),
            "book": summary,
            "equity": equity if not save else None,
        }
        if changed or backtest_service.operators_problem(inputs):
            out["not_reused"] = changed or backtest_service.operators_problem(inputs)
        if save:
            body = backtest_service.canonical_json({k: v for k, v in out.items() if k != "equity"})
            store.finish_run(
                run_id,
                "succeeded",
                duration,
                metrics=summary["metrics"],
                diagnostics=diagnostics,
                events=events,
                series={k: v for k, v in series.items() if v is not None},
                artifacts=[
                    (
                        backtest_service.params_hash(prepared.mapping),
                        "main",
                        "result",
                        "json",
                        body.encode("utf-8"),
                    )
                ],
            )
        report("done", 100.0, "")
        return out
    except BaseException as exc:
        if save:
            cancelled = type(exc).__name__ == "CancelledError"
            store.finish_run(
                run_id,
                "cancelled" if cancelled else "failed",
                int((time.monotonic() - began) * 1000),
                error=None if cancelled else f"{type(exc).__name__}: {exc}",
            )
        raise


__all__ = [
    "CHECK_SCHEMA",
    "check",
    "mapping_of",
    "parse_book_json",
    "parse_book_text",
    "prepare",
    "refuse",
    "run_book",
]
