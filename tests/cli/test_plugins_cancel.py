"""One Ctrl-C at a question, on a real terminal: "Cancelled. Nothing was changed.", exit code 4, in
``plugins remove``, ``plugins install --starter``, ``runs delete`` and ``bots secrets set``
(FINAL-7403). The program is the installed ``vth`` in a throwaway home, as a person starts it.
"""

from __future__ import annotations

import hashlib
import json
import os
import pty
import re
import select
import signal
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from vector_trading.cli.commands.plugins_cancel import CANCELLED
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.models import Environment
from vector_trading.services import plugin_profiles
from vector_trading.services.bots.secrets import BotSecrets
from vector_trading.services.bots.store import BotStore
from vector_trading.services.settings import Settings, load_settings

VTH = str(Path(sys.executable).parent / "vth")
NOW = datetime(2026, 12, 28, tzinfo=UTC)
PROFILE = "equitysi/simple-spot"
MARKET = "market_id: my_spot\nkind: spot\ncurrency: USDT\n"
Typed = Callable[..., tuple[int, str]]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()


@pytest.fixture
def typed(tmp_path: Path, settings: Settings) -> Typed:
    """``typed(*argv, asks=..., answer=...)``: wait for the question, type the answer, and give
    ``(exit code, what the terminal showed)``."""

    def run(*argv: str, asks: str, answer: bytes) -> tuple[int, str]:
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("VT_", "CLAUDE", "ORCA"))}
        env = {**kept, "HOME": str(tmp_path), "VT_HOME": str(settings.home), "TERM": "dumb"}
        pid, terminal = pty.fork()
        if pid == 0:
            os.execve(VTH, [VTH, *argv], env)  # noqa: S606 (the vth of this environment)
        shown = b""
        answered = False
        end = time.monotonic() + 60
        try:
            while time.monotonic() < end:
                if not select.select([terminal], [], [], 1.0)[0]:
                    continue
                try:
                    part = os.read(terminal, 65536)
                except OSError:
                    break
                if not part:
                    break
                shown += part
                if not answered and asks in shown.decode("utf-8", "replace"):
                    time.sleep(0.2)  # the prompt is read after it is written
                    os.write(terminal, answer)
                    answered = True
            else:
                os.kill(pid, signal.SIGKILL)
        finally:
            os.close(terminal)
            status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", shown.decode("utf-8", "replace"))
        assert answered, text
        return status, text.replace("\r\n", "\n")

    return run


@pytest.fixture
def installed(tmp_path: Path, settings: Settings) -> Path:
    """The profile ``my_spot`` as an install leaves it, and one of the person that extends it."""
    file = settings.profiles_dir / "my_spot.yaml"
    file.write_text(MARKET)
    record = {
        "schema": plugin_profiles.RECORD_SCHEMA, "id": PROFILE, "version": "1.0.0",
        "commit": "a" * 40, "source": {"id": "github", "url": "https://github.com/a/b"},
        "market_id": "my_spot", "file": file.name, "pinned": False,
        "sha256": hashlib.sha256(MARKET.encode()).hexdigest(),
        "installed_at": "2026-12-18T09:00:00Z",
    }  # fmt: skip
    folder = tmp_path / ".vector-trading" / "plugins" / "profile"
    folder.mkdir(parents=True)
    (folder / "my_spot.json").write_text(json.dumps(record))
    (settings.profiles_dir / "tight.yaml").write_text("market_id: tight\nextends: my_spot\n")
    return file


@pytest.mark.parametrize(
    ("answer", "code", "stays"), [(b"\x03", 4, True), (b"n\n", 4, True), (b"y\n", 0, False)]
)
def test_the_question_of_a_removal(
    typed: Typed, installed: Path, answer: bytes, code: int, stays: bool
) -> None:
    status, text = typed("plugins", "remove", PROFILE, asks="[y/N]", answer=answer)
    assert status == code, text
    assert "market profiles that extend it: tight" in text
    assert (CANCELLED in text) is stays and installed.exists() is stays
    assert "Traceback" not in text and "at the prompt" not in text


def test_a_ctrl_c_at_the_deletion_of_a_run(typed: Typed, settings: Settings) -> None:
    from vector_trading.services.store import Store

    run = "a" * 32
    store = Store(settings.db_path)
    store.create_run(run, "backtest", {"alpha": "a"})
    status, text = typed("runs", "delete", run, asks="[y/N]", answer=b"\x03")
    assert (status, CANCELLED in text) == (4, True), text
    assert store.find_run(run) is not None


def test_a_ctrl_c_at_the_value_of_a_secret(typed: Typed, settings: Settings) -> None:
    BotStore(settings.home, lambda: NOW).create("analyst", name="Analyst")
    status, text = typed(
        "bots", "secrets", "set", "analyst", "DESK_KEY", asks="Value of DESK_KEY", answer=b"\x03"
    )
    assert (status, CANCELLED in text) == (4, True), text
    assert BotSecrets(settings.home, lambda: NOW).names("analyst") == []


def test_the_accounts_of_a_removal_stay_where_they_are(
    typed: Typed, installed: Path, settings: Settings
) -> None:
    """The question reads the stores and writes none of them."""
    store = FileStore(settings.home / "connectors")
    store.save(AccountDocument("fake", "desk", Environment.SANDBOX, NOW, NOW, {}))
    before = {p: p.read_bytes() for p in settings.home.rglob("*") if p.is_file()}
    assert typed("plugins", "remove", PROFILE, asks="[y/N]", answer=b"\x03")[0] == 4
    after = {p: p.read_bytes() for p in settings.home.rglob("*") if p.is_file()}
    assert {p: after.get(p) for p in before} == before
