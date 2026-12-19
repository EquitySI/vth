"""``vth backtest --book`` and ``--book-json`` (Spec 10 section 13, Spec 16 section 18.33).

Every call runs on a temporary home with the simulated data of the examples (``example_sim`` and
``example_fut``, made on this PC): no network, no real account. The parse and check tests read the
book file and the book JSON, add every refusal of section 13.7 and show that ``--validate``
computes nothing and answers a document that ``$defs/book_check`` of ``vt.backtest.v1.json``
accepts. The functional tests go through the CLI: a two-leg book runs and ``runs show`` gives the
book and both legs, the answers validate against their schema files, ``runs series --leg`` gives a
leg's rows, a book of one ``spot`` leg stores the metrics of the same plain backtest, and a file is
read only where a person typed its path.
"""

from __future__ import annotations

import itertools
import json
import math
import statistics
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import yaml
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from vector_trading import _core, ta
from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.examples import book as example_book
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import book as book_service
from vector_trading.services import examples
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

SCHEMAS = Path(__file__).resolve().parents[2] / "vector_trading" / "cli" / "schemas"
DATASET = "example_sim"
SYMBOLS = "ALPHA,BRAVO,CHARLIE,DELTA"


@pytest.fixture(autouse=True)
def _clean_registries() -> Iterator[None]:
    """A leg's alpha file registers an operator and an alpha: leave neither to a later test."""
    yield
    ta.clear_custom()
    registry.clear()


