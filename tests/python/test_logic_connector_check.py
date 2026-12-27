"""The check of a connector package, ``python -m vector_trading.extensions.logic --type connector``
(Spec 43 section 5.6): its two rules on the fixtures and on its judges, its exit codes and lines, and
what it says when a package cannot be judged."""

from __future__ import annotations

import os
import random
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

import vector_trading
from vector_trading.connectors.contract import CONTRACT_HOOKS, ConnectorContract
from vector_trading.extensions.logic import connector
from vector_trading.extensions.logic.__main__ import main
from vector_trading.extensions.logic.connector import (
    RULES,
    check,
    judge_behaviour,
    judge_submits,
    scan,
)
from vector_trading.extensions.logic.connector_child import SUBMITS, plan
from vector_trading.extensions.logic.report import BROKEN, HOLDS, NOT_PROVED

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/connector"
GOOD = ("good", "live-only")
BAD = {"override": "PKG-CON-R1", "skip": "PKG-CON-R1", "double-write": "PKG-CON-R2"}
BEHAVIOURS = [name for name in vars(ConnectorContract) if name.startswith("test_")]
SEED = 20261227
CORE = "/core/contract.py"

SUITE = """
import pytest
from vector_trading.connectors.contract import ConnectorContract
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Environment

MARKER = ConnectorContract.secret_marker


class Odd(FakeConnector):
    id = "odd"
{connector}

class TestOdd(ConnectorContract):
    def credentials(self):
        return {{"api_key": f"key-{{MARKER}}", "api_secret": f"secret-{{MARKER}}"}}

    def bad_credentials(self):
        return {{"api_key": f"key-{{MARKER}}", "api_secret": "wrong"}}

    @pytest.fixture
    def config(self):
        return ConnectorConfig("odd", "main", Environment.SANDBOX, self.credentials())

    @pytest.fixture
    def connector(self, config):
        return Odd(config, root=None)

    @pytest.fixture
    def transport(self, connector):
        return connector.transport
{suite}
"""


def odd(folder: Path, connector: str = "", suite: str = "", more: str = "") -> Path:
    """A package of one module: the core's in-memory venue with the given changes."""
    module = SUITE.format(
        connector=textwrap.indent(textwrap.dedent(connector), "    "),
        suite=textwrap.indent(textwrap.dedent(suite), "    "),
    )
    return package(folder, module + textwrap.dedent(more))


def package(folder: Path, module: str, value: str = "odd_connector:Odd") -> Path:
    (folder / "odd_connector.py").write_text(module, encoding="utf-8")
    (folder / "pyproject.toml").write_text(
        '[project]\nname = "odd"\n[project.entry-points."vector_trading.connectors"]\n'
        f'odd = "{value}"\n',
        encoding="utf-8",
    )
    return folder


def ask(capsys: pytest.CaptureFixture[str], entry: Path, *more: str) -> tuple[int, str]:
    words = ["--type", "connector", "--entry", str(entry), "--cases", "40", "--seed", "7", *more]
    code = main(words)
    return code, capsys.readouterr().out


def verdicts(entry: Path) -> dict[str, str]:
    report = check(entry, count=60, seed=SEED)
    return {rule: report.state(rule) for rule in RULES}


def broken(rule: str) -> dict[str, str]:
    return dict.fromkeys(RULES, HOLDS) | {rule: BROKEN}


# ---------------------------------------------------------------------- the rules


@pytest.mark.parametrize("name", GOOD)
def test_a_package_that_keeps_every_rule_passes(name: str) -> None:
    assert verdicts(FIXTURES / name) == dict.fromkeys(RULES, HOLDS)


@pytest.mark.parametrize("name", ["override", "skip"])
def test_pkg_con_r1_a_suite_that_hides_a_behaviour_is_refused(name: str) -> None:
    got = verdicts(FIXTURES / name)
    assert got == broken("PKG-CON-R1"), f"PKG-CON-R1: {name}, expected it broken, got {got}"


