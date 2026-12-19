"""Custom profile loading (Spec 07 section 6): override, path, ``extends``, cycles and ``init``.

Every test uses a temporary ``VT_HOME``; the functional tests run the installed ``vth`` command.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import ConfigError, ProfileValidationError
from vector_trading.services import profiles
from vector_trading.services.settings import Settings, load_settings

LONG_SHORT = """\
extends: binance_spot
market_id: binance_spot_longshort
description: Research profile that allows free short positions
allow_short: true
"""


def _settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _write(directory: Path, name: str, text: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(text)
    return path


def _override_text(taker_fee_bps: float) -> str:
    text = (profiles.BUILTIN_DIR / "binance_spot.yaml").read_text()
    return text.replace("taker_fee_bps: 10.0", f"taker_fee_bps: {taker_fee_bps}")


# -- unit tests: the service ------------------------------------------------------------------


def test_user_profile_overrides_builtin_of_same_market_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write(settings.profiles_dir, "my_binance.yaml", _override_text(99.0))

    profile = profiles.get_profile(settings, "binance_spot")
    source = profiles.profile_files(settings)["binance_spot"]
    row = next(r for r in profiles.list_profiles(settings) if r["id"] == "binance_spot")

    assert profile.taker_fee_bps == 99.0
    assert source.overrides and not source.builtin
    assert source.path.name == "my_binance.yaml"
    assert row["overrides"] and row["valid"]
    assert "binance_spot" in profiles.override_notice("binance_spot")


def test_builtin_is_used_without_a_user_file(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    assert profiles.get_profile(settings, "binance_spot").taker_fee_bps == 10.0
    assert not profiles.profile_files(settings)["binance_spot"].overrides


def test_user_file_is_also_found_by_its_file_name(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write(settings.profiles_dir, "repro_prof.yaml", _override_text(10.0))
    _write(settings.profiles_dir, "binance_spot.yaml", "extends: binance_spot\nmarket_id: other\n")

    files = profiles.profile_files(settings)
    listed = [r["id"] for r in profiles.list_profiles(settings)]

    assert profiles.get_profile(settings, "repro_prof").market_id == "binance_spot"
    assert files["repro_prof"].alias and files["binance_spot"].overrides
    assert files["binance_spot"].path.name == "repro_prof.yaml"
    assert profiles.get_profile(settings, "other").market_id == "other"
    assert listed.count("binance_spot") == 1
    assert "repro_prof" not in listed


def test_extends_cycle_through_a_file_name_ends(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write(settings.profiles_dir, "file_a.yaml", "extends: file_b\nmarket_id: a\n")
    _write(settings.profiles_dir, "file_b.yaml", "extends: file_a\nmarket_id: b\n")
    _write(settings.profiles_dir, "copy.yaml", _override_text(10.0))

    with pytest.raises(ProfileValidationError, match="cycle"):
        profiles.get_profile(settings, "a")
    with pytest.raises(ProfileValidationError, match="must differ"):
        profiles.parse_profile("extends: copy\nmarket_id: binance_spot\n", settings)


def test_profile_reference_may_be_a_file_path(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "home")
    path = _write(settings.profiles_dir / "research", "longshort.yaml", LONG_SHORT)

    profile = profiles.get_profile(settings, str(path))

    assert profile.market_id == "binance_spot_longshort"


def test_extends_copies_the_parent_and_changes_one_field(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write(settings.profiles_dir, "binance_spot_longshort.yaml", LONG_SHORT)

    child = profiles.get_profile(settings, "binance_spot_longshort").to_dict()
    parent = profiles.get_profile(settings, "binance_spot").to_dict()

    assert child["allow_short"] is True
    assert parent["allow_short"] is False
    changed = {k for k in parent if parent[k] != child[k]}
    assert changed == {"market_id", "description", "allow_short"}


def test_extends_chain_of_two_user_profiles(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write(settings.profiles_dir, "a.yaml", LONG_SHORT)
    _write(
        settings.profiles_dir,
        "b.yaml",
        "extends: binance_spot_longshort\nmarket_id: cheap\ntaker_fee_bps: 1.0\n",
    )

    profile = profiles.get_profile(settings, "cheap")

    assert profile.allow_short is True
    assert profile.taker_fee_bps == 1.0


def test_extends_cycle_is_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write(settings.profiles_dir, "a.yaml", "extends: b\nmarket_id: a\n")
    _write(settings.profiles_dir, "b.yaml", "extends: a\nmarket_id: b\n")

    with pytest.raises(ProfileValidationError, match="cycle a -> b -> a"):
        profiles.get_profile(settings, "a")
    rows = {r["id"]: r for r in profiles.list_profiles(settings)}
    assert not rows["a"]["valid"] and not rows["b"]["valid"]


def test_extends_with_the_same_market_id_is_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    text = "extends: binance_spot\nmarket_id: binance_spot\n"

    with pytest.raises(ProfileValidationError, match="must differ"):
        profiles.parse_profile(text, settings)


def test_extends_needs_a_market_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    with pytest.raises(ProfileValidationError, match="market_id: required"):
        profiles.parse_profile("extends: binance_spot\nallow_short: true\n", settings)


def test_extends_of_unknown_profile_is_rejected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    with pytest.raises(ProfileValidationError, match="'nope' was not found"):
        profiles.parse_profile("extends: nope\nmarket_id: x\n", settings)


def test_extends_must_name_a_profile_id(tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    with pytest.raises(ProfileValidationError, match="extends: must be"):
        profiles.parse_profile("extends: [binance_spot]\nmarket_id: x\n", settings)


def test_merged_profile_is_still_validated_in_rust(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    text = "extends: binance_spot\nmarket_id: x\ntaker_fee_bsp: 1.0\n"

    result = profiles.validate_yaml(text, settings)

    assert not result["valid"]
    assert any("taker_fee_bsp" in p for p in result["problems"])


def test_missing_and_malformed_files_raise_library_errors(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    broken = _write(settings.profiles_dir, "broken.yaml", "market_id: [unclosed\n")
    listed = _write(settings.profiles_dir, "listed.yaml", "- a\n- b\n")

    with pytest.raises(ConfigError, match="was not found"):
        profiles.get_profile(settings, str(settings.profiles_dir / "missing.yaml"))
    with pytest.raises(ProfileValidationError, match="not valid YAML"):
        profiles.get_profile(settings, str(broken))
    with pytest.raises(ProfileValidationError, match="YAML mapping"):
        profiles.get_profile(settings, str(listed))
    with pytest.raises(ConfigError, match="'nope' was not found"):
        profiles.get_profile(settings, "nope")


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs file modes")
def test_unreadable_file_raises_config_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(settings.profiles_dir, "secret.yaml", LONG_SHORT)
    path.chmod(0)

    try:
        with pytest.raises(ConfigError, match="cannot read profile file"):
            profiles.get_profile(settings, str(path))
    finally:
        path.chmod(0o600)


def test_init_writes_a_valid_file_and_never_overwrites(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    plain = settings.profiles_dir / "my_venue.yaml"
    child = settings.profiles_dir / "my_fees.yaml"

    profiles.init_profile(settings, plain, None)
    profiles.init_profile(settings, child, "binance_spot")

    assert profiles.get_profile(settings, "my_venue").market_id == "my_venue"
    assert profiles.get_profile(settings, "my_fees").taker_fee_bps == 10.0
    assert child.read_text().startswith("extends: binance_spot\n")
    with pytest.raises(ConfigError, match="already exists"):
        profiles.init_profile(settings, child, None)


def test_init_rejects_bad_extends_and_names(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    out = settings.profiles_dir

    with pytest.raises(ConfigError, match="must differ"):
        profiles.init_profile(settings, out / "binance_spot.yaml", "binance_spot")
    with pytest.raises(ConfigError, match="was not found"):
        profiles.init_profile(settings, out / "x.yaml", "nope")
    with pytest.raises(ConfigError, match=r"\.yaml or \.yml"):
        profiles.init_profile(settings, out / "x.txt", None)
    assert not (out / "binance_spot.yaml").exists()


# -- functional tests: the real command line --------------------------------------------------


def _vth(home: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("VT_") and k not in {"HOME", "XDG_CONFIG_HOME"}
    }
    env["VT_HOME"] = str(home)
    env["HOME"] = str(home)
    command = [str(Path(sys.executable).parent / "vth"), *args, "--home", str(home)]
    return subprocess.run(
        command, capture_output=True, text=True, env=env, cwd=cwd or home, timeout=120
    )


def _json(result: subprocess.CompletedProcess[str]) -> Any:
    return json.loads(result.stdout)


def test_cli_show_uses_user_override_and_prints_notice(tmp_path: Path) -> None:
    _write(tmp_path / "profiles", "binance_spot.yaml", _override_text(99.0))

    shown = _vth(tmp_path, "profiles", "show", "binance_spot", "--json")
    listed = _vth(tmp_path, "profiles", "list", "--json")

    assert shown.returncode == 0, shown.stderr
    assert _json(shown)["data"]["taker_fee_bps"] == 99.0
    notices = [line for line in shown.stderr.splitlines() if "overrides" in line]
    assert len(notices) == 1 and "binance_spot" in notices[0]
    row = next(r for r in _json(listed)["data"]["items"] if r["id"] == "binance_spot")
    assert row["overrides"] and row["profile"]["taker_fee_bps"] == 99.0


def test_cli_show_and_validate_a_path_with_extends(tmp_path: Path) -> None:
    _write(tmp_path / "profiles", "my_ext.yaml", LONG_SHORT)

    shown = _vth(tmp_path, "profiles", "show", "profiles/my_ext.yaml", "--json")
    valid = _vth(tmp_path, "profiles", "validate", "profiles/my_ext.yaml", "--json")

    assert shown.returncode == 0, shown.stderr
    assert _json(shown)["data"]["allow_short"] is True
    assert _json(shown)["data"]["taker_fee_bps"] == 10.0
    assert valid.returncode == 0, valid.stdout
    assert _json(valid)["data"]["valid"] is True


def test_cli_rejects_cycle_and_same_market_id(tmp_path: Path) -> None:
    _write(tmp_path / "profiles", "a.yaml", "extends: b\nmarket_id: a\n")
    _write(tmp_path / "profiles", "b.yaml", "extends: a\nmarket_id: b\n")
    _write(tmp_path / "profiles", "same.yaml", "extends: binance_spot\nmarket_id: binance_spot\n")

    cycle = _vth(tmp_path, "profiles", "show", "a", "--json")
    same = _vth(tmp_path, "profiles", "validate", "profiles/same.yaml", "--json")

    assert cycle.returncode == 1
    assert _json(cycle)["error"]["code"] == "PROFILE_INVALID"
    assert "cycle" in _json(cycle)["error"]["message"]
    assert same.returncode == 1
    assert any("must differ" in p for p in _json(same)["data"]["problems"])


def test_cli_show_missing_path_is_a_config_error(tmp_path: Path) -> None:
    result = _vth(tmp_path, "profiles", "show", "profiles/missing.yaml", "--json")

    assert result.returncode == 1
    assert _json(result)["error"]["code"] == "CONFIG_ERROR"


def test_cli_init_then_show(tmp_path: Path) -> None:
    # -o works on a person's own terminal: both init calls are typed there (_terminal).
    made = _terminal(
        tmp_path, "profiles", "init", "-o", "profiles/x.yaml", "--extends", "binance_spot"
    )
    again = _terminal(tmp_path, "profiles", "init", "-o", "profiles/x.yaml")
    shown = _vth(tmp_path, "profiles", "show", "x", "--json")

    assert made.returncode == 0, made.stdout + made.stderr
    assert (tmp_path / "profiles" / "x.yaml").is_file()
    assert again.returncode == 1
    assert "already exists" in _envelope(again)["error"]["message"]
    assert shown.returncode == 0, shown.stderr
    assert _json(shown)["data"]["market_id"] == "x"


# -- callers that cannot read host files: the gateway, a bot and the server ---------------------

# Each file outside the profiles directory carries a marker; no answer may contain it.
PROBES = {
    "keys.yaml": "api_token: PROBE-KEY-123\nmarket_id: zz\n",
    "broken.yaml": "market_id: zz\nnote: PROBE-SCALAR-456: [\n",
    "extends.yaml": "extends: PROBE-EXTENDS-789\nmarket_id: zz\n",
}

CAUSAL = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "@register_alpha(name='sma_ratio')\n"
    "def sma_ratio(df: DataFrame, window: int = 20) -> Series:\n"
    "    return df['close'] / ta.ts_sma(df['close'], window) - 1\n"
)


@pytest.fixture
def research_home(tmp_path: Path) -> Iterator[Settings]:
    """A home with one alpha and the sample panel, and probe files next to it."""
    from vector_trading.host import registry
    from vector_trading.services import data as data_service

    home = tmp_path / "home"
    _write(home / "alphas", "sma_ratio.py", CAUSAL)
    settings = _settings(home)
    data_service.generate_sample(settings, symbols=2, bars_per_symbol=120)
    for name, text in PROBES.items():
        _write(tmp_path / "outside", name, text)
    yield settings
    registry.clear()


def _outside(settings: Settings) -> list[Path]:
    return [settings.home.parent / "outside" / name for name in PROBES]


def _no_probe(answer: Any) -> None:
    assert "PROBE-" not in json.dumps(answer, default=str)


def _gateway(settings: Settings, argv: list[str]) -> dict[str, Any]:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    return runner.run_in_process(root_command(), argv, shared=runner.Shared(settings))


def _refused(answer: dict[str, Any]) -> None:
    assert answer["ok"] is False, answer
    assert answer["error"]["code"] == "CONFIG_ERROR", answer["error"]
    assert "outside the profiles directory" in answer["error"]["message"]
    _no_probe(answer)


def test_profile_path_stays_inside_the_profiles_directory(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "home")
    outside = _write(tmp_path, "other.yaml", LONG_SHORT)
    inside = _write(settings.profiles_dir, "mine.yaml", LONG_SHORT)
    dotted = settings.profiles_dir / ".." / ".." / "other.yaml"

    for reference in (outside, dotted, tmp_path / "missing.yaml"):
        with pytest.raises(ConfigError, match="outside the profiles directory"):
            profiles.get_profile(settings, str(reference))
    assert profiles.get_profile(settings, str(inside)).allow_short is True
    assert profiles.get_profile(settings, str(outside), any_path=True).allow_short is True


def test_symlink_out_of_the_profiles_directory_is_not_followed(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "home")
    target = _write(tmp_path, "secret.yaml", PROBES["keys.yaml"].replace("zz", "linked"))
    link = settings.profiles_dir / "linked.yaml"
    link.symlink_to(target)

    with pytest.raises(ConfigError, match="outside the profiles directory"):
        profiles.get_profile(settings, str(link))
    with pytest.raises(ConfigError, match="'linked' was not found"):
        profiles.get_profile(settings, "linked")
    assert "linked" not in profiles.profile_files(settings)
    _no_probe(profiles.list_profiles(settings))
    text = "extends: linked\nmarket_id: child\n"
    with pytest.raises(ProfileValidationError, match="'linked' was not found"):
        profiles.parse_profile(text, settings)


def test_gateway_backtest_cannot_read_outside_profiles(research_home: Settings) -> None:
    base = ["backtest", "-a", "sma_ratio", "-d", "sample_panel", "--no-save"]

    for path in _outside(research_home):
        _refused(_gateway(research_home, [*base, "--profile", str(path)]))
    inside = _write(research_home.profiles_dir, "mine.yaml", LONG_SHORT)
    allowed = _gateway(research_home, [*base, "--profile", str(inside)])
    assert allowed["ok"], allowed


def test_gateway_compare_and_optimize_cannot_read_outside_profiles(
    research_home: Settings,
) -> None:
    path = str(_outside(research_home)[0])
    base = ["-a", "sma_ratio", "-d", "sample_panel", "--profile", path]

    _refused(_gateway(research_home, ["compare", *base]))
    _refused(_gateway(research_home, ["optimize", *base, "--grid", "window=[10,20]", "--no-split"]))


def test_gateway_profiles_show_cannot_read_outside_profiles(research_home: Settings) -> None:
    for path in _outside(research_home):
        _refused(_gateway(research_home, ["profiles", "show", str(path)]))
        _refused(_gateway(research_home, ["profiles", "calendar", str(path), "--from",
                                          "2026-01-01", "--to", "2026-01-02"]))  # fmt: skip


def _as_father(settings: Settings, *args: str) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json`` run as the Father bot (``VT_BOT_ID=father``)."""
    home = settings.home
    assert _vth(home, "bots", "list", "--json").returncode == 0  # creates the Father
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_") and k != "HOME"}
    env.update({"VT_HOME": str(home), "HOME": str(home), "VT_BOT_ID": "father"})
    command = [str(Path(sys.executable).parent / "vth"), *args, "--json"]
    return subprocess.run(command, capture_output=True, text=True, env=env, cwd=home, timeout=180)


