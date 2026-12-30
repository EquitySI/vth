"""What an empty chat suggests (Spec 29 section 5.5): three sentences by what the home has.

The dataset files and alpha files are counted by their names and one row of a good backtest is
looked for. No file is opened, no alpha runs and no model is asked.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
from pathlib import Path
from typing import Any, Final

from vector_trading.services.settings import Settings

__all__ = ["ITEMS", "suggestions"]

#: The sentences of each basis. The web page has a Vietnamese one for each.
ITEMS: Final[dict[str, tuple[str, str, str]]] = {
    "no_data": (
        "Help me get my first dataset",
        "What can you do for me here?",
        "What data do I need for a first test?",
    ),
    "no_alpha": (
        "Write a simple momentum alpha for my data",
        "What is in my newest dataset?",
        "What makes a good first alpha?",
    ),
    "no_run": (
        "Run a backtest of my newest alpha",
        "Explain what my newest alpha does",
        "Check my newest alpha for look-ahead",
    ),
    "ready": (
        "How did paper do overnight?",
        "Explain the drawdown of my last run",
        "What should I look at first today?",
    ),
}

#: A dataset file, by the rule of ``data list`` (``data_read.ID_RE``, whose module loads Polars).
_DATASET: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.(parquet|csv)")
_ALPHA: Final = re.compile(r"[^_.].*\.py")


def _has_file(folder: Path, name: re.Pattern[str]) -> bool:
    try:
        return any(name.fullmatch(path.name) and path.is_file() for path in folder.iterdir())
    except OSError:
        return False


def _has_backtest(db_path: Path) -> bool:
    if not db_path.is_file():
        return False
    with (
        contextlib.suppress(sqlite3.Error),
        contextlib.closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)) as conn,
    ):
        query = "SELECT 1 FROM runs WHERE kind = 'backtest' AND state = 'succeeded' LIMIT 1;"
        return conn.execute(query).fetchone() is not None
    return False


def suggestions(settings: Settings) -> dict[str, Any]:
    """``{basis, items}``: the first thing the home lacks, or ``ready``, and its sentences."""
    if not _has_file(settings.data_dir, _DATASET):
        basis = "no_data"
    elif not _has_file(settings.alphas_dir, _ALPHA):
        basis = "no_alpha"
    elif not _has_backtest(settings.db_path):
        basis = "no_run"
    else:
        basis = "ready"
    return {"basis": basis, "items": list(ITEMS[basis])}