def test_pkg_con_r1_the_scan_finds_every_override_of_a_behaviour(tmp_path: Path) -> None:
    """In any class, by any kind of definition: a class that is mixed in replaces a behaviour too."""
    for name in BEHAVIOURS:
        for body in (f"def {name}(self): ...", f"async def {name}(self): ...", f"{name} = None"):
            package(tmp_path, f"class Mixed:\n    {body}\n")
            found = [(item.rule, item.path, item.line) for item in scan(tmp_path, BEHAVIOURS)]
            want = [("PKG-CON-R1", "odd_connector.py", 2)]
            assert found == want, f"PKG-CON-R1: {body}, expected {want}, got {found}"


def test_pkg_con_r1_only_the_hooks_may_be_defined_again(tmp_path: Path) -> None:
    """Every other member of the contract, one after the other, in one suite."""
    members = {name for name in vars(ConnectorContract) if not name.startswith("__")}
    assert members > CONTRACT_HOOKS
    checks = sorted(members - CONTRACT_HOOKS - {"secret_marker"})
    lines = "\n".join(f"{name} = ConnectorContract.__dict__['{name}']" for name in checks)
    report = check(odd(tmp_path, suite=lines), count=20, seed=SEED)
    told = {item.message.split()[0] for item in report.findings if item.rule == "PKG-CON-R1"}
    assert told == set(checks), f"PKG-CON-R1: expected {checks}, got {sorted(told)}"


def test_pkg_con_r1_the_judge_of_a_behaviour() -> None:
    """The fixed cases of the rule: only a pass, and a skip in the core's own file, count."""
    ran = {"test": "test_12", "path": CORE, "line": 1, "message": "said"}
    kept = {
        "passed": judge_behaviour(ran | {"outcome": "passed"}, CORE),
        "core skip": judge_behaviour(ran | {"outcome": "skipped"}, CORE),
        "own skip": judge_behaviour(ran | {"outcome": "skipped", "path": "/own.py"}, CORE),
        "failed": judge_behaviour(ran | {"outcome": "failed"}, CORE),
        "mark": judge_behaviour({"test": "test_12", "marks": ["xfail"]}, CORE),
    }
    assert [name for name, said in kept.items() if said is None] == ["passed", "core skip"]


def test_pkg_con_r2_a_connector_that_sends_twice_is_refused() -> None:
    got = verdicts(FIXTURES / "double-write")
    assert got == broken("PKG-CON-R2"), f"PKG-CON-R2: double-write, expected it broken, got {got}"


def row(step: int, order: str, writes: int, outcome: str = "acknowledged") -> dict[str, Any]:
    refused = outcome in ("OrderRejected", "AccountHalted")
    about = {"sequence": 0, "step": step, "injected": None, "refused": refused}
    return about | {"id": order, "writes": writes, "outcome": outcome}


@pytest.mark.parametrize(
    ("second", "allowed"),
    [
        # The first call of `a-1`, then its repeat: how many writes may that make?
        (row(0, "a-1", 1), 0),
        (row(0, "a-1", 1, "VenueUnavailable"), 0),
        (row(0, "a-1", 0), 0),
        (row(0, "a-1", 0, "VenueUnavailable"), 1),
        (row(0, "a-1", 1, "OrderRejected"), 1),
        (row(0, "a-1", 1, "AccountHalted"), 1),
    ],
    ids=["acknowledged", "answer-lost", "ack-no-write", "never-sent", "rejected", "halted"],
)
def test_pkg_con_r2_a_repeat_after_each_first_answer(second: dict[str, Any], allowed: int) -> None:
    kept = [judge_submits([second, row(1, "a-1", writes)]) is None for writes in (0, 1, 2)]
    want = [writes <= allowed for writes in (0, 1, 2)]
    assert kept == want, f"PKG-CON-R2: {second}, a repeat with 0, 1, 2 writes: {kept}"