def test_bot_backtest_and_validate_cannot_read_outside_profiles(research_home: Settings) -> None:
    keys = str(_outside(research_home)[0])
    backtest = ["backtest", "-a", "sma_ratio", "-d", "sample_panel", "--no-save"]

    ran = _as_father(research_home, *backtest, "--profile", keys)
    shown = _as_father(research_home, "profiles", "show", keys)
    checked = _as_father(research_home, "profiles", "validate", keys)

    for result in (ran, shown, checked):
        assert result.returncode == 1, result.stderr
        _refused(_json(result))
        assert "PROBE-" not in result.stderr


def test_local_user_may_still_show_and_validate_any_path(research_home: Settings) -> None:
    home = research_home.home
    keys = str(_outside(research_home)[0])

    refused = _vth(home, "profiles", "validate", keys, "--json")
    checked = _terminal(home, "profiles", "validate", keys)
    inside = _write(research_home.profiles_dir, "mine.yaml", LONG_SHORT)
    shown = _terminal(home, "profiles", "show", str(inside))

    assert refused.returncode == 1
    _refused(_json(refused))
    assert "api_token" not in refused.stdout + refused.stderr
    assert "PROBE-" not in refused.stdout + refused.stderr
    assert checked.returncode == 1
    assert any("api_token" in p for p in _envelope(checked)["data"]["problems"])
    assert shown.returncode == 0, shown.stderr


