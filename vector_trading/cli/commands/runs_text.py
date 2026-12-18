"""The text of ``runs``: the metrics line, the steps, the curve and the legs of a book run."""

from typing import Any

from vector_trading.cli import metrics_line, render
from vector_trading.errors import ConfigError

#: The name of a book run whose book file has none (``services/book.py`` ``DEFAULT_NAME``).
BOOK_NAME = "book"


def line(metrics: dict[str, Any] | None) -> str:
    """The metrics line of a stored result; ``-`` for one with none of its keys (a failed run,
    an optimization as a whole)."""
    if not metrics or not any(key in metrics for key in metrics_line.KEYS):
        return "-"
    return metrics_line.text(metrics)


def with_line_keys(step: dict[str, Any]) -> dict[str, Any]:
    """A step whose train and test metrics hold every key of the metrics line."""
    return {
        **step,
        "train_metrics": metrics_line.fill(step.get("train_metrics")),
        "test_metrics": metrics_line.fill(step.get("test_metrics")),
    }


def curve_steps(steps: list[dict[str, Any]], curves: set[str]) -> set[int]:
    """The indexes of the steps that hold an equity curve. ``steps`` are every step of the run
    and ``curves`` the ``params_hash`` of the curves kept (the best few). A grid that repeats a
    parameter set keeps its curve on the step of its lowest index, so a repeat has none."""
    from vector_trading.services.backtest import params_hash

    first: dict[str, int] = {}
    for step in steps:
        tag = params_hash(step.get("params") or {})
        if tag in curves:
            index = int(step.get("index") or 0)
            first[tag] = min(first.get(tag, index), index)
    return set(first.values())


def trials(run_id: str, steps: list[dict[str, Any]], curved: set[int]) -> list[dict[str, Any]]:
    """Each step as a trial: with every key of the metrics line, its id ``<run>#<index>`` and
    ``curve_run``, the run that holds its equity curve (null when none was kept)."""
    out = []
    for step in steps:
        index = int(step.get("index") or 0)
        out.append(
            {
                **with_line_keys(step),
                "id": f"{run_id}#{index}",
                "curve_run": run_id if index in curved else None,
            }
        )
    return out


def step_lines(steps: list[dict[str, Any]]) -> str:
    """A train line and a test line of every step that has them (Spec 16 section 17.5)."""
    rows = [
        {"rank": s.get("rank"), "split": split, "line": line(s[f"{split}_metrics"])}
        for s in steps
        for split in ("train", "test")
        if s.get(f"{split}_metrics") is not None
    ]
    if not rows:
        return ""
    columns = [("rank", "Rank", "r"), ("split", "Split", "l"), ("line", "Metrics", "l")]
    return "Metrics line\n" + render.table(rows, columns)


def steps_text(
    steps: list[dict[str, Any]], order_by: str, total: int, page: int, page_size: int
) -> str:
    from vector_trading.services.store import step_value

    rows = [
        {
            "rank": s.get("rank"),
            "params": s.get("params"),
            "train": s.get("train"),
            "test": s.get("test"),
            "trades": s.get("trades"),
            "order": step_value(s, order_by),
        }
        for s in steps
    ]
    columns = [
        ("rank", "Rank", "r"),
        ("params", "Params", "l"),
        ("train", "Train", "r"),
        ("test", "Test", "r"),
        ("trades", "Trades", "r"),
    ]
    if order_by not in ("rank", "train", "test", "trades"):
        columns.append(("order", order_by, "r"))
    footer = f"{total} steps, page {page}" + (
        f" (next: --page {page + 1})" if page * page_size < total else ""
    )
    return render.join("Steps\n" + render.table(rows, columns), step_lines(steps), footer)


def curve_line(curve: dict[str, dict[str, list[Any]]]) -> str:
    if not curve:
        return "Curve: none stored"
    parts = [f"{name} {len(table.get('datetime', []))} points" for name, table in curve.items()]
    return "Curve: " + ", ".join(parts)


def book_summary(request: dict[str, Any]) -> dict[str, Any] | None:
    """``{"name", "legs"}`` of a book run's request; ``None`` for a run of one profile."""
    book = request.get("book")
    if not isinstance(book, dict):
        return None
    name, legs = book.get("name"), book.get("legs")
    return {
        "name": name if isinstance(name, str) and name else BOOK_NAME,
        "legs": len(legs) if isinstance(legs, list) else 0,
    }


def leg_table(run: dict[str, Any], what: str, leg: str) -> str:
    """The name a leg's table is stored under, ``equity@hedge``."""
    summary = book_summary(run.get("request") or {})
    if summary is None:
        raise ConfigError(f"run '{run['id']}' is not a book run: --leg names a leg of a book.")
    legs = [item.get("id") for item in (run["request"]["book"].get("legs") or [])]
    if leg not in legs:
        raise ConfigError(
            f"the book of run '{run['id']}' has no leg '{leg}'. Its legs are: "
            f"{', '.join(str(i) for i in legs)}."
        )
    return f"{what}@{leg}"


def book_legs_text(book: dict[str, Any] | None) -> str:
    """One line per leg of a book run, under the book's own line."""
    if book is None:
        return ""
    rows = [
        {
            "leg": leg["id"],
            "kind": leg["kind"],
            "profile": leg["profile"],
            "dataset": leg["dataset"],
            "weight": render.pct(leg["weight"], signed=False),
            "line": line(leg["metrics"]),
        }
        for leg in book["legs"]
    ]
    columns = [
        ("leg", "Leg", "l"),
        ("kind", "Kind", "l"),
        ("profile", "Profile", "l"),
        ("dataset", "Dataset", "l"),
        ("weight", "Weight", "r"),
        ("line", "Metrics", "l"),
    ]
    assumptions = "\n".join(["Assumptions", *book["assumptions"]])
    return render.join(
        f"Book {book['name']}  {book['common_days']} common days",
        render.table(rows, columns),
        assumptions,
    )
