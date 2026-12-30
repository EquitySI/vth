"""The alpha source store: every source once, by its hash, never deleted (Spec 40 section 8.2).

Every home here is a temporary directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app as cli_app
from vector_trading.errors import StoreError
from vector_trading.host import registry
from vector_trading.services import alpha_sources
from vector_trading.services import alphas as alpha_service
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import universe as universe_service
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

OLD = datetime(2020, 5, 4, 3, 2, 1, tzinfo=UTC)


def source_of(name: str, lookback: int = 20) -> str:
    return (
        "from vector_trading import DataFrame, Series, register_alpha, ta\n\n\n"
        f'@register_alpha(name="{name}")\n'
        f"def {name}(df: DataFrame, lookback: int = {lookback}) -> Series:\n"
        '    return (df["close"] > ta.ts_sma(df["close"], lookback)) * 1.0\n'
    )


def hash_of(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


@pytest.fixture(autouse=True)
def clean_registry() -> Iterator[None]:
    registry.clear()
    clear_custom()
    yield
    registry.clear()
    clear_custom()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def older_file(settings: Settings, name: str, source: str) -> Path:
    """An alpha file written before the source store held it."""
    path = settings.alphas_dir / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    os.utime(path, (OLD.timestamp(), OLD.timestamp()))
    return path


def rows(settings: Settings) -> list[tuple[str, str, str]]:
    """``(source_hash, name, origin)`` of every held source."""
    with alpha_sources.connect(settings.db_path) as conn:
        found = conn.execute("SELECT source_hash, name, origin FROM alpha_sources ORDER BY rowid")
        return [tuple(row) for row in found]


def kept(settings: Settings, name: str) -> list[tuple[str, str]]:
    held = alpha_sources.versions(settings.db_path, name)
    return [(v["source_hash"], v["origin"]) for v in held]


# -- the store itself -----------------------------------------------------------------------------


def test_a_source_is_recorded_once_and_keeps_its_first_row(settings: Settings) -> None:
    source = source_of("once")
    with alpha_sources.connect(settings.db_path) as conn:
        first = alpha_sources.record(conn, source, "once", "save", OLD)
        again = alpha_sources.record(conn, source, "renamed", "run", datetime.now(UTC))

    assert first == again == hash_of(source)
    assert alpha_sources.versions(settings.db_path, "once") == [
        {
            "source_hash": first,
            "sha256": hashlib.sha256(source.encode()).hexdigest(),
            "name": "once",
            "first_saved": "2020-05-04T03:02:01Z",
            "origin": "save",
        }
    ]
    assert alpha_sources.versions(settings.db_path, "renamed") == []
    one = alpha_sources.get(settings.db_path, "once", first)
    assert one is not None and one["source"] == source
    assert alpha_sources.get(settings.db_path, "renamed", first) is None


def test_versions_are_newest_first(settings: Settings) -> None:
    with alpha_sources.connect(settings.db_path) as conn:
        new = alpha_sources.record(conn, source_of("a", 2), "a", "save", datetime.now(UTC))
        old = alpha_sources.record(conn, source_of("a", 3), "a", "save", OLD)

    assert [v["source_hash"] for v in alpha_sources.versions(settings.db_path, "a")] == [new, old]


def collide(settings: Settings, source: str) -> None:
    """A held row with the 16 hex of ``source`` but the digest of another source."""
    with alpha_sources.connect(settings.db_path) as conn:
        conn.execute(
            "INSERT INTO alpha_sources (source_hash, sha256, name, source, first_saved, origin) "
            "VALUES (?,?,?,?,?,?)",
            (hash_of(source), hash_of(source) + "0" * 48, "other", "x", "2020-01-01", "save"),
        )


def test_another_source_with_the_same_16_hex_is_refused(settings: Settings) -> None:
    source = source_of("clash")
    collide(settings, source)

    with (
        pytest.raises(StoreError, match=hash_of(source)),
        alpha_sources.connect(settings.db_path) as conn,
    ):
        alpha_sources.record(conn, source, "clash", "save", OLD)

    assert rows(settings) == [(hash_of(source), "other", "save")]


def test_an_unknown_origin_is_refused(settings: Settings) -> None:
    with (
        pytest.raises(StoreError, match="no origin"),
        alpha_sources.connect(settings.db_path) as conn,
    ):
        alpha_sources.record(conn, "x = 1\n", "x", "copy", OLD)


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("UPDATE strategy_versions SET note='changed'", "never changes"),
        ("DELETE FROM strategy_versions", "never deleted"),
    ],
)
def test_a_strategy_version_is_never_updated_or_deleted(
    settings: Settings, statement: str, message: str
) -> None:
    Store(settings.db_path)
    with closing(sqlite3.connect(settings.db_path)) as conn:
        conn.execute("INSERT INTO strategies VALUES ('s', '2026-01-01T00:00:00Z')")
        conn.execute(
            "INSERT INTO strategy_versions VALUES "
            "('s', 1, '2026-01-01T00:00:00Z', 'cli:trader', 'first', 'r_1', NULL, '{}')"
        )
        with pytest.raises(sqlite3.IntegrityError, match=message):
            conn.execute(statement)
        assert conn.execute("SELECT note FROM strategy_versions").fetchall() == [("first",)]


# -- alphas new, save, read and delete ------------------------------------------------------------


def test_a_new_alpha_is_recorded(settings: Settings) -> None:
    made = alpha_service.create(settings, "fresh", "blank", None)

    assert kept(settings, "fresh") == [(hash_of(made["source"]), "new")]


def test_each_saved_source_is_kept(settings: Settings) -> None:
    alpha_service.create(settings, "idea", "blank", None)
    made = hash_of(alpha_service.read_source(settings, "idea")["source"])
    for lookback in (5, 9, 9):
        alpha_service.save_source(settings, "idea", source_of("idea", lookback), None)

    assert sorted(kept(settings, "idea")) == sorted(
        [
            (made, "new"),
            (hash_of(source_of("idea", 5)), "save"),
            (hash_of(source_of("idea", 9)), "save"),
        ]
    )


def test_a_save_that_does_not_import_records_nothing(settings: Settings) -> None:
    alpha_service.create(settings, "broken", "blank", None)
    before = rows(settings)

    out = alpha_service.save_source(settings, "broken", "def broken(:\n", None)

    assert out["import_error"] and rows(settings) == before
    assert alpha_service.read_source(settings, "broken")["source"] == "def broken(:\n"
    assert rows(settings) == before


def test_an_older_file_is_recorded_on_its_first_read_by_its_modification_time(
    settings: Settings,
) -> None:
    older_file(settings, "veteran", source_of("veteran"))

    alpha_service.read_source(settings, "veteran")
    alpha_service.read_source(settings, "veteran")

    (held,) = alpha_sources.versions(settings.db_path, "veteran")
    assert (held["origin"], held["first_saved"]) == ("mtime", "2020-05-04T03:02:01Z")


def test_an_older_file_is_dated_by_its_first_run_when_that_is_earlier(settings: Settings) -> None:
    source = source_of("veteran")
    Store(settings.db_path)
    with closing(sqlite3.connect(settings.db_path)) as conn, conn:
        for run_id, created in (("r_b", "2019-03-01T00:00:00Z"), ("r_a", "2019-02-01T00:00:00Z")):
            conn.execute(
                "INSERT INTO runs (id, kind, source_hash, state, created, request_json) "
                "VALUES (?, 'backtest', ?, 'succeeded', ?, '{}')",
                (run_id, hash_of(source), created),
            )
    older_file(settings, "veteran", source)

    alpha_service.read_source(settings, "veteran")

    (held,) = alpha_sources.versions(settings.db_path, "veteran")
    assert (held["origin"], held["first_saved"]) == ("mtime", "2019-02-01T00:00:00Z")


def test_saving_over_an_older_file_keeps_what_it_replaces(settings: Settings) -> None:
    older_file(settings, "veteran", source_of("veteran", 3))

    alpha_service.save_source(settings, "veteran", source_of("veteran", 4), None)

    assert kept(settings, "veteran") == [
        (hash_of(source_of("veteran", 4)), "save"),
        (hash_of(source_of("veteran", 3)), "mtime"),
    ]


def test_delete_removes_the_file_and_keeps_its_sources(settings: Settings) -> None:
    path = older_file(settings, "gone", source_of("gone"))

    alpha_service.delete(settings, "gone")

    assert not path.exists()
    (held,) = alpha_sources.versions(settings.db_path, "gone")
    one = alpha_sources.get(settings.db_path, "gone", held["source_hash"])
    assert one is not None and one["source"] == source_of("gone")


def test_a_file_stays_when_its_source_cannot_be_kept(settings: Settings) -> None:
    source = source_of("clash")
    path = older_file(settings, "clash", source)
    collide(settings, source)

    # reading still works; changing or removing the file would lose the source, so it is refused
    assert alpha_service.read_source(settings, "clash")["source"] == source
    with pytest.raises(StoreError):
        alpha_service.save_source(settings, "clash", source_of("clash", 7), None)
    with pytest.raises(StoreError):
        alpha_service.delete(settings, "clash")
    assert path.read_text(encoding="utf-8") == source


# -- runs -----------------------------------------------------------------------------------------


def test_a_run_records_the_source_its_request_carries(settings: Settings) -> None:
    store = Store(settings.db_path)
    source = source_of("editor")

    store.create_run(
        "r_1", "backtest", {"source": source}, alpha="editor", source_hash=hash_of(source)
    )

    assert kept(settings, "editor") == [(hash_of(source), "run")]


def test_the_source_is_written_in_the_runs_own_transaction(settings: Settings) -> None:
    store = Store(settings.db_path)
    store.create_run("r_1", "backtest", {"source": source_of("one")}, alpha="one")
    with pytest.raises(StoreError):  # the id is taken: neither the run nor its source is written
        store.create_run("r_1", "backtest", {"source": source_of("two")}, alpha="two")
    collide(settings, source_of("three"))
    with pytest.raises(StoreError):  # the source is refused: the run is not written either
        store.create_run("r_3", "backtest", {"source": source_of("three")}, alpha="three")

    assert [name for _, name, _ in rows(settings)] == ["one", "other"]
    with closing(sqlite3.connect(settings.db_path)) as conn:
        assert conn.execute("SELECT id FROM runs").fetchall() == [("r_1",)]


@pytest.mark.parametrize(
    ("request_body", "facts"),
    [
        ({"source": "binance"}, {}),  # a request that names a data source, with no alpha
        ({"combine": {"a": 1.0}}, {"alpha": "combined"}),
        ({}, {"alpha": "unknown"}),
    ],
)
def test_a_run_without_an_alpha_source_records_none(
    settings: Settings, request_body: dict[str, Any], facts: dict[str, Any]
) -> None:
    Store(settings.db_path).create_run("r_1", "backtest", request_body, **facts)

    assert rows(settings) == []


@pytest.mark.parametrize("kind", ["backtest", "optimization"])
def test_the_first_run_of_a_file_records_its_source(settings: Settings, kind: str) -> None:
    data_service.generate_sample(settings, bars_per_symbol=400)
    older_file(settings, "runner_up", source_of("runner_up"))
    store = Store(settings.db_path)
    request: dict[str, Any] = {"alpha": "runner_up", "dataset": "sample_panel"}

    if kind == "backtest":
        backtest_service.run_backtest(settings, store, request)
    else:
        grid = {**request, "grid": {"lookback": [5, 10]}}
        optimize_service.run_optimization(settings, store, grid)

    assert kept(settings, "runner_up") == [(hash_of(source_of("runner_up")), "mtime")]


# -- the command line -----------------------------------------------------------------------------


@pytest.fixture
def vth(tmp_path: Path) -> Callable[..., dict[str, Any]]:
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> dict[str, Any]:
        out = runner.invoke(cli_app, [*args, "--json", "--home", str(tmp_path)], input=input)
        assert out.exit_code == 0, out.stdout + out.stderr
        data: dict[str, Any] = json.loads(out.stdout)["data"]
        return data

    return run


def test_cli_new_save_backtest_and_delete_keep_every_source(
    vth: Callable[..., dict[str, Any]], settings: Settings
) -> None:
    vth("data", "sample", "--bars", "400")
    vth("alphas", "new", "journey")
    made = vth("alphas", "source", "journey")["source"]
    saved = [source_of("journey", 5), source_of("journey", 9)]
    for source in saved:
        vth("alphas", "save", "journey", "-", input=source)
    run = vth("backtest", "-a", "journey", "-d", "sample_panel")
    vth("alphas", "delete", "journey")

    held = alpha_sources.versions(settings.db_path, "journey")
    assert {v["source_hash"] for v in held} == {hash_of(s) for s in [made, *saved]}
    for source in saved:
        one = alpha_sources.get(settings.db_path, "journey", hash_of(source))
        assert one is not None and one["source"] == source
    ran = Store(settings.db_path).get_run(run["run_id"])
    assert ran["source_hash"] == hash_of(saved[-1])
    assert not (settings.alphas_dir / "journey.py").exists()


# -- the owner of an alpha (FINAL-47) -------------------------------------------------------------

YOU = {"kind": "person", "id": "user", "name": None}


def saved_by(settings: Settings) -> list[tuple[str, str | None]]:
    """``(name, saved_by)`` of every held source, oldest first."""
    with alpha_sources.connect(settings.db_path) as conn:
        found = conn.execute("SELECT name, saved_by FROM alpha_sources ORDER BY rowid")
        return [tuple(row) for row in found]


@pytest.fixture
def agent(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Callable[[str | None], None]:
    """Makes the commands that follow run as the agent ``quant`` ("Quant Lin"), or as a person."""
    folder = bots_root(settings.home) / "quant"
    folder.mkdir(parents=True)
    harness = {"name": None, "model": None, "reasoning": None, "extra_args": []}
    bot = {
        "schema": "vt.bot.v1", "id": "quant", "name": "Quant Lin", "description": "",
        "kind": "bot", "enabled": True, "harness": harness, "platform_access": "read",
        "created_at": "2026-11-22T05:00:00Z", "updated_at": "2026-11-22T05:00:00Z",
    }  # fmt: skip
    (folder / "bot.json").write_text(json.dumps(bot), encoding="utf-8")
    monkeypatch.delenv("VT_BOT_ID", raising=False)

    def become(bot_id: str | None) -> None:
        if bot_id is None:
            monkeypatch.delenv("VT_BOT_ID", raising=False)
        else:
            monkeypatch.setenv("VT_BOT_ID", bot_id)

    return become


def test_the_owner_of_an_alpha_a_person_made(
    vth: Callable[..., dict[str, Any]], settings: Settings, agent: Callable[[str | None], None]
) -> None:
    vth("alphas", "new", "mine")
    vth("alphas", "save", "typed", "-", input=source_of("typed"))

    assert vth("alphas", "show", "mine")["owner"] == YOU
    assert vth("alphas", "show", "typed")["owner"] == YOU
    assert saved_by(settings) == [("mine", "user"), ("typed", "user")]


def test_the_owner_of_an_alpha_an_agent_made_has_the_agents_name(
    vth: Callable[..., dict[str, Any]], settings: Settings, agent: Callable[[str | None], None]
) -> None:
    agent("quant")
    vth("alphas", "new", "drafted")
    agent(None)

    owner = {"kind": "agent", "id": "quant", "name": "Quant Lin"}
    assert vth("alphas", "show", "drafted")["owner"] == owner
    shutil.rmtree(bots_root(settings.home) / "quant")
    assert vth("alphas", "show", "drafted")["owner"] == {**owner, "name": None}


def test_a_later_save_by_somebody_else_does_not_change_the_owner(
    vth: Callable[..., dict[str, Any]], settings: Settings, agent: Callable[[str | None], None]
) -> None:
    agent("quant")
    vth("alphas", "save", "shared", "-", input=source_of("shared", 5))
    agent(None)
    vth("alphas", "save", "shared", "-", input=source_of("shared", 9))

    assert vth("alphas", "show", "shared")["owner"]["id"] == "quant"
    assert saved_by(settings) == [("shared", "bot:quant"), ("shared", "user")]


def test_the_oldest_row_says_the_owner_not_the_order_of_the_inserts(settings: Settings) -> None:
    with alpha_sources.connect(settings.db_path) as conn:
        alpha_sources.record(conn, source_of("a", 2), "a", "save", datetime.now(UTC), "bot:late")
        alpha_sources.record(conn, source_of("a", 3), "a", "save", OLD, "device:phone1")
        alpha_sources.record(conn, source_of("b", 3), "b", "save", OLD, "bot:late")

    owner = alpha_sources.owner(settings.db_path, "a")
    assert owner == {"kind": "person", "id": "device:phone1", "name": None}


def test_a_copy_belongs_to_who_made_the_copy(
    vth: Callable[..., dict[str, Any]], agent: Callable[[str | None], None]
) -> None:
    vth("alphas", "new", "first")
    agent("quant")
    vth("alphas", "duplicate", "first", "--to", "second")

    assert vth("alphas", "show", "first")["owner"] == YOU
    assert vth("alphas", "show", "second")["owner"]["id"] == "quant"


def test_a_file_written_by_hand_and_a_source_a_run_kept_have_no_owner(
    vth: Callable[..., dict[str, Any]], settings: Settings, agent: Callable[[str | None], None]
) -> None:
    older_file(settings, "by_hand", source_of("by_hand"))
    assert vth("alphas", "show", "by_hand")["owner"] is None
    # the next save is no reason to call the alpha that person's
    vth("alphas", "save", "by_hand", "-", input=source_of("by_hand", 7))
    assert vth("alphas", "show", "by_hand")["owner"] is None

    with alpha_sources.connect(settings.db_path) as conn:
        alpha_sources.record_run(conn, {"source": source_of("ran")}, "ran", None, datetime.now(UTC))
    assert alpha_sources.owner(settings.db_path, "ran") is None
    assert alpha_sources.owner(settings.db_path, "nobody") is None


def test_saving_the_data_of_an_alpha_keeps_who_saved_it(
    vth: Callable[..., dict[str, Any]],
    settings: Settings,
    agent: Callable[[str | None], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(universe_service, "check", lambda _universe: None)  # reads market lists
    monkeypatch.setattr(alpha_service, "with_universe", lambda _settings, answer, _data: answer)
    universe = {
        "bar": "1d",
        "markets": ["binance_spot"],
        "filter": {"search": "", "categories": [], "top": 2, "min_value": None},
        "include": [],
        "exclude": [],
    }
    vth("alphas", "new", "wide")
    agent("quant")
    vth("alphas", "save", "wide", "--data", json.dumps({"universe": universe}))

    assert saved_by(settings) == [("wide", "user"), ("wide", "bot:quant")]