def test_server_profile_routes_cannot_read_outside_profiles(
    research_home: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    # The app starts a Jedi warm-up thread; left running at exit it reports a crashed subprocess.
    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    monkeypatch.chdir(research_home.home.parent / "outside")
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    request = {"alpha": "sma_ratio", "dataset": "sample_panel", "save": False}
    with TestClient(create_app(research_home, scheduler=False)) as client:
        shown = client.get("/api/v1/profiles/keys.yaml", headers=headers)
        started = client.post(
            "/api/v1/backtests",
            json={**request, "profile": str(Path("keys.yaml").resolve())},
            headers=headers,
        )
        job = _finished(client, started.json()["job_id"], headers)

    assert shown.status_code >= 400
    _no_probe(shown.json())
    assert "outside the profiles directory" in json.dumps(shown.json())
    assert job["state"] != "done", job
    _no_probe(job)
    assert "outside the profiles directory" in json.dumps(job)


def _finished(client: Any, job_id: str, headers: dict[str, str]) -> dict[str, Any]:
    import time

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        job: dict[str, Any] = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
        if job.get("state") not in ("queued", "running"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} did not finish")


def test_gateway_never_runs_init(tmp_path: Path) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    settings = _settings(tmp_path / "home")
    target = tmp_path / "written.yaml"
    argv = ["profiles", "init", "-o", str(target)]

    result = runner.run_in_process(root_command(), argv, shared=runner.Shared(settings))

    assert result["error"]["code"] == "USAGE"
    assert not target.exists()


# -- the local command line: a person's own --profile may name any file (SGA-15b) ---------------

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
TERMINAL = """\
import os, pty, signal, sys
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
signal.signal(signal.SIGTERM, lambda *_: os.kill(pid, signal.SIGTERM))
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    os.write(1, chunk)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""

# A program that starts vth as its child, as the terminal UI and the desktop app do.
CHILD = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

VTH = str(Path(sys.executable).parent / "vth")
RUN = ["-a", "sma_ratio", "-d", "sample_panel"]
PAPER = ["paper", "start", "-a", "sma_ratio", "--feed", "dataset:sample_panel",
         "--max-order-value", "2000"]  # fmt: skip


def _env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("VT_") and k not in {"HOME", "XDG_CONFIG_HOME"}
    }
    return {**env, "VT_HOME": str(home), "HOME": str(home), **extra}


def _terminal(
    home: Path, *args: str, via: tuple[str, ...] = (), **extra: str
) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json --quiet`` typed on a terminal (``via`` starts it as a child)."""
    command = [sys.executable, "-c", TERMINAL, *via, VTH, *args, "--json", "--quiet"]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        env=_env(home, **extra),
        cwd=home,
        stdin=subprocess.DEVNULL,
        timeout=180,
    )


