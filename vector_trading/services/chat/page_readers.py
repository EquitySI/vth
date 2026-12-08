"""The run and dataset readers of the page context, and what every reader writes with.

``page_context`` owns the route table, the address rules, the caps and the redaction. A reader
only puts lines into a :class:`Parts`; ``page_context`` redacts and cuts them before anything is
sent. A reader reads facts the object's own list already shows: never a price or a row, and it
never runs a query of the address.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from vector_trading.errors import ConfigError, DataError, StoreError

if TYPE_CHECKING:
    from vector_trading.services.settings import Settings

MAX_METRICS = 30
MAX_STEPS = 5
MAX_LIST = 50
NOT_FOUND = "status: not found"
OBJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
CORE, LIST, SOURCE = 0, 1, 2


class PageEnv(Protocol):
    """What a reader needs of a command environment: the settings and the run store."""

    @property
    def settings(self) -> Settings: ...

    @property
    def store(self) -> Any: ...


@dataclass(frozen=True)
class Url:
    """A checked page address: the decoded path and the query without the private keys.

    ``pairs`` holds every kept pair in the order of the address, ``value`` being ``None`` for a
    key written without ``=``.
    """

    path: str
    pairs: tuple[tuple[str, str | None], ...] = ()

    @property
    def query(self) -> Mapping[str, str]:
        """The first value of each key."""
        first: dict[str, str] = {}
        for key, value in self.pairs:
            first.setdefault(key, value or "")
        return first

    def values(self, key: str) -> list[str]:
        """Every non-empty value of ``key``, in the order of the address."""
        return [value for name, value in self.pairs if name == key and value]


@dataclass
class Line:
    text: str
    tier: int = CORE


@dataclass
class Parts:
    """What a route reader returns: the ids, the card summary and the lines of the block."""

    ids: dict[str, str] = field(default_factory=dict)
    summary: list[str] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    truncated: bool = False

    def core(self, text: str) -> None:
        self.lines.append(Line(text, CORE))

    def item(self, text: str) -> None:
        self.lines.append(Line(text, LIST))

    def source(self, text: str) -> None:
        self.lines.append(Line(text, SOURCE))

    def capped(self, items: list[str], limit: int, note: str) -> None:
        """List lines up to ``limit``; a longer list ends with one line that says how many."""
        for text in items[:limit]:
            self.item(text)
        if len(items) > limit:
            self.item(f"… ({len(items) - limit} more {note})")
            self.truncated = True


def one_line(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return " ".join(CONTROL.sub(" ", text).split())


def number(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.6g}"
    return "none" if value is None else one_line(value)


def scalars(table: Any) -> list[tuple[str, str]]:
    """The scalar entries of a metrics mapping, as ``(name, text)`` in stored order."""
    if not isinstance(table, dict):
        return []
    return [
        (one_line(k), number(v))
        for k, v in table.items()
        if v is None or isinstance(v, (bool, int, float, str))
    ]


def missing() -> Parts:
    """The reading of an object that does not resolve: the one line ``status: not found``."""
    parts = Parts()
    parts.core(NOT_FOUND)
    return parts


def run_lines(parts: Parts, run: dict[str, Any], *, with_alpha: bool = False) -> None:
    metrics = scalars(run.get("metrics"))
    head = " · ".join(
        one_line(x) for x in (run.get("id"), run.get("kind"), run.get("state"), run.get("created"))
    )
    parts.core(f"run: {head}" + (f" · alpha {one_line(run.get('alpha'))}" if with_alpha else ""))
    if metrics:
        parts.core("metrics:")
        parts.capped([f"  {k}: {v}" for k, v in metrics], MAX_METRICS, "metrics")
    best = dict(metrics).get("sharpe")
    first = ("sharpe", best) if best is not None else (metrics[0] if metrics else None)
    note = f" · {first[0]} {first[1]}" if first else ""
    parts.summary.append(f"run: {one_line(run.get('id'))}{note}")
    if run.get("error"):
        parts.core(f"error: {one_line(run['error'])}")


def read_run(env: PageEnv, url: Url, run_id: str) -> Parts:
    parts = Parts()
    run: dict[str, Any] | None = None
    try:
        run = env.store.get_run(run_id) if OBJECT_ID.fullmatch(run_id) else None
    except (StoreError, ConfigError):
        run = None
    if run is None:
        return missing()
    parts.ids["run"] = str(run["id"])
    parts.core(f"alpha: {one_line(run.get('alpha'))}")
    parts.core(f"dataset: {one_line(run.get('dataset'))}")
    parts.core(f"profile: {one_line(run.get('profile'))}")
    run_lines(parts, run)
    if run.get("kind") in ("optimize", "optimization"):
        try:
            total, steps = env.store.list_steps(str(run["id"]), page_size=MAX_STEPS)
        except (StoreError, ConfigError):
            total, steps = 0, []
        if steps:
            parts.core(f"steps (top {len(steps)} of {total}):")
        for step in steps[:MAX_STEPS]:
            params = one_line(step.get("params"))
            test = ", ".join(f"{k}={v}" for k, v in scalars(step.get("test_metrics"))[:6])
            parts.item(f"  rank {number(step.get('rank'))}: {params} · test {test or 'none'}")
        if total > len(steps):
            parts.truncated = True
    return parts


def read_dataset(env: PageEnv, url: Url, dataset_id: str) -> Parts:
    """The facts of a dataset or panel, its venues and the view the address shows."""
    from vector_trading.services import catalog, data

    parts = Parts()
    if not data.ID_RE.match(dataset_id):
        return missing()
    try:
        info = data.dataset_info(env.settings, dataset_id)
        columns = catalog.columns(env.settings, dataset_id)
    except (DataError, ConfigError, OSError):
        return missing()
    parts.ids["dataset"] = dataset_id
    symbols = [str(s) for s in info.get("symbols") or []]
    for key in ("id", "rows", "interval", "start", "end", "source", "kind", "market"):
        parts.core(f"{key}: {number(info.get(key))}")
    venues = [f"{v['source']} {v['market']}".strip() for v in info.get("venues") or []]
    parts.core(f"venues: {one_line(', '.join(venues)) or 'none'}")
    if url.pairs:
        _view_lines(parts, url)
    parts.core(f"symbols ({len(symbols)}):")
    parts.capped([f"  {one_line(s)}" for s in symbols], MAX_LIST, "symbols")
    parts.core(f"columns ({len(columns)}):")
    parts.capped(
        [f"  {one_line(c['name'])} ({one_line(c['dtype'])})" for c in columns],
        MAX_LIST,
        "columns",
    )
    if url.query.get("view") == "sql":
        _sql_lines(parts, url.query.get("sql", ""))
    parts.summary.append(f"dataset: {dataset_id} · {number(info.get('rows'))} rows")
    return parts


def _view_lines(parts: Parts, url: Url) -> None:
    """The view of a dataset address: its name, the symbols chosen and the filters in words."""
    parts.core(f"view: {one_line(url.query.get('view') or 'table')}")
    chosen = [
        one_line(name)
        for key in ("symbols", "symbol")
        for value in url.values(key)
        for name in value.split(",")
        if name.strip()
    ]
    if chosen:
        more = f" … ({len(chosen) - MAX_LIST} more)" if len(chosen) > MAX_LIST else ""
        parts.core(f"symbols: {', '.join(chosen[:MAX_LIST])}{more}")
        parts.truncated = parts.truncated or bool(more)
    # ``column:op:value``; a value may hold ':' itself, such as a time.
    filters = [f"filter: {one_line(' '.join(f.split(':', 2)))}" for f in url.values("filter")]
    parts.capped(filters, MAX_LIST, "filters")


def _sql_lines(parts: Parts, sql: str) -> None:
    """The SQL text of the address as source lines. It is never run."""
    if not sql.strip():
        return
    parts.core("sql:")
    for text in sql.splitlines():
        parts.source("  " + text.replace("\t", "    "))
