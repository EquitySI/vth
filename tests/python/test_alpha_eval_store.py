"""The ``alpha_evals`` records and the switch file (Spec 29 section 9)."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.alpha_eval import store as evals
from vector_trading.services.chat.store import ChatStore


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 30, 8, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _rec(alpha: str, state: str = "queued", reason: str | None = None) -> evals.NewRecord:
    return evals.NewRecord("a.py", alpha, "changed", "h0", "h1", state, reason)


def _setup(tmp_path: Path) -> tuple[ChatStore, evals.EvalStore, Clock, str]:
    db = tmp_path / "chat" / "chat.sqlite3"
    chat = ChatStore(db)
    session = chat.create_session(harness="claude", model="m")
    clock = Clock()
    return chat, evals.EvalStore(db, clock), clock, session.id


def _turn(store: evals.EvalStore, session_id: str, *records: evals.NewRecord) -> str:
    return store.add_turn(
        records,
        session_id=session_id,
        message_id="m1",
        bot_id=None,
        schedule_id=None,
        origin="local",
    )


def test_the_table_appears_in_an_existing_chat_database(tmp_path: Path) -> None:
    db = tmp_path / "chat.sqlite3"
    ChatStore(db).create_session(harness="claude", model="m")
    evals.EvalStore(db)
    with sqlite3.connect(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 1
    assert {"sessions", "messages", "alpha_evals"} <= tables


def test_records_of_a_turn_are_written_together(tmp_path: Path) -> None:
    _, store, _, sid = _setup(tmp_path)
    turn = _turn(store, sid, _rec("a"), _rec("b", "skipped", "removed"))
    rows = store.turn_rows(turn)
    assert [(r["alpha"], r["state"], r["reason"]) for r in rows] == [
        ("a", "queued", None),
        ("b", "skipped", "removed"),
    ]
    assert rows[1]["finished_at"] is not None and rows[0]["finished_at"] is None
    assert store.open_turns() == {turn}


def test_a_record_cannot_be_created_running_or_done(tmp_path: Path) -> None:
    _, store, _, sid = _setup(tmp_path)
    with pytest.raises(ConfigError):
        _turn(store, sid, _rec("a"), _rec("b", "done"))
    assert store.rows() == []


LEGAL = {("queued", "running"), ("queued", "skipped"), ("queued", "failed")}
LEGAL |= {("running", "done"), ("running", "failed"), ("running", "timeout")}


@pytest.mark.parametrize("start", ["queued", "running", "done", "failed", "timeout", "skipped"])
@pytest.mark.parametrize("to", ["queued", "running", "done", "failed", "timeout", "skipped"])
def test_every_illegal_move_is_refused(tmp_path: Path, start: str, to: str) -> None:
    _, store, _, sid = _setup(tmp_path)
    turn = _turn(store, sid, _rec("a"))
    rid = store.turn_rows(turn)[0]["id"]
    path = {
        "queued": [],
        "running": ["running"],
        "done": ["running", "done"],
        "failed": ["failed"],
        "timeout": ["running", "timeout"],
        "skipped": ["skipped"],
    }[start]
    for step in path:
        store.move(rid, step)
    if (start, to) in LEGAL:
        store.move(rid, to, reason="r", after_json={"cagr": 0.1})
        row = store.turn_rows(turn)[0]
        assert row["state"] == to
        assert evals.public(row)["after"] == {"cagr": 0.1}
    else:
        with pytest.raises(ConfigError):
            store.move(rid, to)
        assert store.turn_rows(turn)[0]["state"] == start


def test_deleting_a_session_deletes_its_records(tmp_path: Path) -> None:
    chat, store, _, sid = _setup(tmp_path)
    other = chat.create_session(harness="claude", model="m").id
    _turn(store, sid, _rec("a"))
    _turn(store, other, _rec("b"))
    chat.delete_session(sid)
    assert [r["alpha"] for r in store.rows()] == ["b"]


def test_a_stale_running_record_fails_interrupted(tmp_path: Path) -> None:
    _, store, clock, sid = _setup(tmp_path)
    turn = _turn(store, sid, _rec("a"))
    rid = store.turn_rows(turn)[0]["id"]
    store.move(rid, "running")
    clock.now += timedelta(seconds=evals.STALE_SECONDS - 1)
    assert store.mark_stale() == 0
    clock.now += timedelta(seconds=2)
    assert store.mark_stale() == 1
    row = store.turn_rows(turn)[0]
    assert (row["state"], row["reason"]) == ("failed", "interrupted")


def test_a_stale_queued_record_fails_never_started(tmp_path: Path) -> None:
    _, store, clock, sid = _setup(tmp_path)
    turn = _turn(store, sid, _rec("a"))
    clock.now += timedelta(seconds=evals.LOCK_WAIT_SECONDS + evals.TURN_SECONDS - 1)
    assert store.mark_stale() == 0
    clock.now += timedelta(seconds=2)
    assert store.mark_stale() == 1
    row = store.turn_rows(turn)[0]
    assert (row["state"], row["reason"]) == ("failed", "never started")
    assert store.open_turns() == set()


def test_rows_filter_by_session_and_show_the_benchmark(tmp_path: Path) -> None:
    chat, store, clock, sid = _setup(tmp_path)
    other = chat.create_session(harness="claude", model="m").id
    turn = _turn(store, sid, _rec("a"))
    clock.now += timedelta(seconds=1)
    _turn(store, other, _rec("b"))
    rid = store.turn_rows(turn)[0]["id"]
    store.move(
        rid,
        "running",
        benchmark_run_id="r1",
        request_json='{"alpha": "a", "dataset": "d", "profile": "p", "params": {}}',
    )
    assert [r["alpha"] for r in store.rows()] == ["b", "a"]
    assert [r["alpha"] for r in store.rows(limit=1)] == ["b"]
    shown = evals.public(store.rows(session_id=sid)[0])
    assert shown["benchmark"] == {"run_id": "r1", "dataset": "d", "profile": "p"}
    assert "request_json" not in shown and shown["check"] is None


def test_the_switch_is_off_without_a_file_and_with_a_broken_one(tmp_path: Path) -> None:
    assert evals.enabled(tmp_path) is False
    folder = evals.evals_dir(tmp_path)
    folder.mkdir()
    (folder / "settings.json").write_text("{broken")
    assert evals.enabled(tmp_path) is False
    (folder / "settings.json").write_text('{"v": 2, "enabled": true}')
    assert evals.enabled(tmp_path) is False
    (folder / "settings.json").write_text('{"v": 1, "enabled": "yes"}')
    assert evals.enabled(tmp_path) is False


def test_the_switch_persists_with_mode_0600(tmp_path: Path) -> None:
    evals.set_enabled(tmp_path, True)
    assert evals.enabled(tmp_path) is True
    path = evals.evals_dir(tmp_path) / "settings.json"
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
        assert evals.evals_dir(tmp_path).stat().st_mode & 0o777 == 0o700
    evals.set_enabled(tmp_path, False)
    assert evals.enabled(tmp_path) is False