def schema(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((SCHEMAS / f"{name}.json").read_text("utf-8"))
    return document


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(schema(name))


def check_validator() -> Draft202012Validator:
    """The validator of the ``--validate`` answer: ``$defs/book_check`` of ``vt.backtest.v1``."""
    document = schema("vt.backtest.v1")
    return Draft202012Validator(document).evolve(schema=document["$defs"]["book_check"])


def vth(home: Path, *args: str, stdin: str | None = None) -> tuple[int, str]:
    result = CliRunner().invoke(app, [*args, "--home", str(home)], input=stdin)
    return result.exit_code, result.output


def document(out: str) -> dict[str, Any]:
    """The JSON document of a command's output (a notice may come first, on its own line)."""
    lines = [line for line in out.splitlines() if line.startswith("{")]
    found: dict[str, Any] = json.loads(lines[-1])
    return found


def answer(home: Path, *args: str, stdin: str | None = None) -> dict[str, Any]:
    code, out = vth(home, *args, "--json", stdin=stdin)
    assert code == 0, out
    data: dict[str, Any] = document(out)["data"]
    return data


def example() -> dict[str, Any]:
    """The example book as a fresh mapping a test may change."""
    return example_book.book_mapping()


def inline(book: dict[str, Any]) -> list[str]:
    return ["backtest", "--book-json", json.dumps(book)]


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("book")
    code, out = vth(
        path, "data", "download", "--id", DATASET, "-s", "synthetic", "-m", "factor-sim",
        "--symbols", SYMBOLS, "--interval", "1d", "--start", example_book.DATA_START,
        "--end", example_book.DATA_END, "--quiet",
    )  # fmt: skip
    assert code == 0, out
    settings = load_settings({"VT_HOME": str(path)}).ensure()
    examples.copy_demo_alphas(settings.alphas_dir)
    examples.prepare_book(settings)
    return path


@pytest.fixture(scope="module")
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


def run_count(home: Path) -> int:
    total: int = answer(home, "runs", "list")["total"]
    return total


# ---------------------------------------------------------------------------------- parse


def test_parse_the_book_file_and_the_book_json_to_the_same_mapping() -> None:
    from_file = book_service.parse_book_text(example_book.BOOK_YAML)
    wrapped = book_service.parse_book_json(json.dumps({"book": from_file}))
    bare = book_service.parse_book_json(json.dumps(from_file))
    assert from_file == wrapped == bare
    assert from_file["start"] == "2022-01-03"  # YAML reads a date; the mapping holds its text
    assert from_file["name"] == example_book.BOOK_NAME
    assert [leg["id"] for leg in from_file["legs"]] == ["stocks", "hedge"]
    assert from_file == json.loads(json.dumps(from_file))


def test_parse_the_file_of_a_book_without_the_book_key() -> None:
    inner = yaml.safe_load(example_book.BOOK_YAML)["book"]
    assert book_service.parse_book_text(yaml.safe_dump(inner)) == example()


@pytest.mark.parametrize(
    ("text", "kind"),
    [("- a\n- b\n", "mapping"), ("book: 3\n", "mapping"), ("a: [1\n", "YAML"), ("", "mapping")],
)
def test_parse_refuses_a_file_that_is_not_a_book(text: str, kind: str) -> None:
    with pytest.raises(ConfigError, match=kind):
        book_service.parse_book_text(text, "the file")


@pytest.mark.parametrize(("text", "kind"), [("[1]", "mapping"), ("{", "JSON"), ('"x"', "mapping")])
def test_parse_refuses_json_that_is_not_a_book(text: str, kind: str) -> None:
    with pytest.raises(ConfigError, match=kind):
        book_service.parse_book_json(text)


def test_parse_refuses_a_file_over_the_limit() -> None:
    with pytest.raises(ConfigError, match="larger than"):
        book_service.parse_book_text("a: " + "x" * book_service.MAX_BYTES)


# ---------------------------------------------------------------------------------- check


def problems_of(home: Path, book: dict[str, Any]) -> list[dict[str, str]]:
    """The problems ``--validate`` answers for ``book``, after it checked the answer's schema."""
    code, out = vth(home, *inline(book), "--validate", "--json")
    envelope = json.loads(out)
    assert envelope["ok"] is True
    assert envelope["schema"] == book_service.CHECK_SCHEMA
    check_validator().validate(envelope)
    data = envelope["data"]
    assert code == (0 if data["ok"] else 1)
    assert set(data) == {"ok", "problems"}
    problems: list[dict[str, str]] = data["problems"]
    return problems


def test_check_a_valid_book_has_no_problem(home: Path) -> None:
    assert problems_of(home, example()) == []
    code, out = vth(home, *inline(example()), "--validate")
    assert code == 0
    assert "valid" in out


def test_check_computes_nothing_and_stores_nothing(
    home: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("--validate computed something")

    monkeypatch.setattr(_core, "simulate_book", refuse)
    monkeypatch.setattr(backtest_service, "leg_weights", refuse)
    monkeypatch.setattr(backtest_service, "run_backtest", refuse)
    before = run_count(home)
    assert problems_of(home, example()) == []
    assert run_count(home) == before
    prepared, found = book_service.check(settings, example())
    assert found == [] and prepared.resolved


def refuse_legs(book: dict[str, Any]) -> None:
    book["legs"].append({**book["legs"][0], "id": "third", "weight": 0.1})


def refuse_profile(book: dict[str, Any]) -> None:
    book["legs"][1]["profile"] = "vn30f"


def refuse_currency(book: dict[str, Any]) -> None:
    book["legs"][1]["profile"] = "binance_spot"
    book["legs"][1]["dataset"] = DATASET
    book["legs"][1]["hedge"]["symbol"] = "ALPHA"


def refuse_weights(book: dict[str, Any]) -> None:
    book["legs"][0]["weight"] = 0.7


def refuse_hedge_leg(book: dict[str, Any]) -> None:
    book["legs"][1]["hedge"]["leg"] = "stock"


def refuse_hedge_symbol(book: dict[str, Any]) -> None:
    book["legs"][1]["hedge"]["symbol"] = "VN30F1M"


def refuse_interval(book: dict[str, Any]) -> None:
    book["interval"] = "1h"


def refuse_start(book: dict[str, Any]) -> None:
    book["start"] = "2019-01-02"


def refuse_contract(book: dict[str, Any]) -> None:
    book["legs"][1]["dataset"] = DATASET
    book["legs"][1]["hedge"]["symbol"] = "ALPHA"


def refuse_unknown_alpha(book: dict[str, Any]) -> None:
    book["legs"][0]["alpha"] = "no_such_alpha"


def refuse_unknown_dataset(book: dict[str, Any]) -> None:
    book["legs"][0]["dataset"] = "no_such_data"


def refuse_unknown_param(book: dict[str, Any]) -> None:
    book["legs"][0]["params"] = {"no_such_param": 1}


def refuse_path_profile(book: dict[str, Any]) -> None:
    book["legs"][0]["profile"] = "/etc/profile.yaml"


def refuse_leg_field(book: dict[str, Any]) -> None:
    book["legs"][0]["symbols"] = ["ALPHA"]


def refuse_both(book: dict[str, Any]) -> None:
    book["legs"][1]["alpha"] = "demo_momentum"


def refuse_neither(book: dict[str, Any]) -> None:
    del book["legs"][1]["hedge"]


def refuse_unknown_strategy(book: dict[str, Any]) -> None:
    book["legs"][0] = {**book["legs"][0], "strategy": "no_such@1"}
    del book["legs"][0]["alpha"], book["legs"][0]["params"]


def refuse_strategy_and_alpha(book: dict[str, Any]) -> None:
    book["legs"][0]["strategy"] = "no_such@1"


def refuse_strategy_params(book: dict[str, Any]) -> None:
    book["legs"][0]["strategy"] = "no_such@1"
    del book["legs"][0]["alpha"]


def refuse_strategy_type(book: dict[str, Any]) -> None:
    book["legs"][0]["strategy"] = ["no_such@1"]
    del book["legs"][0]["alpha"], book["legs"][0]["params"]


def refuse_no_legs(book: dict[str, Any]) -> None:
    book["legs"] = []


def refuse_book_field(book: dict[str, Any]) -> None:
    book["leverage"] = 3


def refuse_leg_type(book: dict[str, Any]) -> None:
    book["legs"][0]["weight"] = "heavy"
    book["legs"][1] = "hedge"


REFUSALS: list[tuple[str, Callable[[dict[str, Any]], None], str, str]] = [
    ("legs", refuse_legs, "legs", "A book has one or two legs in this version."),
    ("no legs", refuse_no_legs, "legs", "A book has one or two legs in this version."),
    ("profile", refuse_profile, "legs[1].profile", "Unknown profile 'vn30f'."),
    ("profile path", refuse_path_profile, "legs[0].profile", "not a file path"),
    ("currency", refuse_currency, "legs[1].currency", "trades in USDT; this book is in USD"),
    ("weights", refuse_weights, "legs", "Leg weights add up to 0.9; they must add up to 1.0."),
    ("hedge leg", refuse_hedge_leg, "legs[1].hedge.leg", "not an alpha leg of this book"),
    ("hedge symbol", refuse_hedge_symbol, "legs[1].hedge.symbol", "'VN30F1M' is not in dataset"),
    ("interval", refuse_interval, "interval", "Books take daily bars (1d) in this version."),
    ("start", refuse_start, "legs[0].dataset", "starts on"),
    ("contract", refuse_contract, "legs[1].dataset", "has no contract column"),
    ("alpha", refuse_unknown_alpha, "legs[0].alpha", "Unknown alpha 'no_such_alpha'."),
    ("dataset", refuse_unknown_dataset, "legs[0].dataset", "Unknown dataset 'no_such_data'."),
    ("param", refuse_unknown_param, "legs[0].params", "no_such_param"),
    ("leg field", refuse_leg_field, "legs[0].symbols", "is not a leg field"),
    ("strategy", refuse_unknown_strategy, "legs[0].strategy", "Strategy 'no_such'"),
    (
        "strategy and alpha",
        refuse_strategy_and_alpha,
        "legs[0].strategy",
        "A leg has one of alpha, strategy and hedge.",
    ),
    ("strategy params", refuse_strategy_params, "legs[0].params", "takes no params"),
    ("strategy type", refuse_strategy_type, "legs[0].strategy", "must be text."),
    ("both", refuse_both, "legs[1].hedge", "not both"),
    ("neither", refuse_neither, "legs[1].alpha", "needs an alpha or a hedge rule"),
    ("book field", refuse_book_field, "leverage", "unknown field"),
    ("leg type", refuse_leg_type, "legs[1]", "must be a mapping"),
]


@pytest.mark.parametrize(
    ("change", "field", "message"),
    [pytest.param(c, f, m, id=i) for i, c, f, m in REFUSALS],
)
def test_check_names_each_refusal_with_its_field(
    home: Path, change: Callable[[dict[str, Any]], None], field: str, message: str
) -> None:
    book = example()
    change(book)
    found = problems_of(home, book)
    assert any(p["field"] == field and message in p["message"] for p in found), found


def test_check_refuses_a_leg_weight_that_is_text_before_the_core_reads_it(home: Path) -> None:
    book = example()
    book["legs"][0]["weight"] = "heavy"
    assert {"field": "legs[0].weight", "message": "must be a number."} in problems_of(home, book)


def test_check_lists_every_problem_at_once(home: Path) -> None:
    book = example()
    book["interval"] = "1h"
    book["legs"][0]["weight"] = 0.7
    book["legs"][0]["alpha"] = "no_such_alpha"
    fields = [p["field"] for p in problems_of(home, book)]
    assert {"interval", "legs", "legs[0].alpha"} <= set(fields)


def test_check_refuses_the_prices_of_a_scaled_futures_dataset(home: Path) -> None:
    code, out = vth(
        home, "data", "download", "--id", "fut_scaled", "-s", "synthetic", "-m", "futures-sim",
        "--symbols", example_book.FUTURES_SYMBOL, "--interval", "1d", "--start", "2023-01-01",
        "--end", "2024-12-31", "--scale", "100000", "--quiet",
    )  # fmt: skip
    assert code == 0, out
    book = example()
    book["legs"][1]["dataset"] = "fut_scaled"
    found = problems_of(home, book)
    assert any(
        p["field"] == "legs[1].dataset"
        and "stores prices multiplied by its scale 100000" in p["message"]
        and "Download it again with scale 1." in p["message"]
        for p in found
    ), found


def test_check_refuses_prices_that_are_not_raw(home: Path, settings: Settings) -> None:
    """The data layer refuses to import an ``adj_factor`` other than 1.0; a file put into the data
    folder by hand is refused by the book with the field of its leg."""
    frame = pl.read_parquet(settings.data_dir / f"{DATASET}.parquet").with_columns(
        adj_factor=pl.lit(0.5)
    )
    frame.write_parquet(settings.data_dir / "adjusted.parquet")
    book = example()
    book["legs"][0]["dataset"] = "adjusted"
    found = problems_of(home, book)
    assert any(p["field"] == "legs[0].dataset" and "adj_factor" in p["message"] for p in found), (
        found
    )


def test_check_answer_schema_accepts_a_right_answer_and_refuses_a_wrong_one() -> None:
    good = {"ok": True, "schema": book_service.CHECK_SCHEMA, "data": {"ok": True, "problems": []}}
    bad_item = {"field": "legs", "message": "A book has one or two legs in this version."}
    refused = {"ok": True, "schema": book_service.CHECK_SCHEMA}
    refused["data"] = {"ok": False, "problems": [bad_item]}
    check = check_validator()
    check.validate(good)
    check.validate(refused)
    wrong: list[dict[str, Any]] = [
        {**good, "schema": "vt.backtest.v1"},
        {**good, "ok": False},
        {**good, "data": {"ok": False, "problems": []}},
        {**good, "data": {"ok": True, "problems": [bad_item]}},
        {**good, "data": {"ok": True}},
        {**good, "data": {"ok": True, "problems": [], "extra": 1}},
        {**good, "data": {"ok": False, "problems": [{"field": "", "message": "x"}]}},
        {**good, "data": {"ok": False, "problems": [{"field": "legs", "message": ""}]}},
        {**good, "data": {"ok": False, "problems": [{"field": "legs"}]}},
        {**good, "data": {"ok": False, "problems": [{**bad_item, "extra": 1}]}},
        {k: v for k, v in good.items() if k != "data"},
    ]
    for document in wrong:
        assert not check.is_valid(document), document


def test_check_answer_schema_is_self_contained() -> None:
    definition = schema("vt.backtest.v1")["$defs"]["book_check"]
    assert definition["title"] == book_service.CHECK_SCHEMA
    assert definition["properties"]["schema"] == {"const": book_service.CHECK_SCHEMA}
    assert "$ref" not in json.dumps(definition)
    Draft202012Validator.check_schema(definition)


def test_check_needs_a_book_and_refuses_the_other_options_with_it(home: Path) -> None:
    code, out = vth(home, "backtest", "--validate", "--json")
    assert code == 1 and "give --book FILE or --book-json JSON" in out
    for flag in (["-a", "demo_momentum"], ["-d", DATASET], ["-p", "binance_spot"], ["--no-check"]):
        code, out = vth(home, *inline(example()), *flag, "--json")
        error = json.loads(out)["error"]
        assert code == 1 and "--book cannot be used with" in error["message"], out
    both = ["backtest", "--book-json", "{}", "--book", "-"]
    code, out = vth(home, *both, "--json", stdin="{}")
    assert code == 1 and "not both" in out


# ---------------------------------------------------------------------------------- run


@pytest.fixture(scope="module")
def booked(home: Path) -> dict[str, Any]:
    """The answer of the example book run through the CLI once."""
    code, out = vth(home, *inline(example()), "--json")
    assert code == 0, out
    envelope: dict[str, Any] = json.loads(out)
    return envelope


def test_a_two_leg_book_runs_and_stores_one_run(home: Path, booked: dict[str, Any]) -> None:
    validator("vt.backtest.v1").validate(booked)
    data = booked["data"]
    assert data["saved"] is True and "reused" not in data
    assert data["alpha"] == data["alpha_name"] == example_book.BOOK_NAME
    assert data["dataset"] == f"{DATASET} + {example_book.FUTURES_DATASET}"
    assert data["profile"] == f"{example_book.STOCK_PROFILE} + {example_book.FUTURE_PROFILE}"
    assert data["currency"] == "USD"
    book = data["book"]
    assert book["name"] == example_book.BOOK_NAME
    assert [leg["id"] for leg in book["legs"]] == ["stocks", "hedge"]
    assert data["metrics"] == book["metrics"]
    assert data["period"]["bars"] == book["common_days"]
    assert data["trades_count"] == sum(leg["fills"] for leg in book["legs"])


def test_runs_show_gives_the_book_and_both_legs(home: Path, booked: dict[str, Any]) -> None:
    run_id = booked["data"]["run_id"]
    code, out = vth(home, "runs", "show", run_id, "--json")
    assert code == 0, out
    envelope = json.loads(out)
    validator("vt.runs.show.v1").validate(envelope)
    data = envelope["data"]
    run = data["run"]
    assert run["kind"] == "backtest" and run["state"] == "succeeded"
    assert run["book"] == {"name": example_book.BOOK_NAME, "legs": 2}
    assert run["alpha"] == example_book.BOOK_NAME
    assert run["request"]["book"] == example()
    book = data["book"]
    assert book == booked["data"]["book"]
    stocks, hedge = book["legs"]
    assert (stocks["kind"], stocks["profile"], stocks["alpha"]) == (
        "stock",
        example_book.STOCK_PROFILE,
        "demo_momentum",
    )
    assert stocks["params"] == {
        "lookback": 40,
        "skip": 5,
        "top_pct": 0.25,
    }  # the alpha's own defaults
    assert (hedge["kind"], hedge["profile"], hedge["alpha"]) == (
        "future",
        example_book.FUTURE_PROFILE,
        None,
    )
    assert hedge["hedge"] == {"leg": "stocks", "ratio": 1.0, "symbol": example_book.FUTURES_SYMBOL}
    assert (stocks["weight"], hedge["weight"]) == (0.8, 0.2)
    assert hedge["hedge_ratio"] is not None and stocks["hedge_ratio"] is None
    for leg in book["legs"]:
        assert len(leg["profile_hash"]) == 16 and leg["dataset_fingerprint"]
        assert leg["days"] > 0 and leg["fills"] > 0 and "total_return" in leg["metrics"]
    assert run["metrics"]["total_return"] == book["metrics"]["total_return"]


def test_the_hedge_leg_rolls_each_month_and_the_run_lists_the_event(
    home: Path, booked: dict[str, Any]
) -> None:
    hedge = booked["data"]["book"]["legs"][1]
    rolls = [e for e in hedge["events"] if e["kind"] == "ROLL"]
    assert rolls
    assert set(rolls[0]["detail"]) >= {"from", "to", "qty"}
    assert (
        rolls[0]["detail"]["from"].startswith("SIMF")
        and rolls[0]["detail"]["to"] != (rolls[0]["detail"]["from"])
    )
    assert any(
        e["kind"] == "ROLL" and e["detail"]["leg"] == "hedge" for e in booked["data"]["events"]
    )
    run = answer(home, "runs", "show", booked["data"]["run_id"])["run"]
    assert any(e["kind"] == "ROLL" for e in run["events"])


def test_runs_show_in_text_names_the_book_and_each_leg(home: Path, booked: dict[str, Any]) -> None:
    code, out = vth(home, "runs", "show", booked["data"]["run_id"])
    assert code == 0, out
    for word in ("stocks", "hedge", "stock", "future", example_book.BOOK_NAME, "Assumptions"):
        assert word in out
    code, out = vth(home, *inline(example()))
    assert code == 0, out
    assert "Legs" in out and "Book  Return" in out and "reused" in out.lower()


def test_runs_list_rows_give_the_book_and_null_for_a_plain_run(
    home: Path, booked: dict[str, Any]
) -> None:
    plain = answer(
        home, "backtest", "-a", "demo_trend", "-d", DATASET, "-p", "binance_spot", "--no-check",
    )  # fmt: skip
    code, out = vth(home, "runs", "list", "--page-size", "100", "--json")
    assert code == 0, out
    envelope = json.loads(out)
    validator("vt.runs.list.v1").validate(envelope)
    rows = {row["id"]: row for row in envelope["data"]["items"]}
    assert rows[booked["data"]["run_id"]]["book"] == {"name": example_book.BOOK_NAME, "legs": 2}
    assert rows[plain["run_id"]]["book"] is None
    shown = answer(home, "runs", "show", plain["run_id"])
    assert shown["book"] is None and shown["run"]["book"] is None


def test_runs_series_gives_a_leg_s_rows(home: Path, booked: dict[str, Any]) -> None:
    run_id = booked["data"]["run_id"]
    book_rows = answer(home, "runs", "series", run_id, "--what", "equity")
    hedge_rows = answer(home, "runs", "series", run_id, "--what", "equity", "--leg", "hedge")
    stock_rows = answer(home, "runs", "series", run_id, "--what", "equity", "--leg", "stocks")
    assert {"datetime", "equity", "drawdown"} <= set(hedge_rows)
    assert hedge_rows["equity"] != stock_rows["equity"] != book_rows["equity"]
    assert len(hedge_rows["datetime"]) >= len(book_rows["datetime"])
    trades = answer(home, "runs", "series", run_id, "--what", "trades", "--leg", "hedge")
    assert trades["total"] > 0 and "symbol" in trades["columns"]
    positions = answer(home, "runs", "series", run_id, "--what", "positions", "--leg", "stocks")
    assert "datetime" in positions


def test_runs_series_refuses_a_leg_that_is_not_there(home: Path, booked: dict[str, Any]) -> None:
    code, out = vth(home, "runs", "series", booked["data"]["run_id"], "--leg", "nope", "--json")
    assert code == 1 and "has no leg 'nope'" in out and "stocks, hedge" in out
    plain = answer(home, "backtest", "-a", "demo_trend", "-d", DATASET, "-p", "binance_spot")
    code, out = vth(home, "runs", "series", plain["run_id"], "--leg", "hedge", "--json")
    assert code == 1 and "is not a book run" in out


def test_the_same_book_is_reused_and_rerun_stores_a_new_run(
    home: Path, booked: dict[str, Any]
) -> None:
    again = answer(home, *inline(example()))
    assert again["reused"] is True and again["run_id"] == booked["data"]["run_id"]
    assert again["book"] == booked["data"]["book"]
    fresh = answer(home, *inline(example()), "--rerun")
    assert fresh["run_id"] != booked["data"]["run_id"] and "reused" not in fresh
    assert fresh["book"] == booked["data"]["book"]  # determinism: the same inputs, the same result
    changed = example()
    changed["slippage_bps"] = 7
    assert answer(home, *inline(changed))["run_id"] not in (fresh["run_id"], again["run_id"])


def test_a_refused_book_stores_no_run_and_names_every_problem(home: Path) -> None:
    book = example()
    book["interval"] = "1h"
    book["legs"][0]["weight"] = 0.7
    before = run_count(home)
    code, out = vth(home, *inline(book), "--json")
    error = json.loads(out)["error"]
    assert code == 1 and error["code"] == "CONFIG_ERROR"
    fields = {p["field"] for p in error["details"]["problems"]}
    assert {"interval", "legs"} <= fields
    assert run_count(home) == before
    code, out = vth(home, *inline(book))
    assert code == 1 and "interval: Books take daily bars" in out


def test_no_save_runs_the_book_and_stores_nothing(home: Path) -> None:
    before = run_count(home)
    changed = example()
    changed["slippage_bps"] = 11
    data = answer(home, *inline(changed), "--no-save")
    assert data["saved"] is False and data["run_id"] is not None
    assert data["period"]["bars"] > 500 and data["book"]["legs"][1]["fills"] > 0
    assert run_count(home) == before


def test_a_book_of_one_spot_leg_stores_the_metrics_of_the_same_plain_backtest(home: Path) -> None:
    start, end = "2022-01-03", "2024-12-30"
    plain_from = "2022-01-04"  # a daily bar ends at midnight: the bar of 2022-01-03 ends then
    plain = answer(
        home, "backtest", "-a", "demo_trend", "-d", DATASET, "-p", "binance_spot",
        "--from", plain_from, "--initial-cash", "250000", "--slippage-bps", "5", "--rerun",
    )  # fmt: skip
    book = {
        "name": "one_leg",
        "currency": "USDT",
        "initial_cash": 250000,
        "interval": "1d",
        "start": start,
        "end": end,
        "fill_at": "NEXT_OPEN",
        "slippage_bps": 5,
        "legs": [
            {
                "id": "only",
                "profile": "binance_spot",
                "dataset": DATASET,
                "alpha": "demo_trend",
                "weight": 1.0,
            }
        ],
    }
    assert problems_of(home, book) == []
    booked = answer(home, *inline(book))
    shown = answer(home, "runs", "show", booked["run_id"])
    metrics = shown["run"]["metrics"]
    for key, value in plain["metrics"].items():
        assert metrics[key] == value, key
    assert shown["book"]["legs"][0]["metrics"] == shown["book"]["metrics"]
    assert shown["book"]["legs"][0]["kind"] == "spot"
    leg = answer(home, "runs", "series", booked["run_id"], "--leg", "only")
    plain_rows = answer(home, "runs", "series", plain["run_id"], "--max-points", "100000")
    assert leg["equity"][-1] == plain_rows["equity"][-1]


def test_a_book_leg_runs_the_look_ahead_check_of_its_alpha(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str | None] = []
    original = backtest_service.leg_weights

    def watch(*args: Any, **kwargs: Any) -> Any:
        seen.append(args[1].name)
        return original(*args, **kwargs)

    monkeypatch.setattr(backtest_service, "leg_weights", watch)
    changed = example()
    changed["slippage_bps"] = 13
    checked = answer(home, *inline(changed))
    assert seen == ["demo_momentum"]  # the hedge leg has no alpha to check
    assert checked["diagnostics"]["checked"] is True and checked["diagnostics"]["check_bars"] > 0
    changed["check"] = False
    unchecked = answer(home, *inline(changed))
    assert unchecked["diagnostics"]["checked"] is False
    assert unchecked["book"]["legs"] == checked["book"]["legs"]  # the check changes no number


def test_a_look_ahead_alpha_in_a_leg_fails_the_run_and_stores_it_as_failed(
    home: Path, settings: Settings
) -> None:
    (settings.alphas_dir / "peek.py").write_text(
        "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
        "def row_count(x: Series) -> Series:\n"
        "    return x * 0.0 + float(len(x))\n\n"
        "if 'ts_row_count' not in ta.CUSTOM:\n"
        "    ta.register_ta('ts_row_count')(row_count)\n\n"
        "@register_alpha(name='peek', description='sees how many rows exist')\n"
        "def peek(df: DataFrame) -> Series:\n"
        "    return ta.ts_row_count(df['close'])\n",
        encoding="utf-8",
    )
    book = example()
    book["legs"][0]["alpha"] = "peek"
    book["legs"][0].pop("params")
    code, out = vth(home, *inline(book), "--json")
    assert code == 3 and json.loads(out)["error"]["code"] == "LOOKAHEAD", out
    failed = answer(home, "runs", "list", "--state", "failed")["items"]
    assert any(row["book"] == {"name": example_book.BOOK_NAME, "legs": 2} for row in failed)


# ---------------------------------------------------------------------------------- the file


def typed(monkeypatch: pytest.MonkeyPatch, *argv: str) -> None:
    """Make ``argv`` this process's own command line on a terminal it leads (issue 459)."""
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)


def test_a_book_file_runs_where_a_person_typed_its_path(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "book.yaml"
    path.write_text(example_book.BOOK_YAML, encoding="utf-8")
    typed(monkeypatch, "backtest", "--book", str(path), "--validate")
    code, out = vth(home, "backtest", "--book", str(path), "--validate", "--json")
    assert code == 0, out
    assert json.loads(out)["data"] == {"ok": True, "problems": []}
    typed(monkeypatch, "backtest", "--book", str(path))
    code, out = vth(home, "backtest", "--book", str(path), "--json")
    assert code == 0, out
    assert document(out)["data"]["book"]["name"] == example_book.BOOK_NAME


def test_a_book_file_is_not_read_for_a_caller_that_did_not_type_it(
    home: Path, tmp_path: Path
) -> None:
    path = tmp_path / "book.yaml"
    path.write_text(example_book.BOOK_YAML, encoding="utf-8")
    code, out = vth(home, "backtest", "--book", str(path), "--validate", "--json")
    error = json.loads(out)["error"]
    assert code == 1 and "names a file only on a command a person types" in error["message"]
    code, out = vth(home, "backtest", "--book-json", f"@{path}", "--json")
    assert code == 1 and "@" in out


def test_a_book_on_standard_input_works_for_every_caller(home: Path) -> None:
    code, out = vth(
        home, "backtest", "--book", "-", "--validate", "--json", stdin=example_book.BOOK_YAML
    )
    assert code == 0, out
    assert json.loads(out)["data"]["ok"] is True
    code, out = vth(
        home, "backtest", "--book-json", "-", "--validate", "--json", stdin=json.dumps(example())
    )
    assert code == 0, out
    assert json.loads(out)["data"]["ok"] is True


def test_the_book_form_reads_the_check_and_the_start_from_the_same_json(home: Path) -> None:
    """What the form sends (Spec 16 section 18.33): the check, then the start, one JSON."""
    sent = json.dumps(example())
    checked = answer(home, "backtest", "--book-json", sent, "--validate")
    assert checked == {"ok": True, "problems": []}
    started = answer(home, "backtest", "--book-json", sent)
    assert started["book"]["name"] == example_book.BOOK_NAME


# ---------------------------------------------------------------------------------- the data


def futures_bars() -> list[Any]:
    from vector_trading.services.sources.base import DownloadRequest
    from vector_trading.services.sources.synthetic import SyntheticSource

    source = SyntheticSource()
    request = DownloadRequest(
        "synthetic",
        "futures-sim",
        [example_book.FUTURES_SYMBOL],
        "1d",
        datetime(2021, 1, 1, tzinfo=UTC),
        datetime(2024, 12, 31, tzinfo=UTC),
    )
    return source.fetch(source.plan(request)[0], request)


def test_the_futures_market_gives_bars_with_a_contract_that_rolls_each_month() -> None:
    bars = futures_bars()
    assert len(bars) == 1460
    assert bars == futures_bars()  # the same request, the same bars
    contracts = [bar.contract for bar in bars]
    assert contracts[0] == "SIMF2101" and contracts[-1] == "SIMF2412"
    assert len(set(contracts)) == 48
    rolls = [i for i in range(1, len(bars)) if contracts[i] != contracts[i - 1]]
    assert len(rolls) == 47
    for i in rolls:  # a bar ends at the midnight after its day: a roll is a bar of the 1st
        assert (bars[i].end - timedelta(days=1)).day == 1
    assert all(bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
               for bar in bars)  # fmt: skip


def test_the_price_of_a_roll_jumps_by_the_basis_and_not_by_the_market() -> None:
    bars = futures_bars()
    contracts = [bar.contract for bar in bars]
    rolls = [i for i in range(1, len(bars)) if contracts[i] != contracts[i - 1]]
    jumps = [abs(bars[i].open / bars[i - 1].close - 1) for i in rolls]
    ordinary = [
        abs(bars[i].open / bars[i - 1].close - 1) for i in range(1, len(bars)) if i not in rolls
    ]
    assert max(ordinary) < 1e-9  # inside a contract a bar opens where the last one closed
    assert 0 < max(jumps) <= 0.0081 and sum(j > 1e-6 for j in jumps) > 30


def test_the_futures_market_follows_the_market_of_the_simulated_stocks() -> None:
    from vector_trading.services.sources.base import DownloadRequest
    from vector_trading.services.sources.synthetic import SyntheticSource

    source = SyntheticSource()
    request = DownloadRequest(
        "synthetic", "factor-sim", ["ALPHA"], "1d",
        datetime(2021, 1, 1, tzinfo=UTC), datetime(2024, 12, 31, tzinfo=UTC),
    )  # fmt: skip
    stock = source.fetch(source.plan(request)[0], request)
    future = futures_bars()

    def returns(items: list[Any]) -> list[float]:
        return [math.log(b.close / a.close) for a, b in itertools.pairwise(items)]

    x, y = returns(stock), returns(future)
    mx, my = statistics.fmean(x), statistics.fmean(y)
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True))
    corr = cov / math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
    assert corr > 0.3, corr  # one stock: its own noise and trend are in the way
