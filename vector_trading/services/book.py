"""Books: read the book file, check it, run it through the core and store one run (Spec 10
section 13).

A book is one backtest of one or two legs, each with its own profile and dataset and one of an
alpha, a saved strategy version (``strategy: NAME@V``) or a hedge rule. This module reads the
mapping (a YAML or JSON file, or the JSON the book form sends), resolves every leg's profile and
dataset, adds the problems the core cannot see (unknown profiles, datasets, alphas and versions, a
strategy leg that changes what its version pins, the sidecar's ``scale``) and asks the core for its
own problems (``_core.check_book``); ``book_run`` evaluates each alpha and strategy leg's weights,
runs ``_core.simulate_book`` and stores the run. Every rule of a book is the core's; nothing is
recomputed here.
"""

from __future__ import annotations

import json
import struct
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
from vector_trading.services import dataset_meta, session_day, strategy_run
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings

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
LEG_FIELDS = (
    "id", "profile", "dataset", "alpha", "params", "strategy", "hedge", "weight", "risk",
)  # fmt: skip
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
    #: The strategy version of a ``strategy`` leg (``strategy_run.VersionRun``), with its members.
    version: Any = None
    #: False when a field has the wrong type: the core cannot read the leg's mapping.
    typed: bool = True

    @property
    def hedge(self) -> Any:
        return self.raw.get("hedge")

    @property
    def alpha(self) -> str | None:
        found = self.raw.get("alpha")
        return found if isinstance(found, str) else None

    @property
    def strategy(self) -> str | None:
        found = self.raw.get("strategy")
        return found if isinstance(found, str) else None

    @property
    def evaluated(self) -> bool:
        """Whether alpha code gives the leg's weights: an alpha leg or a strategy leg."""
        return bool(self.alpha or self.strategy)

    @property
    def alpha_name(self) -> str | None:
        """The alpha the leg's result names: the alpha, or ``NAME@V`` of a strategy leg."""
        return self.version.name if self.version is not None else self.alpha

    @property
    def risk(self) -> Any:
        """The leg's ``RiskConfig`` mapping: a strategy leg without one takes its version's."""
        found = self.raw.get("risk")
        if found is None and self.version is not None:
            return dict(self.version.risk)
        return found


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
    for key in ("alpha", "strategy"):
        if raw.get(key) is not None and not isinstance(raw[key], str):
            _add(problems, f"{at}.{key}", "must be text.")
            leg.typed = False
    if raw.get("strategy") is not None:
        if raw.get("alpha") is not None or raw.get("hedge") is not None:
            _add(problems, f"{at}.strategy", "A leg has one of alpha, strategy and hedge.")
            leg.typed = False
        if raw.get("params") is not None:
            _add(problems, f"{at}.params", "A strategy leg takes no params: its version pins them.")
    return leg


def _resolve_strategy(settings: Settings, leg: Leg, problems: list[Problem]) -> None:
    """The version of a strategy leg, with its members loaded from the source store, and the pins
    the leg would change (Spec 10 section 13.2). Its profile is the version's pinned one."""
    ref = leg.strategy
    if ref is None or not leg.typed:
        return
    at = f"legs[{leg.index}]"
    try:
        leg.version = strategy_run.load(settings, ref)
    except VectorTradingError as exc:
        _add(problems, f"{at}.strategy", str(exc))
        return
    changed = strategy_run.leg_problems(
        leg.version, leg.profile_id, leg.dataset_id, leg.raw.get("risk")
    )
    for key, message in changed:
        _add(problems, f"{at}.{key}", message)
    if any(key == "profile" for key, _ in changed) or not leg.profile_id:
        return
    profile = leg.version.profile
    if profile.kind not in LEG_KINDS:
        _add(
            problems,
            f"{at}.profile",
            f"Profile '{leg.profile_id}' is kind {profile.kind}; a book takes kind "
            f"{' or '.join(LEG_KINDS)} profiles in this version.",
        )
        return
    leg.profile = profile


def _resolve_profile(settings: Settings, leg: Leg, problems: list[Problem]) -> None:
    at = f"legs[{leg.index}].profile"
    name = leg.profile_id
    if not name or leg.strategy is not None:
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
    """The leg's bars, on the trading day of its profile. A futures leg keeps its ``contract``
    column (Spec 10 section 13.4)."""
    if leg.profile is None or leg.profile.kind != "future":
        return data_service.load_panel(settings, leg.dataset_id, profile=leg.profile)
    frame = data_service.read_frame(settings, leg.dataset_id).sort(["symbol", "datetime"])
    interval = data_service.dataset_info(settings, leg.dataset_id)["interval"]
    panel = _core._panel_from_bytes(_panel_bytes(frame), interval or "1d")
    return session_day.on_profile_day(panel, leg.profile)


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
            _resolve_strategy(settings, leg, problems)
            _resolve_profile(settings, leg, problems)
            _resolve_data(settings, leg, problems)
            _resolve_alpha(settings, leg, problems)
            legs.append(leg)
    return Prepared(book, legs, problems, complete)


def core_book(mapping: Mapping[str, Any]) -> dict[str, Any]:
    """The book mapping the core reads: the book file without its legs."""
    return {k: v for k, v in mapping.items() if k != "legs"}


def core_legs(prepared: Prepared, weights: Mapping[int, Any]) -> list[dict[str, Any]]:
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
                "risk": leg.risk,
                "dataset": leg.dataset_id,
                "alpha_name": leg.alpha_name,
                "params": leg.params if leg.alpha else None,
                "data_fingerprint": leg.fingerprint,
            }
        )
    return out


def _placeholders(prepared: Prepared) -> dict[int, Any]:
    """Weights of zero for each alpha and strategy leg, so the core can check a book that nothing
    evaluated."""
    return {
        leg.index: leg.df["close"] * 0.0
        for leg in prepared.legs
        if leg.evaluated and leg.df is not None
    }


def check(settings: Settings, mapping: Mapping[str, Any]) -> tuple[Prepared, list[Problem]]:
    """Every problem of a book, computing nothing: no alpha runs and nothing is simulated.

    The service's problems come first, then the core's. The core reads a book only when every leg
    is a mapping of the right types with its profile and its bars, so when one is not, its own
    problems follow once those are fixed."""
    prepared = prepare(settings, mapping)
    problems = list(prepared.problems)
    if prepared.resolved:
        found = _core.check_book(core_book(mapping), core_legs(prepared, _placeholders(prepared)))
        problems += [{"field": p["field"] or "book", "message": p["message"]} for p in found]
    return prepared, problems


__all__ = [
    "CHECK_SCHEMA",
    "check",
    "mapping_of",
    "parse_book_json",
    "parse_book_text",
    "prepare",
    "refuse",
]
