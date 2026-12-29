"""The check of a profile package, ``python -m vector_trading.extensions.logic --type profile`` (Spec
43 section 5.7): its rule on the fixtures, on drawn numbers and on every built-in profile, its exit
codes and lines, and what it says about a number that no rule covers."""

from __future__ import annotations

import os
import random
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import moved_profiles
import pytest

import vector_trading
from vector_trading.extensions.logic import profile
from vector_trading.extensions.logic.__main__ import main
from vector_trading.extensions.logic.profile import Ranges, check, judge
from vector_trading.extensions.logic.report import BROKEN, HOLDS
from vector_trading.services.profiles import BUILTIN_DIR, parse_profile

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/profile"
#: The core's profile and the five that left it.
BUILT_IN = sorted([*BUILTIN_DIR.glob("*.yaml"), *moved_profiles.FOLDER.glob("*.yaml")])
FUTURE = {
    "kind": "future",
    "lot_size": 1,
    "contract_multiplier": 100000,
    "initial_margin_pct": 0.17,
    "maintenance_margin_pct": 0.136,
    "fee_per_contract": 23000,
    "at_expiry": "roll",
}
STOCK = {"kind": "stock", "settlement_days": 2, "sell_tax_bps": 10}
SEED = 20261227


def entry(folder: Path, **changes: Any) -> Path:
    """The good fixture's package with other values in its profile."""
    text = (FIXTURES / "good/src/profile.yaml").read_text("utf-8")
    lines = [line for line in text.splitlines() if line.split(":")[0].strip() not in changes]
    lines += [f"  {name}: {value}" for name, value in changes.items()]
    (folder / "src").mkdir(parents=True)
    (folder / "src/profile.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return folder


def ask(capsys: pytest.CaptureFixture[str], folder: Path, *more: str) -> tuple[int, str]:
    code = main(["--type", "profile", "--entry", str(folder), "--seed", "7", *more])
    return code, capsys.readouterr().out


# ---------------------------------------------------------------------- the rule


def test_pkg_pro_r1_the_fixtures() -> None:
    for name, want in (("good", HOLDS), ("thirteen-places", BROKEN)):
        got = check(FIXTURES / name, count=1, seed=SEED).state("PKG-PRO-R1")
        assert got == want, f"PKG-PRO-R1: {name}, expected {want}, got {got}"


def test_pkg_pro_r1_the_judge_of_drawn_numbers() -> None:
    """A number is kept when it lies in its range and has at most 12 decimal places. The oracle
    counts in whole units of the 15th place, so it shares no step with the judge."""
    rng = random.Random(SEED)  # noqa: S311 - a repeatable test, no secret
    ranges = Ranges.load()
    ends = {name: [int(end * 10**15) for end in pair] for name, pair in ranges.fields.items()}
    kept = 0
    for _ in range(max(1_000, int(os.environ.get("LOGIC_CASES", "0")))):
        name = rng.choice(sorted(ends))
        low, high = ends[name]
        unit = 10 ** rng.randint(0, 15)
        near = rng.choice((low, high, rng.randint(low, high), high * 2))
        units = max(0, near // unit * unit + rng.randint(-2, 2) * unit)
        want = low <= units <= high and units % 1_000 == 0
        said = judge(name, Decimal(units).scaleb(-15), ranges)
        assert (said is None) == want, f"PKG-PRO-R1: {name} {units}e-15, kept {want}, got {said}"
        kept += want
    assert kept > 100


@pytest.mark.parametrize(
    ("name", "value", "kept"),
    [
        ("lot_size", "0.000000000001", True),
        ("lot_size", "0.0000000000001", False),
        ("lot_size", "1.0000000000001", False),  # 13 places, inside the range
        ("lot_size", "100", True),
        ("lot_size", "100.000000000001", False),
        ("max_leverage", "5.88", True),
        ("max_leverage", "20", True),
        ("max_leverage", "20.01", False),
        ("taker_fee_bps", "20.5", False),
        ("min_notional", "1E+1", False),
        ("tick_size", "1E+5", True),
    ],
)
def test_pkg_pro_r1_the_ends_of_a_range(name: str, value: str, kept: bool) -> None:
    said = judge(name, Decimal(value), Ranges.load())
    assert (said is None) == kept, f"PKG-PRO-R1: {name} {value}, expected kept {kept}, got {said}"


@pytest.mark.parametrize("path", BUILT_IN, ids=lambda path: path.stem)
def test_pkg_pro_r1_every_built_in_profile_keeps_it(path: Path) -> None:
    report = check(path, count=1, seed=SEED)
    assert report.findings == [], f"PKG-PRO-R1: {path.stem}, {report.text()}"
    assert report.cases == len(Ranges.load().fields)


# ---------------------------------------------------------------------- the command


def test_every_fixture_is_listed_here() -> None:
    assert {item.name for item in FIXTURES.iterdir()} == {"good", "thirteen-places"}
    assert len(BUILT_IN) >= 6


@pytest.mark.parametrize(("name", "code"), [("good", 0), ("thirteen-places", 1)])
def test_the_command_judges_the_fixtures(name: str, code: int) -> None:
    folder = str((FIXTURES / name).relative_to(ROOT))
    command = [sys.executable, "-m", "vector_trading.extensions.logic", "--type", "profile"]
    done = subprocess.run(
        [*command, "--entry", folder], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stderr) == (code, "")
    assert " (7 cases, seed " in done.stdout


def test_a_finding_names_the_field_its_value_and_the_range(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out = ask(capsys, FIXTURES / "thirteen-places")
    assert code == 1
    assert out.startswith(
        "PKG-PRO-R1 src/profile.yaml:15 lot_size is 0.0000000000001, but the money rules are proved "
        "from 0.000000000001 to 100 with at most 12 decimal places\n"
    )


def test_static_gives_the_same_verdict(capsys: pytest.CaptureFixture[str]) -> None:
    """There is no code to run, so nothing is left out."""
    for name in ("good", "thirteen-places"):
        assert ask(capsys, FIXTURES / name, "--static") == ask(capsys, FIXTURES / name)


@pytest.mark.parametrize("fields", [FUTURE, STOCK], ids=["future", "stock"])
def test_a_number_that_no_rule_covers_is_named_and_breaks_nothing(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, fields: dict[str, Any]
) -> None:
    code, out = ask(capsys, entry(tmp_path / "p", **fields))
    named = {
        name for name in profile.NO_RULE if f"not claimed: {name} is {fields.get(name)}" in out
    }
    assert code == 0
    assert named == fields.keys() & profile.NO_RULE
    assert out.count("no rule covers it yet") == len(named)


def test_the_two_lists_name_every_number_of_the_loader(tmp_path: Path) -> None:
    """Each number a profile of any kind can have is in one list, and in one only."""
    known = {*Ranges.load().fields, *profile.NO_RULE, "trading_days_per_year"}
    seen: set[str] = set()
    for number, fields in enumerate((FUTURE, STOCK)):
        path = entry(tmp_path / str(number), **fields) / "src/profile.yaml"
        setup = parse_profile(profile._setup(path, tmp_path / str(number)))
        seen |= {name for name, _ in profile._numbers(setup.to_dict())}
    assert seen == known
    assert not profile.NO_RULE & Ranges.load().fields.keys()


def test_a_number_that_no_list_knows_is_not_proved(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(profile, "NO_RULE", profile.NO_RULE - {"sell_tax_bps"})
    code, out = ask(capsys, entry(tmp_path / "p", **STOCK))
    assert code == 2
    assert "not proved: sell_tax_bps is 10, a number that no list knows" in out


# ---------------------------------------------------------------------- where the profile is


def test_an_entry_that_lists_a_built_in_profile_is_judged_by_the_core_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    (tmp_path / "binance-spot").mkdir()
    code, out = ask(capsys, tmp_path / "binance-spot")
    assert (code, out) == ask(capsys, BUILTIN_DIR / "binance_spot.yaml")
    assert code == 0


def test_every_version_folder_is_judged(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    entry(tmp_path / "0.1.0")
    entry(tmp_path / "0.2.0", max_leverage=21)
    code, out = ask(capsys, tmp_path)
    assert code == 1
    assert out.startswith("PKG-PRO-R1 0.2.0/src/profile.yaml:")
    assert "max_leverage is 21, but" in out
    assert "(14 cases, seed 7)" in out


@pytest.mark.parametrize(
    ("changes", "words"),
    [({"lot_size": -1}, "lot_size"), ({"extends": "binance_spot"}, "extends"), ({"lot": 1}, "lot")],
    ids=["refused-value", "extends", "unknown-field"],
)
def test_a_profile_the_core_does_not_load_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, changes: dict[str, Any], words: str
) -> None:
    code, out = ask(capsys, entry(tmp_path / "p", **changes))
    assert code == 2
    assert words in out.splitlines()[0]


def test_a_folder_without_a_profile_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    code, out = ask(capsys, tmp_path / "missing")
    assert code == 2
    assert "has no src/profile.yaml, and no built-in profile has its name" in out
