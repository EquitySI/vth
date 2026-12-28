"""``vth export act`` and ``vth export actions``: grants and proposals through the command line
and the gateway, on a scratch home with the ``fake`` connector (Spec 38 section 7.4)."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from python.venue_double import CLASSES, serve

from tests.cli.conftest import Out
from vector_trading.cli import runner
from vector_trading.cli.commands import export_act
from vector_trading.cli.main import root_command
from vector_trading.server.app import create_app
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.scopes import BOT, FATHER_DENY, HEAD, check_father
from vector_trading.services.export.act import ActRefused, ActStore, act_db_path
from vector_trading.services.export_keys import KeyStore, export_dir
from vector_trading.services.remote import scopes
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.settings import load_settings

PATHS = (
    "export act grant",
    "export act list",
    "export act revoke",
    "export actions list",
    "export actions show",
    "export actions deny",
    "export actions log",
)
SCHEMAS = {
    "export act grant": "vt.export.act.grant.v1",
    "export act list": "vt.export.act.grants.v1",
    "export act revoke": "vt.export.act.revoke.v1",
    "export actions list": "vt.export.actions.v1",
    "export actions show": "vt.export.action.v1",
    "export actions deny": "vt.export.action.v1",
    "export actions log": "vt.export.actions.log.v1",
}
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": "secret-0123456789"})
LIMITS = (
    "--max-order-value", "1000", "--max-orders-per-day", "5", "--max-notional-per-day", "3000",
)  # fmt: skip
ORDER = {"symbol": "BTCUSDT", "qty": "0.01", "limit_price": "30000", "tif": "GTC"}
LONG_HEX = re.compile(r"[0-9a-f]{20,}")
KEY_IN_TEXT = re.compile(r"vtk_[A-Za-z0-9_-]{43}")
#: The states a stale confirm can be listed under.
STATES = ("CONFIRMED", "UNKNOWN", "FAILED")


@pytest.fixture(autouse=True)
def vt_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("VT_HOME", str(home))
    return home


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope


def failed(out: Out, code: str, exit_code: int = 5) -> dict[str, Any]:
    envelope = out.json()
    assert envelope["ok"] is False, envelope
    assert envelope["schema"] == "vt.error.v1"
    assert (envelope["error"]["code"], out.code) == (code, exit_code), envelope
    error: dict[str, Any] = envelope["error"]
    return error


def assert_usage(out: Out) -> None:
    """A usage error: exit 2, the usage line on stderr and nothing on stdout."""
    assert out.code == 2, out.stdout + out.stderr
    assert "Usage:" in out.stderr
    assert out.stdout == ""


def add_account(pbt: Callable[..., Out], env: str = "sandbox", caps: bool = True) -> None:
    ok(
        pbt(
            "connectors", "add", "fake", "--account", "main", "--env", env,
            "--fields-file", "-", "--json", input=CREDENTIALS,
        )
    )  # fmt: skip
    if caps:
        extra = ("--live", "--i-understand-live-risk") if env == "live" else ()
        ok(
            pbt(
                "connectors", "enable", "fake:main", "--max-order-value", "5000", "--caps-currency", "USDT",
                "--max-orders-per-day", "50", "--max-notional-per-day", "100000", *extra,
                "--json",
            )
        )  # fmt: skip


def make_key(pbt: Callable[..., Out], name: str = "agent") -> dict[str, Any]:
    data: dict[str, Any] = ok(pbt("export", "keys", "create", name, "--json"))["data"]
    return data


def grant(pbt: Callable[..., Out], *extra: str, key: str = "agent") -> Out:
    return pbt(
        "export", "act", "grant", key, "fake:main", "--symbol", "BTCUSDT=0.05", *LIMITS, *extra
    )


def store(home: Path) -> ActStore:
    keys = KeyStore(export_dir(home) / "keys.sqlite3")
    return ActStore(act_db_path(home), keys, lambda: datetime.now(UTC))


@pytest.fixture
def ready(pbt: Callable[..., Out]) -> Callable[..., Out]:
    add_account(pbt)
    make_key(pbt)
    return pbt


# -- grant ---------------------------------------------------------------------------------------


def test_grant_json_stores_the_fakes_tifs_and_the_symbol(
    ready: Callable[..., Out], home: Path
) -> None:
    envelope = ok(grant(ready, "--json"))
    assert envelope["schema"] == "vt.export.act.grant.v1"
    data = envelope["data"]
    assert re.fullmatch(r"g_[0-9a-f]{10}", data["id"])
    assert data["account"] == "fake:main"
    assert data["mode"] == "dry-run"
    assert data["allow_cancel"] is False
    assert data["state"] == "active"
    assert data["symbols"] == {"BTCUSDT": {"base": "BTC", "quote": "USDT", "max_qty": "0.05"}}
    assert data["quote"] == "USDT"
    assert data["tifs"] == ["DAY", "IOC", "FOK", "GTC"]
    assert (data["max_order_value"], data["max_orders_per_day"]) == ("1000", 5)
    assert (data["max_notional_per_day"], data["max_pending"]) == ("3000", 3)
    stored = store(home).grants()
    assert [g.id for g in stored] == [data["id"]]
    assert stored[0].tifs == ("DAY", "IOC", "FOK", "GTC")


def test_grant_text_prints_the_value_limits_in_the_quote(ready: Callable[..., Out]) -> None:
    out = grant(ready, "--symbol", "ETHUSDT=1", "--mode", "send", "--allow-cancel")
    assert out.code == 0, out.stdout + out.stderr
    assert "1000 USDT" in out.stdout
    assert "3000 USDT" in out.stdout
    assert "SEND" in out.stdout
    assert "BTCUSDT" in out.stdout and "ETHUSDT" in out.stdout
    assert "{" not in out.stdout


def test_grant_without_symbol_is_a_usage_error(ready: Callable[..., Out], home: Path) -> None:
    out = ready("export", "act", "grant", "agent", "fake:main", *LIMITS, "--json")
    assert_usage(out)
    assert not act_db_path(home).exists()


@pytest.mark.parametrize(
    "args",
    [
        ("--symbol", "BTCUSDT"),
        ("--symbol", "=1"),
        ("--symbol", "BTCUSDT=1", "--symbol", "BTCUSDT=2"),
        ("--symbol", "BTCUSDT=1", "--mode", "live"),
        ("--symbol", "BTCUSDT=1", "--max-pending", "21"),
        ("--symbol", "BTCUSDT=1", "--expires-hours", "721"),
    ],
)
def test_grant_usage_errors(ready: Callable[..., Out], home: Path, args: tuple[str, ...]) -> None:
    out = ready("export", "act", "grant", "agent", "fake:main", *args, *LIMITS, "--json")
    assert_usage(out)
    assert store(home).grants(include_inactive=True) == []


def test_grant_needs_all_three_value_limits(ready: Callable[..., Out]) -> None:
    out = ready(
        "export", "act", "grant", "agent", "fake:main", "--symbol", "BTCUSDT=1",
        "--max-order-value", "10", "--json",
    )  # fmt: skip
    assert_usage(out)


def test_an_unknown_symbol_stores_nothing(ready: Callable[..., Out], home: Path) -> None:
    out = ready(
        "export", "act", "grant", "agent", "fake:main", "--symbol", "BTCUSDT=1",
        "--symbol", "DOGEUSDT=5", *LIMITS, "--json",
    )  # fmt: skip
    error = failed(out, "ACT_INVALID")
    assert error["details"]["field"] == "symbol"
    assert store(home).grants(include_inactive=True) == []


def test_a_bad_max_qty_is_invalid(ready: Callable[..., Out], home: Path) -> None:
    out = ready(
        "export", "act", "grant", "agent", "fake:main", "--symbol", "BTCUSDT=1e3", *LIMITS,
        "--json",
    )  # fmt: skip
    assert failed(out, "ACT_INVALID")["details"]["field"] == "max_qty"


def test_a_limit_above_the_account_cap(ready: Callable[..., Out]) -> None:
    out = ready(
        "export", "act", "grant", "agent", "fake:main", "--symbol", "BTCUSDT=1",
        "--max-order-value", "5000.01", "--max-orders-per-day", "1",
        "--max-notional-per-day", "1", "--json",
    )  # fmt: skip
    assert failed(out, "ACT_ABOVE_ACCOUNT_CAP")["details"]["limit"] == "max_order_value"


def test_an_account_without_max_order_value(pbt: Callable[..., Out]) -> None:
    add_account(pbt, caps=False)
    make_key(pbt)
    error = failed(grant(pbt, "--json"), "ACT_INVALID")
    assert error["details"]["field"] == "max_order_value"
    assert error["message"] == (
        "the account has no max_order_value; set one with 'vth connectors enable' first"
    )
    assert "--max-order-value" in pbt("connectors", "enable", "--help").stdout


def test_a_grant_in_another_currency_than_the_caps_is_refused(
    pbt: Callable[..., Out], home: Path
) -> None:
    add_account(pbt, caps=False)
    ok(
        pbt(
            "connectors", "enable", "fake:main", "--max-order-value", "5000", "--caps-currency",
            "EUR", "--json",
        )
    )  # fmt: skip
    make_key(pbt)
    error = failed(grant(pbt, "--json"), "ACT_INVALID")
    assert error["details"]["field"] == "caps_currency"
    assert "quoted in USDT, not in the account's caps currency EUR" in error["message"]
    assert not act_db_path(home).exists()


def test_a_grant_on_caps_without_a_currency_is_refused(
    ready: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = export_act._account_and_instruments

    def without_currency(env: Any, account: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        view, listed = read(env, account)
        return {**view, "caps_currency": None}, listed

    monkeypatch.setattr(export_act, "_account_and_instruments", without_currency)
    error = failed(grant(ready, "--json"), "ACT_INVALID")
    assert error["details"]["field"] == "caps_currency"
    assert not act_db_path(home).exists()


def test_a_live_account_is_refused(pbt: Callable[..., Out], home: Path) -> None:
    add_account(pbt, env="live")
    make_key(pbt)
    failed(grant(pbt, "--json"), "ACT_LIVE_REFUSED")
    assert not act_db_path(home).exists()


def test_a_missing_account_or_key(ready: Callable[..., Out]) -> None:
    out = ready(
        "export", "act", "grant", "agent", "fake:nope", "--symbol", "BTCUSDT=1", *LIMITS, "--json"
    )
    assert out.json()["ok"] is False
    assert failed(grant(ready, "--json", key="nobody"), "ACT_INVALID")["details"]["field"] == "key"
    ok(ready("export", "keys", "revoke", "agent", "--json"))
    failed(grant(ready, "--json"), "ACT_INVALID")


def test_a_second_grant_for_the_pair_is_refused(ready: Callable[..., Out]) -> None:
    ok(grant(ready, "--json"))
    failed(grant(ready, "--json"), "ACT_STATE")


# -- list and revoke -----------------------------------------------------------------------------


def test_list_shows_state_and_usage(ready: Callable[..., Out]) -> None:
    assert "No act grants" in ready("export", "act", "list").stdout
    made = ok(grant(ready, "--json"))["data"]
    listed = ok(ready("export", "act", "list", "--json"))
    assert listed["schema"] == "vt.export.act.grants.v1"
    row = listed["data"]["grants"][0]
    assert (row["id"], row["state"]) == (made["id"], "active")
    assert row["usage"] == {"orders": 0, "notional": "0", "pending": 0}
    text = ready("export", "act", "list").stdout
    assert made["id"] in text and "1000 USDT" in text
    ok(ready("export", "act", "revoke", made["id"], "--json"))
    assert ok(ready("export", "act", "list", "--json"))["data"]["grants"] == []
    every = ok(ready("export", "act", "list", "--all", "--json"))["data"]["grants"]
    assert [g["state"] for g in every] == ["revoked"]


def test_revoke_voids_pending_and_prints_the_cancel_commands(
    ready: Callable[..., Out], home: Path
) -> None:
    key = KeyStore(export_dir(home) / "keys.sqlite3").list()[0].id
    made = ok(grant(ready, "--mode", "send", "--json"))["data"]
    acts = store(home)
    resting = acts.propose(key, "fake:main", "order", "req-0001", ORDER, "127.0.0.1")
    acts.begin(resting.id, acts.code(resting.id), "terminal")
    acts.finish(resting.id, "SENT", {"status": "NEW"})
    waiting = acts.propose(key, "fake:main", "order", "req-0002", ORDER, "127.0.0.1")
    out = ready("export", "act", "revoke", "--key", "agent")
    assert out.code == 0, out.stdout + out.stderr
    assert f"vth connectors cancel fake:main --client-order-id mcp-{resting.id}" in out.stdout
    assert "vth connectors orders fake:main --open" in out.stdout
    assert "--state UNKNOWN" in out.stdout
    again = ok(ready("export", "act", "revoke", made["id"], "--json"))
    assert again["schema"] == "vt.export.act.revoke.v1"
    data = again["data"]
    assert data["revoked"] == [] and data["voided"] == []
    assert [p["id"] for p in data["maybe_open"]] == [resting.id]
    assert acts.get(waiting.id).state == "VOIDED"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "args", [(), ("g_0123456789", "--all"), ("--key", "agent", "--all"), ("g_1", "--key", "a")]
)
def test_revoke_needs_exactly_one_target(ready: Callable[..., Out], args: tuple[str, ...]) -> None:
    out = ready("export", "act", "revoke", *args, "--json")
    assert_usage(out)


def test_revoke_of_an_unknown_grant(ready: Callable[..., Out]) -> None:
    failed(ready("export", "act", "revoke", "g_0123456789", "--json"), "ACT_NOT_FOUND")


def test_revoke_of_an_unknown_key_is_not_found_and_changes_nothing(
    ready: Callable[..., Out], home: Path
) -> None:
    key = KeyStore(export_dir(home) / "keys.sqlite3").list()[0].id
    made = ok(grant(ready, "--json"))["data"]
    secret = make_key(ready, name="second")["key"]
    acts = store(home)
    waiting = acts.propose(key, "fake:main", "order", "req-0001", ORDER, "127.0.0.1")
    calls = acts.calls(limit=500)
    for unknown in ("nobody", "k_0000000000", secret):
        out = ready("export", "act", "revoke", "--key", unknown, "--json")
        error = failed(out, "ACT_NOT_FOUND")
        assert error["message"] == "no export key or act grant has this id or name"
        assert unknown not in out.stdout + out.stderr
    text = ready("export", "act", "revoke", "--key", "nobody")
    assert text.code == 5
    assert "no export key or act grant has this id or name" in text.stderr
    assert [g.id for g in acts.grants()] == [made["id"]]
    assert acts.get(waiting.id).state == "PENDING"  # type: ignore[union-attr]
    assert acts.calls(limit=500) == calls
    known = ok(ready("export", "act", "revoke", "--key", "second", "--json"))["data"]
    assert known["revoked"] == [] and known["voided"] == []


def test_revoke_of_a_key_only_its_grants_still_name(ready: Callable[..., Out], home: Path) -> None:
    key = KeyStore(export_dir(home) / "keys.sqlite3").list()[0].id
    made = ok(grant(ready, "--json"))["data"]
    waiting = store(home).propose(key, "fake:main", "order", "req-0001", ORDER, "127.0.0.1")
    with closing(sqlite3.connect(export_dir(home) / "keys.sqlite3")) as conn, conn:
        conn.execute("DELETE FROM keys")
    done = ok(ready("export", "act", "revoke", "--key", key, "--json"))["data"]
    assert done["revoked"] == [made["id"]]
    assert done["voided"] == [waiting.id]


# -- actions -------------------------------------------------------------------------------------


def test_actions_list_show_deny_and_log(ready: Callable[..., Out], home: Path) -> None:
    key = KeyStore(export_dir(home) / "keys.sqlite3").list()[0].id
    ok(grant(ready, "--json"))
    acts = store(home)
    proposal = acts.propose(key, "fake:main", "order", "req-0001", ORDER, "127.0.0.1")
    code = acts.code(proposal.id)
    nonce = json.loads(acts.body(proposal.id))["nonce"]

    listed = ok(ready("export", "actions", "list", "--json"))
    assert listed["schema"] == "vt.export.actions.v1"
    row = listed["data"]["proposals"][0]
    assert (row["id"], row["state"], row["side"], row["type"]) == (
        proposal.id, "PENDING", "BUY", "LIMIT",
    )  # fmt: skip
    assert row["order_value"] == "300" and row["quote"] == "USDT"
    text = ready("export", "actions", "list").stdout
    assert "BUY LIMIT 0.01 BTCUSDT @ 30000 GTC" in text and "300 USDT" in text
    assert ok(ready("export", "actions", "list", "--state", "DENIED", "--json"))["data"] == {
        "proposals": []
    }
    failed(ready("export", "actions", "list", "--state", "NOPE", "--json"), "ACT_INVALID")
    assert ready("export", "actions", "list", "--limit", "201", "--json").code != 0

    shown = ok(ready("export", "actions", "show", proposal.id, "--json"))
    assert shown["schema"] == "vt.export.action.v1"
    assert shown["data"]["proposal"]["id"] == proposal.id
    assert [c["tool"] for c in shown["data"]["calls"]] == ["propose_order"]
    assert proposal.id in ready("export", "actions", "show", proposal.id).stdout
    failed(ready("export", "actions", "show", "p000000000000", "--json"), "ACT_NOT_FOUND")

    denied = ok(ready("export", "actions", "deny", proposal.id, "--json"))
    assert denied["data"]["proposal"]["state"] == "DENIED"
    assert denied["data"]["proposal"]["decided_by"] == "terminal"
    error = failed(ready("export", "actions", "deny", proposal.id, "--json"), "ACT_STATE")
    assert error["details"]["state"] == "DENIED"

    log = ok(ready("export", "actions", "log", "--key", "agent", "--json"))
    assert log["schema"] == "vt.export.actions.log.v1"
    tools = [c["tool"] for c in log["data"]["calls"]]
    assert tools == [
        "export actions deny", "export actions deny", "propose_order", "export act grant",
    ]  # fmt: skip
    assert ok(ready("export", "actions", "log", "--since", "2999-01-01T00:00:00Z", "--json"))[
        "data"
    ] == {"calls": []}
    assert ready("export", "actions", "log", "--since", "yesterday", "--json").code != 0
    assert ready("export", "actions", "log", "--limit", "501", "--json").code != 0
    assert "export actions deny" in ready("export", "actions", "log").stdout

    every = "".join(
        ready(*argv).stdout
        for argv in (
            ("export", "actions", "list", "--json"),
            ("export", "actions", "list"),
            ("export", "actions", "show", proposal.id, "--json"),
            ("export", "actions", "show", proposal.id),
            ("export", "actions", "log", "--json"),
            ("export", "act", "list", "--json"),
        )
    )
    for secret in (nonce, code, code.replace("-", "")):
        assert secret not in every
    assert not LONG_HEX.search(every)
    assert not KEY_IN_TEXT.search(every)


def act_files(home: Path) -> dict[str, bytes]:
    """The act store's database and any journal of it, with their bytes."""
    return {p.name: p.read_bytes() for p in sorted(export_dir(home).glob("act.sqlite3*"))}


