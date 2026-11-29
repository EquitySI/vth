"""The train/test split of ``vth optimize`` (Spec 12 section 3) and its JSON (Spec 13 section 5).

``--no-split`` output validates against ``vt.optimize.v1`` while split output keeps every check it
had. A ``--test-start``, from the flag or the experiment file, splits at the instant it names: one
without ``Z``, ``UTC`` or an offset is UTC, and any other zone name or spelling is refused. A run
stored before every form was read as an instant is not reused for a request whose split moved.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

SCHEMA = Path(__file__).parents[2] / "vector_trading/cli/schemas/vt.optimize.v1.json"

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="probe")
def probe(df, window: int = 10):
    return (ta.cs_rank(df["close"].pct_change(window)) >= 0.5) * 1.0
"""

DATASET = "split_panel"
OPT = ("optimize", "-a", "probe", "-d", DATASET, "-g", "window=[5,10]", "--min-trades", "0")
COMPARISON = ("rank_correlation", "best_train", "best_test", "test_percentile_of_best")


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "probe.py").write_text(ALPHA)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    # Hourly bars ending 2024-01-01T01:00:00Z to 2024-03-03T12:00:00Z.
    data_service.generate_sample(settings, DATASET, symbols=3, bars_per_symbol=1500)
    yield tmp_path
    registry.clear()


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


@pytest.fixture
def vth(home: Path) -> Callable[..., dict[str, Any]]:
    runner = CliRunner()

    def run(*args: str) -> dict[str, Any]:
        out = runner.invoke(app, [*args, "--json", "--home", str(home)])
        assert out.exit_code == 0, out.stdout + out.stderr
        envelope: dict[str, Any] = json.loads(out.stdout)
        return envelope

    return run


# Runs argv[1:] on a new pseudo-terminal it leads, as a person's own shell starts it: only such
# a call reads an experiment file.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


@pytest.fixture
def local(home: Path) -> Callable[..., Any]:
    vth_path = str(Path(sys.executable).parent / "vth")

    def run(*args: str) -> Any:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth_path, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return SimpleNamespace(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)

    return run


def _problems(envelope: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(json.loads(SCHEMA.read_text()))
    return sorted(e.message for e in validator.iter_errors(envelope))


# ---- the schema describes --no-split output and keeps every check on split output ------------


def test_no_split_output_validates(vth: Callable[..., dict[str, Any]]) -> None:
    envelope = vth(*OPT, "--no-split")
    summary = envelope["data"]["summary"]
    assert summary["in_sample_only"] is True and summary["split_time"] is None
    assert not set(COMPARISON) & set(summary)
    assert _problems(envelope) == []


def test_a_reused_no_split_run_validates(vth: Callable[..., dict[str, Any]]) -> None:
    vth(*OPT, "--no-split")
    envelope = vth(*OPT, "--no-split")
    assert envelope["data"]["reused"] is True
    assert _problems(envelope) == []


def test_split_output_validates(vth: Callable[..., dict[str, Any]]) -> None:
    envelope = vth(*OPT)
    assert envelope["data"]["summary"]["in_sample_only"] is False
    assert _problems(envelope) == []


@pytest.mark.parametrize("field", [*COMPARISON, "split_time", "warning", "objective"])
def test_split_output_without_a_summary_field_is_rejected(
    field: str, vth: Callable[..., dict[str, Any]]
) -> None:
    envelope = vth(*OPT)
    del envelope["data"]["summary"][field]
    assert _problems(envelope) == [f"'{field}' is a required property"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        *[(name, "0.5") for name in COMPARISON],
        ("split_time", 5),
        ("split_time", "2024-03-01 12:00:00+00:00"),
        ("in_sample_only", "false"),
        ("combinations", 2.5),
    ],
)
def test_split_output_with_a_retyped_summary_field_is_rejected(
    field: str, value: Any, vth: Callable[..., dict[str, Any]]
) -> None:
    envelope = vth(*OPT)
    envelope["data"]["summary"][field] = value
    assert _problems(envelope)