def _envelope(result: subprocess.CompletedProcess[str]) -> Any:
    lines = [line.strip() for line in result.stdout.splitlines()]
    return json.loads([line for line in lines if line.startswith('{"ok"')][-1])


def _elsewhere(settings: Settings, name: str, text: str) -> Path:
    return _write(settings.home.parent / "elsewhere", name, text)


def _sealed(result: subprocess.CompletedProcess[str]) -> None:
    """Refused for the path, and nothing of the file in any output."""
    assert result.returncode == 1, result.stdout + result.stderr
    _refused(_envelope(result))
    assert "PROBE-" not in result.stdout + result.stderr


def test_typed_profile_needs_every_local_condition(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.cli import runner

    path = "/elsewhere/mine.yaml"
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "backtest", "--profile", path])
    kwargs: dict[str, Any] = {"profile": path}

    assert runner._typed_profile("backtest", kwargs) == path
    assert runner._typed_profile("live run", kwargs) is None
    assert runner._typed_profile("backtest", {"profile": None}) is None
    monkeypatch.setattr(sys, "argv", ["vth", "backtest", f"--profile={path}"])
    assert runner._typed_profile("optimize", kwargs) == path
    monkeypatch.setattr(sys, "argv", ["vth", "backtest", f"-p{path}"])
    assert runner._typed_profile("paper start", kwargs) == path
    monkeypatch.setenv("VT_BOT_ID", "father")
    assert runner._typed_profile("backtest", kwargs) is None
    monkeypatch.delenv("VT_BOT_ID")
    monkeypatch.setattr(sys, "argv", ["vth", "serve"])
    assert runner._typed_profile("backtest", kwargs) is None
    monkeypatch.setattr(sys, "argv", ["vth", "backtest", "--profile", path])
    token = runner._CALL.set(runner.Call(capture=True))
    try:
        assert runner._typed_profile("backtest", kwargs) is None
    finally:
        runner._CALL.reset(token)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: False)
    assert runner._typed_profile("backtest", kwargs) is None


