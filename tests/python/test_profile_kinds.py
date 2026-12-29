"""Market profiles of kind ``spot``, ``stock`` and ``future`` (Spec 07 sections 2.6 and 10).

Every test uses a temporary home. The functional tests run the installed ``vth`` command, the
server application or the public Python API.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import moved_profiles
import polars as pl
import pytest
import yaml
from fastapi.testclient import TestClient

import vector_trading
from vector_trading.errors import ConfigError, ProfileValidationError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import profiles
from vector_trading.services.settings import Settings, load_settings

# The two examples of Spec 07 section 10.3.
STOCK = """\
market_id: vn_stock_example
description: Vietnam stocks, long only (example values)
kind: stock
currency: VND
timezone: Asia/Ho_Chi_Minh
trading_sessions: ["09:00-11:30", "13:00-14:45"]
weekmask: "1111100"
holidays: []
trading_days_per_year: 250
allow_short: false
lot_size: 100
min_notional: 0
taker_fee_bps: 15
settlement_days: 2
sell_tax_bps: 10
"""

FUTURE = """\
market_id: vn30_future_roll_example
description: VN30 index futures, front month, rolled at expiry (example values)
kind: future
currency: VND
timezone: Asia/Ho_Chi_Minh
trading_sessions: ["08:45-11:30", "13:00-14:45"]
weekmask: "1111100"
holidays: []
trading_days_per_year: 250
allow_short: true
lot_size: 1
taker_fee_bps: 0
fee_per_contract: 20000
contract_multiplier: 100000
initial_margin_pct: 0.17
maintenance_margin_pct: 0.136
at_expiry: roll
"""

STOCK_ID = "vn_stock_example"
FUTURE_ID = "vn30_future_roll_example"
#: The core's profile and the five that left it.
BUILTINS = [*(p.stem for p in profiles.BUILTIN_DIR.glob("*.yaml")), *moved_profiles.HASHES]

#: An alpha that fails when it is computed, so a refusal that comes first never shows it.
ALPHA = """\
from vector_trading import register_alpha


@register_alpha(name="must_not_run")
def must_not_run(df, unused: int = 1):
    raise RuntimeError("THE ALPHA WAS COMPUTED")