def test_split_output_marked_in_sample_only_is_rejected(
    vth: Callable[..., dict[str, Any]],
) -> None:
    envelope = vth(*OPT)
    envelope["data"]["summary"]["in_sample_only"] = True
    assert any("is not of type 'null'" in p for p in _problems(envelope))


def test_no_split_output_marked_split_is_rejected(vth: Callable[..., dict[str, Any]]) -> None:
    envelope = vth(*OPT, "--no-split")
    envelope["data"]["summary"]["in_sample_only"] = False
    assert _problems(envelope) == sorted(f"'{f}' is a required property" for f in COMPARISON)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("split_time", "2024-03-01T12:00:00Z"),
        ("rank_correlation", 0.4),
        ("best_test", 1.0),
    ],
)
def test_no_split_output_with_a_test_value_is_rejected(
    field: str, value: Any, vth: Callable[..., dict[str, Any]]
) -> None:
    envelope = vth(*OPT, "--no-split")
    envelope["data"]["summary"][field] = value
    assert _problems(envelope)


def test_no_split_output_with_null_comparison_fields_validates(
    vth: Callable[..., dict[str, Any]],
) -> None:
    envelope = copy.deepcopy(vth(*OPT, "--no-split"))
    envelope["data"]["summary"].update(dict.fromkeys(COMPARISON))
    assert _problems(envelope) == []


# ---- --test-start: every form names an instant; without a zone it is UTC --------------------

FIRST_TEST_BAR = [
    ("2024-03-01 12:00:00+00:00", "2024-03-01T12:00:00Z"),
    ("2024-03-01T12:00:00+00:00", "2024-03-01T12:00:00Z"),
    ("2024-03-01T12:00:00+07:00", "2024-03-01T05:00:00Z"),
    ("2024-03-01 12:00:00+07:00", "2024-03-01T05:00:00Z"),
    ("2024-03-01T03:00:00+07:00", "2024-02-29T20:00:00Z"),
    ("2024-03-01T12:00:00-03:00", "2024-03-01T15:00:00Z"),
    ("2024-03-01 12:00:00-03:30", "2024-03-01T16:00:00Z"),
    ("2024-03-01T12:00:00Z", "2024-03-01T12:00:00Z"),
    ("2024-03-01 12:00:00Z", "2024-03-01T12:00:00Z"),
    ("2024-03-01T12:00:00", "2024-03-01T12:00:00Z"),
    ("2024-03-01 12:00:00", "2024-03-01T12:00:00Z"),
    ("2024-03-01 12:00", "2024-03-01T12:00:00Z"),
    ("2024-03-01T12:30:00", "2024-03-01T13:00:00Z"),
    ("2024-03-01", "2024-03-01T00:00:00Z"),
    ("2024-03-01z", "2024-03-01T00:00:00Z"),
    ("2024-03-01Z", "2024-03-01T00:00:00Z"),
    ("2024-03-01 UTC", "2024-03-01T00:00:00Z"),
    ("2024-03-01T12:00:00z", "2024-03-01T12:00:00Z"),
    ("2024-03-01 12:00:00z", "2024-03-01T12:00:00Z"),
    ("2024-03-01 12:00:00 UTC", "2024-03-01T12:00:00Z"),
    ("2024-03-01T12:00:00UTC", "2024-03-01T12:00:00Z"),
    ("2024-03-01 12:00:00 +07:00", "2024-03-01T05:00:00Z"),
]


