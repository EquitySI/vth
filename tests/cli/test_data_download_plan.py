"""``vth data download --check`` and ``--missing-only`` (UX11-08): the plan of a download read from
this machine only, and a download of just the symbols a dataset does not hold.

The bars come from the offline ``synthetic`` source; a market's symbol list is written into the
throwaway home, so nothing opens a socket.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fake_vendor import serve

from tests.cli.conftest import Out
from vector_trading.services import download_plan, markets, symbol_lists
from vector_trading.services.settings import load_settings

BASE = (
    "data", "download", "--id", "sim", "-s", "synthetic", "-m", "random-walk",
    "--interval", "1d", "--start", "2024-01-01", "--end", "2024-03-01",
)  # fmt: skip


def _snapshot(root: Path) -> dict[str, tuple[int, float]]:
    out = {}
    for folder, _dirs, files in os.walk(root):
        for name in files:
            path = Path(folder) / name
            out[str(path.relative_to(root))] = (path.stat().st_size, path.stat().st_mtime)
    return out


def _data(res: Out) -> dict[str, Any]:
    assert res.code == 0, res.stderr or res.stdout
    document = res.json()
    assert document["schema"] == "vt.data.download.v1"
    data: dict[str, Any] = document["data"]
    return data


@pytest.fixture
def held(pbt: Callable[..., Out]) -> Callable[..., Out]:
    _data(pbt(*BASE, "--symbols", "AAA,BBB", "--json"))
    return pbt


def test_check_says_what_is_held_and_missing_and_writes_nothing(
    held: Callable[..., Out], home: Path
) -> None:
    before = _snapshot(home)
    plan = _data(held(*BASE, "--symbols", "AAA,BBB,CCC", "--mode", "merge", "--check", "--json"))
    assert _snapshot(home) == before, "the check writes nothing"
    assert plan["check"] is True and plan["refusals"] == []
    assert [row["symbol"] for row in plan["held"]] == ["AAA", "BBB"]
    assert all(row["rows"] > 0 and row["start"] < row["end"] for row in plan["held"])
    assert plan["missing"] == ["CCC"]
    [request] = plan["requests"]
    assert (request["source"], request["market"]) == ("synthetic", "random-walk")
    assert request["symbols"] == ["AAA", "BBB", "CCC"]
    assert request["start"].startswith("2024-01-01") and request["end"].startswith("2024-03-01")
    assert plan["chunks"] == request["chunks"] >= 3
    assert 3 * 59 <= plan["rows"] <= 3 * 61, "one bar a day of each symbol, at most"


def test_check_missing_only_plans_the_missing_symbols_into_a_merge(
    held: Callable[..., Out],
) -> None:
    plan = _data(held(*BASE, "--symbols", "AAA,BBB,CCC", "--missing-only", "--check", "--json"))
    assert (plan["mode"], plan["missing_only"]) == ("merge", True)
    assert [r["symbols"] for r in plan["requests"]] == [["CCC"]]
    assert plan["missing"] == ["CCC"] and len(plan["held"]) == 2
    nothing = _data(held(*BASE, "--symbols", "AAA", "--missing-only", "--check", "--json"))
    assert (nothing["requests"], nothing["rows"], nothing["missing"]) == ([], 0, [])


def test_check_lists_the_refusals_by_field(pbt: Callable[..., Out], home: Path) -> None:
    unknown = _data(
        pbt(
            "data", "download", "--id", "x", "-s", "nope", "-m", "m", "--symbols", "A",
            "--check", "--json",
        )
    )  # fmt: skip
    assert [r["field"] for r in unknown["refusals"]] == ["symbols"]
    assert "nope" in unknown["refusals"][0]["message"]
    bad = _data(pbt(*BASE[:3], "bad id!", *BASE[4:], "--symbols", "A", "--check", "--json"))
    assert bad["refusals"][0]["field"] == "dataset_id"
    clash = _data(
        pbt(*BASE, "--symbols", "AAA,BBB", "--symbol-map", "AAA=BBB", "--check", "--json")
    )
    assert clash["refusals"] and "BBB" in clash["refusals"][0]["message"]
    assert not (home / "data" / "x.parquet").exists()


def test_a_market_dataset_is_planned_from_its_list_on_this_machine(
    pbt: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(monkeypatch, "binance")
    settings = load_settings({"VT_HOME": str(home)})
    dataset_id = markets.dataset_id("binance_spot", "1d")
    absent = _data(pbt("data", "download", "--id", dataset_id, "--check", "--json"))
    [refusal] = absent["refusals"]
    assert refusal["field"] == "dataset_id" and "not on this machine" in refusal["message"]
    path = symbol_lists.path_of(settings, "binance_spot")
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = [
        {"symbol": s, "name": s, "category": None, "rank": i, "value_per_day": None,
         "source_market": "spot-usdt"}
        for i, s in enumerate(("BTCUSDT", "ETHUSDT"), 1)
    ]  # fmt: skip
    document = {
        "schema": symbol_lists.SCHEMA, "id": "binance_spot", "default": ["BTCUSDT", "ETHUSDT"],
        "symbols": entries, "changed": None,
    }  # fmt: skip
    path.write_text(json.dumps(document))
    plan = _data(pbt("data", "download", "--id", dataset_id, "--check", "--json"))
    assert plan["refusals"] == [] and plan["interval"] == "1d"
    assert plan["missing"] == ["BTCUSDT", "ETHUSDT"] and plan["held"] == []
    assert [(r["source"], r["market"], r["symbols"]) for r in plan["requests"]] == [
        ("binance", "spot-usdt", ["BTCUSDT", "ETHUSDT"])
    ]


def test_missing_only_downloads_the_missing_symbols_and_keeps_the_rest(
    held: Callable[..., Out], home: Path
) -> None:
    settings = load_settings({"VT_HOME": str(home)})
    before = download_plan.held(settings, "sim")
    result = _data(held(*BASE, "--symbols", "AAA,BBB,CCC", "--missing-only", "--json"))
    assert result["symbols"] == ["AAA", "BBB", "CCC"]
    after = download_plan.held(settings, "sim")
    assert list(after) == ["AAA", "BBB", "CCC"]
    assert {k: after[k] for k in before} == before, "the held symbols are not fetched again"
    again = _data(held(*BASE, "--symbols", "AAA,CCC", "--missing-only", "--json"))
    assert again["downloaded_rows"] == 0 and again["symbols"] == ["AAA", "BBB", "CCC"]


def test_check_cannot_run_on_a_worker(pbt: Callable[..., Out]) -> None:
    res = pbt(*BASE, "--symbols", "AAA", "--check", "--on", "any", "--json")
    assert res.code != 0
    assert "--check reads this machine" in res.json()["error"]["message"]


def test_the_check_sends_nothing() -> None:
    with pytest.raises(Exception, match="reads this machine only"):
        download_plan.offline_http().get_json("https://example.invalid/x")


def test_the_text_of_a_check_is_a_table_and_the_totals(held: Callable[..., Out]) -> None:
    res = held(*BASE, "--symbols", "AAA,CCC", "--mode", "merge", "--check")
    assert res.code == 0, res.stderr
    lines = res.stdout.splitlines()
    assert lines[0].split() == ["Source", "Symbols", "Period", "Requests"]
    assert "missing" in res.stdout and "CCC" in res.stdout
    assert "Nothing was written." in res.stdout and "{" not in res.stdout
