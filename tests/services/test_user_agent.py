"""The data-source user agent names the command, its version and the public core (Spec 36 section 3.2)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from vector_trading.product import PUBLIC_REPOSITORY
from vector_trading.services.sources.base import USER_AGENT, Http
from vector_trading.version import __version__


def test_the_user_agent_is_vth_its_version_and_the_public_core() -> None:
    assert f"vth/{__version__} (research; +https://github.com/EquitySI/vth-oss)" == USER_AGENT
    assert USER_AGENT.endswith(f"+https://github.com/{PUBLIC_REPOSITORY})")


class _Recorder(BaseHTTPRequestHandler):
    seen: ClassVar[list[str | None]] = []

    def do_GET(self) -> None:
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
