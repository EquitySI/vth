#!/usr/bin/env python3
"""End-to-end check of the mobile remote (Spec 30 section 8.3).

Starts a real `vth serve --remote` on loopback with a temporary home and a fake `claude` chat
harness, creates a pairing code with `vth remote pair --json`, then runs the app's own API client
under Node against it: pair with the address from the `link` of the answer and the typed code, `me`, `runs list`, the
reads of the Feed, a streamed `chat send`, a new chat with a chosen harness, model and level, a cancelled `chat send`, a detached
`chat send` whose connection drops and that a re-attach finishes (section 11), a forbidden command,
revoke (which also stops a detached call nobody is attached to) and 401. Finally it stops the server, checks that `server.json` is gone and that the
audit log holds neither the token nor the chat text.

It also reads the pair page and parses its app link with the app's own parser, starts a second
remote server with `--tls`, and checks the served certificate fingerprint from the app link in the
Node runner.
That TLS check is the Node runner pinning the peer certificate; it is not a phone check.

It prepares the bots of the home for the bot steps of the Node runner: the department `research`
and the bot `analyst` with the fake `claude` harness. The runner receives the bot id in
`VT_E2E_BOT`. Before the runner it holds a turn of the fake harness open and reads the field `work` of
the chat: `working`, then `done` (Spec 29 section 5.4). After the runner the instruction file of the bot must start with the generated
marker and the bots audit log must hold no chat text.

A second remote server with a home of its own runs beside the first one, as a second PC of the same phone. It has a fake
sandbox account with the same key. The Node runner pairs with it through the app's own list of computers. The halt of
the first PC, and the Delete of an agent that both have, must not reach the second one; after the first PC revoked the phone, the app shows the date the PC gives,
and the second PC still answers and halts its own account.

Run from the repository root with the project venv: `make mobile-e2e`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from vector_trading.services.bots.instructions import MARKER
from vector_trading.services.chat import get_config_path, update_harness_config
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS

__all__ = ["main"]

ROOT = Path(__file__).resolve().parents[1]
PAIR_RE = re.compile(r"^[0-9A-Z]{4}-[0-9A-Z]{4}$")
DEVICE_RE = re.compile(r"^d_[0-9a-f]{10}$")

#: The department and the bot the Node runner gets in ``VT_E2E_BOT``.
E2E_DEPARTMENT_ID = "research"
E2E_BOT_ID = "analyst"

#: The fake sandbox account the Node runner halts (Spec 30 section 13.2): no venue, no money.
E2E_ACCOUNT_ID = "main"
E2E_ACCOUNT_KEY = f"fake:{E2E_ACCOUNT_ID}"

#: The PC beside the first one, with an account of the same key.
E2E_SECOND_NAME = "mobile-e2e-second-pc"

#: The name the first Node device pairs with; the halt's reason is "halted from <name>".
E2E_DEVICE_NAME = "Mobile E2E phone"

FAKE_HARNESS = '''#!@PYTHON@
"""Fake claude CLI for the mobile E2E check (stream-json, Spec 29 section 6.1)."""

import json
import os
import sys
import time

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (mobile e2e)")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    index = args.index("-p")
    if index + 1 < len(args):
        prompt = args[index + 1]

print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-mobile-e2e"}), flush=True)
if " gate" in prompt or " hold" in prompt or " work" in prompt:
    # Detached chat (Spec 30 section 11): wait for a file the runner writes (gate) or never (hold).
    if " hold" in prompt:
        # Before it waits: a thought and a finished tool call, with a path and a command the phone never shows.
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": "I look at /home/e2e/paper.csv, then BTC/USDT."},
            {"type": "tool_use", "id": "t1", "name": "Bash",
             "input": {"command": "vth runs list --limit 5"}}]}}), flush=True)
        print(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1",
             "content": "/home/e2e/runs.csv: 5 rows"}]}}), flush=True)
    print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
        "delta": {"type": "text_delta", "text": "wait "}}}), flush=True)
    gate = @GATE@ if " gate" in prompt else @HOLD@ if " hold" in prompt else @WORK@
    deadline = time.time() + 120
    while not os.path.exists(gate) and time.time() < deadline:
        time.sleep(0.05)
    print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
        "delta": {"type": "text_delta", "text": "hello " + prompt}}}), flush=True)
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
        "result": "wait hello " + prompt, "session_id": "sess-mobile-e2e"}), flush=True)
    raise SystemExit(0)
if "slow" in prompt:
    print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
        "delta": {"type": "text_delta", "text": "slow "}}}), flush=True)
    time.sleep(600)

print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
    "delta": {"type": "text_delta", "text": "hello "}}}), flush=True)
print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
    "delta": {"type": "text_delta", "text": prompt}}}), flush=True)
# Only this answer tells its use; the ones above end without, as a harness may.
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": "hello " + prompt, "session_id": "sess-mobile-e2e", "total_cost_usd": 0.0125,
    "usage": {"input_tokens": 1200, "output_tokens": 340,
              "cache_creation_input_tokens": 500, "cache_read_input_tokens": 41000}}), flush=True)
'''


class E2EFailure(RuntimeError):
    """A step of the end-to-end scenario failed."""


def _tail(path: Path, lines: int = 20) -> str:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])


def _run(
    argv: list[str],
    *,
    cwd: Path = ROOT,
    timeout: float = 120.0,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - argv is built here, not user input
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )


def _cli(home: Path, *args: str, timeout: float = 180.0) -> dict[str, Any]:
    argv = [sys.executable, "-m", "vector_trading.cli.main", *args, "--home", str(home), "--json"]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    result = _run(argv, timeout=timeout, env=env)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise E2EFailure(
            f"vth {' '.join(args)} failed with code {result.returncode}: "
            f"{detail[-1] if detail else 'no output'}"
        )
    try:
        envelope = json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise E2EFailure(f"vth {' '.join(args)} did not print a JSON envelope: {exc}") from exc
    if not isinstance(envelope, dict) or envelope.get("ok") is not True:
        raise E2EFailure(f"vth {' '.join(args)} returned an error envelope")
    return dict(envelope)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _write_fake_harness(home: Path) -> Path:
    path = home / "fake_claude.py"
    script = (
        FAKE_HARNESS.replace("@PYTHON@", sys.executable)
        .replace("@GATE@", repr(str(home / "e2e-gate")))
        .replace("@HOLD@", repr(str(home / "e2e-hold")))
        .replace("@WORK@", repr(str(home / "e2e-work")))
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def _prepare_home(home: Path) -> None:
    (home / "alphas").mkdir()
    shutil.copyfile(ROOT / "alphas" / "sample_momentum.py", home / "alphas" / "sample_momentum.py")

    print("  data sample")
    _cli(home, "data", "sample")
    print("  backtest sample_momentum")
    _cli(home, "backtest", "--alpha", "sample_momentum", "--dataset", "sample_panel")

    # Only the fake harness may run: every real chat CLI on this computer is turned off.
    for name in sorted(KNOWN_DRIVERS):
        if name != "claude":
            _cli(home, "chat", "harnesses", "set", name, "--disable")
    fake = _write_fake_harness(home)
    # Choosing a harness program works only on a person's own terminal (Spec 29), so the script
    # writes the setting through the service, as the tests do.
    info = update_harness_config(get_config_path(home), "claude", path=str(fake), enabled=True)
    if info.status != "ready":
        raise E2EFailure("the fake claude harness is not ready")
    print("  fake claude harness configured")

    _add_account(home)

    print(f"  department {E2E_DEPARTMENT_ID}")
    _cli(home, "departments", "create", E2E_DEPARTMENT_ID)
    print(f"  bot {E2E_BOT_ID}")
    bot = _cli(
        home,
        "bots",
        "create",
        E2E_BOT_ID,
        "--department",
        E2E_DEPARTMENT_ID,
        "--harness",
        "claude",
    )["data"]
    if bot.get("id") != E2E_BOT_ID or bot.get("department") != E2E_DEPARTMENT_ID:
        raise E2EFailure(f"the bot {E2E_BOT_ID} was not created in {E2E_DEPARTMENT_ID}")
    print(f"  bot {E2E_BOT_ID} in {E2E_DEPARTMENT_ID} with the claude harness")


def _add_account(home: Path) -> None:
    print(f"  connector account {E2E_ACCOUNT_KEY} (fake, sandbox)")
    # The fake connector asks for two fields; these are made-up values for a connector that calls no
    # venue, so the process list may show them.
    _cli(
        home,
        "connectors",
        "add",
        "fake",
        "--account",
        E2E_ACCOUNT_ID,
        "--env",
        "sandbox",
        "--field",
        "api_key=e2e-fake-key",
        "--field",
        "api_secret=e2e-fake-secret",
    )
    # Signed in on the PC, as the Live card needs: the fake connector completes its one step with no venue.
    _cli(
        home,
        "connectors",
        "auth",
        E2E_ACCOUNT_KEY,
        "--field",
        "api_key=e2e-fake-key",
        "--field",
        "api_secret=e2e-fake-secret",
    )


def _session_work(home: Path, title: str) -> dict[str, Any] | None:
    """The field ``work`` of the chat with this title, as ``chat sessions list`` gives it."""
    rows = _cli(home, "chat", "sessions", "list")["data"]["items"]
    row = next((item for item in rows if item["title"] == title), None)
    return None if row is None else row["work"]


def _check_work(home: Path) -> None:
    """A chat reads as ``working`` while its harness runs, then as ``done`` (Spec 29 section 5.4)."""
    text = "e2e held work"
    argv = [sys.executable, "-m", "vector_trading.cli.main", "chat", "send", "--harness", "claude"]
    argv += ["--home", str(home), "--new", "--", "new", text]
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    turn = subprocess.Popen(  # noqa: S603 - argv is built here
        argv, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    try:
        deadline = time.monotonic() + 30
        work = None
        while time.monotonic() < deadline and turn.poll() is None:
            work = _session_work(home, text)
            if work is not None and work["activity"] == "writing":
                break
            time.sleep(0.2)
        if work is None or (work["state"], work["activity"]) != ("working", "writing"):
            raise E2EFailure(f"the chat of a held turn does not read as working: {work}")
        (home / "e2e-work").write_text("", encoding="utf-8")
        if turn.wait(timeout=30) != 0:
            raise E2EFailure(f"the held turn ended with code {turn.returncode}")
        work = _session_work(home, text)
        if work is None or (work["state"], work["activity"]) != ("done", None):
            raise E2EFailure(f"the chat of a finished turn does not read as done: {work}")
    finally:
        if turn.poll() is None:
            turn.kill()
            turn.wait(timeout=5.0)
    print("  chat: work working (writing), then done")


def _ask_for_confirmation(home: Path) -> None:
    """An agent runs a command that needs the person (Spec 30 section 14.14)."""
    argv = [sys.executable, "-m", "vector_trading.cli.main", "paper", "start"]
    argv += ["--alpha", "e2e_private_name", "--feed", "replay:none", "--json"]
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "VT_HOME": str(home),
        "VT_BOT_ID": "father",
        "VT_BOT_ORIGIN": "local",
    }
    result = _run(argv, timeout=60.0, env=env)
    if '"BOT_CONFIRM_REQUIRED"' not in result.stdout:
        raise E2EFailure(f"an agent's command did not ask for a confirmation: {result.stdout}")


def _check_activity(milestones: dict[str, Any]) -> None:
    """The phone read what an agent asks, and marked it read (Spec 30 section 14.14)."""
    listed = milestones.get("activity: list ok") or {}
    if listed.get("agent") != "father" or listed.get("details") != {"command": "paper start"}:
        raise E2EFailure(f"the runner did not find the event of the agent: {listed}")
    read = milestones.get("activity: read ok")
    if not read or (read.get("marked"), read.get("unread")) != (1, 0):
        raise E2EFailure(f"the runner did not mark the event read: {read}")
    print("  activity: list ok")
    print("  activity: read ok")


def _check_usage(home: Path, milestones: dict[str, Any]) -> None:
    """Usage of the app has the sums of the command line for the same time (Spec 41 section 8.6)."""
    seen = milestones.get("usage") or {}
    periods = seen.get("periods") or []
    if len(periods) != 3:
        raise E2EFailure(f"the runner did not read the three periods of Usage: {seen}")
    for period in periods:
        bounds = ("--since", period["since"], "--until", seen["until"])
        data = _cli(home, "usage", "summary", "--by", "harness", *bounds)["data"]
        rows = data["rows"]
        kinds = ("input_tokens", "output_tokens", "cache_tokens")
        sums = {
            "turns": sum(row["turns"] for row in rows),
            "tokens": sum(row[kind] or 0 for row in rows for kind in kinds),
            "cost": round(sum(row["cost_usd"] or 0 for row in rows), 6),
            "silent": data["unknown_turns"],
        }
        read = {**{key: period[key] for key in sums}, "cost": round(period["cost"] or 0, 6)}
        if read != sums or not all(sums.values()):
            raise E2EFailure(f"Usage of the app has {read}, the command line {sums}")
    print(f"  usage: the sums of the app are those of the command line: {sums}")


def _check_plain_http_gets_no_answer(port: int) -> None:
    """Plain HTTP on the TLS port gets no HTTP answer (Spec 30 section 5.9.1)."""
    request = b"GET /healthz HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3.0) as plain:
            plain.settimeout(3.0)
            plain.sendall(request)
            try:
                answer = plain.recv(4096)
            except (ConnectionError, TimeoutError):
                answer = b""
    except (ConnectionError, TimeoutError):
        answer = b""
    if answer.startswith(b"HTTP/") or b"healthz" in answer:
        raise E2EFailure("plain HTTP to the TLS port got an HTTP answer")


def _wait_health(
    port: int,
    proc: subprocess.Popen[bytes],
    *,
    scheme: str = "http",
    cafile: Path | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    url = f"{scheme}://127.0.0.1:{port}/healthz"
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise E2EFailure(f"the remote server exited early with code {proc.returncode}")
        context: ssl.SSLContext | None = None
        if scheme == "https":
            if cafile is None or not cafile.is_file():
                last_error = "the TLS certificate has not been written yet"
                time.sleep(0.1)
                continue
            try:
                context = ssl.create_default_context(cafile=str(cafile))
            except (OSError, ssl.SSLError) as exc:
                last_error = f"cannot load {cafile}: {exc}"
                time.sleep(0.1)
                continue
        try:
            with urllib.request.urlopen(  # noqa: S310 - http(s) URL built here
                url, timeout=1.0, context=context
            ) as response:
                body = json.load(response)
            if body.get("status") == "ok" and body.get("remote") is True:
                return dict(body)
            last_error = f"unexpected health body: {body}"
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            last_error = str(exc)
        time.sleep(0.1)
    raise E2EFailure(
        f"/healthz did not answer with remote=true within {timeout:.0f} s: {last_error}"
    )


def _start_server(
    home: Path,
    port: int,
    out_path: Path,
    err_path: Path,
    *,
    tls: bool = False,
    name: str = "mobile-e2e-pc",
) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONUNBUFFERED"] = "1"
    argv = [
        sys.executable,
        "-m",
        "vector_trading.cli.main",
        "serve",
        "--remote",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        *(["--tls"] if tls else []),
        "--home",
        str(home),
        "--name",
        name,
    ]
    with out_path.open("wb") as out, err_path.open("wb") as err:
        return subprocess.Popen(  # noqa: S603 - argv and file handles are built here
            argv,
            cwd=ROOT,
            env=env,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )


def _stop_server(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5.0)


def _node_binary() -> str:
    node = shutil.which("node")
    if node is None:
        raise E2EFailure("node is not on PATH; install Node.js 22.15 or newer")
    result = _run([node, "--version"], timeout=10.0)
    version = result.stdout.strip().lstrip("v")
    try:
        major_s, minor_s, *_ = version.split(".")
        major, minor = int(major_s), int(minor_s)
    except ValueError as exc:
        raise E2EFailure(f"could not read the Node.js version: {version!r}") from exc
    supported = major >= 24 or (major == 23 and minor >= 5) or (major == 22 and minor >= 15)
    if not supported:
        raise E2EFailure(f"Node.js {version} is too old; the runner needs 22.15 or newer")
    if not (
        ROOT / "apps" / "mobile" / "node_modules" / "@babel" / "core" / "package.json"
    ).exists():
        raise E2EFailure("apps/mobile/node_modules is missing; run: cd apps/mobile && npm ci")
    return node


def _revoke(home: Path, device_id: str) -> None:
    data = _cli(home, "remote", "revoke", device_id)["data"]
    if data.get("revoked") != [device_id]:
        raise E2EFailure(f"revoke did not report {device_id}")


def _node_env(
    code: str, link: str, app_link: str, chat_text: str, slow_text: str, server_name: str
) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "VT_E2E_PAIR_CODE": code,
            "VT_E2E_PAIR_LINK": link,
            "VT_E2E_APP_LINK": app_link,
            "VT_E2E_CHAT_TEXT": chat_text,
            "VT_E2E_SLOW_TEXT": slow_text,
            "VT_E2E_DEVICE_NAME": E2E_DEVICE_NAME,
            "VT_E2E_PLATFORM": "android",
            "VT_E2E_SERVER_NAME": server_name,
            "VT_E2E_BOT": E2E_BOT_ID,
            "VT_E2E_ACCOUNT": E2E_ACCOUNT_KEY,
        }
    )
    return env


def _tls_node_env(
    link: str, app_link: str, code: str, cert_path: Path, fingerprint: str, server_name: str
) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "VT_E2E_TLS_LINK": link,
            "VT_E2E_TLS_APP_LINK": app_link,
            "VT_E2E_TLS_CODE": code,
            "VT_E2E_TLS_CERT": str(cert_path),
            "VT_E2E_TLS_FP": fingerprint,
            "VT_E2E_DEVICE_NAME": "Mobile E2E TLS phone",
            "VT_E2E_PLATFORM": "android",
            "VT_E2E_SERVER_NAME": server_name,
        }
    )
    return env


def _run_node_runner(
    runner: Path,
    home: Path,
    port: int,
    env: dict[str, str],
    err_path: Path,
    *,
    label: str = "node",
) -> dict[str, Any]:
    node = _node_binary()
    register = ROOT / "apps" / "mobile" / "e2e" / "register.mjs"
    argv = [
        node,
        "--import",
        str(register),
        str(runner),
        "--home",
        str(home),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]

    milestones: dict[str, dict[str, Any]] = {}
    with err_path.open("wb") as err:
        proc = subprocess.Popen(  # noqa: S603 - argv is built here, not user input
            argv,
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            text=True,
        )
        if proc.stdout is None or proc.stdin is None:
            raise E2EFailure(f"the {label} runner has no stdin or stdout pipe")
        stdout = proc.stdout
        stdin = proc.stdin
        lines: queue.Queue[str | None] = queue.Queue()

        def pump() -> None:
            for line in stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=pump, name=f"{label}-e2e-output", daemon=True).start()
        deadline = time.monotonic() + 180.0
        revoked = False
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise E2EFailure(f"the {label} runner timed out")
                try:
                    line = lines.get(timeout=remaining)
                except queue.Empty:
                    raise E2EFailure(f"the {label} runner timed out") from None
                if line is None:
                    break
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    raise E2EFailure(
                        f"the {label} runner printed a non-JSON line: {line.strip()!r}"
                    ) from None
                name = str(event.get("event", ""))
                print(f"  {label} {json.dumps(event, sort_keys=True)}")
                milestones[name] = event
                if name == "need_code":
                    # A new code ends the unused ones, so the second one is made only now.
                    stdin.write(f"{_cli(home, 'remote', 'pair')['data']['code']}\n")
                    stdin.flush()
                if name == "ready":
                    device_id = str(event.get("device_id", ""))
                    if not DEVICE_RE.match(device_id):
                        raise E2EFailure(
                            f"the {label} runner reported a bad device id: {device_id}"
                        )
                    _revoke(home, device_id)
                    revoked = True
                    stdin.write("revoked\n")
                    stdin.flush()
                if name == "failed":
                    raise E2EFailure(f"the {label} runner failed: {event.get('error')}")
            proc.wait(timeout=20.0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)
    if proc.returncode != 0:
        raise E2EFailure(
            f"the {label} runner exited with code {proc.returncode}: {_tail(err_path)}"
        )
    if not revoked:
        raise E2EFailure(f"the {label} runner never reached the revoke step")
    if "ok" not in milestones:
        raise E2EFailure(f"the {label} runner did not report success")
    return milestones


def _run_node(
    home: Path,
    port: int,
    code: str,
    link: str,
    app_link: str,
    chat_text: str,
    slow_text: str,
    server_name: str,
    err_path: Path,
    with_link_check: bool,
    second: dict[str, Any],
) -> dict[str, Any]:
    env = _node_env(code, link, app_link, chat_text, slow_text, server_name)
    env["VT_E2E_SECOND_LINK"] = str(second["link"])
    env["VT_E2E_SECOND_CODE"] = str(second["code"])
    if with_link_check:
        env["VT_E2E_WITH_LINK"] = "1"
    runner = ROOT / "apps" / "mobile" / "e2e" / "runner.ts"
    return _run_node_runner(runner, home, port, env, err_path)


def _run_tls_node(
    home: Path,
    port: int,
    link: str,
    app_link: str,
    code: str,
    cert_path: Path,
    fingerprint: str,
    server_name: str,
    err_path: Path,
    with_link_check: bool,
) -> dict[str, Any]:
    env = _tls_node_env(link, app_link, code, cert_path, fingerprint, server_name)
    if with_link_check:
        env["VT_E2E_WITH_LINK"] = "1"
    runner = ROOT / "apps" / "mobile" / "e2e" / "tls.ts"
    return _run_node_runner(runner, home, port, env, err_path, label="node tls")


def _certificate_fingerprint(cert_path: Path) -> str:
    pem = cert_path.read_text(encoding="ascii")
    der = ssl.PEM_cert_to_DER_cert(pem)
    return hashlib.sha256(der).hexdigest()


def _check_audit(home: Path, code: str, texts: list[str], *, min_lines: int = 6) -> int:
    audit_path = home / "remote" / "audit.log"
    if not audit_path.exists():
        raise E2EFailure("the audit log was not written")
    audit = audit_path.read_text(encoding="utf-8", errors="replace")
    if code in audit or code.replace("-", "") in audit:
        raise E2EFailure("the audit log holds the pairing code")
    for text in texts:
        if text in audit:
            raise E2EFailure("the audit log holds chat text")
    if re.search(r"authorization|bearer", audit, re.IGNORECASE):
        raise E2EFailure("the audit log holds an authorization header")
    lines = [line for line in audit.splitlines() if line.strip()]
    if len(lines) < min_lines:
        raise E2EFailure(f"the audit log has only {len(lines)} lines")
    return len(lines)


def _check_new_chat(home: Path, milestones: dict[str, Any]) -> None:
    """The Feed was read, and the PC holds the chat the phone made with what the person chose."""
    feed = milestones.get("feed") or {}
    if feed.get("accounts") != 1 or not feed.get("agents") or not feed.get("chats"):
        raise E2EFailure(f"the runner did not read the Feed: {feed}")
    made = milestones.get("chat_new") or {}
    session_id = str(made.get("session_id", ""))
    rows = _cli(home, "chat", "sessions", "list")["data"]["items"]
    row = next((item for item in rows if item["id"] == session_id), None)
    if row is None:
        raise E2EFailure(f"the PC does not hold the new chat of the phone: {made}")
    chosen = (row["harness"], row["model"], row["reasoning"])
    if chosen != (made.get("harness"), made.get("model"), made.get("reasoning")):
        raise E2EFailure(f"the new chat of the phone answers with {chosen}")
    print(f"  feed: read; new chat: {' '.join(map(str, chosen))}")
    if not (milestones.get("chat_search") or {}).get("hits"):
        raise E2EFailure("the search through the messages found no chat")
    renewed = milestones.get("chat_home") or {}
    homes = {item["id"]: item["home"] for item in rows if item["bot_id"] == E2E_BOT_ID}
    if homes.get(str(renewed.get("home"))) is not True:
        raise E2EFailure(f"the PC has another Home than the phone renewed: {renewed}")
    if homes.get(str(renewed.get("previous")), False) is not False:
        raise E2EFailure(f"the old Home still is the Home: {renewed}")
    print("  chat: found by a word of a message; Home renewed once, the second time refused")


def _check_detached(home: Path, milestones: dict[str, Any]) -> None:
    """Spec 30 section 11: the runner re-attached, and the revoke stopped the held call."""
    detached = milestones.get("chat_detached")
    if not detached or detached.get("other_device") != "CALL_NOT_FOUND":
        raise E2EFailure("the runner did not re-attach to a detached chat call")
    held = milestones.get("chat_held")
    if not held:
        raise E2EFailure("the runner did not leave a detached call running for the revoke")
    if not {"reasoning", "tool"} <= set(held.get("rows") or []):
        raise E2EFailure(f"the held call gave the phone no thought or no tool row: {held}")
    audit = home / "remote" / "audit.log"
    deadline = time.monotonic() + 15.0
    while True:
        lines = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
        stopped = [
            line for line in lines if line["route"] == "stream" and line.get("reason") == "revoked"
        ]
        if stopped:
            break
        if time.monotonic() > deadline:
            raise E2EFailure("the revoke did not stop the detached call within 15 s")
        time.sleep(0.1)
    if stopped[-1]["code"] != "CANCELLED" or stopped[-1]["ok"] is not False:
        raise E2EFailure("the detached call of the revoked device did not end CANCELLED")
    attaches = [line for line in lines if line["route"] == "attach"]
    if not any(line["status"] == 200 for line in attaches):
        raise E2EFailure("the audit log has no attach line")
    if not any(line.get("code") == "CALL_NOT_FOUND" for line in attaches):
        raise E2EFailure("the audit log has no CALL_NOT_FOUND attach line")
    print(
        f"  detached chat: re-attached after seq {detached['after']}, "
        f"{detached['replayed']} events replayed; another device got CALL_NOT_FOUND; "
        "the held call gave a thought and a tool row; the revoke stopped it"
    )


def _check_halt(home: Path, milestones: dict[str, Any]) -> None:
    """Spec 30 section 13.2 and Spec 16 section 18.40: the phone read the Live card of the fake account through the app's
    own module, halted the account, and could not resume it."""
    live = milestones.get("live")
    if not live or live.get("key") != E2E_ACCOUNT_KEY or live.get("currency") is None:
        raise E2EFailure(f"the runner did not read the Live card of the fake account: {live}")
    halt = milestones.get("halt")
    if not halt or halt.get("key") != E2E_ACCOUNT_KEY or halt.get("halted") is not True:
        raise E2EFailure("the runner did not halt the fake account")
    reason = f"halted from {E2E_DEVICE_NAME}"
    refused = milestones.get("halt_refused", {}).get("commands")
    expected = [
        f"connectors {name}" for name in ("resume", "enable", "disable", "submit", "cancel")
    ]
    if refused != expected:
        raise E2EFailure(f"the phone's refused commands are {refused}, not {expected}")

    accounts = _cli(home, "connectors", "accounts")["data"]["accounts"]
    account = next((item for item in accounts if item["key"] == E2E_ACCOUNT_KEY), None)
    if account is None or account.get("halted") is not True:
        raise E2EFailure("connectors accounts on the PC does not show the account halted")
    log = _cli(home, "connectors", "log", E2E_ACCOUNT_KEY)["data"]["items"]
    halts = [item for item in log if item.get("kind") == "halt"]
    if len(halts) != 1 or halts[0].get("reason") != reason:
        raise E2EFailure("the account's log does not hold one halt with the device's name")
    if not str(halts[0].get("actor", "")).startswith("device:"):
        raise E2EFailure("the halt in the account's log is not by a device")
    if any(item.get("kind") == "resume" for item in log):
        raise E2EFailure("the account's log holds a resume")

    # The audit log: the Live card's three reads went through, none was refused, and the device sent exactly one halt.
    device_id = milestones.get("paired", {}).get("device_id")
    if not isinstance(device_id, str) or not DEVICE_RE.match(device_id):
        raise E2EFailure("the runner did not report its device id")
    audit = home / "remote" / "audit.log"
    lines = [
        json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    mine = [line for line in lines if line.get("device_id") == device_id]
    for command in ("connectors accounts", "connectors account", "connectors orders"):
        calls = [line for line in mine if line.get("command") == command]
        if not any(line["status"] == 200 and line["ok"] is True for line in calls):
            raise E2EFailure(f"the audit log has no {command} line that went through")
        if any(line.get("code") == "FORBIDDEN_COMMAND" for line in calls):
            raise E2EFailure(f"the audit log has a refused {command} line")
    halted = [line for line in mine if line.get("command") == "connectors halt"]
    if len(halted) != 1 or halted[0]["status"] != 200 or halted[0]["ok"] is not True:
        raise E2EFailure(f"the audit log does not hold exactly one halt from the device: {halted}")
    print(
        f"  live: {E2E_ACCOUNT_KEY} read ({live['currency']}); halted from the phone ({reason}), "
        "one halt in the audit log; resume refused"
    )


def _check_two(home: Path, second_home: Path, milestones: dict[str, Any]) -> None:
    """Spec 30 section 6.5: the first PC ended the phone's pairing and the second one did not; each halt is on its own PC."""
    names = milestones.get("two_computers", {}).get("names")
    if names != ["mobile-e2e-pc", E2E_SECOND_NAME]:
        raise E2EFailure(f"the runner's list of computers is {names}")
    if milestones.get("halt_of_two", {}).get("second") is not False:
        raise E2EFailure("the runner did not report the second PC's account as not halted")
    twin = milestones.get("agent_of_two", {}).get("id")
    held = [
        twin in {item["id"] for item in _cli(pc, "bots", "list")["data"]["items"]}
        for pc in (home, second_home)
    ]
    if held != [False, True]:
        raise E2EFailure(f"the Delete of agent {twin} on the first PC left it on the two as {held}")

    device_id = milestones["paired"]["device_id"]
    devices = {item["id"]: item for item in _cli(home, "remote", "devices")["data"]["items"]}
    ended = milestones.get("revoked_of_two", {})
    if not ended.get("revoked_at") or ended["revoked_at"] != devices[device_id]["revoked_at"]:
        raise E2EFailure(f"the app does not show the date of the revoke: {ended}")
    second_id = milestones["two_computers"]["second_device_id"]
    second_devices = _cli(second_home, "remote", "devices")["data"]["items"]
    if [(item["id"], item["revoked"]) for item in second_devices] != [(second_id, False)]:
        raise E2EFailure("the second PC does not list the phone once, as active")

    log = _cli(second_home, "connectors", "log", E2E_ACCOUNT_KEY)["data"]["items"]
    halts = [item for item in log if item.get("kind") == "halt"]
    if [item.get("actor") for item in halts] != [f"device:{second_id}"]:
        raise E2EFailure(f"the second PC's log does not hold its own halt alone: {halts}")
    print(
        f"  two computers: {ended['revoked']} ended the pairing at {ended['revoked_at']}; "
        f"{ended['working']} still answers; each has the one halt meant for it"
    )


