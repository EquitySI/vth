"""Tests for `pbt remote` commands and `pbt serve --remote` (Spec 30 §5, Spec 28)."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.cli.conftest import Out
from vector_trading.services.remote import remote_dir
from vector_trading.services.remote.server_json import write_server_json
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.remote.tls import ensure_tls


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    data = out.json()
    assert data["ok"] is True
    return data["data"]


# -- pbt remote pair ------------------------------------------------------------------------------


def test_remote_pair_requires_host_and_port_when_no_server_running(pbt: Callable[..., Out]) -> None:
    res = pbt("remote", "pair")
    assert res.code == 1
    assert "no remote server is running for this home" in (res.stderr + res.stdout)


def test_remote_pair_text_and_json_with_explicit_host_port(pbt: Callable[..., Out]) -> None:
    # Text output
    text_out = pbt("remote", "pair", "--host", "127.0.0.1", "--port", "8765")
    assert text_out.code == 0
    assert "Code" in text_out.stdout
    assert "Link" in text_out.stdout
    assert "vtpair://127.0.0.1:8765?code=" in text_out.stdout
    assert "█" in text_out.stdout
    assert "On the phone:" in text_out.stdout
    assert "no remote server is running for this home yet" in text_out.stdout

    # JSON output
    data = ok(pbt("remote", "pair", "--host", "127.0.0.1", "--port", "8765", "--json"))
    assert len(data["code"]) == 9  # ABCD-EFGH
    assert data["link"].startswith("vtpair://127.0.0.1:8765?code=")
    assert data["host"] == "127.0.0.1"
    assert data["port"] == 8765
    assert data["network"] == "loopback"
    assert data["server_running"] is False
    assert data["ttl_seconds"] == 300


def test_remote_pair_reads_live_server_json(pbt: Callable[..., Out], home: Path) -> None:
    # Write a live-like server.json with mock is_server_live
    write_server_json(
        home,
        {
            "pid": os.getpid(),
            "host": "100.101.102.103",
            "port": 8765,
            "bind": "100.101.102.103",
            "name": "mock-pc",
            "started": "2026-11-22T00:00:00Z",
            "scheme": "http",
            "version": "0.1.0",
        },
    )

    from unittest.mock import patch

    with patch("vector_trading.services.remote.server_json.is_server_live", return_value=True):
        data = ok(pbt("remote", "pair", "--json"))
        assert data["host"] == "100.101.102.103"
        assert data["name"] == "mock-pc"
        assert data["server_running"] is True
        assert data["network"] == "vpn"
        assert "mock-pc" in data["link"]


def test_remote_pair_reads_the_fingerprint_of_a_live_https_server(
    pbt: Callable[..., Out], home: Path
) -> None:
    fingerprint = "0123456789abcdef" * 4
    write_server_json(
        home,
        {
            "pid": os.getpid(),
            "host": "100.101.102.103",
            "port": 8765,
            "bind": "100.101.102.103",
            "name": "mock-pc",
            "started": "2026-11-22T00:00:00Z",
            "scheme": "https",
            "fp": fingerprint,
            "version": "0.1.0",
        },
    )

    from unittest.mock import patch

    with patch("vector_trading.services.remote.server_json.is_server_live", return_value=True):
        text = pbt("remote", "pair")
        assert text.code == 0
        assert f"&fp={fingerprint}" in text.stdout
        assert "mock-pc (https://100.101.102.103:8765)" in text.stdout

        data = ok(pbt("remote", "pair", "--json"))
        assert data["link"].endswith(f"&fp={fingerprint}")


def test_remote_pair_refuses_https_without_a_fingerprint(
    pbt: Callable[..., Out], home: Path
) -> None:
    write_server_json(
        home,
        {
            "pid": os.getpid(),
            "host": "192.168.1.20",
            "port": 8765,
            "bind": "192.168.1.20",
            "name": "mock-pc",
            "started": "2026-11-22T00:00:00Z",
            "scheme": "https",
            "version": "0.1.0",
        },
    )

    from unittest.mock import patch

    with patch("vector_trading.services.remote.server_json.is_server_live", return_value=True):
        res = pbt("remote", "pair")
        assert res.code == 1
        assert "did not publish a certificate fingerprint" in (res.stderr + res.stdout)


def test_remote_pair_validation(pbt: Callable[..., Out]) -> None:
    # TTL out of range
    res_ttl_low = pbt("remote", "pair", "--ttl", "59", "--host", "127.0.0.1", "--port", "8765")
    assert res_ttl_low.code == 1
    assert "--ttl must be between 60 and 3600" in (res_ttl_low.stderr + res_ttl_low.stdout)

    res_ttl_high = pbt("remote", "pair", "--ttl", "3601", "--host", "127.0.0.1", "--port", "8765")
    assert res_ttl_high.code == 1
    assert "--ttl must be between 60 and 3600" in (res_ttl_high.stderr + res_ttl_high.stdout)

    # Label too long
    res_label = pbt("remote", "pair", "--label", "x" * 65, "--host", "127.0.0.1", "--port", "8765")
    assert res_label.code == 1
    assert "--label must be at most 64" in (res_label.stderr + res_label.stdout)


# -- pbt remote devices ---------------------------------------------------------------------------


def test_remote_devices_empty_and_populated(pbt: Callable[..., Out], home: Path) -> None:
    # Empty
    empty_res = pbt("remote", "devices")
    assert empty_res.code == 0
    assert "No paired devices. Pair one with: vth remote pair" in empty_res.stdout

    empty_json = ok(pbt("remote", "devices", "--json"))
    assert empty_json["items"] == []

    # Insert devices into store
    r_dir = remote_dir(home)
    store = RemoteStore(r_dir / "remote.sqlite3")
    code_obj = store.create_code()
    _dev1, _tok1 = store.redeem(code_obj.code, "Alice Phone", "ios", "192.168.1.50")
    code_obj2 = store.create_code()
    dev2, _tok2 = store.redeem(code_obj2.code, "Bob Tablet", "android", "192.168.1.51")
    store.revoke(dev2.id)

    # Text mode table
    text_res = pbt("remote", "devices")
    assert text_res.code == 0
    assert "Alice Phone" in text_res.stdout
    assert "Bob Tablet" in text_res.stdout
    assert "active" in text_res.stdout
    assert "revoked" in text_res.stdout

    # JSON mode
    json_data = ok(pbt("remote", "devices", "--json"))
    items = json_data["items"]
    assert len(items) == 2
    assert items[0]["name"] == "Bob Tablet"
    assert items[0]["revoked"] is True
    assert items[1]["name"] == "Alice Phone"
    assert items[1]["revoked"] is False


# -- pbt remote revoke ----------------------------------------------------------------------------


def test_remote_revoke_validation_and_behavior(pbt: Callable[..., Out], home: Path) -> None:
    # No args or both
    assert pbt("remote", "revoke").code == 1
    assert pbt("remote", "revoke", "d_123", "--all").code == 1

    r_dir = remote_dir(home)
    store = RemoteStore(r_dir / "remote.sqlite3")
    code1 = store.create_code()
    dev1, _ = store.redeem(code1.code, "Phone 1", "ios", "127.0.0.1")
    code2 = store.create_code()
    dev2, _ = store.redeem(code2.code, "Phone 2", "android", "127.0.0.1")

    # Unknown device
    assert pbt("remote", "revoke", "d_unknown").code == 1

    # Revoke single device
    res_rev = pbt("remote", "revoke", dev1.id)
    assert res_rev.code == 0
    assert f"Revoked {dev1.id} (Phone 1)." in res_rev.stdout

    # Already revoked device (not an error)
    res_already = pbt("remote", "revoke", dev1.id)
    assert res_already.code == 0
    assert f"{dev1.id} was already revoked." in res_already.stdout
    already_json = ok(pbt("remote", "revoke", dev1.id, "--json"))
    assert already_json["revoked"] == []
    assert already_json["already_revoked"] == [dev1.id]

    # Revoke --all (only remaining active dev2 should be revoked)
    all_data = ok(pbt("remote", "revoke", "--all", "--json"))
    assert all_data["revoked"] == [dev2.id]

    # Revoke --all when no active devices
    empty_all = pbt("remote", "revoke", "--all")
    assert empty_all.code == 0
    assert "No active devices." in empty_all.stdout


# -- pbt remote status ----------------------------------------------------------------------------


def test_remote_status_not_running_and_running(pbt: Callable[..., Out], home: Path) -> None:
    # Not running
    status_text = pbt("remote", "status")
    assert status_text.code == 0
    assert "not running" in status_text.stdout

    status_data = ok(pbt("remote", "status", "--json"))
    assert status_data["running"] is False
    assert status_data["server"] is None
    assert status_data["devices"]["active"] == 0
    assert status_data["pending_codes"] == 0

    # With live server mock
    write_server_json(
        home,
        {
            "pid": 12345,
            "host": "100.100.1.1",
            "port": 8765,
            "bind": "100.100.1.1",
            "name": "rig",
            "started": "2026-11-22T04:25:00Z",
            "scheme": "http",
            "version": "0.1.0",
        },
    )

    from unittest.mock import patch

    with patch("vector_trading.services.remote.server_json.is_server_live", return_value=True):
        running_data = ok(pbt("remote", "status", "--json"))
        assert running_data["running"] is True
        assert running_data["server"]["pid"] == 12345
        assert running_data["server"]["network"] == "vpn"
        assert running_data["server"]["url"] == "http://100.100.1.1:8765"
        assert "fp" not in running_data["server"]


def test_remote_status_shows_the_tls_fingerprint(pbt: Callable[..., Out], home: Path) -> None:
    fingerprint = "fedcba9876543210" * 4
    write_server_json(
        home,
        {
            "pid": 12345,
            "host": "192.168.1.20",
            "port": 8765,
            "bind": "192.168.1.20",
            "name": "rig",
            "started": "2026-11-22T04:25:00Z",
            "scheme": "https",
            "fp": fingerprint,
            "version": "0.1.0",
        },
    )

    from unittest.mock import patch

    with patch("vector_trading.services.remote.server_json.is_server_live", return_value=True):
        data = ok(pbt("remote", "status", "--json"))
        assert data["server"]["url"] == "https://192.168.1.20:8765"
        assert data["server"]["fp"] == fingerprint

        text = pbt("remote", "status")
        assert text.code == 0
        assert fingerprint in text.stdout


def test_remote_commands_reject_ndjson(pbt: Callable[..., Out]) -> None:
    assert pbt("remote", "pair", "--ndjson").code == 2
    assert pbt("remote", "devices", "--ndjson").code == 2
    assert pbt("remote", "revoke", "--all", "--ndjson").code == 2
    assert pbt("remote", "status", "--ndjson").code == 2


# -- pbt serve options validation -----------------------------------------------------------------


def test_serve_options_validation_without_remote(pbt: Callable[..., Out]) -> None:
    # Remote-only options refused without --remote
    res_name = pbt("serve", "--name", "my-server")
    assert res_name.code == 1
    assert "--name is only allowed with --remote" in (res_name.stderr + res_name.stdout)

    res_pub = pbt("serve", "--allow-public")
    assert res_pub.code == 1
    assert "--allow-public is only allowed with --remote" in (res_pub.stderr + res_pub.stdout)

    res_pair = pbt("serve", "--pair")
    assert res_pair.code == 1
    assert "--pair is only allowed with --remote" in (res_pair.stderr + res_pair.stdout)

    res_tls = pbt("serve", "--tls")
    assert res_tls.code == 1
    assert "--tls is only allowed with --remote" in (res_tls.stderr + res_tls.stdout)

    res_auto = pbt("serve", "--host", "auto")
    assert res_auto.code == 1
    assert "--host auto is only allowed with --remote" in (res_auto.stderr + res_auto.stdout)


def test_serve_options_validation_with_remote(pbt: Callable[..., Out]) -> None:
    # --allow-remote is refused
    res_allow_remote = pbt("serve", "--remote", "--allow-remote")
    assert res_allow_remote.code == 1
    assert "use --allow-public with --remote" in (res_allow_remote.stderr + res_allow_remote.stdout)

    # --reload is refused
    res_reload = pbt("serve", "--remote", "--reload")
    assert res_reload.code == 1
    assert "--reload is not allowed with --remote" in (res_reload.stderr + res_reload.stdout)

    # Bad port
    res_port = pbt("serve", "--remote", "--port", "70000")
    assert res_port.code == 1
    assert "--port must be between 1 and 65535" in (res_port.stderr + res_port.stdout)

    # Bad hostname
    res_host = pbt("serve", "--remote", "--host", "localhost")
    assert res_host.code == 1
    assert "not a valid IP literal" in (res_host.stderr + res_host.stdout)

    # Public address without --allow-public
    res_pub = pbt("serve", "--remote", "--host", "203.0.113.19")
    assert res_pub.code == 1
    assert "without --allow-public" in (res_pub.stderr + res_pub.stdout)

    # 0.0.0.0 without --allow-public
    res_any = pbt("serve", "--remote", "--host", "0.0.0.0")  # noqa: S104
    assert res_any.code == 1
    assert "without --allow-public" in (res_any.stderr + res_any.stdout)

    # Name with control chars
    res_bad_name = pbt("serve", "--remote", "--name", "bad\nserver")
    assert res_bad_name.code == 1
    assert "control characters" in (res_bad_name.stderr + res_bad_name.stdout)


# -- real subprocess integration test --------------------------------------------------------------


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.mark.integration
def test_serve_remote_real_session(home: Path) -> None:
    """Real session: pbt serve --remote, pair with curl, devices, revoke, curl 401."""
    port = _get_free_port()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])

    cmd = [
        sys.executable,
        "-m",
        "vector_trading.cli.main",
        "serve",
        "--remote",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--home",
        str(home),
    ]

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        # 1. Wait for /healthz to report remote: true
        deadline = time.time() + 15.0
        live = False
        while time.time() < deadline:
            try:
                resp = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1.0)
                if resp.status_code == 200 and resp.json().get("remote") is True:
                    live = True
                    break
            except Exception:
                time.sleep(0.2)
        assert live, "Server failed to start and report remote: true within 15s"

        # Check server.json exists and mode 0600 on POSIX
        server_json_path = remote_dir(home) / "server.json"
        assert server_json_path.is_file()
        if os.name == "posix":
            assert oct(server_json_path.stat().st_mode & 0o777) == "0o600"

        # 2. Refusal of a second server for the same home
        second_cmd = [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "serve",
            "--remote",
            "--host",
            "127.0.0.1",
            "--port",
            str(_get_free_port()),
            "--home",
            str(home),
        ]
        res_sec = subprocess.run(second_cmd, env=env, capture_output=True, text=True, check=False)
        assert res_sec.returncode == 1
        assert "a remote server already runs for this home" in (res_sec.stderr + res_sec.stdout)

        # 3. pbt remote pair (reads advertised address from server.json)
        pair_cmd = [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "remote",
            "pair",
            "--home",
            str(home),
            "--json",
        ]
        pair_res = subprocess.run(pair_cmd, env=env, capture_output=True, text=True, check=True)
        import json

        pair_data = json.loads(pair_res.stdout)["data"]
        code = pair_data["code"]  # ABCD-EFGH
        assert pair_data["server_running"] is True

        # 4. Pair over HTTP using the code
        pair_resp = httpx.post(
            f"http://127.0.0.1:{port}/api/v1/remote/pair",
            json={"code": code, "device_name": "Integration Phone", "platform": "ios"},
        )
        assert pair_resp.status_code == 200
        auth_data = pair_resp.json()
        token = auth_data["token"]
        device_id = auth_data["device_id"]
        assert token and device_id

        # 5. Call GET /api/v1/remote/me with Bearer token
        me_resp = httpx.get(
            f"http://127.0.0.1:{port}/api/v1/remote/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert me_resp.status_code == 200
        assert me_resp.json()["device_id"] == device_id

        # 6. pbt remote devices lists the active device
        devs_cmd = [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "remote",
            "devices",
            "--home",
            str(home),
            "--json",
        ]
        devs_res = subprocess.run(devs_cmd, env=env, capture_output=True, text=True, check=True)
        devs_items = json.loads(devs_res.stdout)["data"]["items"]
        assert len(devs_items) == 1
        assert devs_items[0]["id"] == device_id
        assert devs_items[0]["revoked"] is False

        # 7. pbt remote revoke <device_id>
        rev_cmd = [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "remote",
            "revoke",
            device_id,
            "--home",
            str(home),
        ]
        subprocess.run(rev_cmd, env=env, capture_output=True, text=True, check=True)

        # 8. Re-request with the same token -> 401 UNAUTHORIZED
        me_after_resp = httpx.get(
            f"http://127.0.0.1:{port}/api/v1/remote/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert me_after_resp.status_code == 401

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    # 9. Verify server.json was removed in finally block
    assert not (remote_dir(home) / "server.json").exists()


@pytest.mark.integration
def test_serve_remote_tls_real_session(home: Path) -> None:
    """Real HTTPS session: pinned client pairs, a different certificate is refused."""
    port = _get_free_port()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    base_url = f"https://127.0.0.1:{port}"

    cmd = [
        sys.executable,
        "-m",
        "vector_trading.cli.main",
        "serve",
        "--remote",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--tls",
        "--pair",
        "--home",
        str(home),
    ]

    proc = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        server_json_path = remote_dir(home) / "server.json"
        cert_path = remote_dir(home) / "tls" / "cert.pem"
        pinned: ssl.SSLContext | None = None
        deadline = time.time() + 15.0
        live = False
        while time.time() < deadline:
            if cert_path.is_file():
                if pinned is None:
                    pinned = ssl.create_default_context(cafile=str(cert_path))
                try:
                    resp = httpx.get(f"{base_url}/healthz", verify=pinned, timeout=1.0)
                    if resp.status_code == 200 and resp.json().get("remote") is True:
                        live = True
                        break
                except (httpx.HTTPError, ValueError):
                    live = False
            time.sleep(0.2)
        assert live, "HTTPS server failed to start and report remote: true within 15s"
        assert pinned is not None

        info = json.loads(server_json_path.read_text(encoding="utf-8"))
        fingerprint = info["fp"]
        assert info["scheme"] == "https"
        assert len(fingerprint) == 64
        assert fingerprint == fingerprint.lower()
        if os.name == "posix":
            assert oct((remote_dir(home) / "tls" / "key.pem").stat().st_mode & 0o777) == "0o600"

        # The fingerprint in server.json is the SHA-256 of the DER certificate the
        # server presents, so a client that trusts the certificate can pin it.
        context = ssl.create_default_context(cafile=str(cert_path))
        with (
            socket.create_connection(("127.0.0.1", port), timeout=2.0) as raw,
            context.wrap_socket(raw, server_hostname="127.0.0.1") as tls_socket,
        ):
            peer_der = tls_socket.getpeercert(binary_form=True)
        assert hashlib.sha256(peer_der).hexdigest() == fingerprint

        # pbt remote pair reads the live HTTPS server and puts fp in the link.
        pair_cmd = [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "remote",
            "pair",
            "--home",
            str(home),
            "--json",
        ]
        pair_res = subprocess.run(pair_cmd, env=env, capture_output=True, text=True, check=True)
        pair_data = json.loads(pair_res.stdout)["data"]
        code = pair_data["code"]
        assert pair_data["server_running"] is True
        assert pair_data["link"].endswith(f"&fp={fingerprint}")

        # A client that trusts only this certificate pairs over HTTPS.
        with httpx.Client(verify=pinned) as client:
            pair_resp = client.post(
                f"{base_url}/api/v1/remote/pair",
                json={"code": code, "device_name": "TLS Phone", "platform": "android"},
            )
            assert pair_resp.status_code == 200
            auth_data = pair_resp.json()
            token = auth_data["token"]
            me_resp = client.get(
                f"{base_url}/api/v1/remote/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert me_resp.status_code == 200
            assert me_resp.json()["device_id"] == auth_data["device_id"]

        # A client that trusts a different certificate refuses the connection.
        other = ensure_tls(home / "other-home", ["127.0.0.1"])
        other_context = ssl.create_default_context(cafile=str(other.cert_path))
        with pytest.raises(httpx.ConnectError):
            httpx.get(f"{base_url}/healthz", verify=other_context, timeout=2.0)

        status_cmd = [
            sys.executable,
            "-m",
            "vector_trading.cli.main",
            "remote",
            "status",
            "--home",
            str(home),
            "--json",
        ]
        status_res = subprocess.run(status_cmd, env=env, capture_output=True, text=True, check=True)
        status_data = json.loads(status_res.stdout)["data"]
        assert status_data["running"] is True
        assert status_data["server"]["url"] == base_url
        assert status_data["server"]["fp"] == fingerprint

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    assert not (remote_dir(home) / "server.json").exists()


def test_serve_banner_phone_line_is_the_spec_text() -> None:
    """The banner's phone line names everything a phone can make the PC do (Spec 30 §5.4)."""
    from vector_trading.cli.commands.serve import _format_banner

    spec = (Path(__file__).resolve().parents[2] / "specs/30_MOBILE_REMOTE.md").read_text()
    section = spec.split("### 5.4 ", 1)[1].split("### 5.5 ", 1)[0]
    wanted = [line for line in section.splitlines() if line.startswith("  phone  ")]
    banner = _format_banner("workstation", "127.0.0.1", 8765, 0, [("127.0.0.1", "loopback")])
    got = [line for line in banner.splitlines() if line.startswith("  phone  ")]
    assert got == wanted
    assert got == [
        "  phone      watch runs, datasets, paper trading and connectors, control paper "
        "trading, chat, update the PC; nothing else"
    ]
