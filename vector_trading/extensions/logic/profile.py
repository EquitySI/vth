"""The rule of a profile package (Spec 43 section 5.7): PKG-PRO-R1.

A profile is numbers, not code, so nothing runs here: the core's own loader reads the file, and
every number that the money rules of the simulator use is compared with ``ranges.json``, the ranges
those rules are proved over.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import VectorTradingError
from vector_trading.extensions.logic.report import NOT_PROVED, Finding, Report

__all__ = ["NOT_CLAIMED", "NO_RULE", "RULES", "Ranges", "check", "judge"]

IN_RANGE: Final = "PKG-PRO-R1"
RULES: Final = (IN_RANGE,)
#: The state of a number that no rule is about: it is told, and it breaks nothing.
NOT_CLAIMED: Final = "not claimed"

#: The numbers that only the book engine uses. No rule covers them yet, so nothing is claimed.
NO_RULE: Final = frozenset(
    {
        "contract_multiplier",
        "fee_per_contract",
        "initial_margin_pct",
        "maintenance_margin_pct",
        "sell_tax_bps",
        "settlement_days",
    }
)
#: The numbers that are no money: this one only annualizes metrics.
_NO_MONEY: Final = frozenset({"trading_days_per_year"})

_RANGES: Final = Path(__file__).parent / "ranges.json"


def _plain(value: Decimal) -> str:
    """``value`` without an exponent: 0.0000000000001, not 1E-13."""
    return f"{value.normalize():f}"


@dataclass(frozen=True)
class Ranges:
    """The ranges of a profile's numbers, as exact decimals."""

    places: int
    fields: Mapping[str, tuple[Decimal, Decimal]]

    @classmethod
    def load(cls) -> Ranges:
        document = json.loads(_RANGES.read_text("utf-8"), parse_float=Decimal, parse_int=Decimal)
        fields = {name: (item["min"], item["max"]) for name, item in document["profile"].items()}
        return cls(int(document["decimal_places"]), fields)


def judge(name: str, value: Decimal, ranges: Ranges) -> str | None:
    """``None`` when a number of a profile keeps PKG-PRO-R1, else its name, its value and what is
    allowed."""
    low, high = ranges.fields[name]
    exponent = value.normalize().as_tuple().exponent
    places = -exponent if isinstance(exponent, int) else ranges.places + 1
    if low <= value <= high and places <= ranges.places:
        return None
    return (
        f"{name} is {_plain(value)}, but the money rules are proved from {_plain(low)} to "
        f"{_plain(high)} with at most {ranges.places} decimal places"
    )


def _numbers(profile: Mapping[str, Any]) -> Iterator[tuple[str, Decimal]]:
    """The numbers of a loaded profile, each the shortest decimal of its f64: what the file says."""
    for name, value in sorted(profile.items()):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            yield name, Decimal(repr(value))


def _files(entry: Path) -> list[Path]:
    """The profile of an entry: its ``src/profile.yaml``, that of each version folder, the file
    itself, or for an entry that only lists a built-in profile the core's own file."""
    from vector_trading.services.profiles import BUILTIN_DIR

    if entry.is_file():
        return [entry]
    forms = ("src/profile.yaml", "profile.yaml", "*/src/profile.yaml", "*/profile.yaml")
    for form in forms:
        found = sorted(entry.glob(form))
        if found:
            return found
    built_in = BUILTIN_DIR / f"{entry.resolve().name.replace('-', '_')}.yaml"
    if built_in.is_file():
        return [built_in]
    raise ValueError(f"{entry} has no src/profile.yaml, and no built-in profile has its name")


def _setup(path: Path, entry: Path) -> str:
    """The setup object of a profile file as the core's loader reads it."""
    from vector_trading.extensions.profile_file import parse_profile_file

    text = path.read_text("utf-8")
    if path == entry or not path.is_relative_to(entry):
        return text  # a profile alone, as in the core and in a profiles folder
    return parse_profile_file(text, src=path.parent.name == "src").setup


def _line(text: str, name: str) -> int:
    """The line of a field, or 0 for one the loader filled in."""
    found = re.search(rf"^\s*{name}\s*:", text, re.MULTILINE)
    return 0 if found is None else text.count("\n", 0, found.start(0) + len(found[0])) + 1


def _judge(path: Path, entry: Path, ranges: Ranges) -> tuple[list[Finding], int]:
    """The findings of one profile, and how many numbers were compared with a range."""
    from vector_trading.services.profiles import parse_profile

    text = path.read_text("utf-8")
    name_of = str(path.relative_to(entry)) if path.is_relative_to(entry) else path.name
    name_of = path.name if path == entry else name_of
    found: list[Finding] = []
    numbers = dict(_numbers(parse_profile(_setup(path, entry)).to_dict()))

    def add(name: str, message: str, *state: str) -> None:
        found.append(Finding(IN_RANGE, name_of, _line(text, name), message, *state))

    for name in sorted(ranges.fields.keys() - numbers.keys()):
        add(name, f"{name} has no value", NOT_PROVED)
    for name, value in numbers.items():
        if name in ranges.fields:
            broken = judge(name, value, ranges)
            if broken is not None:
                add(name, broken)
        elif name in NO_RULE:
            add(name, f"{name} is {_plain(value)}: no rule covers it yet", NOT_CLAIMED)
        elif name not in _NO_MONEY:
            add(name, f"{name} is {_plain(value)}, a number that no list knows", NOT_PROVED)
    return found, len(ranges.fields.keys() & numbers.keys())


def check(entry: Path, *, count: int, seed: int, static: bool = False) -> Report:
    """The verdict on every profile of ``entry``. ``count``, ``seed`` and ``static`` change nothing:
    each number is compared once, and no code of the package runs."""
    report = Report(RULES, seed, 0)
    try:
        ranges = Ranges.load()
        for path in _files(entry):
            found, compared = _judge(path, entry, ranges)
            report.findings.extend(found)
            report.cases += compared
    except (OSError, ValueError, VectorTradingError) as error:
        report.findings.append(Finding(IN_RANGE, str(entry), 0, str(error), NOT_PROVED))
    return report
