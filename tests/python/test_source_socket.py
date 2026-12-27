"""The guarded WebSocket of a source (Spec 27 section 3.2): ``wss`` to a host the class names, or no
socket at all. The server of these tests is the other end of a socket pair; nothing leaves the
machine."""

from __future__ import annotations

import socket
import ssl
import threading
from typing import Any

import pytest

from vector_trading.errors import DataError
from vector_trading.services.sources.base import Source, StreamError
from vector_trading.services.sources.mqtt import MqttClient, MqttError
from vector_trading.services.sources.ws import open_socket

HOST = "feed.example.test"


class Feed(Source):
    id = "socket-feed"
    hosts = (HOST,)


class Nowhere(Source):
    id = "nowhere-feed"


class PlainContext:
    """A TLS context that leaves the socket as it is."""

    def wrap_socket(self, sock: socket.socket, **_: Any) -> socket.socket:
        return sock


@pytest.fixture
def dialled(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every address a socket was opened to; the server answers each with ``302`` to another host."""
    seen: list[Any] = []

    def dial(address: Any = None, *_: Any, **__: Any) -> socket.socket:
        seen.append(address)
        here, there = socket.socketpair()

        def answer() -> None:
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = there.recv(4096)
                if not chunk:
                    return
                data += chunk
            there.sendall(
                b"HTTP/1.1 302 Found\r\nLocation: wss://other.example.test/\r\n"
                b"Content-Length: 0\r\nConnection: close\r\n\r\n"
            )
            there.close()

        threading.Thread(target=answer, daemon=True).start()
        return here

    monkeypatch.setattr(socket, "create_connection", dial)
    monkeypatch.setattr(ssl, "create_default_context", lambda *_, **__: PlainContext())
    for name in (
        "https_proxy",
        "HTTPS_PROXY",
        "all_proxy",
        "ALL_PROXY",
        "wss_proxy",
        "socks_proxy",
    ):
        monkeypatch.delenv(name, raising=False)
    return seen


@pytest.mark.parametrize(
    "url",
    [
        f"ws://{HOST}/",
        f"https://{HOST}/",
        HOST,
        "",
        "wss://other.example.test/",
        f"wss://{HOST}.other.example.test/",
        f"wss://{HOST}@other.example.test/",
        f"wss://name:word@{HOST}/",
        f"wss://{HOST}:port/",
        "wss:///path",
        "wss://[::1/",
    ],
)
def test_an_address_that_is_not_wss_to_a_named_host_opens_nothing(
    url: str, dialled: list[Any]
) -> None:
    with pytest.raises(StreamError, match="source 'socket-feed' may not open this socket"):
        open_socket(Feed(), url)
    assert dialled == []


def test_a_source_that_names_no_host_opens_nothing(dialled: list[Any]) -> None:
    with pytest.raises(StreamError, match="none"):
        open_socket(Nowhere(), f"wss://{HOST}/")
    assert dialled == []


@pytest.mark.parametrize("option", ["sock", "address", "host", "proxy", "ssl", "server_hostname"])
def test_an_option_that_says_where_the_socket_goes_is_refused(
    option: str, dialled: list[Any]
) -> None:
    with pytest.raises(StreamError, match=option):
        open_socket(Feed(), f"wss://{HOST}/", **{option: ("other.example.test", 443)})
    assert dialled == []


@pytest.mark.parametrize(
    ("url", "port"), [(f"wss://{HOST}/ws", 443), (f"wss://{HOST}:8443/", 8443)]
)
def test_a_named_host_is_dialled_and_its_redirect_is_not_followed(
    url: str, port: int, dialled: list[Any]
) -> None:
    with pytest.raises(Exception, match="302"):
        open_socket(Feed(), url, open_timeout=5)
    assert dialled == [(HOST, port)]


def test_the_mqtt_client_opens_the_guarded_socket(dialled: list[Any]) -> None:
    with pytest.raises(MqttError, match="may not open this socket"):
        MqttClient("wss://other.example.test/", source=Feed()).connect()
    assert dialled == []
    with pytest.raises(MqttError, match="cannot reach"):
        MqttClient(f"wss://{HOST}/", source=Feed(), connect_timeout=5).connect()
    assert dialled == [(HOST, 443)]


def test_the_mqtt_client_needs_a_source_or_a_transport() -> None:
    with pytest.raises(MqttError, match="needs the source"):
        MqttClient(f"wss://{HOST}/")


def test_a_stream_error_is_a_data_error_that_every_feed_raises() -> None:
    assert issubclass(StreamError, DataError) and issubclass(MqttError, StreamError)