@pytest.mark.parametrize(("text", "first"), FIRST_TEST_BAR)
def test_test_start_gives_the_exact_first_test_bar(
    text: str, first: str, settings: Settings, store: Store
) -> None:
    request = {"alpha": "probe", "dataset": DATASET, "grid": {"window": [5]}, "test_start": text}
    out = optimize_service.run_optimization(settings, store, request)
    assert out["summary"]["split_time"] == first


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("2024-03-01 12:00:00+00:00", "2024-03-01T12:00:00Z"),
        ("2024-03-01T12:00:00+07:00", "2024-03-01T05:00:00Z"),
        ("2024-03-01 12:00:00", "2024-03-01T12:00:00Z"),
        ("2024-03-01 12:00:00 UTC", "2024-03-01T12:00:00Z"),
        ("2024-03-01z", "2024-03-01T00:00:00Z"),
    ],
)
def test_the_flag_and_the_experiment_file_split_at_the_instant(
    text: str,
    first: str,
    vth: Callable[..., dict[str, Any]],
    local: Callable[..., Any],
    home: Path,
) -> None:
    by_flag = vth(*OPT, "--test-start", text)["data"]
    assert by_flag["summary"]["split_time"] == first
    path = home / "sweep.yaml"
    path.write_text(
        f"alpha: probe\ndata: {DATASET}\nmin_trades: 0\ngrid:\n  window: [5, 10]\n"
        f"test_start: {text}\n"
    )
    out = local("optimize", "--config", str(path), "--json", "--rerun")
    assert out.exit_code == 0, out.stdout + out.stderr
    assert json.loads(out.stdout)["data"]["summary"]["split_time"] == first


# ---- another zone name or spelling is refused, never guessed ---------------------------------

REFUSED = [
    "2024-03-01 12:00:00 EST",
    "2024-03-01 12:00:00 GMT",
    "2024-03-01 12:00:00 Asia/Ho_Chi_Minh",
    "2024-03-01T12:00:00 Utc",
    "2024-03-01T12",
    "20240301",
    "2024-13-01",
    "1 March 2024",
]


@pytest.mark.parametrize("text", REFUSED)
def test_another_zone_or_spelling_is_refused_and_nothing_is_stored(
    text: str, settings: Settings, store: Store
) -> None:
    request = {"alpha": "probe", "dataset": DATASET, "grid": {"window": [5]}, "test_start": text}
    with pytest.raises(ConfigError, match="is not a time this run can read"):
        optimize_service.run_optimization(settings, store, request)
    assert store.list_runs()[0] == 0


@pytest.mark.parametrize("text", ["2024-03-01 12:00:00 EST", "2024-03-01T12"])
def test_another_zone_or_spelling_is_a_config_error_in_the_cli(text: str, home: Path) -> None:
    out = CliRunner().invoke(app, [*OPT, "--test-start", text, "--json", "--home", str(home)])
    assert out.exit_code == 1, out.stdout + out.stderr
    error = json.loads(out.stdout)["error"]
    assert error["code"] == "CONFIG_ERROR" and f"'{text}'" in error["message"]


def test_a_test_start_is_not_read_without_a_split(settings: Settings, store: Store) -> None:
    request = {
        "alpha": "probe",
        "dataset": DATASET,
        "grid": {"window": [5]},
        "no_split": True,
        "test_start": "2024-03-01 12:00:00 EST",
    }
    out = optimize_service.run_optimization(settings, store, request)
    assert out["summary"]["split_time"] is None


# ---- an offset that takes the instant out of the datetime range -----------------------------

OUT_OF_RANGE = ["0001-01-01T00:00:00+07:00", "9999-12-31T23:00:00-07:00"]
TOO_FEW_BARS = "the train/test split leaves fewer than 10 bars on one side. Change test_frac."


@pytest.mark.parametrize("text", OUT_OF_RANGE)
def test_an_instant_out_of_range_is_the_ordinary_split_refusal_in_the_cli(
    text: str, home: Path
) -> None:
    out = CliRunner().invoke(app, [*OPT, "--test-start", text, "--json", "--home", str(home)])
    assert out.exit_code == 1, out.stdout + out.stderr
    error = json.loads(out.stdout)["error"]
    assert error["code"] == "CONFIG_ERROR" and error["message"] == TOO_FEW_BARS


