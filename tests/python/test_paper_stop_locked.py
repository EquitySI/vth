"""The stop control of a paper session (Spec 15 section 8) while the state file is busy.

Another program that holds the write lock of the state file is a second SQLite connection inside
``BEGIN IMMEDIATE``. The sessions replay a small sample dataset in a temporary home: no venue, no
account, no network.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import pytest

from vector_trading import _core
from vector_trading.services import data, paper
from vector_trading.services.settings import Settings, load_settings

BARS = 30
#: The first bar is only stored: a session decides from its second bar on.
WARM_UP = 1
ALPHA = """\
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="stop_probe", lookback=1)
def stop_probe(df: DataFrame) -> Series:
    return df["close"] * 0.0 + 0.1
"""


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    home = tmp_path_factory.mktemp("home")
    (home / "alphas").mkdir()
    (home / "alphas" / "stop_probe.py").write_text(ALPHA)
    made = load_settings({"VT_HOME": str(home)}).ensure()
    data.generate_sample(made, "sample_panel", 3, BARS, "60m", 7)
    return made


@pytest.fixture(autouse=True)
def no_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """The checks of the alpha before a start are not what is tested here."""
    monkeypatch.setattr(paper.paper_gate, "ready", lambda *args: None)


def session(
    settings: Settings, db: Path, on_bar: Callable[[int], None] | None = None, **options: Any
) -> dict[str, Any]:
    """Run a replay to its end; ``on_bar`` is called with the number of bars traded so far."""
    traded = 0

    def emit(kind: str, payload: dict[str, Any]) -> None:
        nonlocal traded
        if kind == "bar":
            traded += 1
            if on_bar is not None:
                on_bar(traded)

    opts = paper.PaperOptions(
        alpha="stop_probe",
        dataset="sample_panel",
        max_order_value=1e9,
        min_bars=WARM_UP + 1,
        db=db,
        **options,
    )
    feed = paper.DatasetFeed(settings, "sample_panel")
    return paper.run_paper(settings, opts, feed, _core.CancelToken(), emit)


@contextmanager
def held(db: Path, begin: str = "BEGIN IMMEDIATE") -> Iterator[None]:
    """Another program holds the write lock of ``db``."""
    with closing(sqlite3.connect(db, timeout=0, isolation_level=None)) as other:
        other.execute(begin)
        try:
            yield
        finally:
            other.execute("ROLLBACK")


def rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql).fetchall()


def test_a_stop_while_the_file_is_locked_ends_the_session_at_the_next_bar(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    failed: list[str] = []

    def on_bar(traded: int) -> None:
        if traded == 5:
            with held(db):
                try:
                    paper.set_control(db, "stopped")
                except sqlite3.OperationalError as exc:
                    failed.append(str(exc))

    summary = session(settings, db, on_bar)

    assert (failed, summary["bars_processed"], summary["stopped"]) == ([], 5, True)


def test_a_session_ends_while_the_lock_stays_with_another_program(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    other = sqlite3.connect(db, timeout=0, isolation_level=None)

    def on_bar(traded: int) -> None:
        if traded == 5:
            other.execute("BEGIN IMMEDIATE")
            db.with_name("STOP").touch()

    with closing(other):
        summary = session(settings, db, on_bar)
        assert other.in_transaction

    assert (summary["bars_processed"], summary["stopped"]) == (5, True)


def test_the_write_lock_is_free_while_the_alpha_runs(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "paper.sqlite3"
    real, free = paper.evaluate, []

    def evaluate(*args: Any) -> Any:
        try:
            with held(db):
                free.append(True)
        except sqlite3.OperationalError:
            free.append(False)
        return real(*args)

    monkeypatch.setattr(paper, "evaluate", evaluate)
    session(settings, db)

    assert free == [True] * (BARS - WARM_UP)


def test_status_and_table_answer_while_a_writer_holds_the_file(
    settings: Settings, tmp_path: Path
) -> None:
    db = tmp_path / "paper.sqlite3"
    seen: list[Any] = []

    def on_bar(traded: int) -> None:
        if traded == 5:
            with held(db, "BEGIN EXCLUSIVE"):
                try:
                    seen.append(paper.status(db)["counts"]["decisions"])
                    seen.append(len(paper.read_table(db, "equity")["datetime"]))
                except sqlite3.OperationalError as exc:
                    seen.append(str(exc))

    session(settings, db, on_bar)

    assert seen == [5, 5]


def test_a_new_session_after_a_stop_trades_every_bar(settings: Settings, tmp_path: Path) -> None:
    db = tmp_path / "paper.sqlite3"

    def stop(traded: int) -> None:
        if traded == 5:
            paper.set_control(db, "stopped")

    assert session(settings, db, stop)["bars_processed"] == 5

    fresh = session(settings, db, new_session=True)

    assert (fresh["bars_processed"], fresh["stopped"]) == (BARS - WARM_UP, False)
    assert not db.with_name("STOP").exists()