def _check_alerts(home: Path, milestones: dict[str, Any]) -> None:
    """Spec 30 sections 14.7 to 14.9: the phone read the alerts and marked them read."""
    count = milestones.get("alerts_count")
    if not count or count.get("unread") != 2 or count.get("worst") != "warning":
        raise E2EFailure(f"the runner did not count two unread alerts, worst warning: {count}")
    listed = milestones.get("alerts_list")
    if (
        not listed
        or listed.get("kind") != "live_halted"
        or listed.get("ref") != E2E_ACCOUNT_KEY
        or listed.get("link") != f"/live/accounts?account={E2E_ACCOUNT_KEY}"
    ):
        raise E2EFailure(f"the runner did not find the halt alert first: {listed}")
    read = milestones.get("alerts_read")
    if (
        not read
        or read.get("marked") != 2
        or read.get("unread") != 0
        or read.get("id") != listed["first"]
    ):
        raise E2EFailure(f"the runner did not mark both alerts read: {read}")
    refused = milestones.get("alerts_before_refused")
    if (
        not refused
        or refused.get("status") != 403
        or refused.get("kind") != "FORBIDDEN_COMMAND"
        or refused.get("command") != "alerts read"
    ):
        raise E2EFailure(
            f"alerts read --before was not refused with 403 FORBIDDEN_COMMAND: {refused}"
        )

    # The PC sees the same: the halt alert is read, and nothing is unread.
    data = _cli(home, "alerts", "list")["data"]
    if data["unread"] != 0 or data["worst"] is not None:
        raise E2EFailure("vth alerts list on the PC still shows an unread alert")
    halt = next((item for item in data["items"] if item["id"] == listed["first"]), None)
    if halt is None or halt["kind"] != "live_halted" or halt["read"] is not True:
        raise E2EFailure("vth alerts list on the PC does not show the halt alert read")
    if not halt.get("read_at"):
        raise E2EFailure("the halt alert has no read_at on the PC")
    if any(item["read"] is not True for item in data["items"]):
        raise E2EFailure("an alert is still unread on the PC after Mark all read")

    # The audit log names the phone's device for the read, and for the refused option.
    device_id = milestones.get("paired", {}).get("device_id")
    if not isinstance(device_id, str) or not DEVICE_RE.match(device_id):
        raise E2EFailure("the runner did not report its device id")
    audit = home / "remote" / "audit.log"
    lines = [
        json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    reads = [
        line
        for line in lines
        if line.get("command") == "alerts read" and line.get("device_id") == device_id
    ]
    if not any(
        line["route"] == "cli" and line["status"] == 200 and line["ok"] is True for line in reads
    ):
        raise E2EFailure("the audit log has no alerts read line with the device's id")
    if not any(line["status"] == 403 and line.get("code") == "FORBIDDEN_COMMAND" for line in reads):
        raise E2EFailure("the audit log has no refused alerts read line with the device's id")
    print(
        f"  alerts: 2 unread (worst warning); {listed['first']} live_halted for {E2E_ACCOUNT_KEY}; "
        "marked 2 read; alerts read --before refused (403); the PC and the audit log agree"
    )


def _check_server_json_gone(home: Path) -> None:
    path = home / "remote" / "server.json"
    if path.exists():
        raise E2EFailure("server.json was not removed when the server stopped")


def _check_bots(home: Path, texts: list[str]) -> None:
    """Check the bots of the home: the instruction file of the bot and the bots audit log."""
    instruction = home / "bots" / E2E_BOT_ID / "CLAUDE.md"
    if instruction.exists():
        content = instruction.read_text(encoding="utf-8", errors="replace")
        if not content.startswith(MARKER):
            raise E2EFailure(f"{instruction.name} of bot '{E2E_BOT_ID}' has no generated marker")
        print(f"  {instruction.name} of bot '{E2E_BOT_ID}' starts with the marker")
    else:
        print(f"  no {instruction.name} yet: the runner did not chat with the bot")

    audit_path = home / "bots" / "audit.log"
    if not audit_path.exists():
        raise E2EFailure("the bots audit log was not written")
    audit = audit_path.read_text(encoding="utf-8", errors="replace")
    for text in texts:
        if text in audit:
            raise E2EFailure("the bots audit log holds chat text")
    lines = [line for line in audit.splitlines() if line.strip()]
    print(f"  bots audit log {len(lines)} lines, no chat text")


def _check_bot_sessions(milestones: dict[str, Any]) -> None:
    """The Bot screen's argv lists the bot's sessions in ``data.items`` (Spec 31 section 9.2)."""
    listed = milestones.get("bots: sessions list ok")
    if listed is None:
        raise E2EFailure("the Node runner did not list the sessions of the bot")
    if listed.get("bot") != E2E_BOT_ID:
        raise E2EFailure(f"the session list reported another bot: {listed.get('bot')}")
    total = listed.get("total")
    if not isinstance(total, int) or total < 1:
        raise E2EFailure(f"the session list of the bot is empty: {listed}")
    chat = milestones.get(f"bots: chat with {E2E_BOT_ID} ok") or {}
    if listed.get("session_id") != chat.get("session_id"):
        raise E2EFailure("the session list does not hold the session of the bot chat")
    print("  bots: sessions list ok")


def _check_agent_setup(milestones: dict[str, Any]) -> None:
    """The phone sets up an agent; destroying one and starting an account stay refused (D-150)."""
    for name in ("bots: create ok", "bots: edit ok", "bots: delete ok"):
        if not (milestones.get(name) or {}).get("id"):
            raise E2EFailure(f"the runner did not report '{name}'")
        print(f"  {name}")
    for name in ("bots: purge refused (403)", "connectors: enable refused (403)"):
        refused = milestones.get(name) or {}
        if (refused.get("status"), refused.get("kind")) != (403, "FORBIDDEN_COMMAND"):
            raise E2EFailure(f"the runner did not see '{name}': {refused}")
        print(f"  {name}")


def _check_schedules(milestones: dict[str, Any]) -> None:
    """The phone writes the bot's soul and adds a schedule, but no command and no delete (D-150)."""
    listed = milestones.get("schedules: list ok")
    if listed is None:
        raise E2EFailure("the Node runner did not list the schedules of the bot")
    if listed.get("bot") != E2E_BOT_ID:
        raise E2EFailure(f"the schedule list reported another bot: {listed.get('bot')}")
    if not isinstance(listed.get("total"), int):
        raise E2EFailure("the schedule list reported no total")
    for name in ("soul: set ok", "schedules: preview ok", "schedules: add ok"):
        if name not in milestones:
            raise E2EFailure(f"the Node runner did not report '{name}'")
    for name in ("schedules: command refused (403)", "schedules: delete refused (403)"):
        refused = milestones.get(name) or {}
        if (refused.get("status"), refused.get("kind")) != (403, "FORBIDDEN_COMMAND"):
            raise E2EFailure(f"the Node runner did not see '{name}': {refused}")
        print(f"  {name}")
    print("  soul: set ok; schedules: list ok, preview ok, add ok")


def run(*, keep: bool, with_link_check: bool, with_tls_check: bool) -> int:
    home = Path(tempfile.mkdtemp(prefix="vt-mobile-e2e-")).resolve()
    port = _free_port()
    out_path = home / "server.out"
    err_path = home / "server.err"
    node_err = home / "node.err"
    second_home = home / "second-pc"
    second_err_path = home / "second-server.err"
    server: subprocess.Popen[bytes] | None = None
    second_server: subprocess.Popen[bytes] | None = None
    try:
        print(f"remote E2E in {home}")
        _prepare_home(home)
        _check_work(home)
        _ask_for_confirmation(home)

        print(f"  serve --remote on 127.0.0.1:{port}")
        server = _start_server(home, port, out_path, err_path)
        health = _wait_health(port, server)
        print(f"  /healthz {json.dumps(health, sort_keys=True)}")

        pair = _cli(home, "remote", "pair")["data"]
        code = str(pair["code"])
        link = str(pair["link"])
        if not PAIR_RE.match(code):
            raise E2EFailure(f"vth remote pair returned a bad code: {code}")
        if pair.get("server_running") is not True or int(pair.get("port", 0)) != port:
            raise E2EFailure("vth remote pair did not read the live server.json")
        if link != f"http://127.0.0.1:{port}/pair":
            raise E2EFailure(f"vth remote pair returned another link: {link}")
        print(f"  pairing code {code} (valid {pair['ttl_seconds']} s) at {link}")

        second_port = _free_port()
        second_home.mkdir()
        print(f"  serve --remote on 127.0.0.1:{second_port} (the second PC)")
        _add_account(second_home)
        second_server = _start_server(
            second_home,
            second_port,
            home / "second-server.out",
            second_err_path,
            name=E2E_SECOND_NAME,
        )
        _wait_health(second_port, second_server)
        second = _cli(second_home, "remote", "pair")["data"]
        if second.get("link") != f"http://127.0.0.1:{second_port}/pair":
            raise E2EFailure(f"vth remote pair of the second PC returned {second.get('link')}")

        suffix = uuid.uuid4().hex[:12]
        chat_text = f"mobile e2e hello {suffix}"
        slow_text = f"mobile e2e slow {suffix}"
        milestones = _run_node(
            home,
            port,
            code,
            link,
            str(pair["app_link"]),
            chat_text,
            slow_text,
            str(pair.get("name", "")),
            node_err,
            with_link_check,
            second,
        )
        _check_new_chat(home, milestones)
        _check_detached(home, milestones)
        _check_halt(home, milestones)
        _check_two(home, second_home, milestones)
        _check_alerts(home, milestones)
        _check_activity(milestones)
        _check_usage(home, milestones)

        print("  checking the bot of the home")
        _check_bots(home, [chat_text, slow_text])
        _check_bot_sessions(milestones)
        _check_agent_setup(milestones)
        _check_schedules(milestones)

        print("  stopping the servers")
        _stop_server(server)
        server = None
        _stop_server(second_server)
        second_server = None
        _check_server_json_gone(home)
        _check_server_json_gone(second_home)
        print("  server.json removed")

        lines = _check_audit(home, code, [chat_text, slow_text])
        print(f"  audit log {lines} lines, no code, no chat text, no authorization header")
        second_lines = _check_audit(second_home, str(second["code"]), [chat_text, slow_text])
        print(f"  audit log of the second PC {second_lines} lines, the same")

        tls_milestones: dict[str, Any] = {}
        if with_tls_check:
            tls_port = _free_port()
            tls_out_path = home / "tls-server.out"
            tls_err_path = home / "tls-server.err"
            tls_node_err = home / "tls-node.err"
            cert_path = home / "remote" / "tls" / "cert.pem"

            print(f"  serve --remote --tls on 127.0.0.1:{tls_port}")
            server = _start_server(
                home, tls_port, tls_out_path, tls_err_path, tls=True, name="mobile-e2e-tls-pc"
            )
            tls_health = _wait_health(tls_port, server, scheme="https", cafile=cert_path)
            print(f"  /healthz https {json.dumps(tls_health, sort_keys=True)}")
            _check_plain_http_gets_no_answer(tls_port)
            print("  plain HTTP to the TLS port got no answer")

            info_path = home / "remote" / "server.json"
            try:
                info = json.loads(info_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise E2EFailure(f"cannot read the TLS server.json: {exc}") from exc
            if info.get("scheme") != "https":
                raise E2EFailure("the TLS server.json does not say scheme=https")
            fingerprint = info.get("fp")
            if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
                raise E2EFailure("the TLS server.json has no valid certificate fingerprint")
            actual_fingerprint = _certificate_fingerprint(cert_path)
            if actual_fingerprint != fingerprint:
                raise E2EFailure("server.json fp is not the SHA-256 of the certificate on disk")
            print(f"  certificate sha256 {fingerprint}")

            tls_pair = _cli(home, "remote", "pair")["data"]
            tls_code = str(tls_pair["code"])
            tls_link = str(tls_pair["link"])
            if not PAIR_RE.match(tls_code):
                raise E2EFailure(f"vth remote pair returned a bad TLS code: {tls_code}")
            if (
                tls_pair.get("server_running") is not True
                or int(tls_pair.get("port", 0)) != tls_port
            ):
                raise E2EFailure("vth remote pair did not read the live TLS server.json")
            tls_app_link = str(tls_pair["app_link"])
            if tls_link != f"https://127.0.0.1:{tls_port}/pair":
                raise E2EFailure(f"vth remote pair returned another TLS link: {tls_link}")
            if not tls_app_link.endswith(f"&fp={fingerprint}"):
                raise E2EFailure("the TLS app link does not carry the fingerprint")
            print(f"  TLS pairing code {tls_code} (app link carries fp)")

            tls_milestones = _run_tls_node(
                home,
                tls_port,
                tls_link,
                tls_app_link,
                tls_code,
                cert_path,
                fingerprint,
                str(tls_pair.get("name", "")),
                tls_node_err,
                with_link_check,
            )

            print("  stopping the TLS server")
            _stop_server(server)
            server = None
            _check_server_json_gone(home)
            print("  server.json removed (TLS)")

            tls_lines = _check_audit(home, tls_code, [], min_lines=4)
            if tls_lines <= lines:
                raise E2EFailure("the TLS requests were not written to the audit log")
            print(
                f"  TLS audit log {tls_lines} lines, no code, no authorization header "
                "(Node runner certificate check, not a phone)"
            )
        else:
            print("  SKIP TLS check: disabled with --no-tls-check")
        if not with_link_check:
            print("  SKIP link parser check: disabled with --no-link-check")

        print(f"  node steps: {', '.join(sorted(milestones))}")
        if tls_milestones:
            print(f"  TLS node steps: {', '.join(sorted(tls_milestones))}")

        print("E2E PASSED")
        return 0
    except E2EFailure as exc:
        print(f"E2E FAILED: {exc}", file=sys.stderr)
        for running in (server, second_server):
            if running is not None:
                _stop_server(running)
        for path in (
            err_path,
            second_err_path,
            node_err,
            home / "tls-server.err",
            home / "tls-node.err",
        ):
            if path.exists() and _tail(path):
                print(f"{path.name}:\n{_tail(path)}", file=sys.stderr)
        return 1
    finally:
        for running in (server, second_server):
            if running is not None:
                _stop_server(running)
        if keep:
            print(f"kept {home}")
        else:
            shutil.rmtree(home, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mobile remote end-to-end check (Spec 30 section 8.3)"
    )
    parser.add_argument(
        "--keep", action="store_true", help="Keep the temporary home for inspection."
    )
    parser.add_argument(
        "--with-link-check",
        dest="with_link_check",
        action="store_true",
        default=True,
        help="Parse the pairing link with the app parser (default: on).",
    )
    parser.add_argument(
        "--no-link-check",
        dest="with_link_check",
        action="store_false",
        help="Skip the pairing link parser check.",
    )
    parser.add_argument(
        "--with-tls-check",
        dest="with_tls_check",
        action="store_true",
        default=True,
        help="Run the HTTPS server and certificate fingerprint check (default: on).",
    )
    parser.add_argument(
        "--no-tls-check",
        dest="with_tls_check",
        action="store_false",
        help="Skip the TLS server and certificate fingerprint check.",
    )
    args = parser.parse_args(argv)
    return run(
        keep=args.keep, with_link_check=args.with_link_check, with_tls_check=args.with_tls_check
    )


if __name__ == "__main__":
    raise SystemExit(main())
