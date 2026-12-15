"""The UI-session credential of the Plugins page (Spec 41 section 16.3 as changed by CCR-41-11).

A Python package, a market profile or a dataset changes by click only from a page a person
paired: the server shows a one-time code on its own terminal, the person types it into the page,
and the session cookie is replaced by a granted one for 15 minutes. Each attacker of the threat
model is tried here and refused: a bot token, a worker credential, a harness turn, a plugin in the
sandbox frame, a page from another origin, and a replayed or expired credential. The paired page
is allowed.

The target is a fixture market profile in a real ``file://`` git repository
(``test_plugin_profiles.Shelf``); the server's terminal is a fake that keeps what it was told.
No network.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import SPOT, Shelf, shelf  # noqa: F401
from test_plugin_sources import Clock

from vector_trading.server.app import create_app
from vector_trading.server.routes.plugins_changes import SESSION_COOKIE
from vector_trading.services import plugin_ui_session
from vector_trading.services.plugin_change_rules import audit_path
from vector_trading.services.plugin_changes import ChangeService
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_ui_session import GRANT_SECONDS, UiSessions

BASE = "http://127.0.0.1:8000"
UI = {
    "Origin": BASE,
    "Sec-Fetch-Site": "same-origin",
    "X-Requested-By": "vth-ui",
    "Content-Type": "application/json",
}
PROFILE = "equitysi/simple-spot"
PAIR = "/api/v1/plugins/session/pair"
CONFIRM = "/api/v1/plugins/session/confirm"
PREPARE = "/api/v1/plugins/changes/prepare"
APPLY = "/api/v1/plugins/changes/apply"
OFFERED = "/api/v1/plugins/changes"
_CODE = re.compile(r"type this code there: ([0-9A-Z]{4}-[0-9A-Z]{4})")


class Terminal:
    """The controlling terminal of the server process: it keeps every line it was told."""

    def __init__(self) -> None:
        self.told: list[str] = []
        self.present = True

    def __call__(self, text: str) -> bool:
        self.told.append(text)
        return True

    def code(self) -> str:
        found = _CODE.search(self.told[-1])
        assert found is not None, self.told
        return found[1]


class Page:
    def __init__(self, app: Any, terminal: Terminal, timer: Clock, held: Any) -> None:
        self.app, self.terminal, self.clock, self.shelf = app, terminal, timer, held

    def client(self, host: str = "127.0.0.1") -> TestClient:
        return TestClient(self.app, base_url=BASE, client=(host, 50000))

    def restart(self) -> None:
        """A new server process: new memory, so no code and no grant survive."""
        self.app.state.plugin_changes = service(self.clock, self.terminal)


def service(timer: Clock, terminal: Terminal) -> ChangeService:
    run_now: Callable[[Callable[[], None]], None] = lambda work: work()  # noqa: E731
    ui = UiSessions(clock=timer, wall=timer, present=lambda: terminal.present, tell=terminal)
    return ChangeService(
        clock=timer, wall=timer, spawn=run_now, sources=lambda: registry.sources(), ui=ui
    )


def make_page(settings: Any, held: Any, timer: Clock) -> Page:
    terminal = Terminal()
    app = create_app(settings, web_dist=None, scheduler=False)
    app.state.plugin_changes = service(timer, terminal)
    return Page(app, terminal, timer, held)


@pytest.fixture
def page(shelf: Shelf) -> Iterator[Page]:  # noqa: F811
    shelf.release("profile", "simple-spot", "1.0.0", {"profile.yaml": SPOT})
    made = make_page(shelf.settings, shelf, Clock())
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


def post(client: TestClient, path: str, body: Any, headers: dict[str, str] | None = None) -> Any:
    return client.post(path, content=json.dumps(body), headers=headers or UI)


def pair(client: TestClient, terminal: Terminal) -> str:
    """Pair ``client`` as the person does; returns the granted session id."""
    asked = post(client, PAIR, {})
    assert asked.status_code == 200, asked.text
    assert terminal.code() not in asked.text, "the code is shown only on the terminal"
    done = post(client, CONFIRM, {"code": terminal.code()})
    assert done.status_code == 200, done.text
    assert done.json()["paired"] is True
    cookie = done.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie, cookie
    assert f"Max-Age={int(GRANT_SECONDS)}" in cookie and "Path=/api/v1/plugins" in cookie
    return str(client.cookies[SESSION_COOKIE])


def prepare(client: TestClient, headers: dict[str, str] | None = None, **change: Any) -> Any:
    body = {"kind": "profile", "action": "install", "name": PROFILE, **change}
    return post(client, PREPARE, body, headers)


def refused(answer: Any, reason: str, code: str = "FORBIDDEN") -> None:
    assert answer.status_code != 200, answer.text
    assert (answer.json()["code"], answer.json()["reason"]) == (code, reason), answer.text


def installed(page: Page) -> list[str]:
    folder = page.shelf.settings.profiles_dir
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def audit() -> list[dict[str, Any]]:
    path = audit_path()
    return [json.loads(x) for x in path.read_text().splitlines()] if path.is_file() else []


# ------------------------------------------------------------------ allowed: the paired page


def test_the_paired_page_installs_a_profile(page: Page) -> None:
    with page.client() as ui:
        before = post(ui, PAIR, {})
        assert before.status_code == 200, before.text
        first = ui.cookies[SESSION_COOKIE]
        done = post(ui, CONFIRM, {"code": page.terminal.code()})
        assert done.status_code == 200, done.text
        assert ui.cookies[SESSION_COOKIE] != first, "pairing rotates the session id"
        offered = ui.get(OFFERED, headers={"X-Requested-By": "vth-ui"}).json()
        assert offered["ui_session"]["paired"] is True
        assert offered["kinds"]["profile"]["changes"] == "click"
        review = prepare(ui)
        assert review.status_code == 200, review.text
        assert review.json()["review"]["kind"] == "profile" and installed(page) == []
        applied = post(ui, APPLY, {"confirm_id": review.json()["confirm_id"]})
        assert applied.status_code == 200, applied.text
        job = ui.get(f"/api/v1/plugins/changes/jobs/{applied.json()['job_id']}", headers=UI)
        assert job.json()["state"] == "succeeded", job.text
    assert installed(page) == ["my_spot.yaml"]
    steps = [(x["step"], x["action"], x["result"]) for x in audit()]
    assert steps == [
        ("session", "pair", "prepared"),
        ("session", "confirm", "changed"),
        ("prepare", "install", "prepared"),
        ("apply", "install", "changed"),
    ]


def test_the_code_and_the_session_are_in_no_file_and_no_environment(
    page: Page,
    tmp_path: Path,
) -> None:
    """Nothing a child process inherits or a program can read holds the credential: it lives in
    the server's memory only (the environment children get is this process's)."""
    with page.client() as ui:
        post(ui, PAIR, {})
        code = page.terminal.code()
        assert post(ui, CONFIRM, {"code": code}).status_code == 200
        granted = str(ui.cookies[SESSION_COOKIE])
        assert prepare(ui).status_code == 200
    secrets = (code, code.replace("-", ""), granted)
    for value in os.environ.values():
        assert not any(secret in value for secret in secrets)
    files = [p for p in tmp_path.rglob("*") if p.is_file() and ".git" not in p.parts]
    assert audit_path() in files, "the audit file is read too"
    for path in files:
        data = path.read_bytes()
        assert not any(secret.encode() in data for secret in secrets), path


# ------------------------------------------------------------------ refused: each attacker


def test_a_bot_token_is_refused(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with page.client() as bot:
        token = {**UI, "Authorization": "Bearer vtx_" + "a" * 40}
        refused(prepare(bot, headers=token), "not_ui_session")
        refused(post(bot, PAIR, {}, token), "not_ui_session")
    with page.client() as ui:
        pair(ui, page.terminal)
        token = {**UI, "Authorization": "Bearer vtx_" + "a" * 40}
        refused(prepare(ui, headers=token), "not_ui_session")  # even with the page's cookie
    monkeypatch.setenv("VT_BOT_ID", "b_research")  # the server runs as a bot
    with page.client() as bot:
        refused(post(bot, PAIR, {}), "not_ui_session")
    assert not plugin_ui_session.can_pair({"VT_BOT_ID": "b_research"})
    assert installed(page) == []


def test_a_worker_credential_is_refused(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    with page.client() as worker:
        device = {**UI, "Authorization": "Bearer dev_" + "b" * 40}
        refused(prepare(worker, headers=device), "not_ui_session")
        refused(post(worker, PAIR, {}, device), "not_ui_session")
    monkeypatch.setenv("VT_BOT_ORIGIN", "schedule")
    monkeypatch.setenv("VT_BOT_DIR", "/bots/b_worker")
    with page.client() as worker:
        refused(post(worker, PAIR, {}), "not_ui_session")
    assert not plugin_ui_session.can_pair({"VT_BOT_ORIGIN": "schedule", "VT_BOT_DIR": "/b"})
    assert installed(page) == []


def test_a_worker_child_has_no_terminal_to_read_or_show_a_code() -> None:
    """A scheduled harness runs in a new session (``schedule_runner``): it has no controlling
    terminal, so it can neither be shown a code nor pass the pairing check itself."""
    probe = (
        "from vector_trading.services import plugin_ui_session as s;"
        "print(s.tell_terminal('x'), s.can_pair({}))"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=60,
        start_new_session=True, stdin=subprocess.DEVNULL, check=False,
    )  # fmt: skip
    assert done.stdout.split() == ["False", "False"], done.stderr


def test_a_harness_turn_is_refused(page: Page, monkeypatch: pytest.MonkeyPatch) -> None:
    """A harness on this machine that forges every header of the page can ask for a code, which
    goes to the person's terminal; it cannot read it, and guessing voids the code."""
    with page.client() as harness:
        refused(prepare(harness), "not_ui_session")
        assert post(harness, PAIR, {}).status_code == 200
        for _ in range(4):
            refused(post(harness, CONFIRM, {"code": "AAAA-AAAA"}), "code_wrong")
        refused(post(harness, CONFIRM, {"code": "AAAA-AAAA"}), "code_void")
        refused(post(harness, CONFIRM, {"code": page.terminal.code()}), "code_unknown")
        refused(prepare(harness), "not_ui_session")
    with page.client() as ui:  # the person pairs; the harness's own session gains nothing
        pair(ui, page.terminal)
    with page.client() as harness:
        refused(prepare(harness), "not_ui_session")
    monkeypatch.setenv("VT_BOT_ID", "b_chat")
    monkeypatch.setenv("VT_BOT_ORIGIN", "local")
    with page.client() as harness:
        refused(prepare(harness), "not_ui_session")
    assert installed(page) == []


