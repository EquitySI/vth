"""Custom profile loading (Spec 07 section 6): override, path, ``extends``, cycles and ``init``.

Every test uses a temporary ``VT_HOME``; the functional tests run the installed ``vth`` command.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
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


def test_profile_reference_may_be_a_file_path(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "home")
    path = _write(tmp_path / "elsewhere", "longshort.yaml", LONG_SHORT)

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
    broken = _write(tmp_path, "broken.yaml", "market_id: [unclosed\n")
    listed = _write(tmp_path, "listed.yaml", "- a\n- b\n")

    with pytest.raises(ConfigError, match="was not found"):
        profiles.get_profile(settings, str(tmp_path / "missing.yaml"))
    with pytest.raises(ProfileValidationError, match="not valid YAML"):
        profiles.get_profile(settings, str(broken))
    with pytest.raises(ProfileValidationError, match="YAML mapping"):
        profiles.get_profile(settings, str(listed))
    with pytest.raises(ConfigError, match="'nope' was not found"):
        profiles.get_profile(settings, "nope")


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs file modes")
def test_unreadable_file_raises_config_error(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    path = _write(tmp_path, "secret.yaml", LONG_SHORT)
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
    _write(tmp_path, "same.yaml", "extends: binance_spot\nmarket_id: binance_spot\n")

    cycle = _vth(tmp_path, "profiles", "show", "a", "--json")
    same = _vth(tmp_path, "profiles", "validate", "same.yaml", "--json")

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
    made = _vth(tmp_path, "profiles", "init", "-o", "profiles/x.yaml", "--extends", "binance_spot")
    again = _vth(tmp_path, "profiles", "init", "-o", "profiles/x.yaml", "--json")
    shown = _vth(tmp_path, "profiles", "show", "x", "--json")

    assert made.returncode == 0, made.stderr
    assert (tmp_path / "profiles" / "x.yaml").is_file()
    assert again.returncode == 1
    assert "already exists" in _json(again)["error"]["message"]
    assert shown.returncode == 0, shown.stderr
    assert _json(shown)["data"]["market_id"] == "x"


# -- callers that cannot read host files: a phone (gateway) and a bot ---------------------------


def test_gateway_show_reads_profile_files_only_inside_the_profiles_dir(tmp_path: Path) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    settings = _settings(tmp_path / "home")
    inside = _write(settings.profiles_dir, "mine.yaml", LONG_SHORT)
    outside = _write(tmp_path / "private", "other.yaml", LONG_SHORT)
    shared = runner.Shared(settings)
    root = root_command()

    refused = runner.run_in_process(root, ["profiles", "show", str(outside)], shared=shared)
    escaped = str(settings.profiles_dir / ".." / "private" / "other.yaml")
    dotted = runner.run_in_process(root, ["profiles", "show", escaped], shared=shared)
    allowed = runner.run_in_process(root, ["profiles", "show", str(inside)], shared=shared)
    by_id = runner.run_in_process(root, ["profiles", "show", "mine.yaml"], shared=shared)

    assert refused["error"]["code"] == "CONFIG_ERROR"
    assert "inside" in refused["error"]["message"]
    assert dotted["error"]["code"] == "CONFIG_ERROR"
    assert allowed["ok"] and allowed["data"]["allow_short"] is True
    assert not by_id["ok"]


def test_bot_show_reads_profile_files_only_inside_the_profiles_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.cli.commands.profiles import _reference
    from vector_trading.cli.runner import Call, Env

    home = tmp_path / "home"
    settings = _settings(home)
    inside = _write(settings.profiles_dir, "mine.yaml", LONG_SHORT)
    outside = _write(tmp_path, "other.yaml", LONG_SHORT)
    env = Env(Call(), home, "profiles show")

    assert _reference(env, str(outside)) == str(outside)
    monkeypatch.setenv("VT_BOT_ID", "some-bot")
    with pytest.raises(ConfigError, match="inside"):
        _reference(env, str(outside))
    assert _reference(env, str(inside)) == str(inside.resolve())
    assert _reference(env, "binance_spot") == "binance_spot"


def test_gateway_never_runs_init(tmp_path: Path) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    settings = _settings(tmp_path / "home")
    target = tmp_path / "written.yaml"
    argv = ["profiles", "init", "-o", str(target)]

    result = runner.run_in_process(root_command(), argv, shared=runner.Shared(settings))

    assert result["error"]["code"] == "USAGE"
    assert not target.exists()
