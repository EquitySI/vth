"""The token of a request to ``vth serve --remote`` (``server/remote_access.credential``).

A request carries at most one ``Authorization`` header. With exactly one, that header decides
alone: ``Bearer <token>`` is the token, anything else is none. With two or more the request has
no token, whatever the headers hold and whether a cookie comes too: it is answered 401 with the
usual error body, and a websocket with them is closed as unauthorized.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.server.remote_access import COOKIE_NAME, Credential, credential
from vector_trading.services.remote import remote_dir
from vector_trading.services.settings import load_settings

TOKEN = "A" * 43
OTHER = "B" * 43


def _auth(*values: str) -> list[tuple[bytes, bytes]]:
    return [(b"authorization", value.encode("latin-1")) for value in values]


def _cookie(token: str) -> list[tuple[bytes, bytes]]:
    return [(b"cookie", f"{COOKIE_NAME}={token}".encode("ascii"))]


# ---- credential(): the header rule ---------------------------------------------------------------


def test_one_bearer_header_is_the_token() -> None:
    assert credential(_auth(f"Bearer {TOKEN}")) == Credential(TOKEN, "bearer")
    assert credential(_auth(f"bearer {TOKEN}")) == Credential(TOKEN, "bearer")
    assert credential([(b"Authorization", f"Bearer {TOKEN}".encode())]) == Credential(
        TOKEN, "bearer"
    )


def test_one_header_still_decides_alone_over_the_cookie() -> None:
    assert credential(_auth(f"Bearer {TOKEN}") + _cookie(OTHER)) == Credential(TOKEN, "bearer")
    assert credential(_auth("Bearer nope") + _cookie(OTHER)) is None
    assert credential(_cookie(OTHER)) == Credential(OTHER, "cookie")


@pytest.mark.parametrize(
    "values",
    [
        (f"Bearer {TOKEN}", f"Bearer {TOKEN}"),
        (f"Bearer {TOKEN}", f"Bearer {OTHER}"),
        ("Bearer nope", f"Bearer {TOKEN}"),
        (f"Bearer {TOKEN}", "Bearer nope"),
        (f"Bearer {TOKEN}", ""),
        ("", f"Bearer {TOKEN}"),
        (f"Bearer {TOKEN}", f"Bearer {TOKEN}", f"Bearer {TOKEN}"),
    ],
    ids=["same", "two_tokens", "bad_first", "bad_last", "empty_last", "empty_first", "three"],
)
def test_two_or_more_headers_are_no_token(values: tuple[str, ...]) -> None:
    assert credential(_auth(*values)) is None
    assert credential(_auth(*values) + _cookie(TOKEN)) is None
    mixed = [(b"authorization", values[0].encode()), (b"Authorization", values[1].encode())]
    assert credential(mixed + list(_auth(*values[2:]))) is None


# ---- the middleware: http and websocket ------------------------------------------------------------


def _app(tmp_path: Path) -> Any:
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    remote = RemoteConfig(name="main", host="127.0.0.1", port=8765)
    return create_app(settings, web_dist=tmp_path / "no_ui", remote=remote)


def _pair_phone(client: TestClient, app: Any) -> str:
    state: RemoteState = app.state.remote
    code = state.store.create_code(ttl_seconds=300)
    resp = client.post(
        "/api/v1/remote/pair",
        json={"code": code.code, "device_name": "Alex's phone", "platform": "ios"},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["token"])


def _body(resp: Any) -> dict[str, Any]:
    """The error body without its ``request_id`` (a new one per answer)."""
    body: dict[str, Any] = resp.json()
    body["error"].pop("request_id")
    return body


def _audit(tmp_path: Path) -> list[dict[str, Any]]:
    path = remote_dir(tmp_path / "home") / "audit.log"
    return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.mark.parametrize(
    ("method", "path"), [("GET", "/api/v1/remote/me"), ("POST", "/api/v1/cli")]
)
def test_a_request_with_two_authorization_headers_gets_401_and_the_usual_body(
    tmp_path: Path, method: str, path: str
) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token = _pair_phone(client, app)
        body = {"json": {"argv": ["version"]}} if method == "POST" else {}
        one = client.request(method, path, headers={"Authorization": f"Bearer {token}"}, **body)
        assert one.status_code == 200, one.text
        missing = client.request(method, path, **body)
        assert missing.status_code == 401
        for values in ((token, token), (token, "x" * 43), ("x" * 43, token)):
            headers = [("Authorization", f"Bearer {value}") for value in values]
            two = client.request(method, path, headers=headers, **body)
            assert two.status_code == 401, two.text
            assert _body(two) == _body(missing)
            assert two.json()["error"]["kind"] == "UNAUTHORIZED"
            assert two.headers["www-authenticate"] == "Bearer"
        # One header again behaves as before.
        again = client.request(method, path, headers={"Authorization": f"Bearer {token}"}, **body)
        assert again.status_code == 200, again.text
    codes = [line["code"] for line in _audit(tmp_path) if line["status"] == 401]
    assert codes == ["UNAUTHORIZED"] * 4
    assert token not in (remote_dir(tmp_path / "home") / "audit.log").read_text()


def test_a_websocket_with_two_authorization_headers_is_unauthorized(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        token = _pair_phone(client, app)
        # One header: the device is known, and no route of remote mode takes a websocket.
        with (
            pytest.raises(WebSocketDisconnect) as one,
            client.websocket_connect("/ws", headers={"Authorization": f"Bearer {token}"}),
        ):
            pass
        assert one.value.code == 1008
        two = httpx.Headers([("Authorization", f"Bearer {token}")] * 2)
        assert two.get_list("authorization") == [f"Bearer {token}"] * 2
        with (
            pytest.raises(WebSocketDisconnect) as closed,
            client.websocket_connect("/ws", headers=two),
        ):
            pass
        assert closed.value.code == 1008
    refused = [(x["status"], x["code"]) for x in _audit(tmp_path) if x["route"] == "other"]
    assert refused == [(404, "NOT_FOUND"), (401, "UNAUTHORIZED")]