def test_a_code_asked_by_another_session_is_refused(page: Page) -> None:
    """A program asks for a code; the person, meaning to pair, cannot hand the program's code to
    their page, and the program's session cannot take a code it never saw."""
    with page.client() as program, page.client() as ui:
        assert post(ui, PAIR, {}).status_code == 200  # the page holds a session now
        page.clock.now += plugin_ui_session.CODE_SECONDS
        assert post(program, PAIR, {}).status_code == 200
        refused(post(ui, PAIR, {}), "pairing_pending", "BUSY")
        refused(post(ui, CONFIRM, {"code": page.terminal.code()}), "code_unknown")
        refused(prepare(ui), "not_ui_session")
        refused(prepare(program), "not_ui_session")
    assert installed(page) == []


def test_a_phone_or_a_tablet_cannot_pair(page: Page) -> None:
    """A caller on another machine (a server started with ``--allow-host``) is never the page on
    this machine: no code is shown for it."""
    with page.client("192.168.1.20") as tablet:
        refused(post(tablet, PAIR, {}), "not_local")
        refused(post(tablet, CONFIRM, {"code": "AAAA-AAAA"}), "not_local")
        offered = tablet.get(OFFERED, headers={"X-Requested-By": "vth-ui"}).json()
        assert offered["ui_session"] == {"paired": False, "expires_at": None, "can_pair": False}
    assert page.terminal.told == []