def test_only_the_typed_reference_may_leave_the_profiles_directory(tmp_path: Path) -> None:
    from vector_trading.cli import runner

    settings = _settings(tmp_path / "home")
    typed = _write(tmp_path, "typed.yaml", LONG_SHORT)
    other = _write(tmp_path, "other.yaml", PROBES["keys.yaml"])

    token = runner._LOCAL_PROFILE.set(str(typed))
    try:
        assert profiles.get_profile(settings, str(typed)).allow_short is True
        with pytest.raises(ConfigError, match="outside the profiles directory") as refused:
            profiles.get_profile(settings, str(other))
    finally:
        runner._LOCAL_PROFILE.reset(token)
    assert "PROBE-" not in str(refused.value)
    with pytest.raises(ConfigError, match="outside the profiles directory"):
        profiles.get_profile(settings, str(typed))


def test_large_and_binary_profile_files_are_not_read(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    big = _write(settings.profiles_dir, "big.yaml", "x: PROBE-BIG\n" * 200_000)
    binary = settings.profiles_dir / "binary.yaml"
    binary.write_bytes(b"\xff\xfePROBE-BIN")

    with pytest.raises(ConfigError, match="larger than") as large:
        profiles.get_profile(settings, str(big))
    with pytest.raises(ConfigError, match="not UTF-8") as undecoded:
        profiles.get_profile(settings, str(binary))
    assert "PROBE-" not in str(large.value) + str(undecoded.value)


def test_local_terminal_loads_an_outside_profile_on_every_run_command(
    research_home: Settings,
) -> None:
    home = research_home.home
    path = str(_elsewhere(research_home, "longshort.yaml", LONG_SHORT))
    _write(home, "tilde.yaml", LONG_SHORT)

    runs = {
        "backtest": _terminal(home, "backtest", *RUN, "--no-save", "--profile", path),
        "backtest --profile=": _terminal(home, "backtest", *RUN, "--no-save", f"--profile={path}"),
        "backtest ~": _terminal(home, "backtest", *RUN, "--no-save", "-p", "~/tilde.yaml"),
        "compare": _terminal(home, "compare", *RUN, "--profile", path),
        "optimize": _terminal(
            home, "optimize", *RUN, "--profile", path, "--grid", "window=[10,20]", "--no-split"
        ),
        "paper start": _terminal(
            home, *PAPER, "--profile", path, "--db", str(home / "paper.sqlite3")
        ),
    }

    for name, result in runs.items():
        assert result.returncode == 0, (name, result.stdout[-2000:])
        assert _envelope(result)["ok"] is True, name


def test_local_terminal_reads_only_the_profile_it_typed(research_home: Settings) -> None:
    home = research_home.home
    keys = str(_outside(research_home)[0])
    experiment = _write(home, "exp.yaml", f"profile: {keys}\ngrid:\n  window: [10, 20]\n")
    child = _write(research_home.profiles_dir, "child.yaml",
                   f"extends: {keys}\nmarket_id: child\n")  # fmt: skip

    from_config = _terminal(home, "optimize", *RUN, "--config", str(experiment), "--no-split")
    extended = _terminal(home, "backtest", *RUN, "--no-save", "--profile", str(child))

    _sealed(from_config)
    assert extended.returncode == 1
    assert _envelope(extended)["error"]["code"] == "PROFILE_INVALID"
    assert "PROBE-" not in extended.stdout + extended.stderr


def test_local_terminal_errors_for_directories_devices_and_large_files(
    research_home: Settings,
) -> None:
    home = research_home.home
    folder = home.parent / "elsewhere" / "folder.yaml"
    folder.mkdir(parents=True)
    big = _elsewhere(research_home, "big.yaml", "x: PROBE-BIG\n" * 200_000)
    base = ["backtest", *RUN, "--no-save", "--profile"]

    for target, message in ((folder, "was not found"), (Path(os.devnull), "was not found"),
                            (big, "larger than")):  # fmt: skip
        result = _terminal(home, *base, str(target))
        assert result.returncode == 1, result.stdout
        error = _envelope(result)["error"]
        assert error["code"] == "CONFIG_ERROR" and message in error["message"], error
        assert "PROBE-" not in result.stdout


def test_children_bots_and_detached_processes_stay_limited(research_home: Settings) -> None:
    home = research_home.home
    keys = str(_outside(research_home)[0])
    assert _vth(home, "bots", "list", "--json").returncode == 0  # creates the Father
    run = ["backtest", *RUN, "--no-save", "--profile", keys]
    detached = subprocess.run(
        [VTH, *run, "--json"],
        capture_output=True,
        text=True,
        env=_env(home, VT_LOCAL="1", VT_BOT_ORIGIN="local", VT_BOT_ID=""),
        cwd=home,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        timeout=180,
    )

    _sealed(_terminal(home, *run, via=(sys.executable, "-c", CHILD)))
    _sealed(_terminal(home, *run, VT_BOT_ID="father"))
    _sealed(_terminal(home, *PAPER, "--profile", keys, via=(sys.executable, "-c", CHILD)))
    _sealed(detached)


def test_gateway_argv_and_a_local_host_cannot_widen_the_limit(
    research_home: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli import runner

    keys = str(_outside(research_home)[0])
    inside = str(_write(research_home.profiles_dir, "mine.yaml", LONG_SHORT))
    base = ["backtest", *RUN, "--no-save"]
    forms = [
        [*base, f"--profile={keys}"],
        [*base, f"-p{keys}"],
        [*base, "--profile", inside, "--profile", keys],
        [*base, "--profile", keys, "--"],
        ["optimize", *RUN, "--profile", keys, "--grid", "window=[10,20]", "--no-split"],
        [*PAPER, "--profile", keys, "--db", str(research_home.home / "p.sqlite3")],
    ]
    odd = [
        [*base, "--profile", keys, "--local"],
        [*base, "--prof", keys],
        [*base, "--profile", "--json", keys],
    ]

    # The host process itself was typed on a terminal with this very --profile.
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", *base, "--profile", keys])
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    token = runner._LOCAL_PROFILE.set(keys)
    try:
        answers = [_gateway(research_home, argv) for argv in forms]
        others = [_gateway(research_home, argv) for argv in odd]
    finally:
        runner._LOCAL_PROFILE.reset(token)

    for answer in answers:
        _refused(answer)
    for answer in others:
        assert answer["ok"] is False
        _no_probe(answer)


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def test_server_started_on_a_terminal_stays_limited(research_home: Settings) -> None:
    import signal
    import time

    import httpx

    home = research_home.home
    keys = str(_outside(research_home)[0])
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    headers = {"Sec-Fetch-Site": "same-origin", "Host": f"localhost:{port}"}
    command = [sys.executable, "-c", TERMINAL, VTH, "serve", "--host", "127.0.0.1",
               "--port", str(port), "--no-scheduler"]  # fmt: skip
    server = subprocess.Popen(
        command,
        env=_env(home),
        cwd=home.parent / "outside",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 90
        while True:
            try:
                httpx.get(f"{url}/healthz", headers=headers, timeout=2)
                break
            except httpx.TransportError:
                assert time.monotonic() < deadline and server.poll() is None
                time.sleep(0.3)
        with httpx.Client(base_url=url, headers=headers, timeout=120) as client:
            gateway = client.post("/api/v1/cli", json={"argv": [
                "backtest", *RUN, "--no-save", "--profile", keys]}).json()  # fmt: skip
            shown = client.get("/api/v1/profiles/keys.yaml")
            started = client.post("/api/v1/backtests", json={
                "alpha": "sma_ratio", "dataset": "sample_panel", "save": False,
                "profile": keys}).json()  # fmt: skip
            job = _finished(client, started["job_id"], {})
    finally:
        server.send_signal(signal.SIGTERM)
        output = server.communicate(timeout=60)[0].decode(errors="replace")

    _refused(gateway)
    assert shown.status_code >= 400
    _no_probe(shown.json())
    assert job["state"] != "done", job
    _no_probe(job)
    assert "outside the profiles directory" in json.dumps(job)
    assert "PROBE-" not in output
