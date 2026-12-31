"""In-app alerts: the store's rules, the cleaned texts and the producers (Spec 30 section 14).

Every database here lives in a temporary home; the clock is a fake one.
"""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from vector_trading import _core
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.host import registry
from vector_trading.services import alerts, paper
from vector_trading.services import data as data_service
from vector_trading.services.alert_check import scheduled_turn_lost
from vector_trading.services.alerts import AlertNotFound, AlertStore, clean
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
START = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def tick(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "data" / "vt.sqlite"


@pytest.fixture
def box(path: Path, clock: Clock) -> AlertStore:
    return AlertStore(path, clock)


def record(
    box: AlertStore,
    object: str = "p_1",
    kind: str = "paper_stopped",
    severity: str = "info",
    **extra: Any,
) -> str | None:
    return box.record(
        kind,
        severity,
        object,
        object,
        "/paper",
        extra.pop("subject", f"{object} stopped"),
        extra.pop("message", "It stopped."),
        extra.pop("details", {"session": object}),
        **extra,
    )


def ids(listing: dict[str, Any]) -> list[str]:
    return [item["id"] for item in listing["items"]]


# -- the alert and the list -----------------------------------------------------------------------


def test_an_alert_has_the_fields_of_section_14_3(box: AlertStore) -> None:
    assert record(box, details={"session": "p_1", "bars": 3, "error": None}) == "al_1"
    listing = box.list()
    assert listing["items"] == [
        {
            "id": "al_1",
            "kind": "paper_stopped",
            "severity": "info",
            "subject": "p_1 stopped",
            "message": "It stopped.",
            "time": "2026-12-06T09:00:00Z",
            "read": False,
            "read_at": None,
            "count": 1,
            "ref": "p_1",
            "link": "/paper",
            "details": {"session": "p_1", "bars": 3, "error": None},
        }
    ]
    assert {k: v for k, v in listing.items() if k != "items"} == {
        "unread": 1,
        "total": 1,
        "worst": "info",
        "newest": "al_1",
        "by_severity": {"info": 1, "warning": 0, "critical": 0},
        "next": None,
    }


def test_an_empty_home_answers_the_empty_list(box: AlertStore) -> None:
    assert box.list() == {
        "unread": 0,
        "total": 0,
        "worst": None,
        "newest": None,
        "by_severity": {"info": 0, "warning": 0, "critical": 0},
        "next": None,
        "items": [],
    }


def test_the_list_is_newest_first_and_pages_with_before(box: AlertStore) -> None:
    for n in range(5):
        record(box, f"p_{n}")
    first = box.list(limit=2)
    assert ids(first) == ["al_5", "al_4"] and first["next"] == "al_4" and first["total"] == 5
    second = box.list(limit=2, before=first["next"])
    assert ids(second) == ["al_3", "al_2"] and second["next"] == "al_2"
    last = box.list(limit=2, before=second["next"])
    assert ids(last) == ["al_1"] and last["next"] is None


def test_the_order_is_the_recording_order_not_the_time(box: AlertStore, clock: Clock) -> None:
    record(box, "p_1")
    clock.tick(hours=-1)
    record(box, "p_2")
    assert ids(box.list()) == ["al_2", "al_1"]


def test_limit_0_answers_the_counts_with_no_items(box: AlertStore) -> None:
    record(box, "p_1", severity="critical")
    record(box, "p_2")
    assert box.list(limit=0) == {
        "unread": 2,
        "total": 2,
        "worst": "critical",
        "newest": "al_2",
        "by_severity": {"info": 1, "warning": 0, "critical": 1},
        "next": None,
        "items": [],
    }


@pytest.mark.parametrize("limit", [-1, 201])
def test_a_limit_outside_0_to_200_is_a_config_error(box: AlertStore, limit: int) -> None:
    with pytest.raises(ConfigError, match="0 to 200"):
        box.list(limit=limit)


@pytest.mark.parametrize("bad", ["12", "al_", "al_1x", "al_-1", "AL_1", "al_" + "9" * 19, ""])
def test_a_malformed_id_is_a_config_error(box: AlertStore, bad: str) -> None:
    with pytest.raises(ConfigError, match="al_ and digits"):
        box.mark_read(bad)
    with pytest.raises(ConfigError, match="al_ and digits"):
        box.list(before=bad)


def test_unread_filters_the_items_and_the_total(box: AlertStore) -> None:
    record(box, "p_1", severity="critical")
    record(box, "p_2")
    box.mark_read("al_1")
    listing = box.list(unread=True)
    assert ids(listing) == ["al_2"]
    assert listing["total"] == 1 and listing["unread"] == 1 and listing["worst"] == "info"
    assert box.list()["total"] == 2


# -- marking read ---------------------------------------------------------------------------------


def test_one_alert_is_marked_read_once(box: AlertStore, clock: Clock) -> None:
    record(box, "p_1")
    record(box, "p_2")
    clock.tick(minutes=5)
    assert box.mark_read("al_1") == {"marked": 1, "unread": 1, "worst": "info", "newest": "al_2"}
    clock.tick(minutes=5)
    assert box.mark_read("al_1")["marked"] == 0
    old = box.list()["items"][1]
    assert old["read"] is True and old["read_at"] == "2026-12-06T09:05:00Z"


def test_through_marks_that_alert_and_every_older_unread_one(box: AlertStore) -> None:
    for n in range(4):
        record(box, f"p_{n}")
    box.mark_read("al_1")
    assert box.mark_read("al_3", through=True) == {
        "marked": 2,
        "unread": 1,
        "worst": "info",
        "newest": "al_4",
    }
    assert ids(box.list(unread=True)) == ["al_4"]


def test_an_unknown_or_replaced_id_is_alert_not_found(box: AlertStore) -> None:
    record(box, "p_1")
    record(box, "p_1")
    for gone in ("al_1", "al_99"):
        with pytest.raises(AlertNotFound, match="deleted or replaced") as info:
            box.mark_read(gone, through=True)
        assert info.value.details == {"id": gone}
    assert box.list()["unread"] == 1


# -- one unread alert per kind and object ---------------------------------------------------------


def test_an_event_replaces_the_unread_alert_of_its_kind_and_object(
    box: AlertStore, clock: Clock
) -> None:
    record(box, "p_1")
    record(box, "p_2")
    clock.tick(minutes=1)
    assert record(box, "p_1", subject=lambda count: f"{count} times") == "al_3"
    items = box.list()["items"]
    assert [i["id"] for i in items] == ["al_3", "al_2"]
    assert items[0]["count"] == 2 and items[0]["subject"] == "2 times"
    assert items[0]["time"] == "2026-12-06T09:01:00Z"
    record(box, "p_1", kind="paper_paused", severity="warning")
    assert box.list()["total"] == 3  # another kind is another alert


def test_a_read_alert_never_changes(box: AlertStore, clock: Clock) -> None:
    record(box, "p_1")
    box.mark_read("al_1")
    before = box.list()["items"][0]
    clock.tick(minutes=1)
    assert record(box, "p_1", message="Again.") == "al_2"
    newest, old = box.list()["items"]
    assert old == before and newest["count"] == 1


def test_a_sign_in_alert_is_raised_once_per_lost_session(box: AlertStore, clock: Clock) -> None:
    def ask(signed_in_at: str | None) -> str | None:
        return record(
            box,
            "dnse:main",
            kind="needs_sign_in",
            severity="warning",
            signed_in_at=signed_in_at,
        )

    assert ask("2026-12-06T08:00:00Z") == "al_1"
    clock.tick(minutes=1)
    assert ask("2026-12-06T08:00:00Z") is None
    box.mark_read("al_1")
    assert ask("2026-12-06T08:00:00+00:00") is None  # read or not
    assert ask(None) is None and ask("") is None  # no sign-in on record: one at all
    clock.tick(minutes=1)
    assert ask("2026-12-06T09:01:30Z") == "al_2"  # signed in after the alert, lost again
    assert box.list()["total"] == 2


# -- retention and limits -------------------------------------------------------------------------


def test_read_alerts_go_after_30_days_and_every_alert_after_90(
    box: AlertStore, clock: Clock
) -> None:
    record(box, "p_read")
    record(box, "p_unread")
    box.mark_read("al_1")
    clock.tick(days=30)
    record(box, "p_new")
    assert box.list()["total"] == 3  # exactly 30 days is not older than 30 days
    clock.tick(seconds=1)
    record(box, "p_later")
    assert [i["ref"] for i in box.list()["items"]] == ["p_later", "p_new", "p_unread"]
    clock.tick(days=60)
    record(box, "p_last")
    assert "p_unread" not in [i["ref"] for i in box.list()["items"]]


def test_only_the_500_newest_are_kept(box: AlertStore) -> None:
    for n in range(503):
        record(box, f"p_{n}")
    listing = box.list(limit=200)
    assert listing["total"] == 500 and listing["newest"] == "al_503"
    assert ids(box.list(before="al_5"))[-1] == "al_4"
    assert box.list(before="al_4")["items"] == []


def test_texts_and_details_are_cut_to_their_limits(box: AlertStore) -> None:
    long = "word " * 400
    record(
        box,
        subject=long,
        message=long,
        details={"error": long, "last_error": long, "a": long, "b": long, "c": long},
    )
    item = box.list()["items"][0]
    assert len(item["subject"]) == 80 and item["subject"].endswith("...")
    assert len(item["message"]) == 280 and item["message"].endswith("...")
    assert len(json.dumps(item["details"], separators=(",", ":")).encode()) <= 2048


def test_a_halt_reason_is_at_most_120_characters(box: AlertStore) -> None:
    record(box, "x:y", kind="live_halted", severity="critical", details={"reason": "why " * 99})
    assert len(box.list()["items"][0]["details"]["reason"]) == 120


def test_details_stay_flat_text_numbers_and_nulls(box: AlertStore) -> None:
    record(box, details={"a": float("nan"), "b": 1.5, "c": None, "d": ["x"], "e": "two\nlines"})
    assert box.list()["items"][0]["details"] == {
        "a": None,
        "b": 1.5,
        "c": None,
        "d": "['x']",
        "e": "two lines",
    }


# -- no paths and no secrets ----------------------------------------------------------------------

HEX = "9f2c4e8a1b7d3f60c5a4e2d19b8f7c36a0e5d4c3b2a19f8e7d6c5b4a39281706"
DEVICE = "Zk3-9qLm_T7vXe2RbHn8yCd4WsPa6JfUo1Ig0NxQtEz"


@pytest.mark.parametrize(
    ("text", "gone"),
    [
        ("No such file or directory: '/home/ann/vt/data/x.parquet'", "ann"),
        ("No such file: '/home/ann/My Documents/x.csv'", "Documents"),
        ("cannot read /var/lib/vt/secret.key now", "secret.key"),
        ("failed at path=/root/vt", "/root"),
        ("could not open ~/vt/data/vt.sqlite", "vt.sqlite"),
        ("bad file C:\\Users\\ann\\alpha.py", "ann"),
        ('File "alphas/mom.py", line 3', "mom.py"),
        ("read data/panels/x.parquet failed", "panels"),
        ("GET https://api.example.test/v1/order?signature=abc123 failed", "signature"),
        ("GET https://user:hunter2@example.test/ failed", "hunter2"),
        ("file:///home/ann/x was refused", "ann"),
        ("login failed: password=hunter2, retry", "hunter2"),
        ('bad body {"api_secret": "s3cr3t-value"}', "s3cr3t"),
        ("API_KEY: AbCd1234 rejected", "AbCd1234"),
        ("header Authorization: Bearer abc.def123 rejected", "def123"),
        ("sent Bearer abcdef123456 to it", "abcdef123456"),
        ("key sk-abc123def456 refused", "abc123"),
        ("key AKIAIOSFODNN7EXAMPLE refused", "IOSFODNN"),
        (f"signature {HEX} mismatch", HEX),
        (f"device token {DEVICE} revoked", DEVICE),
    ],
)
def test_paths_and_secrets_are_removed(text: str, gone: str) -> None:
    assert gone not in clean(text, 500)


@pytest.mark.parametrize(
    "text",
    [
        "name 'lookbak' is not defined",
        "dataset 'example_sim' not found",
        "the live feed timed out after 30 s",
        "BTC/USDT moved 1 / 2 of the way; n/a",
        "3 runs of mom_demo finished",
        "binance:main halted",
        "Stopped by its controls (STOP file) after 1204 bars; equity 8578.57.",
        "run 5c1e9a07d3b24f86 of a_rather_long_alpha_name_with_2_parts_and_more_v2",
    ],
)
def test_plain_words_are_kept(text: str) -> None:
    assert clean(text, 500) == text


def test_every_stored_text_is_cleaned(box: AlertStore, path: Path) -> None:
    leak = "password=hunter2 in '/home/ann/vt/alphas/x.py'"
    record(box, subject=leak, message=leak, details={"error": leak, "reason": leak})
    stored = "\n".join(sqlite3.connect(path).iterdump())
    assert "hunter2" not in stored and "/home/ann" not in stored
    assert "[redacted]" in stored and "[path]" in stored


def test_a_very_long_text_loses_its_last_partial_word() -> None:
    text = "x " * 2047 + "secretkey123456789012345678901234567890"
    assert "secretkey" not in clean(text, 10_000)


# -- the store file -------------------------------------------------------------------------------


def test_recording_never_touches_a_running_run(box: AlertStore, path: Path) -> None:
    store = Store(path)
    store.create_run("r_still_running", "backtest", {}, alpha="mom")
    record(box)
    box.list()
    box.mark_read("al_1")
    assert store.get_run("r_still_running")["state"] == "running"


def test_a_new_file_is_migrated_and_in_wal_mode(box: AlertStore, path: Path) -> None:
    assert record(box) == "al_1"
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] >= 4
    conn.close()


