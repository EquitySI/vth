"""``vth serve --remote`` as a phone reaches it: the request's ``Authorization`` headers.

A real server process on loopback, a device paired with ``vth remote pair``, and raw HTTP/1.1
requests (``http.client`` sends each header as written, so two ``Authorization`` lines reach the
server as two). One ``Bearer`` header is answered as before; two or more get 401 with the usual
error body and an ``UNAUTHORIZED`` audit line, which holds no token.
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from vector_trading.services.remote import remote_dir

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("VT_HOME", "VT_BOT_ID")}
    env["PYTHONPATH"] = str(ROOT)
    return env


def _vth(home: Path, *args: str) -> dict[str, Any]:
    argv = [sys.executable, "-m", "vector_trading.cli.main", *args, "--home", str(home), "--json"]
    done = subprocess.run(argv, env=_env(), capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    data: dict[str, Any] = json.loads(done.stdout)["data"]
    return data


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[Path, int]]:
    home = tmp_path / "home"
    port = _free_port()
    argv = [sys.executable, "-m", "vector_trading.cli.main", "serve", "--remote"]
    argv += ["--host", "127.0.0.1", "--port", str(port), "--home", str(home)]
    proc = subprocess.Popen(
        argv, env=_env(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
    )
    try:
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
            try:
                live = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1.0)
                if live.status_code == 200 and live.json().get("remote") is True:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        else:
            pytest.fail("vth serve --remote did not answer /healthz within 30 s")
        yield home, port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=15)


def _pair(home: Path, port: int) -> str:
    code = _vth(home, "remote", "pair")["code"]
    resp = httpx.post(
        f"http://127.0.0.1:{port}/api/v1/remote/pair",
        json={"code": code, "device_name": "Test phone", "platform": "ios"},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["token"])


def _get(port: int, path: str, authorization: list[str]) -> tuple[int, dict[str, str], Any]:
    """``GET path`` with one ``Authorization`` line per value, each sent as written."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.putrequest("GET", path)
        for value in authorization:
            conn.putheader("Authorization", value)
        conn.endheaders()
        resp = conn.getresponse()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, headers, json.loads(resp.read())
    finally:
        conn.close()


def test_two_authorization_headers_get_401_from_a_real_server(server: tuple[Path, int]) -> None:
    home, port = server
    token = _pair(home, port)
    bearer = f"Bearer {token}"

    status, _, me = _get(port, "/api/v1/remote/me", [bearer])
    assert status == 200
    device_id = me["device_id"]
    status, _, missing = _get(port, "/api/v1/remote/me", [])
    assert status == 401

    for values in ([bearer, bearer], [bearer, "Bearer " + "x" * 43], ["Bearer nope", bearer]):
        status, headers, body = _get(port, "/api/v1/remote/me", values)
        assert status == 401, body
        assert {**body["error"], "request_id": ""} == {**missing["error"], "request_id": ""}
        assert body["error"]["kind"] == "UNAUTHORIZED"
        assert headers["www-authenticate"] == "Bearer"

    status, _, again = _get(port, "/api/v1/remote/me", [bearer])
    assert status == 200 and again["device_id"] == device_id

    audit = (remote_dir(home) / "audit.log").read_text()
    lines = [json.loads(line) for line in audit.splitlines()]
    refused = [(x["status"], x["code"], x["device_id"]) for x in lines if x["status"] == 401]
    assert refused == [(401, "UNAUTHORIZED", None)] * 4
    assert token not in audit
    devices = _vth(home, "remote", "devices")
    assert [(d["id"], d["revoked"]) for d in devices["items"]] == [(device_id, False)]