def test_the_reads_report_a_confirm_killed_after_begin_as_the_sweep_does(
    ready: Callable[..., Out], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A confirm killed after ``begin`` leaves its proposal ``CONFIRMED``. 119 s later the read
    commands still show it so; 121 s later they show ``UNKNOWN`` (``FAILED`` on a ``dry-run``
    grant) with ``STALE_CONFIRMED``, as after the next write. No read changes the store's files,
    and ``export actions log`` prints the same at both times."""
    clock = {"at": datetime.now(UTC).replace(microsecond=0)}
    monkeypatch.setattr(export_act, "_now", lambda: clock["at"])
    make_key(ready, "checker")
    ok(grant(ready, "--mode", "send", "--json"))
    ok(grant(ready, "--json", key="checker"))
    keys = KeyStore(export_dir(home) / "keys.sqlite3")
    ids = {k.name: k.id for k in keys.list()}
    acts = ActStore(act_db_path(home), keys, lambda: clock["at"])
    made: dict[str, str] = {}
    for name in ("agent", "checker"):
        p = acts.propose(ids[name], "fake:main", "order", "req-0001", ORDER, "127.0.0.1")
        acts.begin(p.id, acts.code(p.id), "terminal")
        made[name] = p.id
    send, dry = made["agent"], made["checker"]
    start = clock["at"]

    def data(*argv: str) -> Any:
        return ok(ready(*argv, "--json"))["data"]

    def reads() -> dict[str, Any]:
        before = act_files(home)
        seen = {
            "list": data("export", "actions", "list")["proposals"],
            "send": data("export", "actions", "show", send)["proposal"],
            "dry": data("export", "actions", "show", dry)["proposal"],
            "text": ready("export", "actions", "list").stdout,
            **{s: data("export", "actions", "list", "--state", s)["proposals"] for s in STATES},
            "usage": {g["mode"]: g["usage"] for g in data("export", "act", "list")["grants"]},
            "log": data("export", "actions", "log"),
            "log text": ready("export", "actions", "log").stdout,
        }
        assert act_files(home) == before
        return seen

    clock["at"] = start + timedelta(seconds=119)
    young = reads()
    assert [(p["id"], p["state"], p["outcome"]) for p in young["list"]] == [
        (dry, "CONFIRMED", None), (send, "CONFIRMED", None),
    ]  # fmt: skip
    assert [p["id"] for p in young["CONFIRMED"]] == [dry, send]
    assert young["UNKNOWN"] == young["FAILED"] == []
    counted = {"orders": 1, "notional": "300", "pending": 0}
    assert young["usage"] == {"send": counted, "dry-run": counted}

    clock["at"] = start + timedelta(seconds=121)
    stale = reads()
    assert (stale["send"]["state"], stale["send"]["outcome"]["code"]) == (
        "UNKNOWN", "STALE_CONFIRMED",
    )  # fmt: skip
    assert (stale["dry"]["state"], stale["dry"]["outcome"]["code"]) == (
        "FAILED", "STALE_CONFIRMED",
    )  # fmt: skip
    assert [p["state"] for p in stale["list"]] == ["FAILED", "UNKNOWN"]
    assert "UNKNOWN" in stale["text"] and "CONFIRMED" not in stale["text"]
    assert [p["id"] for p in stale["UNKNOWN"]] == [send]
    assert [p["id"] for p in stale["FAILED"]] == [dry]
    assert stale["CONFIRMED"] == []
    assert stale["usage"] == {
        "send": counted,
        "dry-run": {"orders": 0, "notional": "0", "pending": 0},
    }
    assert (stale["log"], stale["log text"]) == (young["log"], young["log text"])

    acts.record_call(None, "list_proposals", "ok", "terminal")
    swept = reads()
    for name in ("list", "send", "dry", "text", *STATES, "usage"):
        assert swept[name] == stale[name], name


def test_a_key_typed_as_an_id_is_neither_stored_nor_printed(
    ready: Callable[..., Out], home: Path
) -> None:
    secret = make_key(ready, name="second")["key"]
    ok(grant(ready, "--json"))
    outputs = [
        ready(*argv)
        for argv in (
            ("export", "actions", "deny", secret, "--json"),
            ("export", "actions", "show", secret, "--json"),
            ("export", "act", "revoke", secret, "--json"),
            ("export", "actions", "log", "--json"),
            ("export", "actions", "log"),
        )
    ]
    for out in outputs:
        assert secret not in out.stdout + out.stderr
    assert secret.encode() not in act_db_path(home).read_bytes()


# -- registration, the gateway, the phone and bots ----------------------------------------------


def test_the_commands_are_registered_with_their_schemas() -> None:
    root_command()
    for path, schema in SCHEMAS.items():
        spec = runner.REGISTRY[path]
        assert spec.schema == schema
        assert spec.gateway is (path != "export act grant")
        assert spec.stream is False


@pytest.mark.parametrize("path", PATHS)
def test_the_phone_refuses_every_act_path(path: str) -> None:
    assert path in scopes.REFUSED
    assert path not in scopes.MOBILE
    with pytest.raises(CommandForbidden):
        scopes.check(path.split())


@pytest.mark.parametrize("path", PATHS)
def test_bots_are_denied_every_act_path(path: str) -> None:
    assert path in FATHER_DENY
    assert path not in BOT
    assert path not in HEAD
    with pytest.raises(BotForbidden) as exc:
        check_father([*path.split(), "x"], "local")
    assert exc.value.details["command"] == path


def test_the_allow_list_leaves_out_grant() -> None:
    allow = json.loads(
        (Path(__file__).resolve().parents[2] / "apps/desktop/src-tauri/allowlist.json").read_text()
    )
    names = {row["name"] for row in allow}
    assert "export act grant" not in names
    assert set(PATHS) - {"export act grant"} <= names


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)})
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_gateway_refuses_grant(
    ready: Callable[..., Out], client: TestClient, home: Path
) -> None:
    argv = ["export", "act", "grant", "agent", "fake:main", "--symbol", "BTCUSDT=1", *LIMITS]
    out = client.post("/api/v1/cli", json={"argv": argv}).json()
    assert out["ok"] is False
    assert "'export act grant' is not available through the gateway." in out["error"]["message"]
    assert not act_db_path(home).exists()


def test_the_gateway_lists_denies_and_revokes(
    ready: Callable[..., Out], client: TestClient, home: Path
) -> None:
    key = KeyStore(export_dir(home) / "keys.sqlite3").list()[0].id
    made = ok(grant(ready, "--json"))["data"]
    proposal = store(home).propose(key, "fake:main", "order", "req-0001", ORDER, "127.0.0.1")
    listed = client.post("/api/v1/cli", json={"argv": ["export", "act", "list"]}).json()
    assert listed["data"]["grants"][0]["id"] == made["id"]
    denied = client.post(
        "/api/v1/cli", json={"argv": ["export", "actions", "deny", proposal.id]}
    ).json()
    assert denied["data"]["proposal"]["decided_by"] == "gateway"
    refused = client.post(
        "/api/v1/cli", json={"argv": ["export", "actions", "deny", proposal.id]}
    ).json()
    assert refused["error"]["code"] == "ACT_STATE"
    gone = client.post("/api/v1/cli", json={"argv": ["export", "act", "revoke", "--all"]}).json()
    assert gone["data"]["revoked"] == [made["id"]]
    rows = store(home).calls(limit=1)
    assert (rows[0].tool, rows[0].peer) == ("export act revoke", "gateway")


# -- the connector of an account ------------------------------------------------------------------


@pytest.mark.parametrize("connector", ["binance", "binance-sandbox"])
def test_the_tifs_of_an_old_and_a_new_sandbox_account_are_the_venues(
    connector: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An account made before the sandbox connectors keeps its venue id (Spec 34, 12.4)."""
    serve(monkeypatch, CLASSES["binance-sandbox"])
    expected = [item.value for item in CLASSES["binance-sandbox"].capabilities.tifs]
    assert export_act._tifs({"connector": connector, "environment": "SANDBOX"}) == expected


@pytest.mark.parametrize(
    ("connector", "environment"),
    [
        ("binance", "LIVE"),
        ("binance-sandbox", "LIVE"),
        ("ssi", "SANDBOX"),
        ("nowhere-sandbox", "SANDBOX"),
    ],
)
def test_no_other_account_gets_tifs(connector: str, environment: str) -> None:
    with pytest.raises(ActRefused) as caught:
        export_act._tifs({"connector": connector, "environment": environment})
    assert caught.value.code == "ACT_INVALID"
    assert "no connector serves this account" in str(caught.value)