def test_a_plugin_in_the_sandbox_frame_is_refused(page: Page) -> None:
    """``sandbox="allow-scripts"``: the frame's origin is opaque (``Origin: null``), its requests
    are cross-site and a strict cookie is not sent; here it is sent anyway, the worst case."""
    with page.client() as ui:
        pair(ui, page.terminal)
        frame = {**UI, "Origin": "null", "Sec-Fetch-Site": "cross-site"}
        answer = prepare(ui, headers=frame)
        assert answer.status_code == 403, answer.text
        answer = post(ui, PAIR, {}, frame)
        assert answer.status_code == 403, answer.text
    assert installed(page) == []


@pytest.mark.parametrize(
    ("origin", "site"),
    [("http://127.0.0.1:9999", "same-site"), ("https://evil.example", "cross-site")],
)
def test_a_page_from_another_origin_is_refused(page: Page, origin: str, site: str) -> None:
    """Another port of this machine is the same site, so its page's request carries the strict
    cookie; the ``Origin`` and ``Sec-Fetch-Site`` checks refuse it."""
    with page.client() as ui:
        pair(ui, page.terminal)
        other = {**UI, "Origin": origin, "Sec-Fetch-Site": site}
        assert prepare(ui, headers=other).status_code == 403
        assert post(ui, CONFIRM, {"code": "AAAA-AAAA"}, other).status_code == 403
    assert installed(page) == []