"""


def _home(root: Path) -> Path:
    for name in ("alphas", "profiles", "data"):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / "profiles" / "stock.yaml").write_text(STOCK)
    (root / "profiles" / "future.yaml").write_text(FUTURE)
    (root / "alphas" / "must_not_run.py").write_text(ALPHA)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [
        (start + timedelta(days=day), "AAA", 100.0, 110.0, 99.0, 100.0 + day % 7, 1000.0)
        for day in range(120)
    ]
    schema = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    frame = pl.DataFrame(rows, schema=schema, orient="row")
    frame.write_parquet(root / "data" / "bars.parquet")
    return root


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return _home(tmp_path)


def _settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)})


def _vth(home: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["VT_HOME"] = str(home)  # the fake connector keeps its order book there
    command = [str(Path(sys.executable).with_name("vth")), *args, "--home", str(home)]
    return subprocess.run(
        command, capture_output=True, text=True, env=env, cwd=home, input=stdin, timeout=120
    )


def _data(result: subprocess.CompletedProcess[str]) -> Any:
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)["data"]


def _canonical_hash(fields: dict[str, Any]) -> str:
    """The hash as Spec 07 section 2.6 words it, computed outside the engine.

    Valid for values that JSON writers spell alike, which is every value of these profiles.
    """
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _refusal(profile_id: str, kind: str, use: str = "this command") -> str:
    return f"Profile '{profile_id}' is kind {kind}; {use} takes kind spot profiles in this version."


def _problems(text: str) -> list[str]:
    result = profiles.validate_yaml(text)
    assert result["valid"] is False
    return result["problems"]


# -- unit tests: loading, validation and the hash -------------------------------------------------


@pytest.mark.parametrize(("text", "kind"), [(STOCK, "stock"), (FUTURE, "future")])
def test_the_example_profiles_load(text: str, kind: str) -> None:
    profile = profiles.parse_profile(text)
    fields = profile.to_dict()

    assert profile.kind == kind
    assert fields["kind"] == kind
    assert vector_trading.MarketProfile.from_dict(fields) == profile
    assert vector_trading.MarketProfile(**yaml.safe_load(text)) == profile


@pytest.mark.parametrize("profile_id", BUILTINS)
def test_a_builtin_stays_spot_with_the_dictionary_it_had(profile_id: str, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    if profile_id in moved_profiles.HASHES:
        moved_profiles.put(settings.profiles_dir, profile_id)
    profile = profiles.get_profile(settings, profile_id)

    assert profile.kind == "spot"
    assert not {"kind", "settlement_days", "contract_multiplier"} & set(profile.to_dict())
    assert len(profile.to_dict()) == 16


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            "extends: binance_spot\nmarket_id: a\ncontract_multiplier: 10\n",
            "contract_multiplier: Field 'contract_multiplier' needs kind: future.",
        ),
        (
            "extends: binance_spot\nmarket_id: a\nsettlement_days: 2\n",
            "settlement_days: Field 'settlement_days' needs kind: stock.",
        ),
        (
            STOCK.replace("settlement_days: 2\n", ""),
            "settlement_days: required for kind stock.",
        ),
        (
            STOCK.replace("allow_short: false", "allow_short: true"),
            "allow_short: kind stock must be false in this version "
            "(short stock needs borrow data).",
        ),
        (
            FUTURE.replace("maintenance_margin_pct: 0.136", "maintenance_margin_pct: 0.5"),
            "maintenance_margin_pct: maintenance_margin_pct must not exceed initial_margin_pct.",
        ),
        (
            FUTURE.replace("lot_size: 1\n", "lot_size: 0.5\n"),
            "lot_size: kind future trades whole contracts.",
        ),
    ],
)
def test_each_rule_has_its_message(text: str, problem: str) -> None:
    assert _problems(text) == [problem]


@pytest.mark.parametrize(
    ("base", "field", "value"),
    [
        (STOCK, "settlement_days", ".nan"),
        (STOCK, "settlement_days", "-1"),
        (STOCK, "settlement_days", "6"),
        (STOCK, "sell_tax_bps", ".nan"),
        (STOCK, "sell_tax_bps", ".inf"),
        (STOCK, "sell_tax_bps", "-.inf"),
        (STOCK, "sell_tax_bps", "-1"),
        (FUTURE, "contract_multiplier", ".inf"),
        (FUTURE, "contract_multiplier", "0"),
        (FUTURE, "contract_multiplier", "-1"),
        (FUTURE, "initial_margin_pct", ".nan"),
        (FUTURE, "initial_margin_pct", "-0.1"),
        (FUTURE, "initial_margin_pct", "1.01"),
        (FUTURE, "maintenance_margin_pct", ".nan"),
        (FUTURE, "maintenance_margin_pct", "0"),
        (FUTURE, "fee_per_contract", ".nan"),
        (FUTURE, "fee_per_contract", ".inf"),
        (FUTURE, "fee_per_contract", "-1"),
        (FUTURE, "at_expiry", "hold"),
    ],
)
def test_a_non_finite_negative_or_out_of_range_value_is_refused(
    base: str, field: str, value: str
) -> None:
    lines = [line for line in base.splitlines() if not line.startswith(f"{field}:")]
    text = "\n".join([*lines, f"{field}: {value}"]) + "\n"

    with pytest.raises(ProfileValidationError) as refused:
        profiles.parse_profile(text)

    assert f"  - {field}: " in str(refused.value)


@pytest.mark.parametrize("text", [STOCK, FUTURE])
def test_the_hash_is_the_sha256_of_the_canonical_json(text: str) -> None:
    profile = profiles.parse_profile(text)

    assert profile.profile_hash == _canonical_hash(profile.to_dict())


def test_the_hash_does_not_depend_on_the_process_or_the_key_order(home: Path) -> None:
    fields = yaml.safe_load(FUTURE)
    reversed_text = yaml.safe_dump(dict(reversed(list(fields.items()))), sort_keys=False)
    code = (
        "import sys\n"
        "from vector_trading.services import profiles\n"
        "print(profiles.parse_profile(sys.argv[1]).profile_hash)\n"
    )
    hashes = set()
    for seed, text in (("1", FUTURE), ("2", reversed_text), ("3", FUTURE)):
        done = subprocess.run(
            [sys.executable, "-c", code, text],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": seed},
            cwd=home,
            timeout=120,
            check=True,
        )
        hashes.add(done.stdout.strip())

    assert hashes == {profiles.parse_profile(FUTURE).profile_hash}


@pytest.mark.parametrize("text", [STOCK, FUTURE])
def test_the_hash_changes_with_any_field(text: str) -> None:
    # A smallest order above both lot sizes, so that changing the lot alone stays valid.
    profile = profiles.parse_profile(text).replace(min_qty=500)
    changes: dict[str, Any] = {
        "market_id": "other",
        "description": "other",
        "currency": "USD",
        "timezone": "UTC",
        "trading_sessions": ["09:00-12:00"],
        "weekmask": "1111110",
        "holidays": ["2026-01-01"],
        "trading_days_per_year": 249,
        "max_leverage": 2.0,
        "lot_size": 2,
        "min_qty": 600,
        "min_notional": 1.0,
        "tick_size": 0.5,
        "taker_fee_bps": 16,
        "maker_fee_bps": 17,
    }
    if profile.kind == "stock":
        changes |= {"settlement_days": 3, "sell_tax_bps": 11}
    else:
        changes |= {
            "allow_short": False,
            "contract_multiplier": 1,
            "initial_margin_pct": 0.2,
            "maintenance_margin_pct": 0.1,
            "fee_per_contract": 1,
            "at_expiry": "close",
        }

    for field, value in changes.items():
        changed = profile.replace(**{field: value})
        assert changed.profile_hash != profile.profile_hash, field


def test_get_profile_refuses_other_kinds_unless_asked(home: Path) -> None:
    settings = _settings(home)

    with pytest.raises(ConfigError) as refused:
        profiles.get_profile(settings, STOCK_ID)
    assert _refusal(STOCK_ID, "stock") in str(refused.value)
    with pytest.raises(ConfigError) as refused:
        profiles.get_profile(settings, FUTURE_ID, use="a book leg")
    assert _refusal(FUTURE_ID, "future", "a book leg") in str(refused.value)

    for profile_id in (STOCK_ID, FUTURE_ID, "binance_spot"):
        assert profiles.get_profile(settings, profile_id, kinds=profiles.KINDS)


def test_extends_keeps_the_kind_and_its_fields(home: Path) -> None:
    child = f"extends: {FUTURE_ID}\nmarket_id: close_at_expiry\nat_expiry: close\n"
    (home / "profiles" / "child.yaml").write_text(child)
    profile = profiles.get_profile(_settings(home), "close_at_expiry", kinds=profiles.KINDS)

    assert profile.kind == "future"
    assert profile.to_dict()["at_expiry"] == "close"
    assert profile.to_dict()["contract_multiplier"] == 100000.0


# -- functional tests: profiles list, show and validate -------------------------------------------


def test_cli_show_prints_a_future_profile(home: Path) -> None:
    shown = _data(_vth(home, "profiles", "show", FUTURE_ID, "--json"))
    text = _vth(home, "profiles", "show", FUTURE_ID)

    assert shown["kind"] == "future"
    assert shown["contract_multiplier"] == 100000.0
    assert shown["at_expiry"] == "roll"
    assert shown["profile_hash"] == profiles.parse_profile(FUTURE).profile_hash
    assert text.returncode == 0, text.stderr
    assert shown["profile_hash"] in text.stdout
    assert "future" in text.stdout


def test_cli_show_adds_only_kind_and_hash_to_a_spot_profile(home: Path) -> None:
    shown = _data(_vth(home, "profiles", "show", "binance_spot", "--json"))
    profile = profiles.get_profile(_settings(home), "binance_spot")

    assert shown == {
        **profile.to_dict(),
        "kind": "spot",
        "profile_hash": profile.profile_hash,
    }


def test_cli_list_gives_each_row_its_kind_and_hash(home: Path) -> None:
    (home / "profiles" / "broken.yaml").write_text(
        FUTURE.replace(FUTURE_ID, "broken").replace("at_expiry: roll\n", "")
    )
    listed = _data(_vth(home, "profiles", "list", "--json"))
    text = _vth(home, "profiles", "list")
    rows = {row["id"]: row for row in listed["items"]}

    assert rows[STOCK_ID]["kind"] == "stock"
    assert rows[STOCK_ID]["settlement_days"] == 2
    assert rows[STOCK_ID]["profile"]["sell_tax_bps"] == 10.0
    assert rows[FUTURE_ID]["kind"] == "future"
    assert rows[FUTURE_ID]["settlement_days"] is None
    assert rows["binance_spot"]["kind"] == "spot"
    assert rows["binance_spot"]["settlement_days"] is None
    assert "kind" not in rows["binance_spot"]["profile"]
    for row in (rows[STOCK_ID], rows[FUTURE_ID], rows["binance_spot"]):
        assert row["profile_hash"] == _canonical_hash_of(home, row["id"])
        assert row["profile_hash"] in text.stdout
    broken = rows["broken"]
    assert (broken["valid"], broken["kind"]) == (False, "future")
    assert (broken["profile_hash"], broken["settlement_days"]) == ("", None)
    assert "Kind" in text.stdout and "Hash" in text.stdout


def _canonical_hash_of(home: Path, profile_id: str) -> str:
    return profiles.get_profile(_settings(home), profile_id, kinds=profiles.KINDS).profile_hash


@pytest.mark.parametrize(("name", "kind"), [("stock", "stock"), ("future", "future")])
def test_cli_validate_accepts_every_kind(home: Path, name: str, kind: str) -> None:
    path = f"profiles/{name}.yaml"
    checked = _data(_vth(home, "profiles", "validate", path, "--json"))
    text = _vth(home, "profiles", "validate", path)

    assert checked["valid"] is True
    assert checked["kind"] == kind
    assert len(checked["profile_hash"]) == 16
    assert text.stdout.startswith("Valid.\n")
    assert checked["profile_hash"] in text.stdout


# -- functional tests: every command that runs a profile ------------------------------------------

RUNS = {
    "backtest": ["backtest", "--alpha", "must_not_run", "--dataset", "bars"],
    "compare": ["compare", "--alpha", "must_not_run", "--dataset", "bars"],
    "optimize": [
        "optimize",
        "--alpha",
        "must_not_run",
        "--dataset",
        "bars",
        "--grid",
        "unused=[1,2]",
    ],
}


@pytest.mark.parametrize("command", sorted(RUNS))
@pytest.mark.parametrize("by", ["id", "path"])
@pytest.mark.parametrize(("name", "kind"), [("stock", "stock"), ("future", "future")])
def test_cli_run_is_refused_before_any_computation(
    home: Path, command: str, by: str, name: str, kind: str
) -> None:
    profile_id = STOCK_ID if kind == "stock" else FUTURE_ID
    reference = profile_id if by == "id" else f"profiles/{name}.yaml"

    done = _vth(home, *RUNS[command], "--profile", reference, "--json")

    assert done.returncode != 0, done.stdout
    assert _refusal(profile_id, kind) in done.stdout
    assert "THE ALPHA WAS COMPUTED" not in done.stdout + done.stderr


def test_cli_paper_start_is_refused(home: Path) -> None:
    done = _vth(
        home,
        "paper",
        "start",
        "--alpha",
        "must_not_run",
        "--feed",
        "dataset:bars",
        "--profile",
        FUTURE_ID,
        "--max-order-value",
        "1000",
        "--json",
    )

    assert done.returncode != 0, done.stdout
    assert "paper trading takes kind spot profiles in this version" in done.stdout
    assert _refusal(FUTURE_ID, "future", "paper trading") in done.stdout
    assert "THE ALPHA WAS COMPUTED" not in done.stdout + done.stderr
    assert not (home / "data" / "paper.sqlite3").exists()


@pytest.mark.parametrize(
    "args",
    [
        ["signal", "--alpha", "must_not_run", "--dataset", "bars"],
        ["data", "validate", "bars"],
        ["profiles", "calendar", FUTURE_ID, "--from", "2026-01-01", "--to", "2026-01-31"],
    ],
    ids=["signal", "data-validate", "calendar"],
)
def test_cli_other_users_of_a_profile_refuse_too(home: Path, args: list[str]) -> None:
    (home / "alphas" / "must_not_run.py").write_text(
        ALPHA.replace('raise RuntimeError("THE ALPHA WAS COMPUTED")', 'return df["close"] * 0.0')
    )  # signal computes the alpha before it loads the profile
    if args[0] != "profiles":
        args = [*args, "--profile", FUTURE_ID]

    done = _vth(home, *args, "--json")

    assert done.returncode != 0, done.stdout
    assert _refusal(FUTURE_ID, "future") in done.stdout


def test_cli_live_run_is_refused_and_sends_nothing(home: Path) -> None:
    """``live run`` shares ``signal_bar``: the alpha is computed, then the profile is refused,
    before any intent or order. The same run on a profile of kind spot does send one."""
    (home / "alphas" / "must_not_run.py").write_text(
        ALPHA.replace('raise RuntimeError("THE ALPHA WAS COMPUTED")', 'return df["close"] * 0 + 1')
    )
    # A live run acts only on a current bar, of a symbol the connector lists.
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = [
        (today - timedelta(days=age), "BTCUSDT", 31000.0, 31100.0, 30900.0, 31000.0, 10.0)
        for age in range(59, -1, -1)
    ]
    schema = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
    pl.DataFrame(rows, schema=schema, orient="row").write_parquet(home / "data" / "now.parquet")
    fields = json.dumps({"api_key": "key-0123456789", "api_secret": "secret-0123456789"})
    add = ("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
    cap = ("--max-order-value", "100000", "--caps-currency", "USDT")
    for args, stdin in (
        ((*add, "--fields-file", "-"), fields),
        (("connectors", "auth", "fake:main"), None),
        (("connectors", "enable", "fake:main", *cap), None),
    ):
        done = _vth(home, *args, "--json", stdin=stdin)
        assert done.returncode == 0, done.stdout + done.stderr
    run = ("live", "run", "--connector", "fake:main", "--alpha", "must_not_run", "-d", "now")
    flags = ("--max-order-value", "100000", "--live", "--json")

    refused = _vth(home, *run, "--profile", FUTURE_ID, *flags)
    after_refusal = _data(_vth(home, "connectors", "orders", "fake:main", "--json"))
    # binance_perp: kind spot, with the lot the fake venue takes.
    moved_profiles.put(home / "profiles", "binance_perp")
    sent = _vth(home, *run, "--profile", "binance_perp", *flags)
    after_spot = _data(_vth(home, "connectors", "orders", "fake:main", "--json"))

    assert refused.returncode != 0, refused.stdout
    assert _refusal(FUTURE_ID, "future") in refused.stdout
    assert "client_order_id" not in json.dumps(after_refusal), after_refusal
    assert sent.returncode == 0, sent.stdout + sent.stderr
    assert "client_order_id" in json.dumps(after_spot), after_spot


# -- functional tests: the server and the public API ----------------------------------------------


@pytest.fixture
def client(home: Path) -> Any:
    registry.clear()
    with TestClient(create_app(_settings(home), web_dist=home / "no_ui")) as test_client:
        yield test_client
    registry.clear()


def test_server_profile_route_accepts_every_kind(client: TestClient) -> None:
    stock = client.get(f"/api/v1/profiles/{STOCK_ID}")
    future = client.get(f"/api/v1/profiles/{FUTURE_ID}")
    listed = client.get("/api/v1/profiles")

    assert stock.status_code == 200, stock.text
    assert stock.json()["settlement_days"] == 2
    assert future.status_code == 200, future.text
    assert future.json()["kind"] == "future"
    assert {row["id"] for row in listed.json() if row["valid"]} >= {STOCK_ID, FUTURE_ID}


@pytest.mark.parametrize(
    ("route", "extra"),
    [("/api/v1/backtests", {}), ("/api/v1/optimizations", {"grid": {"unused": [1, 2]}})],
)
def test_server_runs_refuse_before_any_computation(
    client: TestClient, route: str, extra: dict[str, Any]
) -> None:
    body = {"alpha": "must_not_run", "dataset": "bars", "profile": STOCK_ID, **extra}

    started = client.post(route, json=body)
    assert started.status_code == 202, started.text
    job = started.json()["job_id"]
    events = client.get(f"/api/v1/jobs/{job}/events").text
    finished = client.get(f"/api/v1/jobs/{job}").json()

    assert finished["state"] == "failed", finished
    assert _refusal(STOCK_ID, "stock") in json.dumps(finished)
    assert "THE ALPHA WAS COMPUTED" not in events + json.dumps(finished)


@pytest.mark.parametrize("run", ["backtest", "compare", "optimize"])
def test_public_api_refuses_an_inline_profile(
    home: Path, monkeypatch: pytest.MonkeyPatch, run: str
) -> None:
    monkeypatch.setenv("VT_HOME", str(home))
    registry.clear()
    data = vector_trading.load_data(home / "data" / "bars.parquet")
    inline = vector_trading.MarketProfile(**yaml.safe_load(FUTURE))
    call = getattr(vector_trading, run)
    extra = {"grid": {"unused": [1, 2]}} if run == "optimize" else {}

    with pytest.raises(ConfigError) as refused:
        call(data=data, alpha="must_not_run", profile=inline, **extra)

    assert _refusal(FUTURE_ID, "future") in str(refused.value)
    registry.clear()