def test_pkg_con_r2_the_judge_of_drawn_submits() -> None:
    """A venue that keeps the rule passes; one write too many at any submit is named there."""
    rng = random.Random(SEED)  # noqa: S311 - a repeatable test, no secret
    for number in range(max(1_000, int(os.environ.get("LOGIC_CASES", "0")))):
        used: set[int] = set()
        rows = []
        for step, (order, kind) in enumerate(plan(str(number), number)):
            if order in used:
                rows.append(row(step, f"a-{order}", 0))
            elif kind in ("rejected", "halted"):
                refusal = "OrderRejected" if kind == "rejected" else "AccountHalted"
                rows.append(row(step, f"a-{order}", rng.randint(0, 1), refusal))
            elif kind is not None and rng.random() < 0.5:
                rows.append(row(step, f"a-{order}", 0, "VenueUnavailable"))
            else:
                used.add(order)
                outcome = "VenueUnavailable" if kind else "acknowledged"
                rows.append(row(step, f"a-{order}", 1, outcome))
        assert judge_submits(rows) is None, f"PKG-CON-R2: {rows}"
        fault = rng.randrange(len(rows))
        most = 0 if rows[fault]["id"] in {f"a-{i}" for i in _reached(rows[:fault])} else 1
        rows[fault] = rows[fault] | {"writes": most + 1}
        said = judge_submits(rows)
        assert said is not None and said.startswith(f"submit {fault + 1} "), (
            f"PKG-CON-R2: {rows}, expected submit {fault + 1} refused, got {said}"
        )


def _reached(rows: list[dict[str, Any]]) -> set[int]:
    return {int(item["id"][2:]) for item in rows if item["writes"] and not item["refused"]}


def test_the_submits_hold_every_failure_and_repeats() -> None:
    first = plan("1", 0)
    assert first == plan("2", 0)
    assert {kind for _, kind in first} == {
        None,
        "rate_limited",
        "unavailable",
        "rejected",
        "halted",
    }
    for sequence in range(50):
        drawn = plan("1", sequence)
        assert len(drawn) == SUBMITS
        assert len({order for order, _ in drawn}) < SUBMITS
    assert plan("1", 3) == plan("1", 3) != plan("2", 3)


# ---------------------------------------------------------------------- the command


def test_every_fixture_is_listed_here() -> None:
    assert {item.name for item in FIXTURES.iterdir()} == {*GOOD, *BAD}


