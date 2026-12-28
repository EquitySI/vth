"""The example fund's manifest and the commands it may run (Spec 18 section 8.6)."""

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest
import venue_double

from vector_trading.connectors.demo_guard import DEMO_ENDPOINTS
from vector_trading.connectors.models import SECRET_MASK
from vector_trading.errors import ConfigError
from vector_trading.services import examples_manifest as manifests
from vector_trading.services.bots.template_store import list_templates

#: Made-up values: what a test must never find in an answer.
DUMMY = "dummy-value-for-a-test"


@pytest.fixture
def document() -> dict[str, Any]:
    copied: dict[str, Any] = copy.deepcopy(dict(manifests.load()))
    return copied


def test_the_manifest_is_valid_and_holds_the_fund(document: dict[str, Any]) -> None:
    assert manifests.problems(document) == []
    assert document["schema"] == "vt.examples.manifest.v1"
    assert [row["id"] for row in document["departments"]] == [
        "investment",
        "research",
        "risk",
        "data",
        "operations",
    ]
    assert document["departments"][0]["head"] == "demo-cio"
    hired = [row["id"] for row in document["agents"] if row["available"]]
    assert sorted(hired) == [
        "demo-analyst",
        "demo-backtester",
        "demo-cio",
        "demo-data-engineer",
        "demo-data-steward",
        "demo-ops",
        "demo-paper",
        "demo-perf",
        "demo-pm",
        "demo-researcher",
        "demo-risk",
        "demo-risk-manager",
    ]
    shown = {row["id"]: row["reason"] for row in document["agents"] if not row["available"]}
    assert set(shown) == {"compliance", "execution-trader"}
    assert all(shown.values())
    assert [row["key"] for row in document["accounts"]] == [
        "fake:demo",
        "binance-demo:demo",
        "dnse-sandbox:demo",
    ]
    assert all(row["paused"] is True for row in document["schedules"])
    assert len(document["schedules"]) == 3
    assert document["strategy"]["name"] == "demo_book"


def test_every_agent_is_hired_from_a_template_the_package_ships(document: dict[str, Any]) -> None:
    shipped = {template.id for template in list_templates()}
    wanted = {row["template"] for row in document["agents"] if row["available"]}
    assert wanted <= shipped


def test_each_item_has_one_step_and_one_id(document: dict[str, Any]) -> None:
    items = manifests.items(document)
    keys = [(item["kind"], item["id"]) for item in items]
    assert len(set(keys)) == len(keys) == 40
    assert {item["step"] for item in items} == set(range(1, 16))
    assert [item["step"] for item in items] == sorted(item["step"] for item in items)
    states = {item["state"] for item in items}
    assert states == {"waiting", "not_available"}


def _account(document: dict[str, Any], **changes: Any) -> None:
    document["accounts"][1].update(changes)


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda d: d.update(schema="other"), "schema"),
        (lambda d: d["steps"].pop(), "steps must hold 15"),
        (lambda d: _account(d, venue="binance", key="binance:demo"), "not a demo account"),
        (lambda d: _account(d, kind="live"), "not a demo account"),
        (lambda d: _account(d, key="binance:demo"), "not a demo account"),
        (lambda d: d["schedules"][0].update(paused=False), "is not paused"),
        (lambda d: d["schedules"][0].update(agent="compliance"), "has no agent"),
        (lambda d: d["runs"][0].update(args=["paper", "start"]), "is no backtest"),
        (lambda d: d["runs"][0].update(id="optimize-x"), "is not named after its command"),
        (lambda d: d["datasets"][0].update(args=["-s", "binance"]), "is not simulated"),
        (lambda d: d["agents"][0].update(department="sales"), "is in no department"),
        (lambda d: d["agents"][0].update(template=None), "has a template only when"),
        (lambda d: d["departments"][0].update(head="demo-ops"), "the head of investment"),
        (lambda d: d["agents"][0].update(step=16), "is in no step"),
    ],
)
def test_a_manifest_that_could_not_be_set_up_is_named(
    document: dict[str, Any], change: Callable[[dict[str, Any]], Any], said: str
) -> None:
    change(document)
    assert said in "; ".join(manifests.problems(document))


@pytest.mark.parametrize(
    "command",
    [
        "trading order submit fake:demo",
        "connectors enable binance-sandbox:demo --live",
        "connectors add binance --account demo --env live",
        "connectors add binance --account demo --env=live",
        "connectors add binance --account demo --env",
        "connectors add binance --account demo --env sandbox --env live",
        "connectors add binance-sandbox --account demo --verify",
        "connectors add fake --account demo --field api_key=x",
        "connectors auth dnse-sandbox:demo",
        "paper start --alpha demo_trend",
        "live run --live",
        "bots schedules add demo-pm brief - --cron 0 7 * * *",
        "bots chat demo-pm",
        "strategies assign fake:demo",
        "",
    ],
)
def test_no_order_live_or_paper_command_passes(command: str) -> None:
    with pytest.raises(ConfigError):
        manifests.check_args(command.split())


def test_the_runs_of_the_manifest_pass(document: dict[str, Any]) -> None:
    for run in document["runs"]:
        if "book" not in run:
            manifests.check_args(run["args"])


#: The demo connectors with a stand-in for their plugin.
DEMO = sorted(set(DEMO_ENDPOINTS) & set(venue_double.CLASSES))


@pytest.mark.parametrize("venue", DEMO)
def test_a_field_says_whether_it_is_set_and_never_its_value(
    venue: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    venue_double.serve(monkeypatch, venue_double.CLASSES[venue])
    fields = manifests.account_fields(venue, {})
    assert fields
    assert all(field["set"] is False and field["value"] == SECRET_MASK for field in fields)

    prefix = f"VT_CONNECTORS_{venue.upper().replace('-', '_')}_"
    env = {f"{prefix}{field['name'].upper()}": DUMMY for field in fields}
    known = manifests.account_fields(venue, env)

    assert all(field["set"] is True and field["value"] == SECRET_MASK for field in known)
    assert DUMMY not in json.dumps(known)


def test_the_list_gives_the_command_that_fits_each_account(document: dict[str, Any]) -> None:
    def commands(there: set[str]) -> list[str | None]:
        return [row["command"] for row in manifests.listing(document, {}, there)["accounts"]]

    assert commands(set()) == [
        None,
        "vth connectors add binance-demo --account demo",
        "vth connectors add dnse-sandbox --account demo",
    ]
    assert commands({"dnse-sandbox:demo"})[2] == "vth connectors auth dnse-sandbox:demo"
