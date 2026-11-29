"""The access log never shows an export key (Spec 38 section 5.6)."""

from __future__ import annotations

import contextlib
import http.client
import logging
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from vector_trading.server.access_log import (
    REDACTED,
    RedactKeyFilter,
    install_access_log_filter,
    redact_query,
)
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings

SECRET = "vtk_" + "S" * 43


def _record(path: Any) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", path, "1.1", 200),
        None,
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (f"/api/v1/export/events?key={SECRET}", "/api/v1/export/events?key=REDACTED"),
        (f"/x?%6Bey={SECRET}", "/x?%6Bey=REDACTED"),
        (f"/x?%6bey={SECRET}&topics=a", "/x?%6bey=REDACTED&topics=a"),
        (f"/x?k%65y={SECRET}", "/x?k%65y=REDACTED"),
        (f"/x?key={SECRET}&key={SECRET}", "/x?key=REDACTED&key=REDACTED"),
        (f"/x?a=1&key={SECRET}&b=2", "/x?a=1&key=REDACTED&b=2"),
        ("/x?key=", "/x?key=REDACTED"),
        (f"/x?monkey={SECRET}", f"/x?monkey={SECRET}"),
        (f"/x?keys={SECRET}", f"/x?keys={SECRET}"),
        (f"/x?KEY={SECRET}", f"/x?KEY={SECRET}"),
        ("/x?key", "/x?key"),
        (f"/key={SECRET}", f"/key={SECRET}"),
        ("/x", "/x"),
    ],
)
def test_redact_query(path: str, expected: str) -> None:
    assert redact_query(path) == expected


def test_the_filter_rewrites_the_path_and_never_drops_a_record() -> None:
    record = _record(f"/api/v1/export/events?key={SECRET}&topics=runs")
    assert RedactKeyFilter().filter(record) is True
    message = record.getMessage()
    assert SECRET not in message
    assert f"key={REDACTED}&topics=runs" in message
    for args in [None, ("a",), ("a", "b", 3, "1.1", 200), {"path": f"?key={SECRET}"}]:
        other = _record("/x")
        other.args = args  # type: ignore[assignment]
        assert RedactKeyFilter().filter(other) is True
        assert other.args == args


def test_the_filter_is_installed_once(tmp_path: Path) -> None:
    logger = logging.getLogger("uvicorn.access")
    before = [f for f in logger.filters if isinstance(f, RedactKeyFilter)]
    for f in before:
        logger.removeFilter(f)
    try:
        settings = load_settings({"VT_HOME": str(tmp_path)})
        create_app(settings, web_dist=tmp_path / "no_ui")
        create_app(settings, web_dist=tmp_path / "no_ui")
        installed = [f for f in logger.filters if isinstance(f, RedactKeyFilter)]
        assert len(installed) == 1
        assert install_access_log_filter() is installed[0]
    finally:
        for f in logger.filters[:]:
            if isinstance(f, RedactKeyFilter):
                logger.removeFilter(f)
        for f in before:
            logger.addFilter(f)


@contextlib.contextmanager
def _serve(app: Any) -> Iterator[int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    config = uvicorn.Config(app, log_config=None, access_log=True, lifespan="on")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15.0
        while not server.started:
            assert thread.is_alive(), "the server stopped before it started"
            assert time.monotonic() < deadline, "the server did not start within 15 s"
            time.sleep(0.05)
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=15.0)
        sock.close()


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


def test_a_real_server_logs_no_key(tmp_path: Path) -> None:
    app = create_app(load_settings({"VT_HOME": str(tmp_path)}), web_dist=tmp_path / "no_ui")
    logger = logging.getLogger("uvicorn.access")
    capture = _Capture()
    level = logger.level
    logger.addHandler(capture)
    logger.setLevel(logging.INFO)
    try:
        with _serve(app) as port:
            for path in (
                f"/api/v1/export/events?key={SECRET}",
                f"/api/v1/export/probe?%6Bey={SECRET}",
                f"/healthz?key={SECRET}",
            ):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
                try:
                    conn.request("GET", path, headers={"Authorization": f"Bearer {SECRET}"})
                    resp = conn.getresponse()
                    body = resp.read().decode()
                    assert SECRET not in body
                    assert SECRET not in str(resp.getheaders())
                finally:
                    conn.close()
    finally:
        logger.removeHandler(capture)
        logger.setLevel(level)
    assert len(capture.lines) == 3, capture.lines
    assert all(REDACTED in line for line in capture.lines)
    assert not any(SECRET in line for line in capture.lines)