@pytest.mark.parametrize("name", GOOD)
def test_the_command_passes_a_good_package(name: str) -> None:
    """The real command in its own process, with the default 1,000 cases and a fresh seed."""
    entry = str((FIXTURES / name).relative_to(ROOT))
    command = [sys.executable, "-m", "vector_trading.extensions.logic", "--type", "connector"]
    done = subprocess.run(
        [*command, "--entry", entry], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("holds: PKG-CON-R1, PKG-CON-R2; broken: none; ")
    assert "(1000 cases, seed " in done.stdout


@pytest.mark.parametrize(("name", "rule"), BAD.items())
def test_a_bad_package_is_refused_with_its_own_rule_only(
    capsys: pytest.CaptureFixture[str], name: str, rule: str
) -> None:
    code, out = ask(capsys, FIXTURES / name)
    finding, summary = out.splitlines()
    assert code == 1
    module = f"src/vth/community_equitysi/fixture_{name}/testing.py:"
    where = module if rule == "PKG-CON-R1" else "pyproject.toml:"
    assert finding.startswith(f"{rule} {where}")
    assert f"broken: {rule}; not proved: none (40 cases, seed 7)" in summary


def test_a_version_folder_is_judged_like_its_package(capsys: pytest.CaptureFixture[str]) -> None:
    assert ask(capsys, FIXTURES / "override" / "0.1.0") == ask(capsys, FIXTURES / "override")


def test_static_reads_the_text_and_proves_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = ask(capsys, FIXTURES / "good", "--static")
    assert code == 2
    assert "not proved: PKG-CON-R1, PKG-CON-R2 (0 cases, seed 7)" in out
    code, out = ask(capsys, FIXTURES / "override", "--static")
    assert code == 1
    assert "test_22d_base_url_is_normalized of the core's contract is overridden" in out


def test_a_connector_made_from_the_template_passes(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    out = tmp_path / "package"
    renderer = ROOT / "scripts/render_venue_template.py"
    words = ["--mode", "live", "--venue", "example", "--out", str(out)]
    words += ["--template-dir", str(ROOT / "docs/venue-template")]
    subprocess.run([sys.executable, str(renderer), *words], check=True, capture_output=True)
    client = next(out.rglob("client.py"))
    value = ".".join(client.relative_to(out).with_suffix("").parts) + ":ExampleLive"
    (out / "pyproject.toml").write_text(
        f'[project.entry-points."vector_trading.connectors"]\nexample = "{value}"\n',
        encoding="utf-8",
    )
    code, said = ask(capsys, out)
    assert code == 0, said


# ---------------------------------------------------------------------- the environment fence


@pytest.mark.parametrize(
    ("served", "other", "hosts"),
    [
        ("LIVE", "SANDBOX", ("LIVE",)),
        ("LIVE", "SANDBOX", ("LIVE", "SANDBOX")),
        ("SANDBOX", "LIVE", ("LIVE", "SANDBOX")),
    ],
    ids=["live-only", "live-with-both-hosts", "sandbox-with-both-hosts"],
)
def test_the_fence_gives_an_address_only_where_the_connector_has_none(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    served: str,
    other: str,
    hosts: tuple[str, ...],
) -> None:
    """The connector has one address, of the environment it serves, and refuses to be built without
    one; its host table may name both environments. It writes the address of each instance."""
    seen = tmp_path / "seen"
    table = ", ".join(f'Environment.{name}: ("{name.lower()}.example",)' for name in hosts)
    name = "odd-sandbox" if served == "SANDBOX" else "odd"
    body = f"""
    import dataclasses
    id = "{name}"
    capabilities = dataclasses.replace(
        FakeConnector.capabilities, environments=(Environment.{served},)
    )
    base_urls = {{Environment.{served}: "https://{served.lower()}.example"}}
    hosts = {{{table}}}

    def __init__(self, config, http=None, clock=None, **more):
        super().__init__(config, http, clock, root=None)
        address = self.resolve_base_url(config.environment)
        assert address, "no address"
        with open({str(seen)!r}, "a") as file:
            print(self.id, config.environment.value, address, file=file)
    """
    entry = tmp_path / "package"
    entry.mkdir()
    module = odd(entry, connector=body) / "odd_connector.py"
    config = f'ConnectorConfig("{name}", "main", Environment.{served}'
    text = module.read_text("utf-8")
    module.write_text(text.replace('ConnectorConfig("odd", "main", Environment.SANDBOX', config))

    code, out = ask(capsys, entry)

    assert code == 0, out
    built = [line.split() for line in seen.read_text("utf-8").splitlines()]
    assert {(where, address) for item, where, address in built if "-fence-" in item} == {
        (served, f"https://{served.lower()}.example"),
        (other, f"https://{other.lower()}.fence.invalid"),
    }


# ---------------------------------------------------------------------- odd packages


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"suite": "pytestmark = pytest.mark.skip"}, "is marked skip by the package"),
        ({"suite": "pytestmark = pytest.mark.xfail"}, "is marked xfail by the package"),
        (
            {"suite": "async def _probe_service_fence(self, cls, tmp_path): ..."},
            "_probe_service_fence of the core's contract is overridden",
        ),
        (
            {"suite": "@pytest.fixture(autouse=True)\ndef closed(self): pytest.skip('closed')"},
            "is skipped by the package: Skipped: closed at",
        ),
        (
            {"connector": "async def cancel(self, client_order_id): return None"},
            "test_16_cancel failed",
        ),
        (
            {
                "connector": """
                async def connect(self):
                    import socket
                    socket.create_connection(("192.0.2.1", 9), timeout=1)
                """
            },
            "the package asked for the network: socket.getaddrinfo '192.0.2.1'",
        ),
    ],
    ids=["mark-skip", "mark-xfail", "helper", "autouse", "wrong-connector", "network"],
)
def test_a_behaviour_that_did_not_pass_breaks_r1(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, changes: dict[str, str], words: str
) -> None:
    code, out = ask(capsys, odd(tmp_path, **changes))
    assert code == 1, out
    assert next(line for line in out.splitlines() if words in line).startswith("PKG-CON-R1 ")