def test_a_replayed_session_id_from_before_the_pairing_is_refused(page: Page) -> None:
    """An id seen or planted before the pairing (a cookie set by another port of this machine)
    is not the granted one: pairing rotates it."""
    with page.client() as ui:
        assert post(ui, PAIR, {}).status_code == 200
        planted = str(ui.cookies[SESSION_COOKIE])
        assert post(ui, CONFIRM, {"code": page.terminal.code()}).status_code == 200
    with page.client() as program:
        program.cookies.set(SESSION_COOKIE, planted, domain="127.0.0.1", path="/api/v1/plugins")
        refused(prepare(program), "not_ui_session")
    assert installed(page) == []


def test_an_expired_credential_is_refused(page: Page) -> None:
    with page.client() as ui:
        pair(ui, page.terminal)
        page.clock.now += GRANT_SECONDS
        refused(prepare(ui), "not_ui_session")
        assert ui.get(OFFERED, headers={"X-Requested-By": "vth-ui"}).json()["ui_session"] == {
            "paired": False, "expires_at": None, "can_pair": True,
        }  # fmt: skip
        assert post(ui, PAIR, {}).status_code == 200  # a code expires too
        page.clock.now += plugin_ui_session.CODE_SECONDS
        refused(post(ui, CONFIRM, {"code": page.terminal.code()}), "code_expired")
    assert installed(page) == []


def test_a_grant_that_ends_between_review_and_apply_is_refused(page: Page) -> None:
    with page.client() as ui:
        pair(ui, page.terminal)
        page.clock.now += GRANT_SECONDS - 30
        review = prepare(ui)
        assert review.status_code == 200, review.text
        page.clock.now += 60
        refused(post(ui, APPLY, {"confirm_id": review.json()["confirm_id"]}), "not_ui_session")
    assert installed(page) == []


def test_a_replayed_code_or_a_restart_is_refused(page: Page) -> None:
    with page.client() as ui:
        post(ui, PAIR, {})
        code = page.terminal.code()
        assert post(ui, CONFIRM, {"code": code}).status_code == 200
        refused(post(ui, CONFIRM, {"code": code}), "code_unknown")
        assert prepare(ui).status_code == 200
        page.restart()
        refused(prepare(ui), "not_ui_session")
        refused(post(ui, CONFIRM, {"code": code}), "code_unknown")
    assert installed(page) == []


# ------------------------------------------------------------------ no terminal: terminal only


def test_a_server_with_no_terminal_offers_no_pairing(page: Page) -> None:
    """The desktop sidecar, a server in the background or on Windows: no code can be shown, so
    packages, profiles and datasets stay terminal-only."""
    page.terminal.present = False
    with page.client() as ui:
        refused(post(ui, PAIR, {}), "no_terminal", "UNAVAILABLE")
        offered = ui.get(OFFERED, headers={"X-Requested-By": "vth-ui"}).json()
        assert offered["kinds"]["profile"]["changes"] == "terminal"
        assert offered["kinds"]["profile"]["reason"] == "no_terminal"
        refused(prepare(ui), "not_ui_session")
    assert page.terminal.told == []


def test_the_terminal_line_holds_no_control_character() -> None:
    told: list[str] = []
    clock = Clock()
    ui = UiSessions(
        clock=clock, wall=clock, present=lambda: True, tell=lambda t: told.append(t) or True
    )
    ui.pair("s" * 43, "http://127.0.0.1:8000\x1b]0;owned\x07")
    assert "\x1b" not in told[0] and "\x07" not in told[0]
    assert all(ch.isprintable() or ch == "\n" for ch in told[0])
