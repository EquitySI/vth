"""``docs/cli/15_live_session.md`` says what the code does (Spec 33 section 14.8).

The options, the keys, the states and the codes of the page are compared with the command line, the
code and the spec, and every ``bash`` block runs with the installed ``vth`` on an empty home. No
account exists there, so no venue is contacted.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import typer.main
from python.venue_double import write_site

from vector_trading.cli.main import app
from vector_trading.services import live_session, live_session_base

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs" / "cli"
PAGE = DOCS / "15_live_session.md"
TEXT = PAGE.read_text(encoding="utf-8")
SPEC = (REPO / "specs" / "33_LIVE_CONNECTORS.md").read_text(encoding="utf-8")


def section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def fenced(language: str) -> list[str]:
    return re.findall(rf"^```{language}\n(.*?)^```$", TEXT, flags=re.MULTILINE | re.DOTALL)


def options(*path: str) -> set[str]:
    """Every option of a command, but those that every command has."""
    command = typer.main.get_command(app)
    for name in path:
        command = command.commands[name]  # type: ignore[attr-defined]
    found = {opt for param in command.params for opt in param.opts if opt.startswith("--")}
    return found - {"--home", "--quiet", "--help"}


@pytest.mark.parametrize("name", ["start", "status", "stop"])
def test_every_option_of_the_command_is_on_the_page(name: str) -> None:
    usage = "\n".join(fenced("text"))
    body = section(TEXT, "## 2. `vth live start`", "## 3.") if name == "start" else usage
    missing = {opt for opt in options("live", name) if opt not in body}
    # The last two commands take the output options only.
    assert missing <= (set() if name == "start" else {"--ndjson"})


def test_every_code_of_the_spec_is_on_the_page_with_what_to_do() -> None:
    table = section(SPEC, "### 14.8 ", "### 14.9 ")
    codes = set(re.findall(r"^\| `(LIVE_SESSION_\w+)` \|", table, flags=re.MULTILINE))
    assert len(codes) == 12
    rows = dict(
        re.findall(r"^\| `(LIVE_SESSION_\w+)` \| .+? \| (.+) \|$", TEXT, flags=re.MULTILINE)
    )
    assert set(rows) == codes and all(rows.values())
    known = {
        value
        for value in vars(live_session_base).values()
        if isinstance(value, str) and value.startswith("LIVE_SESSION_")
    }
    assert known == set(re.findall(r"`(LIVE_SESSION_\w+)`", TEXT))


def test_every_key_and_state_is_on_the_page_and_in_the_schemas() -> None:
    keys = {*live_session_base.EMPTY, "account", "state", "needs_restart", "wanted", "at"}
    answer = section(TEXT, "## 5. ", "| `bar.state` |")
    rows = re.findall(r"^\| (`.+?`) \|", answer, flags=re.MULTILINE)
    assert {key for row in rows for key in re.findall(r"`(\w+)`", row)} == keys
    schema = section(
        (DOCS / "07_json_schemas.md").read_text(encoding="utf-8"), "### 4.54 ", "\n## 5."
    )
    assert all(re.search(rf"\b{key}: ", schema) for key in keys)
    table = section(TEXT, "| `state` | Meaning |", "## 4. ")
    states = re.findall(r"^\| `(\w+)` \|", table, flags=re.MULTILINE)
    assert states == ["none", "starting", "running", "waiting", "stopping", "stopped"]
    assert ",".join(states) in schema
    for reason in live_session_base.WAITS:
        assert reason in schema


def test_the_numbers_of_the_page_are_those_of_the_code() -> None:
    made = live_session.Options("binance-demo:main", 1.0)
    assert f"| `--max-orders-per-bar N` | `{made.max_orders_per_bar}` |" in TEXT
    assert f"| `--poll S` | `{made.poll:g}` |" in TEXT
    assert f"more than {made.bar_timeout:g} s" in TEXT
    assert live_session.MAX_FAILURES == 3 and "three failed bars in a row" in TEXT


@pytest.mark.parametrize(
    "path", [PAGE, DOCS / "12_live.md", DOCS / "README.md", REPO / "docs" / "demo_only.md"]
)
def test_the_links_resolve_and_lead_to_the_page(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    targets = [link.split("#")[0] for link in re.findall(r"\]\((?!https?:)([^)#][^)]*)\)", text)]
    assert targets
    for target in targets:
        assert (path.parent / target).resolve().exists(), f"{path.name} links to {target}"
    assert path == PAGE or any(target.endswith("15_live_session.md") for target in targets)


def test_the_page_promises_nothing_and_shows_no_code() -> None:
    for word in ("FINAL-", "planned", "will ", "soon", "later version", "vth#"):
        assert word not in TEXT
    assert "type the code at the prompt" in TEXT and not re.search(r"otp=|\b\d{6}\b", TEXT)


def commands() -> list[tuple[list[str], int, str]]:
    """Each command of the ``bash`` blocks: its words, its exit code and what it prints."""
    found = []
    for line in "".join(fenced("bash")).splitlines():
        command, exit_code, words = re.fullmatch(r"(vth .+?) +# exit (\d): (.+)", line).groups()  # type: ignore[union-attr]
        found.append((shlex.split(command), int(exit_code), words))
    return found


def test_the_blocks_try_the_three_commands() -> None:
    tried = {" ".join(words[1:3]) for words, _, _ in commands()}
    assert {"live start", "live status", "live stop"} <= tried


def test_each_bash_block_runs_on_an_empty_home(tmp_path: Path) -> None:
    program = Path(sys.executable).parent / ("vth.exe" if os.name == "nt" else "vth")
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("VT_", "BINANCE", "DNSE"))}
    # The page is for a person who has the connector of the account: its plugin is installed.
    path = write_site(tmp_path / "site", tmp_path / "book", tmp_path / "wire", "binance-demo")
    env = {**kept, "VT_HOME": str(tmp_path / "home"), "HOME": str(tmp_path), "PYTHONPATH": path}
    for words, exit_code, printed in commands():
        done = subprocess.run(
            [str(program), *words[1:]],
            env=env,
            cwd=tmp_path,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=100,
            check=False,
        )
        seen = " ".join((done.stdout + done.stderr).split())
        assert (done.returncode, printed in seen) == (exit_code, True), f"{words}: {seen}"
    assert not (tmp_path / "wire").exists()  # no command asked the venue