def test_a_plugin_and_a_conftest_are_refused(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    odd(tmp_path)
    assert ask(capsys, tmp_path)[0] == 0
    (tmp_path / "conftest.py").write_text("", encoding="utf-8")
    with (tmp_path / "pyproject.toml").open("a", encoding="utf-8") as project:
        project.write('[project.entry-points.pytest11]\nodd = "odd_connector"\n')
    code, out = ask(capsys, tmp_path)
    assert code == 1
    assert re.findall(r"^PKG-CON-R1 (\S+) ", out, re.MULTILINE) == [
        "pyproject.toml:0",
        "conftest.py:1",
    ]


@pytest.mark.parametrize(
    ("changes", "code", "words"),
    [
        ({"more": "TestOdd = None"}, 2, "no contract class builds 'odd' (Spec 33 section 9)"),
        ({"more": "class Other(Odd): ...\nMine, Odd = Odd, Other"}, 0, "broken: none"),
        ({"more": "raise RuntimeError('on purpose')"}, 2, "could not be imported: RuntimeError"),
        ({"more": "import os; os._exit(0)"}, 2, "ended its process while it was imported"),
        ({"more": "Odd = lambda: []"}, 2, "has no connector"),
        ({"suite": "def foreign_cursor(self): import os; os._exit(0)"}, 2, "before the last"),
        ({"connector": "import sys; print('{}'); sys.stdout.flush()"}, 0, "broken: none"),
    ],
    ids=["no-suite", "another-class", "raises", "exits", "empty", "exits-later", "prints"],
)
def test_what_cannot_be_judged_is_not_proved(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    changes: dict[str, str],
    code: int,
    words: str,
) -> None:
    got, out = ask(capsys, odd(tmp_path, **changes))
    assert words in out
    assert got == code


def test_a_suite_of_a_subclass_shows_nothing_of_the_connector(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """The connector that is shipped is judged, not one made for its tests."""
    module = SUITE.format(connector="", suite="").replace("return Odd(config", "return Mine(config")
    code, out = ask(capsys, package(tmp_path, f"{module}\nclass Mine(Odd): ...\n"))
    assert code == 2
    assert "no contract class builds 'odd'" in out


def test_a_connector_that_takes_no_orders_writes_nothing(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    body = """
    import dataclasses
    from vector_trading.connectors import errors
    capabilities = dataclasses.replace(FakeConnector.capabilities, supports_orders=False)
    async def submit(self, order):
        raise self.errors.AccountHalted("no orders", reason=self.errors.ORDERS_REFUSED)
    async def cancel(self, client_order_id):
        raise self.errors.AccountHalted("no orders", reason=self.errors.ORDERS_REFUSED)
    """
    code, out = ask(capsys, odd(tmp_path, connector=body))
    assert code == 0, out


def test_a_transport_that_counts_nothing_is_not_proved(tmp_path: Path) -> None:
    suite = """
    @pytest.fixture
    def transport(self, connector):
        class Silent(type(connector.transport)):
            writes = property(lambda self: 0, lambda self, value: None)
        connector.transport = Silent(connector)
        return connector.transport
    """
    report = check(odd(tmp_path, suite=suite), count=20, seed=SEED)
    said = [item.message for item in report.findings if item.rule == "PKG-CON-R2"]
    assert report.state("PKG-CON-R2") == NOT_PROVED
    assert "the transport counted no write in 20 submits" in said[0]


def test_a_package_that_does_not_answer_in_time_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connector, "BEHAVIOUR_LIMIT", 3.0)
    code, out = ask(capsys, odd(tmp_path, suite="def foreign_cursor(self):\n    while True: pass"))
    assert code == 2
    assert "gave no answer within 3 s" in out


def test_a_folder_without_a_package_is_not_proved(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert ask(capsys, tmp_path)[0] == 2
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "odd"\n', encoding="utf-8")
    code, out = ask(capsys, tmp_path)
    assert code == 2
    assert "declares no entry point in vector_trading.connectors" in out


def test_the_package_runs_without_the_settings_of_the_user(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_HOME", "/somewhere")
    monkeypatch.setenv("SOME_TOKEN", "x")
    seen = "import os; assert not {'VT_HOME', 'SOME_TOKEN'} & set(os.environ)"
    assert ask(capsys, odd(tmp_path, more=seen))[0] == 0