@pytest.mark.parametrize("text", OUT_OF_RANGE)
def test_an_instant_out_of_range_is_the_ordinary_split_refusal_in_the_api(
    text: str, settings: Settings
) -> None:
    body = {
        "alpha": "probe",
        "dataset": DATASET,
        "grid": {"window": [5]},
        "min_trades": 0,
        "test_start": text,
    }
    with TestClient(create_app(settings, web_dist=settings.home / "no_ui")) as client:
        started = client.post("/api/v1/optimizations", json=body)
        assert started.status_code < 300, started.text
        deadline = time.monotonic() + 120
        job: dict[str, Any] = {}
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/jobs/{started.json()['job_id']}").json()
            if job["state"] in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(0.05)
    assert job["state"] == "failed"
    assert job["error"] == {"kind": "ConfigError", "message": TOO_FEW_BARS}


# ---- a run stored before every form was read as an instant ----------------------------------


def _stored_before_the_fix(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    store: Store,
    request: dict[str, Any],
    old: str,
) -> dict[str, Any]:
    """The run the code before this fix stored: it compared ``test_start`` as text with the bar
    times, so it split at ``old`` and its ``config_hash`` holds no instant."""
    instant = datetime.fromisoformat(old)
    with monkeypatch.context() as patch:
        patch.setattr(optimize_service, "split_instant", lambda text: instant)
        patch.setattr(
            optimize_service,
            "_split_key",
            lambda no_split, frac, start: {
                "no_split": no_split,
                "test_frac": frac,
                "test_start": start,
            },
        )
        return optimize_service.run_optimization(settings, store, request)


# ``old`` is where the text comparison split: a space or ``z`` sorts before ``T``, so it split at
# the start or the end of the day instead of the named instant.
@pytest.mark.parametrize(
    ("text", "old", "new"),
    [
        ("2024-03-01 12:00:00", "2024-03-01T00:00:00Z", "2024-03-01T12:00:00Z"),
        ("2024-03-01z", "2024-03-02T00:00:00Z", "2024-03-01T00:00:00Z"),
        ("2024-03-01 12:00:00 UTC", "2024-03-01T00:00:00Z", "2024-03-01T12:00:00Z"),
        ("2024-03-01 12:00:00+00:00", "2024-03-01T00:00:00Z", "2024-03-01T12:00:00Z"),
        ("2024-03-01T12:00:00+07:00", "2024-03-01T12:00:00Z", "2024-03-01T05:00:00Z"),
        ("2024-03-01T12:00:00z", "2024-03-01T13:00:00Z", "2024-03-01T12:00:00Z"),
    ],
)
def test_a_run_split_at_the_wrong_moment_is_not_reused(
    text: str,
    old: str,
    new: str,
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    store: Store,
) -> None:
    request = {"alpha": "probe", "dataset": DATASET, "grid": {"window": [5]}, "test_start": text}
    stale = _stored_before_the_fix(monkeypatch, settings, store, request, old)
    assert stale["summary"]["split_time"] == old
    out = optimize_service.run_optimization(settings, store, request, reuse=True)
    assert "reused" not in out and out["run_id"] != stale["run_id"]
    assert out["summary"]["split_time"] == new


@pytest.mark.parametrize(
    ("text", "split"),
    [
        ("2024-03-01T12:00:00Z", "2024-03-01T12:00:00Z"),
        ("2024-03-01T12:00:00+00:00", "2024-03-01T12:00:00Z"),
        ("2024-03-01T12:00:00", "2024-03-01T12:00:00Z"),
        ("2024-03-01", "2024-03-01T00:00:00Z"),
    ],
)
def test_a_run_whose_split_did_not_move_is_still_reused(
    text: str, split: str, monkeypatch: pytest.MonkeyPatch, settings: Settings, store: Store
) -> None:
    request = {"alpha": "probe", "dataset": DATASET, "grid": {"window": [5]}, "test_start": text}
    before = _stored_before_the_fix(monkeypatch, settings, store, request, split)
    out = optimize_service.run_optimization(settings, store, request, reuse=True)
    assert out["reused"] is True and out["run_id"] == before["run_id"]
    assert out["summary"]["split_time"] == before["summary"]["split_time"] == split
