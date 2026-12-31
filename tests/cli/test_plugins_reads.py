"""The reads of ``vth plugins install --starter`` and ``--missing``: at most six plugins at a time,
in a fixed order, and a lost network said as one (Spec 37 sections 10 and 16, FINAL-7403). No
socket is opened: every read is a stand-in that waits.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.commands.plugins_cancel import CANCELLED
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError, DataError
from vector_trading.services import plugin_change_items, plugin_install, plugin_starter
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources import lookup, network, raw_http, side_by_side

sys.path.append(str(Path(__file__).parents[1] / "python"))

from order_double import no_sockets

LOST = "Check the network of this computer, then run the command again."


class Vendor:
    """Stands in for the dry run of one plugin: it takes ``seconds`` and counts who is reading."""

    def __init__(self) -> None:
        self.seconds = 0.05
        self.now = self.most = 0
        self.read: list[str] = []
        self.on_read: Any = None
        self._guard = threading.Lock()

    def install(self, plugin: str, version: str, **how: Any) -> dict[str, Any]:
        assert how["dry_run"] is True
        with self._guard:
            self.now += 1
            self.most = max(self.most, self.now)
            self.read.append(plugin)
        try:
            time.sleep(self.seconds)
            if self.on_read is not None:
                self.on_read(plugin)
        finally:
            with self._guard:
                self.now -= 1
        return {"status": "dry_run", "after": {"version": version, "commit": "a" * 40},
                "manifest": {"hosts": ["https://a.example.com"], "sends": "Nothing."}}  # fmt: skip


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Vendor:
    """The twenty-two plugins of the starter groups, none of them installed: no program of a chat
    harness is on this computer, so the group ``chat`` offers the three official ones."""
    served = Vendor()
    no_sockets(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt"))
    monkeypatch.setattr(lookup, "installed", lambda *_a: ())
    monkeypatch.setattr(plugin_starter, "program_found", lambda _row: False)
    monkeypatch.setattr(
        plugin_starter, "_items",
        lambda wanted: {row.plugin: SimpleNamespace(id=row.plugin) for row in wanted},
    )  # fmt: skip
    monkeypatch.setattr(plugin_change_items, "fingerprint", lambda _item, _version: "line")
    monkeypatch.setattr(
        plugin_install, "choose", lambda *_a: SimpleNamespace(built_in=None, version="1.0.0")
    )
    monkeypatch.setattr(plugin_install, "install", served.install)
    monkeypatch.setattr(runner, "_typed_local", lambda _forms: True)
    monkeypatch.setattr(runner, "_cancel_requested", False)
    return served


def _starter() -> tuple[int, dict[str, Any], str]:
    words = ["plugins", "install", "--starter", "--dry-run", "--json"]
    done = CliRunner().invoke(app, words)
    return done.exit_code, json.loads(done.stdout), done.stderr


def test_twenty_two_reads_of_a_second_end_within_six(vendor: Vendor) -> None:
    vendor.seconds = 1.0
    began = time.monotonic()
    code, said, _err = _starter()
    took = time.monotonic() - began
    names = [item["plugin"] for item in said["data"]["items"]]
    assert (code, len(names)) == (0, 22)
    assert took < 6.0, f"{took:.1f} s"
    assert vendor.most == side_by_side.READS == 6
    assert sorted(vendor.read) == sorted(names), "each plugin is read once"


def test_the_order_is_the_one_of_the_list(vendor: Vendor) -> None:
    wanted = [row.plugin for row in plugin_starter.in_group()]
    late = {name: 0.2 if at % 3 == 0 else 0.0 for at, name in enumerate(wanted)}
    vendor.on_read = lambda plugin: time.sleep(late[plugin])
    for _ in range(2):
        assert [item["plugin"] for item in _starter()[1]["data"]["items"]] == wanted


def test_one_plugin_that_cannot_be_read_leaves_the_others(vendor: Vendor) -> None:
    def fails(plugin: str) -> None:
        if plugin == "equitysi/twap":
            raise DataError("no")

    vendor.on_read = fails
    states = {i["plugin"]: (i["status"], i["error"]) for i in _starter()[1]["data"]["items"]}
    assert states.pop("equitysi/twap") == ("failed", "no")
    assert set(states.values()) == {("ready", None)}


def test_a_ctrl_c_during_the_reads_starts_no_other(vendor: Vendor) -> None:
    def stop(_plugin: str) -> None:
        runner.cancel_current()
        raise DataError("git could not read it: Check the URL and your git sign-in")

    vendor.on_read = stop
    code, said, _err = _starter()
    assert (code, said["error"]["code"], said["error"]["message"]) == (4, "CANCELLED", CANCELLED)
    assert len(vendor.read) <= 6


def test_a_cancel_that_comes_after_the_last_read_counts() -> None:
    with pytest.raises(CancelledError):
        side_by_side.in_order([], lambda x: x, done=lambda _n: None, cancelled=lambda: True)


# ---------------------------------------------------------------------- a lost network


@pytest.mark.parametrize(
    ("text", "host"),
    [
        ("fatal: unable to access 'https://github.com/a/b/': Could not resolve host: github.com",
         "github.com"),
        ("fatal: unable to access 'https://git.example.com/a/b/': Failed to connect to "
         "git.example.com port 443 after 21002 ms: Couldn't connect to server", "git.example.com"),
        ("fatal: unable to access 'x': Recv failure: Connection reset by peer", "git.example.com"),
        ("WARNING: Retrying after connection broken by 'NewConnectionError(\"HTTPSConnection(host="
         "'pypi.org', port=443): Failed to establish a new connection: [Errno -2] Name or service "
         "not known\")'", "pypi.org"),
    ],
)  # fmt: skip
def test_git_and_pip_without_a_network_name_the_host(text: str, host: str) -> None:
    url = "https://git.example.com/a/b"
    done = subprocess.CompletedProcess(["git"], 128, "", f"{text}\n")
    said = str(rules._git_failed(url, done))
    assert said == f"no network connection to {host}. {LOST}"
    assert "sign-in" not in said


def test_pip_without_a_network_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "ERROR: x\nfatal: unable to access 'y': Could not resolve host: github.com\nfailed"
    done = subprocess.CompletedProcess(["pip"], 1, "", text)
    monkeypatch.setattr(rules, "_run", lambda *_a, **_k: done)
    with pytest.raises(DataError, match=r"^no network connection to github\.com\. "):
        rules._pip(["pip"], "stage", timeout=1.0, url="https://github.com/a/b", commit=None)


@pytest.mark.parametrize("text", ["fatal: repository 'x' not found", "could not read Username", ""])
def test_any_other_failure_keeps_its_words(text: str) -> None:
    assert network.lost(text, "https://github.com/a/b") is None


def test_a_request_never_names_a_python_class(monkeypatch: pytest.MonkeyPatch) -> None:
    import http.client
    import socket
    import ssl

    host = raw_http.RAW_HOST
    cases: list[tuple[Exception, str]] = [
        (socket.gaierror(-2, "Name or service not known"), f"no network connection to {host}. {LOST}"),
        (TimeoutError("timed out"), f"no network connection to {host}. {LOST}"),
        (http.client.RemoteDisconnected("gone"), f"no network connection to {host}. {LOST}"),
        (ssl.SSLCertVerificationError(1, "bad"),
         f"the certificate of {host} was not accepted, so nothing was read"),
        (ssl.SSLError(1, "bad"), f"{host} broke off its answer. Run the command again."),
        (http.client.IncompleteRead(b""), f"{host} broke off its answer. Run the command again."),
    ]  # fmt: skip
    for error, said in cases:

        def refuse(*_a: Any, error: Exception = error, **_k: Any) -> None:
            raise error

        monkeypatch.setattr(http.client.HTTPSConnection, "request", refuse)
        with pytest.raises(DataError) as caught:
            raw_http.RawHttp().get("/a/b/main/index.json", etag=None, limit=10)
        assert str(caught.value) == said
