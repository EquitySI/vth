"""What the core still serves without any plugin (Spec 41 section 1.2): this list and nothing else.

Everything else of a kind that has plugins comes from a package. A new name here is a decision, and
belongs in the table of the spec first, which the last test reads.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from vector_trading.extensions import contracts

ROOT = Path(__file__).parents[2]
#: kind -> the names that the core serves itself.
CORE: dict[str, list[str]] = {
    "execution": ["limit", "market"],
    "profile": ["binance_spot"],
    "dataset": ["synthetic"],
    "connector": ["fake", "fake-otp", "fake-shared"],
    "harness": [],
}
#: A process of its own, where no test has registered anything and no package is found.
_ASK = """
import json
from importlib import metadata
metadata.entry_points = lambda **_: metadata.EntryPoints()
from vector_trading.connectors import registry
from vector_trading.services import profiles, sources
from vector_trading.services.chat import harness_registry
from vector_trading.services.execution.algos import BUILTIN_ALGOS, CORE_NAMES
assert set(CORE_NAMES) == set(BUILTIN_ALGOS)
assert set(sources.SOURCES) == set(sources.CORE_SOURCES)
found = registry.discover()
assert {cls.__module__ for cls in found.values()} == {"vector_trading.connectors.fake"}
print(json.dumps({
    "execution": sorted(BUILTIN_ALGOS),
    "profile": sorted(n for n, f in profiles.profile_files(None).items() if f.builtin),
    "dataset": sorted(sources.CORE_SOURCES),
    "connector": sorted({name for name, _ in found}),
    "harness": list(harness_registry.installed_names()),
}))
"""


@pytest.fixture(scope="module")
def served(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[str]]:
    folder = tmp_path_factory.mktemp("core")
    env = {"VT_HOME": str(folder), "HOME": str(folder), "PYTHONPATH": str(ROOT)}
    out = subprocess.run(
        [sys.executable, "-c", _ASK], env=env, cwd=folder, capture_output=True, text=True,
        check=False,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    found = json.loads(out.stdout)
    assert isinstance(found, dict)
    return found


@pytest.mark.parametrize("kind", CORE)
def test_the_core_serves_exactly_the_names_of_the_list(
    served: dict[str, list[str]], kind: str
) -> None:
    assert served[kind] == CORE[kind]


def test_the_wheel_of_vth_offers_no_plugin_to_itself() -> None:
    """A harness in the package of vth itself would be the core's harness by another way."""
    offered = [
        entry
        for entry in metadata.distribution("vector-trading").entry_points
        if entry.group.startswith("vector_trading.")
    ]
    assert offered == []


def test_the_spec_lists_the_same_names() -> None:
    text = (ROOT / "specs" / "41_EXTENSION_INTERFACES.md").read_text(encoding="utf-8")
    section = text.partition("### 1.2 ")[2].partition("\n## ")[0]
    rows = re.findall(r"^\| `([a-z-]+)` \| ([^|]+) \|", section, re.MULTILINE)
    listed = {kind: sorted(re.findall(r"`([^`]+)`", names)) for kind, names in rows}
    assert listed == {kind: CORE.get(kind, []) for kind in contracts.PLUGIN_KINDS}
