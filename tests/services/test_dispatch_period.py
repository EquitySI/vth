"""The end of a period on a main and a worker in two time zones (FINAL-7505): the same bars, the
same metrics and the same key, and a run of an older worker that says its zone is not known.

The main is this process with ``TZ=UTC``; the job of the worker is a process with
``TZ=Asia/Ho_Chi_Minh``. The test sets both, vth sets none.
"""

from __future__ import annotations

import json
import shlex
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from tests.services.two_homes import TwoHomes, ok
from vector_trading import ta
from vector_trading.host import registry
from vector_trading.services import backtest
from vector_trading.services.dispatch import importer
from vector_trading.services.remote import node_client
from vector_trading.services.store import Store

pytestmark = pytest.mark.skipif(
    not hasattr(time, "tzset"), reason="this system has no time.tzset to change the zone with"
)

RUN = ("backtest", "-a", "sample_momentum", "-d", "daily", "--to", "2024-04-30", "--json")


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TwoHomes]:
    # The main is this process: an operator that an earlier test left would be in its key alone.
    ta.clear_custom()
    registry.clear()
    monkeypatch.setattr(node_client, "TIMEOUT_SECONDS", 60.0)  # as in test_dispatch_loopback
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    made = TwoHomes(tmp_path, monkeypatch)
    try:
        times = [datetime(2024, 1, 2, tzinfo=UTC) + timedelta(days=i) for i in range(120)]
        prices = [100.0 + i % 7 for i in range(120)]
        pl.DataFrame(
            {"datetime": times, "symbol": "AAA"}
            | {name: prices for name in ("open", "high", "low", "close", "volume")}
        ).write_parquet(made.main_settings.data_dir / "daily.parquet")
        yield made
    finally:
        made.stop()
        monkeypatch.undo()
        time.tzset()


def _hash(homes: TwoHomes, run_id: str) -> str:
    run = ok(homes.main("runs", "show", run_id, "--json"))["run"]
    assert run["end_zone"] == "known"
    return str(run["config_hash"])


def test_a_main_and_a_worker_in_two_zones_read_the_same_bars(
    homes: TwoHomes, tmp_path: Path
) -> None:
    zone = tmp_path / "zone.json"
    code = f"import json, time; json.dump(time.timezone, open({str(zone)!r}, 'w'))"
    python = tmp_path / "python_in_vietnam"
    python.write_text(
        "#!/bin/sh\nexport TZ=Asia/Ho_Chi_Minh\n"
        f"{shlex.join([sys.executable, '-c', code])}\n"
        f'exec {shlex.quote(sys.executable)} "$@"\n'
    )
    python.chmod(0o755)
    homes.jobs.python = str(python)

    here = ok(homes.main(*RUN, "--rerun"))
    there = ok(homes.main(*RUN, "--rerun", "--on", "worker-box"))
    assert time.timezone == 0 and json.loads(zone.read_text()) == -25_200

    assert there["run_id"] != here["run_id"]
    period = {"start": "2024-01-02T00:00:00Z", "end": "2024-04-30T00:00:00Z", "bars": 120}
    assert here["period"] == there["period"] == period
    assert here["metrics"] == there["metrics"]
    assert _hash(homes, here["run_id"]) == _hash(homes, there["run_id"])


def test_a_run_of_an_older_worker_says_that_its_zone_is_not_known(
    homes: TwoHomes, tmp_path: Path
) -> None:
    made = ok(homes.main(*RUN))
    store = Store(homes.main_settings.db_path)
    try:
        inputs: dict[str, Any] = {**(store.run_inputs(made["run_id"]) or {}), "to": "2024-04-30"}
        with store._tx() as conn:  # what the version before stored: the text as the end
            conn.execute(
                "UPDATE runs SET config_hash = ?, config_json = ? WHERE id = ?",
                (*backtest.config_key(inputs), made["run_id"]),
            )
        importer.export_run(store, made["run_id"], tmp_path / "run.tar")
        with store._tx() as conn:
            conn.execute("DELETE FROM runs")
        assert importer.import_run(store, tmp_path / "run.tar")["imported"] is True
    finally:
        store.close()
    shown = ok(homes.main("runs", "show", made["run_id"], "--json"))["run"]
    assert shown["end_zone"] == "unknown"
    again = ok(homes.main(*RUN))  # the same request is never given that run
    assert again["run_id"] != made["run_id"] and not again.get("reused")
