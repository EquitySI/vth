"""``vth exec run --execution-profile`` as it is typed (Spec 44 section 12), on the fake connector.

The venue of these tests fills a LIMIT order that crosses when it arrives. The clock is a fake one
that only the run moves, but for the one test of 15 seconds.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from exec_algos import EvenSteps, installed

from vector_trading.cli import runner
from vector_trading.cli.commands import exec as exec_cmd
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import FillsPage, OrderStatus
from vector_trading.services.execution import FakeClock
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.profiles import store
from vector_trading.services.settings import load_settings

NOW = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
CREDENTIALS = json.dumps({"api_key": "key-exec-0123456789", "api_secret": "MARKER-exec-s3cr3t"})
#: Two slices of half the order, then the last order, in 15 seconds.
TRY = """\
schema: vt.exec.profile.v1
id: try
version: 1.0.0
title: Try
summary: Two slices that cross in ten seconds, and the rest at the end.
algorithm: {name: even-steps, version: "1", options: {}}
timing:
  hours: always
  window: 10s
  pace: 5s
  latest_end: {after: 15s, before_close: none}
  pauses: none
  at_end: last-order
  last_order_before: 5s
price: {first: cross, rest_for: none, cross_when_behind: none}
size: {largest_slice: {share_of_order: 0.5, value: none}, volume_share: none}
data: {max_quote_age: 2s}
"""
Pbt = Any
REAL_CLOCK, REAL_SLEEP = exec_cmd._clock, exec_cmd._sleep_until


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch, home: Path) -> FakeClock:
    """One fake clock for the service, the run and the journal; no sleep."""
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
            monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home))
    fake = FakeClock(NOW)
    monkeypatch.setattr(exec_cmd, "_clock", fake)
    monkeypatch.setattr(exec_cmd, "_sleep_until", fake.sleep_until)
    return fake


@pytest.fixture(autouse=True)
def _even_steps() -> Iterator[None]:
    """One algorithm of contract revision 2 is installed."""
    with installed(EvenSteps()):
        yield


@pytest.fixture(autouse=True)
def _crossing_orders_fill(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake venue fills a LIMIT order that crosses its touch when it arrives."""
    submit = FakeConnector.submit

    async def crossing(venue: FakeConnector, order: Any) -> Any:
        quote = await venue.quote(order.symbol)
        ack = await submit(venue, order)
        buys = order.side.value == "BUY"
        price = order.limit_price
        if price is not None and (price >= quote.ask if buys else price <= quote.bid):
            venue.transport.fill_one([order.client_order_id])
        return ack

    monkeypatch.setattr(FakeConnector, "submit", crossing)


def add_account(pbt: Pbt, *, cap: str = "1000000") -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stdout + out.stderr
    assert pbt("connectors", "auth", "fake:main", "--json").code == 0
    flags = ("--max-order-value", cap, "--caps-currency", "USDT", "--json")
    enabled = pbt("connectors", "enable", "fake:main", *flags)
    assert enabled.code == 0, enabled.stdout + enabled.stderr


def save(home: Path, text: str = TRY) -> store.Stored:
    """The profile as ``vth exec profiles save`` stores it."""
    settings = load_settings({"VT_HOME": str(home)})
    return store.publish(settings, store.LOCAL, text.encode(), source={"kind": "file"})[0]


def run(pbt: Pbt, *extra: str, qty: str = "0.1", mode: str = "--json") -> Any:
    return pbt(
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy",
        "--qty", qty, mode, *extra,
    )  # fmt: skip


