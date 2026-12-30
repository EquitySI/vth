"""The alpha library: every alpha with the facts of its backtests (Spec 26 section 5.6).

One row per alpha file: its parameters and the metrics of its latest successful backtest, so the
list can be searched, filtered and sorted without opening a run; with a window, the runs created
inside it only. Here too: ``alphas duplicate`` (a copy of the file under a new name) and
``alphas archive`` / ``unarchive`` (the file moves to ``alphas/.archive/`` and back, its runs and
kept sources stay)."""

from __future__ import annotations

import ast
import contextlib
import json
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import AlphaNotFoundError, ConfigError
from vector_trading.host import registry
from vector_trading.services import alphas as alpha_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

log = logging.getLogger("vector_trading.library")

#: The folder of the alphas directory that archived alpha files move to.
ARCHIVE = ".archive"
_DEF = re.compile(rb"(?:async\s+)?def\s+")

METRICS = (
    "total_return", "cagr", "sharpe_ratio", "sortino_ratio", "max_drawdown", "calmar_ratio",
    "turnover", "trades", "win_rate", "annual_volatility", "profit_factor",
)  # fmt: skip


def _modified(settings: Settings, file: str | None) -> str | None:
    if not file:
        return None
    path = Path(file) if Path(file).is_absolute() else settings.alphas_dir / file
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return None


def latest_runs(store: Store) -> dict[str, dict[str, Any]]:
    """The latest successful backtest of each alpha (by alpha name)."""
    out: dict[str, dict[str, Any]] = {}
    for run in store.backtest_summaries():  # newest first
        if run["state"] == "succeeded" and run["metrics"] and run["alpha"] not in out:
            out[run["alpha"]] = run
    return out


def _inside(created: str, since: str | None, until: str | None) -> bool:
    return (since is None or created >= since) and (until is None or created <= until)


def library(
    settings: Settings, store: Store, since: str | None = None, until: str | None = None
) -> list[dict[str, Any]]:
    """Every alpha with its run counts and the metrics of its latest successful backtest, over
    the runs created from ``since`` to ``until`` (``created`` texts, both included; ``None``
    leaves that side open)."""
    runs_by_alpha: dict[str, list[dict[str, Any]]] = {}
    for run in store.backtest_summaries():
        if _inside(run["created"], since, until):
            runs_by_alpha.setdefault(run["alpha"], []).append(run)
    rows = []
    for alpha in alpha_service.list_all(settings):
        runs = runs_by_alpha.get(alpha["name"], [])
        done = [r for r in runs if r["state"] == "succeeded" and r["metrics"]]
        last = runs[0] if runs else None
        shown = done[0] if done else None
        sharpes = [r["metrics"].get("sharpe_ratio") for r in done]
        rows.append(
            {
                "name": alpha["name"],
                "description": alpha.get("description") or "",
                "file": alpha.get("file"),
                "source_hash": alpha.get("source_hash"),
                "modified": _modified(settings, alpha.get("file")),
                "error": alpha.get("error"),
                "data": alpha.get("data"),
                "params": alpha.get("params") or [],
                "runs": len(runs),
                "succeeded": len(done),
                "last_run": (
                    {k: last[k] for k in ("id", "created", "state", "dataset", "profile")}
                    if last
                    else None
                ),
                "metrics_run": shown["id"] if shown else None,
                "metrics": {k: shown["metrics"].get(k) for k in METRICS} if shown else None,
                "best_sharpe": max((s for s in sharpes if s is not None), default=None),
                "profiles": sorted({r["profile"] for r in runs if r["profile"]}),
                "datasets": sorted({r["dataset"] for r in runs if r["dataset"]}),
            }
        )
    return rows


# ---- duplicate, archive, unarchive ---------------------------------------------------------------


def _given(call: ast.Call) -> ast.expr | None:
    """The name a ``register_alpha(...)`` call gives: its ``name=`` or first argument."""
    given = next((k.value for k in call.keywords if k.arg == "name"), None)
    return given if given is not None or not call.args else call.args[0]


def _registered(tree: ast.Module) -> list[str]:
    """The names every ``@register_alpha(...)`` of ``tree`` registers."""
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for call in node.decorator_list:
            if not isinstance(call, ast.Call):
                continue
            if getattr(call.func, "id", getattr(call.func, "attr", None)) != "register_alpha":
                continue
            given = _given(call)
            if given is None:
                out.add(node.name)
            elif isinstance(given, ast.Constant) and isinstance(given.value, str):
                out.add(given.value)
    return sorted(out)


def _locate(settings: Settings, name: str) -> tuple[Path, str, ast.Module]:
    """The file of the alpha ``name``, its text and its tree, read without running it; refused
    when the file registers another alpha too (archive and duplicate take a whole file)."""
    from vector_trading.services import alpha_setup

    path, source, _declared = alpha_setup.locate(settings, name)
    tree = ast.parse(source, filename=str(path))
    others = [n for n in _registered(tree) if n != name]
    if others:
        raise ConfigError(
            f"{path.name} also registers {', '.join(others)}: the command takes the whole file. "
            f"Move alpha '{name}' to a file of its own first."
        )
    return path, source, tree


def _free(settings: Settings, name: str) -> Path:
    """``<name>.py`` in the alphas directory, refused when the alpha or that file exists."""
    from vector_trading.services import alpha_setup

    try:
        taken = alpha_setup.locate(settings, name)[0]
    except AlphaNotFoundError:
        taken = None
    target = settings.alphas_dir / f"{name}.py"
    if taken is not None or target.exists():
        found = taken.name if taken is not None else target.name
        raise ConfigError(f"alpha '{name}' already exists ({found}). Pick another name.")
    return target