def test_a_failed_write_is_logged_and_returns_none(
    tmp_path: Path, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "data").write_text("a file where the folder should be")
    box = AlertStore(tmp_path / "data" / "vt.sqlite", clock)
    with caplog.at_level(logging.WARNING, logger="vector_trading.alerts"):
        assert record(box) is None
    assert "was not written" in caplog.text


def test_an_unknown_kind_or_severity_is_not_written(box: AlertStore) -> None:
    assert record(box, kind="surprise") is None
    assert record(box, severity="loud") is None
    assert box.list()["total"] == 0


def lock_after_migrate(path: Path, monkeypatch: pytest.MonkeyPatch) -> sqlite3.Connection:
    """Another opener takes the write lock of the new file right after this one migrated it,
    which is what a second process does when its own ``migrate`` runs then."""
    path.parent.mkdir(parents=True)
    other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    migrate = alerts.migrate

    def migrate_then_lock(db: Path) -> None:
        migrate(db)
        other.execute("BEGIN IMMEDIATE")

    monkeypatch.setattr(alerts, "migrate", migrate_then_lock)
    return other


def free_on_first_wait(other: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """``other`` ends its transaction when the alert store first waits for it, however slow the
    machine is. The returned list gets the length of each wait; no time passes in between."""
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        if other.in_transaction:
            other.execute("COMMIT")

    monkeypatch.setattr(alerts, "time", SimpleNamespace(monotonic=lambda: 0.0, sleep=sleep))
    return waits


def test_the_first_write_waits_for_another_opener_of_a_new_file(
    box: AlertStore, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with closing(lock_after_migrate(path, monkeypatch)) as other:
        waits = free_on_first_wait(other, monkeypatch)
        assert record(box) == "al_1"
        assert waits, "the write never found the file locked"
        assert other.execute("PRAGMA journal_mode").fetchone() == ("wal",)


def test_a_write_looks_for_a_free_file_in_short_even_steps(
    box: AlertStore, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SQLite's own wait looks every 100 ms: other writers, each done in a moment, then keep an
    alert out until its time is up."""
    assert record(box) == "al_1"
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        waits = free_on_first_wait(other, monkeypatch)
        assert record(box) == "al_2"
    assert waits == [alerts.BUSY_PAUSE_SECONDS]
    assert waits[0] <= 0.01


def test_the_first_write_stops_waiting_after_the_busy_time(
    box: AlertStore,
    path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(alerts, "BUSY_SECONDS", 0.2)
    caplog.set_level(logging.WARNING, logger="vector_trading.alerts")
    with closing(lock_after_migrate(path, monkeypatch)):
        assert record(box) is None
    assert "database is locked" in caplog.text


def test_two_processes_write_at_once(path: Path) -> None:
    script = (
        "import sys\n"
        "from datetime import UTC, datetime\n"
        "from pathlib import Path\n"
        "from vector_trading.services.alerts import AlertStore\n"
        "box = AlertStore(Path(sys.argv[1]), lambda: datetime.now(UTC))\n"
        "for n in range(40):\n"
        "    who = f'{sys.argv[2]}_{n % 4}'\n"
        "    assert box.record('paper_stopped', 'info', who, who, '/paper', 's', 'm', {})\n"
    )
    procs = [
        subprocess.Popen([sys.executable, "-c", script, str(path), name], stderr=subprocess.PIPE)
        for name in ("a", "b", "c")
    ]
    codes = [(p.wait(timeout=120), p.stderr.read() if p.stderr else b"") for p in procs]
    assert all(code == 0 for code, _ in codes), codes
    listing = AlertStore(path, lambda: datetime.now(UTC)).list(limit=200)
    assert listing["total"] == 12
    assert all(item["count"] == 10 for item in listing["items"])


# -- the run producer -----------------------------------------------------------------------------


def end_run(
    store: Store, run_id: str, state: str = "succeeded", kind: str = "backtest", **end: Any
) -> None:
    store.create_run(run_id, kind, {}, alpha="mom_demo", dataset="sample_panel")
    duration = end.pop("duration_ms", 161_000)
    store.finish_run(run_id, state, duration, **end)


def test_a_finished_run_raises_run_finished(path: Path, clock: Clock, box: AlertStore) -> None:
    store = Store(path, clock)
    end_run(store, "5c1e9a07", metrics={"total_return": 0.1834, "sharpe_ratio": 1.42})
    item = box.list()["items"][0]
    assert item == {
        "id": "al_1",
        "kind": "run_finished",
        "severity": "info",
        "subject": "Backtest of mom_demo finished",
        "message": "A backtest on sample_panel took 2m 41s: total return +18.34%, Sharpe 1.42.",
        "time": "2026-12-06T09:00:00Z",
        "read": False,
        "read_at": None,
        "count": 1,
        "ref": "5c1e9a07",
        "link": "/research/runs/5c1e9a07",
        "details": {
            "run_kind": "backtest",
            "alpha": "mom_demo",
            "dataset": "sample_panel",
            "duration_ms": 161000,
            "total_return": 0.1834,
            "sharpe_ratio": 1.42,
            "error": None,
        },
    }


def test_three_runs_of_one_alpha_are_one_alert(path: Path, box: AlertStore) -> None:
    store = Store(path)
    for n in range(3):
        end_run(store, f"run{n}", metrics={"total_return": 0.1834, "sharpe_ratio": 1.42})
    (item,) = box.list()["items"]
    assert item["count"] == 3 and item["ref"] == "run2"
    assert item["subject"] == "3 runs of mom_demo finished"
    assert item["message"] == (
        "The newest, a backtest on sample_panel, took 2m 41s: total return +18.34%, Sharpe 1.42."
    )


def test_a_failed_run_raises_run_failed(path: Path, box: AlertStore) -> None:
    store = Store(path)
    end_run(
        store,
        "e07f",
        "failed",
        "optimize",
        duration_ms=12_400,
        error="DataError: dataset 'example_sim' not found.",
    )
    (item,) = box.list()["items"]
    assert (item["kind"], item["severity"]) == ("run_failed", "warning")
    assert item["subject"] == "Optimization of mom_demo failed"
    assert item["message"] == "After 12 s: DataError: dataset 'example_sim' not found."
    assert item["details"]["run_kind"] == "optimization"
    assert item["details"]["total_return"] is None


def test_a_cancelled_run_raises_nothing(path: Path, box: AlertStore) -> None:
    end_run(Store(path), "r1", "cancelled")
    assert box.list()["total"] == 0


def test_a_run_of_examples_generate_raises_nothing(
    path: Path, box: AlertStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_EXAMPLES_RUN", "1")
    store = Store(path)
    end_run(store, "r1")
    end_run(store, "r2", "failed", error="x")
    assert box.list()["total"] == 0
    assert store.get_run("r1")["state"] == "succeeded"


@pytest.mark.parametrize("kind", ["strategy_fit", "strategy_holdout"])
def test_a_strategy_fit_or_holdout_look_raises_nothing(box: AlertStore, kind: str) -> None:
    for state in ("succeeded", "failed"):
        alerts.run_ended(
            box,
            "r1",
            state,
            run_kind=kind,
            alpha="a",
            dataset="d",
            duration_ms=1,
            metrics={"total_return": 0.1},
            error=None,
        )
    assert box.list()["total"] == 0


def test_the_end_of_an_unknown_run_raises_nothing(path: Path, box: AlertStore) -> None:
    Store(path).finish_run("nope", "succeeded", 1)
    assert box.list()["total"] == 0


def test_a_failed_alert_write_leaves_the_run_ended(path: Path) -> None:
    store = Store(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TRIGGER refuse BEFORE INSERT ON alerts BEGIN SELECT RAISE(ABORT, 'no'); END"
    )
    conn.commit()
    conn.close()
    store.create_run("r1", "backtest", {}, alpha="mom")
    store.finish_run("r1", "succeeded", 1, metrics={"total_return": 0.1})
    assert store.get_run("r1")["state"] == "succeeded"


def test_a_producer_that_cannot_word_its_alert_does_not_fail(path: Path) -> None:
    box = AlertStore(path, lambda: datetime.now(UTC))
    alerts.run_ended(
        box,
        "r1",
        "succeeded",
        run_kind="backtest",
        alpha="a",
        dataset=None,
        duration_ms=1,
        metrics={"total_return": "not a number"},
        error=None,
    )
    assert box.list()["items"][0]["message"] == "A backtest took 0 s."


def test_a_run_a_worker_ran_raises_the_alert_of_a_run_ended_on_the_main(
    tmp_path: Path, path: Path, clock: Clock, box: AlertStore
) -> None:
    from vector_trading.services.dispatch import importer

    worker = Store(tmp_path / "worker" / "vt.sqlite", clock)
    end_run(worker, "5c1e9a07", metrics={"total_return": 0.1834, "sharpe_ratio": 1.42})
    end_run(worker, "c0ffee00", "cancelled")
    importer.export_runs(worker, ["5c1e9a07", "c0ffee00"], tmp_path / "runs.tar")
    worker.close()
    local = AlertStore(tmp_path / "worker" / "vt.sqlite", clock).list()["items"]
    main = Store(path, clock)
    for _ in range(2):
        importer.import_run(main, tmp_path / "runs.tar")
    main.close()
    assert box.list()["items"] == local
    assert [(a["kind"], a["ref"], a["count"]) for a in local] == [("run_finished", "5c1e9a07", 1)]


# -- the paper producers --------------------------------------------------------------------------


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    # These tests are about alerts: the pre-check of a paper start is left out.
    monkeypatch.setattr(paper.paper_gate, "ready", lambda *args: 2)
    (tmp_path / "alphas").mkdir()
    shutil.copy(ALPHAS / "sample_momentum.py", tmp_path / "alphas" / "sample_momentum.py")
    (tmp_path / "alphas" / "broken.py").write_text(
        "from vector_trading import register_alpha\n\n\n"
        "@register_alpha(name='broken')\n"
        "def broken(df):\n"
        "    raise ValueError('lookbak at /home/ann/x.py is not defined')\n"
    )
    registry.clear()
    found = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(found, "sample_panel", 3, 60, "60m", 7)
    yield found
    registry.clear()


def options(settings: Settings, alpha: str = "sample_momentum") -> paper.PaperOptions:
    return paper.PaperOptions(
        alpha=alpha, dataset="sample_panel", max_order_value=1e9, buffer_bars=500
    )


def run(
    settings: Settings,
    opts: paper.PaperOptions,
    clock: Clock,
    token: Any = None,
    emit: paper.Emit | None = None,
) -> dict[str, Any]:
    feed = paper.DatasetFeed(settings, "sample_panel")
    return paper.run_paper(
        settings, opts, feed, token or _core.CancelToken(), emit=emit, clock=clock
    )


def listed(settings: Settings) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = AlertStore(settings.db_path, Clock()).list()["items"]
    return items


def test_a_session_at_the_end_of_its_data_raises_paper_stopped(
    settings: Settings, clock: Clock
) -> None:
    out = run(settings, options(settings), clock)
    (item,) = listed(settings)
    assert (item["kind"], item["severity"]) == ("paper_stopped", "info")
    assert item["ref"] == out["session"] and item["link"] == "/research/runs?kind=paper"
    assert item["subject"] == f"Paper session {out['session']} stopped"
    assert item["time"] == "2026-12-06T09:00:00Z"
    bars = out["bars_processed"]
    assert 0 < bars <= 60
    assert item["message"].startswith(f"Its feed ran out of bars after {bars} bars; equity ")
    assert item["details"] == {
        "session": out["session"],
        "alpha": "sample_momentum",
        "reason": "data_end",
        "by": None,
        "error": None,
        "equity": out["equity"],
        "bars": bars,
    }


def test_a_session_stopped_by_its_controls_says_who(settings: Settings, clock: Clock) -> None:
    db = paper.default_db(settings)

    def stop(kind: str, payload: dict[str, Any]) -> None:
        if kind == "bar" and not (db.with_name("STOP")).exists():
            paper.set_control(db, "stopped")

    out = run(settings, options(settings), clock, emit=stop)
    assert out["stopped"] is True
    (item,) = listed(settings)
    assert item["severity"] == "info" and item["details"]["reason"] == "stopped"
    assert item["details"]["by"] == "STOP file"
    assert item["message"].startswith("Stopped by its controls (STOP file) after ")


def test_a_cancelled_session_raises_a_warning(settings: Settings, clock: Clock) -> None:
    token = _core.CancelToken()

    def cancel(kind: str, payload: dict[str, Any]) -> None:
        if kind == "bar":
            token.cancel()

    with pytest.raises(CancelledError):
        run(settings, options(settings), clock, token, cancel)
    (item,) = listed(settings)
    assert (item["severity"], item["details"]["reason"]) == ("warning", "cancelled")
    assert item["details"]["by"] is None and item["details"]["error"] is None


def test_an_error_ends_the_session_as_critical_and_goes_on(
    settings: Settings, clock: Clock
) -> None:
    def explode(kind: str, payload: dict[str, Any]) -> None:
        raise RuntimeError("the live feed timed out after 30 s")

    with pytest.raises(RuntimeError, match="timed out"):
        run(settings, options(settings), clock, emit=explode)
    (item,) = listed(settings)
    assert (item["severity"], item["details"]["reason"]) == ("critical", "error")
    assert item["subject"].endswith("stopped on an error")
    assert item["message"] == (
        "The paper loop ended on an error: the live feed timed out after 30 s. "
        "Start the session again on the PC."
    )


def test_three_alpha_errors_in_a_row_raise_paper_paused(settings: Settings, clock: Clock) -> None:
    out = run(settings, options(settings, "broken"), clock)
    paused = [i for i in listed(settings) if i["kind"] == "paper_paused"]
    (item,) = paused
    assert item["severity"] == "warning" and item["count"] == 1
    assert item["subject"] == f"Paper session {out['session']} paused itself"
    assert item["details"]["errors"] == 3
    assert "/home/ann" not in json.dumps(item) and "[path]" in item["details"]["last_error"]
    assert item["message"].startswith("3 alpha errors in a row; the last: ")


def test_a_start_that_makes_no_session_raises_nothing(settings: Settings, clock: Clock) -> None:
    opts = options(settings)
    opts.max_order_value = None
    with pytest.raises(ConfigError):
        run(settings, opts, clock)
    assert listed(settings) == []


def test_a_failed_alert_write_leaves_the_session_stopped(settings: Settings, clock: Clock) -> None:
    broken = settings.db_path
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("not a database")
    out = run(settings, options(settings), clock)
    assert out["bars_processed"] > 0 and out["stopped"] is False


def test_by_severity_counts_the_unread_of_the_home_whatever_the_filter(box: AlertStore) -> None:
    record(box, "p_1", severity="critical")
    record(box, "p_2", severity="warning")
    record(box, "p_3")
    record(box, "p_4")
    box.mark_read("al_3")
    expected = {"info": 1, "warning": 1, "critical": 1}
    assert box.list()["by_severity"] == expected
    assert box.list(unread=True, limit=0)["by_severity"] == expected
    assert box.list(before="al_2", limit=1)["by_severity"] == expected
    box.mark_read("al_4", through=True)
    assert box.list()["by_severity"] == {"info": 0, "warning": 0, "critical": 0}


def test_a_scheduled_turn_that_did_not_start_is_one_alert_of_its_run(box: AlertStore) -> None:
    for run in ("daily.1", "daily.1", "daily.2"):
        scheduled_turn_lost(box, "analyst", "daily", "BOT_BUSY", run)
    (alert,) = box.list()["items"]
    assert (alert["kind"], alert["severity"], alert["count"]) == ("run_failed", "warning", 2)
    assert alert["ref"] == "daily.2"
    assert alert["link"] == "/bots/schedules"
    assert alert["subject"] == "analyst: a scheduled turn did not start"
    assert alert["message"] == (
        "The turn of bot analyst in schedule daily did not start, so it did nothing. "
        "Other vth processes kept the bots busy."
    )
    scheduled_turn_lost(box, "analyst", "weekly", "CONFIG", "weekly.1")
    assert box.list()["items"][0]["message"].endswith("The error is CONFIG.")
