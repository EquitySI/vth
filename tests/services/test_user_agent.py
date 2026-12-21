"""The data-source user agent names the command, its version and the public core (Spec 36 section 3.2),
and a source's client reaches only the hosts its class names, also through a redirect (Spec 41
section 5.2)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from vector_trading.errors import DataError
from vector_trading.product import PUBLIC_REPOSITORY
from vector_trading.services.sources import base, http
from vector_trading.services.sources.base import USER_AGENT, Http
from vector_trading.version import __version__


def test_the_user_agent_is_vth_its_version_and_the_public_core() -> None:
    assert f"vth/{__version__} (research; +https://github.com/EquitySI/vth-oss)" == USER_AGENT
    assert USER_AGENT.endswith(f"+https://github.com/{PUBLIC_REPOSITORY})")


class _Recorder(BaseHTTPRequestHandler):
    seen: ClassVar[list[str | None]] = []
    paths: ClassVar[list[tuple[str, str]]] = []

    def do_GET(self) -> None:
        host = self.headers.get("Host", "").partition(":")[0]
        _Recorder.paths.append((host, self.path))
        port = self.server.server_address[1]
        hops = {"/to-named": "127.0.0.1", "/to-other": "localhost"}
        if self.path in hops:
            self.send_response(302)
            self.send_header("Location", f"http://{hops[self.path]}:{port}/landed")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        _Recorder.seen.append(self.headers.get("User-Agent"))
        body = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def local_server() -> Iterator[str]:
    _Recorder.seen = []
    _Recorder.paths = []
    server = HTTPServer(("127.0.0.1", 0), _Recorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_a_source_request_sends_the_user_agent(local_server: str) -> None:
    http = Http(retries=0)
    try:
        assert http.get_json(local_server) == {"ok": True}
    finally:
        http.close()

    assert _Recorder.seen == [f"vth/{__version__} (research; +https://github.com/EquitySI/vth-oss)"]


def test_http_lives_in_its_own_module_and_base_still_names_it() -> None:
    assert base.Http is http.Http and base.USER_AGENT is http.USER_AGENT
    assert base.NotFound is http.NotFound


def test_a_bound_client_follows_a_redirect_to_a_host_it_names(local_server: str) -> None:
    client = Http(retries=0).bound("here", ("127.0.0.1",), 0.0)
    try:
        assert client.get_json(f"{local_server}to-named") == {"ok": True}
    finally:
        client.close()

    assert _Recorder.paths == [("127.0.0.1", "/to-named"), ("127.0.0.1", "/landed")]
    assert _Recorder.seen == [USER_AGENT]


def test_a_bound_client_refuses_a_redirect_to_a_host_it_does_not_name(local_server: str) -> None:
    client = Http(retries=0).bound("here", ("127.0.0.1",), 0.0)
    try:
        with pytest.raises(DataError, match="source 'here' asked for localhost"):
            client.get_json(f"{local_server}to-other")
    finally:
        client.close()

    assert _Recorder.paths == [("127.0.0.1", "/to-other")]  # nothing reached the other host


def test_a_bound_client_refuses_a_host_it_does_not_name_before_sending(local_server: str) -> None:
    client = Http(retries=0).bound("here", ("example.com",), 0.0)
    try:
        with pytest.raises(DataError, match=r"does not name \(example.com\)"):
            client.get_json(local_server)
    finally:
        client.close()

    assert _Recorder.paths == []


def test_an_unbound_client_follows_a_redirect_as_before(local_server: str) -> None:
    client = Http(retries=0)
    try:
        assert client.get_json(f"{local_server}to-other") == {"ok": True}
    finally:
        client.close()

    assert _Recorder.paths == [("127.0.0.1", "/to-other"), ("localhost", "/landed")]


def test_a_source_class_that_names_no_hosts_sends_nothing(local_server: str) -> None:
    class Plain(base.Source):
        id = "plain"

    source = Plain(Http(retries=0))
    try:
        with pytest.raises(DataError, match=r"source 'plain' asked for 127\.0\.0\.1.*no host"):
            source.http.get_json(local_server)
    finally:
        source.http.close()

    assert _Recorder.paths == []