def renamed(source: str, tree: ast.Module, name: str, new: str) -> str:
    """``source`` with the alpha ``name`` registered as ``new``: the decorator's name (keyword
    or first argument) and, when it is named so, the function; every other byte stays."""
    fn, call = alpha_service.register_alpha_defs(tree, name)[0]
    raw = source.encode("utf-8")
    starts = [0]
    for line in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))

    def offset(line: int, column: int) -> int:  # ast columns are UTF-8 byte offsets
        return starts[line - 1] + column

    edits: list[tuple[int, int, bytes]] = []
    given = _given(call)
    if given is not None and given.end_lineno is not None and given.end_col_offset is not None:
        edits.append(
            (
                offset(given.lineno, given.col_offset),
                offset(given.end_lineno, given.end_col_offset),
                json.dumps(new).encode("utf-8"),
            )
        )
    if fn.name == name:
        found = _DEF.match(raw, offset(fn.lineno, fn.col_offset))
        if found is not None:
            edits.append((found.end(), found.end() + len(name.encode("utf-8")), new.encode()))
    for start, end, text in sorted(edits, reverse=True):
        raw = raw[:start] + text + raw[end:]
    return raw.decode("utf-8")


def owner(settings: Settings, name: str) -> dict[str, str | None] | None:
    """The owner of the alpha ``name`` (:func:`alpha_sources.owner`), with the name of an agent;
    the name of one that was deleted is null."""
    from vector_trading.services import alpha_sources
    from vector_trading.services.bots.model import load_bot
    from vector_trading.services.bots.paths import bots_root

    found = alpha_sources.owner(settings.db_path, name)
    if found is not None and found["kind"] == "agent":
        # a deleted agent or a damaged file has no name
        with contextlib.suppress(Exception):
            found["name"] = load_bot(bots_root(settings.home) / str(found["id"])).name
    return found


def duplicate(
    settings: Settings, name: str, new: str, saved_by: str | None = None
) -> dict[str, Any]:
    """Copy the file of the alpha ``name`` to ``<new>.py`` with the alpha registered as
    ``new``, and load it. The copy belongs to ``saved_by``, who makes it."""
    if not registry.NAME_RE.match(new):
        raise ConfigError(
            f"alpha name '{new}' is invalid. Use lower-case letters, digits and underscores."
        )
    _path, source, tree = _locate(settings, name)
    target = _free(settings, new)
    text = renamed(source, tree, name, new)
    saved = alpha_service.save_source(settings, new, text, None, saved_by)
    return {
        "name": new,
        "duplicate_of": name,
        "file": target.name,
        "etag": saved["etag"],
        "import_error": saved["import_error"],
    }


def _archive_dir(settings: Settings) -> Path:
    folder = settings.alphas_dir / ARCHIVE
    if folder.is_symlink():
        raise ConfigError(f"{folder} is a link; archive writes only inside the alphas directory.")
    return folder


def _move(path: Path, target: Path) -> None:
    """Move ``path`` to ``target``, never over a file that is there."""
    try:
        os.link(path, target)
    except FileExistsError:
        raise ConfigError(f"{target.name} is already in {target.parent}.") from None
    path.unlink()


def _forget(path: Path) -> None:
    for stale in [n for n, s in registry.ALPHAS.items() if s.file == str(path)]:
        registry.ALPHAS.pop(stale)


def archive(settings: Settings, name: str) -> dict[str, Any]:
    """Move the file of the alpha ``name`` to ``alphas/.archive/``; it leaves every list. Its
    source is kept first, like a delete (``alphas versions`` still reads it)."""
    path, _source, _tree = _locate(settings, name)
    folder = _archive_dir(settings)
    target = folder / path.name
    if target.exists():
        raise ConfigError(
            f"an archived {path.name} is already in {ARCHIVE}/. Unarchive or remove it first."
        )
    # a read keeps the source; a file that does not import has no version to keep
    with contextlib.suppress(AlphaNotFoundError, ConfigError):
        alpha_service.read_source(settings, name)
    folder.mkdir(exist_ok=True)
    _move(path, target)
    _forget(path)
    return {"name": name, "archived": True, "file": f"{ARCHIVE}/{path.name}"}


def unarchive(settings: Settings, name: str) -> dict[str, Any]:
    """Move the archived file of the alpha ``name`` back to the alphas directory and load it."""
    if not registry.NAME_RE.match(name):
        raise ConfigError(
            f"alpha name '{name}' is invalid. Use lower-case letters, digits and underscores."
        )
    folder = _archive_dir(settings)
    hits = []
    for path in sorted(folder.glob("*.py")) if folder.is_dir() else []:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        if alpha_service.register_alpha_defs(tree, name):
            hits.append(path)
    if not hits:
        raise AlphaNotFoundError(f"no archived alpha '{name}' in {folder}.")
    if len(hits) > 1:
        files = ", ".join(p.name for p in hits)
        raise ConfigError(f"alpha '{name}' is archived in several files ({files}). Keep one.")
    _free(settings, name)
    target = settings.alphas_dir / hits[0].name
    _move(hits[0], target)
    try:
        registry.load_file(target)
    except Exception as exc:  # the file is back; the listing shows the error
        log.warning("alpha %s did not load after unarchive: %s", name, exc)
    return {"name": name, "archived": False, "file": target.name}