def data_of(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    return json.loads(out.stdout)["data"]


def venue_orders(home: Path) -> list[dict[str, Any]]:
    path = home / "connectors" / "fake-main.fake.json"
    return list(json.loads(path.read_text(encoding="utf-8"))["orders"].values())


def venue_filled(home: Path) -> Decimal:
    return sum((Decimal(order["filled_qty"]) for order in venue_orders(home)), Decimal(0))


@pytest.fixture
def behind(monkeypatch: pytest.MonkeyPatch) -> None:
    """The venue answers FILLED for each order, which all cross here, and its list of fills does not
    show the fill yet."""
    crossing = FakeConnector.submit

    async def filled(venue: FakeConnector, order: Any) -> Any:
        return replace(await crossing(venue, order), status=OrderStatus.FILLED)

    async def nothing_yet(venue: FakeConnector, cursor: str | None) -> FillsPage:
        return FillsPage(fills=(), cursor=cursor)

    monkeypatch.setattr(FakeConnector, "submit", filled)
    monkeypatch.setattr(FakeConnector, "fills_since", nothing_yet)


def test_an_order_answered_as_filled_is_not_sent_again_while_the_fill_list_is_behind(
    pbt: Pbt, home: Path, behind: None
) -> None:
    add_account(pbt)
    save(home)
    out = run(pbt, "--execution-profile", "local/try", "--live")
    assert venue_filled(home) == Decimal("0.1")
    data = data_of(out)
    assert (data["state"], data["filled_qty"]) == ("DONE", "0.1")


def test_a_rerun_counts_an_answer_that_only_the_order_audit_has(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, behind: None
) -> None:
    add_account(pbt)
    save(home)
    words = ("--execution-profile", "local/try", "--live")
    append = ExecJournal.append

    def dies(journal: ExecJournal, row: dict[str, Any]) -> None:
        """The process is gone after the answer, before the journal has it."""
        if row["row"] == "profile_sent":
            raise Killed
        append(journal, row)

    with monkeypatch.context() as patch:
        patch.setattr(ExecJournal, "append", dies)
        with pytest.raises(Killed):
            run(pbt, *words)
    assert venue_filled(home) == Decimal("0.05")
    out = run(pbt, *words)
    assert venue_filled(home) == Decimal("0.1")
    data = data_of(out)
    assert (data["state"], data["filled_qty"]) == ("DONE", "0.1")


def test_a_live_run_ends_with_its_profile_in_the_report(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    stored = save(home)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    assert (data["state"], data["filled_qty"], data["unfilled_qty"]) == ("DONE", "0.1", "0")
    told = data["execution_profile"]
    assert (told["id"], told["version"], told["sha256"], told["from"]) == (
        "local/try", "1.0.0", stored.sha256, "order",
    )  # fmt: skip
    assert {row["kind"] for row in told["rules"]} == {"hard", "aim"} and len(told["rules"]) == 14
    orders = venue_orders(home)
    assert [(Decimal(row["qty"]), row["status"]) for row in orders] == [
        (Decimal("0.05"), "FILLED"), (Decimal("0.05"), "FILLED"),
    ]  # fmt: skip


def test_a_run_of_15_seconds_by_the_real_clock(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one test that waits. It looks every 2 s, and no order goes out at or after the end."""
    monkeypatch.setattr(exec_cmd, "_clock", REAL_CLOCK)
    monkeypatch.setattr(exec_cmd, "_sleep_until", REAL_SLEEP)
    add_account(pbt)
    save(home)
    begun = datetime.now(UTC)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    took = (datetime.now(UTC) - begun).total_seconds()
    assert data["state"] == "DONE" and data["filled_qty"] == "0.1" and 5 <= took <= 20
    first, second = (datetime.fromisoformat(row["due_at"]) for row in data["slices"])
    assert 4 <= (second - first).total_seconds() <= 8  # a row tells whole seconds
    told = data["execution_profile"]
    assert second < datetime.fromisoformat(told["latest_end"])


# ------------------------------------------------------------------------- the account's choice


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A person types on their own terminal."""
    monkeypatch.setattr(runner, "_typed_local", lambda _forms: True)


def use(pbt: Pbt, *words: str) -> Any:
    return pbt("exec", "profiles", "use", "fake:main", *words, "--json")


def test_an_account_follows_the_profile_it_was_given(pbt: Pbt, home: Path, typed: None) -> None:
    add_account(pbt)
    none = data_of(use(pbt))
    assert none["id"] is None and set(none) == {
        "account", "id", "version", "sha256", "picked_at", "problem", "newer",
    }  # fmt: skip
    stored = save(home)
    picked = data_of(use(pbt, "local/try"))
    assert (picked["id"], picked["version"], picked["sha256"], picked["picked_at"]) == (
        "local/try", "1.0.0", stored.sha256, "2026-01-05T09:00:00Z",
    )  # fmt: skip
    save(home, TRY.replace("version: 1.0.0", "version: 1.1.0"))
    assert data_of(use(pbt)) == picked | {"newer": "1.1.0"}

    data = data_of(run(pbt, "--live"))
    told = data["execution_profile"]
    assert (told["version"], told["from"], data["state"]) == ("1.0.0", "account", "DONE")
    assert pbt("exec", "profiles", "use", "fake:main", "none").stdout == (
        "fake:main follows no execution profile.\n"
    )
    plain = ("--algo", "market", "--window", "2026-01-05T09:00:00Z/2026-01-05T09:30:00Z")
    clock_back = run(pbt, *plain)
    assert data_of(clock_back)["execution_profile"] is None


def test_only_a_person_at_the_terminal_picks_and_everybody_reads(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    save(home)
    for words in (("local/try",), ("none",)):
        out = use(pbt, *words)
        assert out.code == 1 and "their own terminal" in json.loads(out.stdout)["error"]["message"]
    assert data_of(use(pbt))["id"] is None


def test_a_choice_that_cannot_be_used_is_told_and_changes_nothing(
    pbt: Pbt, home: Path, typed: None
) -> None:
    add_account(pbt)
    save(home)
    picked = data_of(use(pbt, "local/try"))
    settings = load_settings({"VT_HOME": str(home)})
    store.discard(settings, store.LOCAL, "try", "1.0.0")
    out = use(pbt)
    told = data_of(out)
    assert told["problem"]["code"] == "EXEC_PROFILE_MISSING"
    assert {**told, "problem": None} == picked
    assert "is refused" in json.loads(out.stdout)["warnings"][0]
    assert use(pbt, "local/other").code == 1 and data_of(use(pbt)) == told
    unknown = pbt("exec", "profiles", "use", "fake:other", "local/try", "--json")
    assert unknown.code != 0 and "fake:other" in unknown.stdout


def test_a_single_order_follows_no_profile_and_its_dry_run_says_so(
    pbt: Pbt, home: Path, typed: None
) -> None:
    add_account(pbt)
    save(home)
    order = {"client_order_id": "one-1", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT",
             "qty": "0.01", "limit_price": "31000"}  # fmt: skip
    words = ("connectors", "submit", "fake:main", "--order", "-", "--json")

    def checks(*extra: str) -> list[dict[str, Any]]:
        return data_of(pbt(*words, *extra, input=json.dumps(order)))["risk"]["checks"]

    before = checks()
    data_of(use(pbt, "local/try"))
    after = checks()
    assert after[:-1] == before and after[-1]["name"] == "execution_profile"
    assert after[-1]["ok"] is True and "fake:main follows local/try@1.0.0" in after[-1]["detail"]
    assert "execution_profile" not in {row["name"] for row in checks("--live")}


# ------------------------------------------------------------------------- what is refused


SESSIONS = '{timezone: UTC, days: [mon, tue, wed, thu, fri], sessions: ["01:00-08:00"]}'


@pytest.mark.parametrize(
    ("code", "changes", "qty", "said"),
    [
        ("EXEC_PROFILE_ALGO", (("name: even-steps", "name: market"),), "0.1", "market"),
        ("EXEC_RULE_TIME", (("hours: always", f"hours: {SESSIONS}"),), "0.1", "local/try"),
        ("EXEC_RULE_SLICE", (), "0.001", "largest slice"),
        (
            "EXEC_RULE_VOLUME",
            (("volume_share: none", "volume_share: {share: 0.1, over: 5m}"),),
            "0.1",
            "vth data follow",
        ),
    ],
)
def test_a_rule_that_cannot_be_kept_refuses_before_anything_is_written(
    pbt: Pbt, home: Path, code: str, changes: tuple[tuple[str, str], ...], qty: str, said: str
) -> None:
    add_account(pbt)
    text = TRY
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    save(home, text)
    refused(run(pbt, "--execution-profile", "local/try", "--live", qty=qty), code, said, home)


def refused(out: Any, code: str, said: str, home: Path, exit_code: int = 1) -> dict[str, Any]:
    error = json.loads(out.stdout)["error"]
    assert (error["code"], out.code) == (code, exit_code), out.stdout
    assert said in error["message"], error
    assert venue_orders(home) == [] and not (home / "execution").exists()
    return error


def test_a_profile_that_is_gone_or_changed_refuses_and_no_other_takes_its_place(
    pbt: Pbt, home: Path, typed: None
) -> None:
    add_account(pbt)
    save(home, TRY.replace("id: try", "id: other"))
    wanted = ("--execution-profile", "local/try", "--live")
    refused(run(pbt, *wanted), "EXEC_PROFILE_MISSING", "vth exec profiles save", home)
    save(home)
    data_of(use(pbt, "local/try"))
    (path,) = home.glob("execution-profiles/local/try/1.0.0.yaml")
    path.write_text(TRY.replace("share_of_order: 0.5", "share_of_order: 0.6"), encoding="utf-8")
    refused(run(pbt, "--live"), "EXEC_PROFILE_INVALID", "changed", home)
    settings = load_settings({"VT_HOME": str(home)})
    store.discard(settings, store.LOCAL, "try", "1.0.0")
    save(home, TRY.replace("share_of_order: 0.5", "share_of_order: 0.6"))
    refused(run(pbt, "--live"), "EXEC_PROFILE_INVALID", "pick it again", home)
    store.discard(settings, store.LOCAL, "try", "1.0.0")
    save(home)
    assert data_of(run(pbt, "--live"))["state"] == "DONE"


def test_without_a_young_quote_nothing_begins(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_account(pbt)
    save(home)
    quote = FakeConnector.quote

    async def old(venue: FakeConnector, symbol: str, *, at: datetime | None = None) -> Any:
        return await quote(venue, symbol, at=NOW - timedelta(seconds=3))

    monkeypatch.setattr(FakeConnector, "quote", old)
    wanted = ("--execution-profile", "local/try", "--live")
    refused(run(pbt, *wanted), "EXEC_RULE_DATA", "quote", home)


@pytest.mark.parametrize(
    "flag",
    [
        ("--algo", "market"), ("--interval", "30s"), ("--param", "a=1"), ("--touch", "join"),
        ("--window", "2026-01-05T09:00:00Z/2026-01-05T10:00:00Z"), ("--lookback-days", "20"),
        ("--fallback", "uniform"), ("--max-quote-age-seconds", "5"),
    ],
)  # fmt: skip
def test_a_flag_that_the_profile_decides_is_refused(
    pbt: Pbt, home: Path, typed: None, flag: tuple[str, str]
) -> None:
    add_account(pbt)
    save(home)
    wanted = ("--execution-profile", "local/try", "--live")
    error = refused(run(pbt, *wanted, *flag), "EXEC_PARAM", flag[0], home)
    assert "local/try" in error["message"] and "--execution-profile none" in error["message"]
    data_of(use(pbt, "local/try"))
    refused(run(pbt, *flag, "--live"), "EXEC_PARAM", "the account fake:main", home)


# ------------------------------------------------------------------------- how it runs


def rows_of(out: Any) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out.stdout.splitlines()]


def test_ndjson_has_a_row_for_each_change_and_the_report_last(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    save(home)
    out = run(pbt, "--execution-profile", "local/try", "--live", mode="--ndjson")
    assert out.code == 0, out.stdout + out.stderr
    *events, last = rows_of(out)
    changes = [row["change"] for row in events if row["event"] == "exec"]
    assert changes == ["started", "sent", "settled", "sent", "settled", "done"]
    assert last["data"]["schema"] == "vt.exec.run.v1" and last["data"]["state"] == "DONE"
    sent = [row for row in events if row.get("change") == "sent"]
    assert [row["client_order_id"] for row in sent] == [
        row["client_order_id"] for row in last["data"]["slices"]
    ]


def test_the_report_validates_against_its_schema(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    save(home)
    path = Path(exec_cmd.__file__).parents[1] / "schemas/vt.exec.run.v1.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    for extra in ((), ("--live",)):
        out = run(pbt, "--execution-profile", "local/try", *extra)
        jsonschema.validate(json.loads(out.stdout), schema)


def test_a_run_waits_over_a_break(pbt: Pbt, home: Path) -> None:
    hours = '{timezone: UTC, days: [mon], sessions: ["08:00-09:01", "09:03-10:00"]}'
    text = TRY
    for old, new in (
        ("hours: always", f"hours: {hours}"), ("window: 10s", "window: 2m"),
        ("pace: 5s", "pace: 1m"), ("after: 15s", "after: 3m"),
    ):  # fmt: skip
        text = text.replace(old, new)
    add_account(pbt)
    save(home, text)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    assert data["state"] == "DONE"
    due = [row["due_at"] for row in data["slices"]]
    assert due == ["2026-01-05T09:00:00Z", "2026-01-05T09:03:00Z"]


@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT"])
def test_a_signal_takes_the_open_order_back_and_stops(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, clock: FakeClock, name: str
) -> None:
    """The first order rests. The signal comes while the run waits for its next look: the handler of
    ``vth`` turns the token of the command."""
    text = TRY.replace("first: cross, rest_for: none", "first: passive, rest_for: 5s")
    add_account(pbt)
    save(home, text)
    slept = []
    number = getattr(signal, name)

    async def sleep(at: datetime) -> None:
        slept.append(at)
        if len(slept) == 1:
            signal.raise_signal(number)
        await clock.sleep_until(at)

    monkeypatch.setattr(exec_cmd, "_sleep_until", sleep)
    monkeypatch.setattr(runner, "_cancel_requested", False)
    before = signal.signal(number, lambda *_: runner.cancel_current())
    try:
        out = run(pbt, "--execution-profile", "local/try", "--live")
    finally:
        signal.signal(number, before)
    data = json.loads(out.stdout)["data"]
    assert (data["state"], data["errors"][-1]["code"], out.code) == ("STOPPED", "CANCELLED", 4)
    (order,) = venue_orders(home)
    assert order["status"] == "CANCELED" and data["execution_profile"]["unknown_qty"] == "0"
    audit = (home / "connectors/fake-main.orders.jsonl").read_text(encoding="utf-8")
    cancels = [row for row in map(json.loads, audit.splitlines()) if row["action"] == "cancel"]
    assert len(cancels) == 1


class Killed(BaseException):
    """The process is gone."""


@pytest.mark.parametrize("name", ["local/try", "try"])
def test_after_a_crash_a_run_without_its_profile_takes_its_order_back(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, clock: FakeClock, name: str
) -> None:
    add_account(pbt)
    save(home, TRY.replace("first: cross, rest_for: none", "first: passive, rest_for: 5s"))

    async def dies(at: datetime) -> None:
        raise Killed

    monkeypatch.setattr(exec_cmd, "_sleep_until", dies)
    words = ("--execution-profile", name, "--live")
    with pytest.raises(Killed):
        run(pbt, *words)
    assert [order["status"] for order in venue_orders(home)] == ["NEW"]
    monkeypatch.setattr(exec_cmd, "_sleep_until", clock.sleep_until)
    store.discard(load_settings({"VT_HOME": str(home)}), store.LOCAL, "try", "1.0.0")
    out = run(pbt, *words)
    data = json.loads(out.stdout)["data"]
    code = data["errors"][-1]["code"]
    assert (data["state"], code, out.code) == ("STOPPED", "EXEC_PROFILE_MISSING", 1)
    assert [order["status"] for order in venue_orders(home)] == ["CANCELED"]
    clock.advance(seconds=1)
    again = run(pbt, *words)  # that run has ended, and a new order needs the profile
    assert again.code == 1 and json.loads(again.stdout)["error"]["code"] == "EXEC_PROFILE_MISSING"
    assert len(venue_orders(home)) == 1


#: ``vth`` in a process of its own, with the algorithm of the tests and a fake clock that stands at
#: ``NOW``. With ``WAITS`` it stops at its first wait, for good, and says so in that file; with
#: ``READS`` it does so where it reads the instrument.
AS_A_PROCESS = """\
import os, pathlib, time
from datetime import datetime
from exec_algos import EvenSteps, installed
from vector_trading.cli.commands import exec as exec_cmd
from vector_trading.cli.main import main
from vector_trading.services.execution import FakeClock

fake = FakeClock(datetime.fromisoformat(os.environ["NOW"]))
exec_cmd._clock, exec_cmd._sleep_until = fake, fake.sleep_until
if "WAITS" in os.environ:

    async def stuck(at):
        pathlib.Path(os.environ["WAITS"]).write_text("waits")
        time.sleep(300)

    exec_cmd._sleep_until = stuck
if "READS" in os.environ:
    make = exec_cmd._market_source

    def source(*given):
        market = make(*given)

        async def instrument(account, symbol):
            pathlib.Path(os.environ["READS"]).write_text("reads")
            time.sleep(300)

        market.instrument = instrument
        return market

    exec_cmd._market_source = source
with installed(EvenSteps()):
    main()
"""


def process(home: Path, *extra: str, **env: str) -> subprocess.Popen[str]:
    """The live command of ``run`` for 0.1 by ``local/try``, as another process would give it."""
    tests = Path(__file__).parents[1]
    words = (
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy", "--qty",
        "0.1", "--execution-profile", "local/try", "--live", "--json", "--home", str(home), *extra,
    )  # fmt: skip
    return subprocess.Popen(
        [sys.executable, "-c", AS_A_PROCESS, *words],
        env={**os.environ, "PYTHONPATH": f"{tests}{os.pathsep}{tests.parent}", **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def reached(first: subprocess.Popen[str], mark: Path) -> None:
    """Wait until the process has written ``mark``, where it stops."""
    deadline = time.monotonic() + 100
    while not mark.exists():
        assert first.poll() is None and time.monotonic() < deadline, first.communicate()
        time.sleep(0.05)


def first_rows(home: Path) -> list[str]:
    """The parent id of each run that the journal of the account has."""
    rows = ExecJournal(journal_path(home, "fake", "main")).read()
    return [row["parent_id"] for row in rows if row.get("row") == "profile_plan"]


def test_the_same_command_in_a_second_process_sends_nothing_while_the_first_runs(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It comes a second later, while the first still reads the instrument and has no row yet."""
    add_account(pbt)
    save(home)
    make, second = exec_cmd._market_source, []

    def source(*given: Any) -> Any:
        made = make(*given)
        read = made.instrument

        async def instrument(account: str, symbol: str) -> Any:
            if not second:
                other = process(home, NOW=(NOW + timedelta(seconds=1)).isoformat())
                out, err = other.communicate(timeout=100)
                second.append((other.returncode, out, err))
            return await read(account, symbol)

        made.instrument = instrument
        return made

    monkeypatch.setattr(exec_cmd, "_market_source", source)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    assert (data["state"], data["filled_qty"]) == ("DONE", "0.1")
    ((code, out, err),) = second
    said = json.loads(out)["error"]
    assert (code, said["code"]) == (1, "EXEC_PARENT_CONFLICT"), out + err
    assert "another vth process works this order" in said["message"]
    assert [Decimal(row["qty"]) for row in venue_orders(home)] == [Decimal("0.05")] * 2
    assert len(first_rows(home)) == 1


def test_a_killed_process_leaves_no_lock_and_the_same_command_goes_on_with_its_run(
    pbt: Pbt, home: Path, tmp_path: Path, clock: FakeClock
) -> None:
    add_account(pbt)
    save(home)
    waits = tmp_path / "waits"
    first = process(home, NOW=NOW.isoformat(), WAITS=str(waits))
    try:
        reached(first, waits)
    finally:
        first.kill()
        first.communicate(timeout=100)
    (parent_id,) = first_rows(home)
    assert len(venue_orders(home)) == 1
    # The files stay, and the kernel has freed the locks that the process had.
    assert len(list((home / "connectors").glob("fake-main.exec-*.lock"))) == 2
    clock.advance(seconds=5)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    assert (data["state"], data["filled_qty"], data["parent_id"]) == ("DONE", "0.1", parent_id)
    assert first_rows(home) == [parent_id]
    assert list((home / "connectors").glob("fake-main.exec-*.lock")) == []


def test_an_order_without_an_id_sends_nothing_while_a_process_with_one_starts_it(
    pbt: Pbt, home: Path, tmp_path: Path, clock: FakeClock
) -> None:
    """The first process has a --parent-id and reads the instrument, so no row of it is there. Once it
    is killed it holds nothing."""
    add_account(pbt)
    save(home)
    reads = tmp_path / "reads"
    first = process(home, "--parent-id", "mine-1", NOW=NOW.isoformat(), READS=str(reads))
    try:
        reached(first, reads)
        said = run(pbt, "--execution-profile", "local/try", "--live")
        assert said.code == 1, said.stdout
        assert json.loads(said.stdout)["error"]["code"] == "EXEC_PARENT_CONFLICT", said.stdout
        assert venue_orders(home) == [] and first_rows(home) == []
    finally:
        first.kill()
        first.communicate(timeout=100)
    clock.advance(seconds=5)
    data = data_of(run(pbt, "--execution-profile", "local/try", "--live"))
    assert (data["state"], data["filled_qty"]) == ("DONE", "0.1")


def test_a_dry_run_shows_the_schedule_and_writes_nothing(pbt: Pbt, home: Path, typed: None) -> None:
    """Ten slices, and the account may send four orders a day."""
    add_account(pbt)
    capped = pbt(
        "connectors", "enable", "fake:main", "--max-order-value", "1000000", "--caps-currency",
        "USDT", "--max-orders-per-day", "4", "--json",
    )  # fmt: skip
    assert capped.code == 0, capped.stdout
    text = TRY.replace("window: 10s", "window: 50s").replace("after: 15s", "after: 60s")
    save(home, text.replace("share_of_order: 0.5", "share_of_order: 0.2"))
    words = ("--execution-profile", "local/try")
    data = data_of(run(pbt, *words))
    told = data["execution_profile"]
    assert data["state"] == "PLANNED" and len(data["slices"]) == 10
    assert told["orders_per_day"] == [
        {"day": "2026-01-05", "planned": 10, "sent": 0, "cap": 4, "fits": False}
    ]
    assert told["latest_end"] == "2026-01-05T09:01:00Z" and told["value_per_day"] is None
    shown = pbt(
        "exec", "run", "--account", "fake:main", "--symbol", "BTCUSDT", "--side", "buy", "--qty",
        "0.1", *words,
    )  # fmt: skip
    assert shown.code == 0
    (line,) = [line for line in shown.stdout.splitlines() if "can end with a rest" in line]
    assert all(number in line for number in ("10 ", "0 ", "4"))
    assert "local/try@1.0.0 (of the order)" in shown.stdout
    assert "Dry run: nothing was sent." in shown.stdout
    assert venue_orders(home) == [] and not (home / "execution").exists()


def test_the_commands_of_exec_load_no_asyncio_before_one_runs() -> None:
    """``vth --help`` imports every command module, so an import at the top of one slows each start
    (``test_bots_guard`` holds the budget). The run by a profile loads ``asyncio`` when it runs."""
    probe = "import sys, vector_trading.cli.commands.exec as _; print('asyncio' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
