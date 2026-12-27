"""A small MQTT 5 client over a WebSocket, for public market-data feeds (Spec 27 section 5.2).

It implements what a read-only subscriber needs and nothing else: CONNECT, SUBSCRIBE (QoS 0),
incoming PUBLISH, PINGREQ and DISCONNECT. The transport is any object with ``send(bytes)``,
``recv(timeout)`` and ``close()``, so tests drive it with an in-memory server; the real transport
is the guarded socket of ``sources/ws.py`` with the ``mqtt`` subprotocol.
"""

from __future__ import annotations

import random
import struct
import time
from collections.abc import Callable, Iterator
from functools import partial
from typing import Protocol

from vector_trading.services.sources.base import Source, StreamError
from vector_trading.services.sources.ws import open_socket

CONNECT, CONNACK, PUBLISH, SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = (
    1,
    2,
    3,
    8,
    9,
    12,
    13,
    14,
)
_REASONS = {
    128: "unspecified error",
    129: "malformed packet",
    133: "client identifier not valid",
    134: "bad user name or password",
    135: "not authorized",
    136: "server unavailable",
    137: "server busy",
    138: "banned",
}


class Transport(Protocol):
    """What the client needs from a connection."""

    def send(self, data: bytes) -> None: ...

    def recv(self, timeout: float) -> bytes | None:
        """The next frame, or ``None`` when nothing arrived within ``timeout`` seconds."""

    def close(self) -> None: ...


class MqttError(StreamError):
    """The broker refused the connection or a subscription, or the link broke."""


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        digit, n = n % 128, n // 128
        out.append(digit | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _text(value: str) -> bytes:
    raw = value.encode()
    return struct.pack(">H", len(raw)) + raw


def _packet(first: int, body: bytes) -> bytes:
    return bytes([first]) + _varint(len(body)) + body


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        byte = buf[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, i
        shift += 7


def split_packets(data: bytes) -> list[tuple[int, bytes]]:
    """The ``(first byte, body)`` of every MQTT packet in a WebSocket frame."""
    out: list[tuple[int, bytes]] = []
    i = 0
    while i < len(data):
        first = data[i]
        size, i = _read_varint(data, i + 1)
        out.append((first, data[i : i + size]))
        i += size
    return out


def connect_packet(
    client_id: str, username: str | None, password: str | None, keepalive: int
) -> bytes:
    flags = 0x02  # clean start
    if username is not None:
        flags |= 0x80
    if password is not None:
        flags |= 0x40
    body = _text("MQTT") + bytes([5, flags]) + struct.pack(">H", keepalive) + b"\x00"
    body += _text(client_id)
    if username is not None:
        body += _text(username)
    if password is not None:
        body += _text(password)
    return _packet(CONNECT << 4, body)


def subscribe_packet(packet_id: int, topics: list[str]) -> bytes:
    body = struct.pack(">H", packet_id) + b"\x00"
    for topic in topics:
        body += _text(topic) + b"\x00"  # QoS 0
    return _packet((SUBSCRIBE << 4) | 0x02, body)


def parse_publish(body: bytes) -> tuple[str, bytes]:
    """``(topic, payload)`` of a QoS 0 PUBLISH (MQTT 5: the properties are skipped)."""
    size = struct.unpack(">H", body[:2])[0]
    topic = body[2 : 2 + size].decode()
    rest = body[2 + size :]
    length, at = _read_varint(rest, 0)
    return topic, rest[at + length :]


class WebSocketTransport:
    """A socket of ``source`` as a ``Transport`` (the ``mqtt`` subprotocol, binary frames)."""

    def __init__(self, source: Source, uri: str, origin: str | None, timeout: float) -> None:
        self._ws = open_socket(
            source,
            uri,
            subprotocols=["mqtt"],
            origin=origin,
            open_timeout=timeout,
            max_size=None,
        )

    def send(self, data: bytes) -> None:
        self._ws.send(data)

    def recv(self, timeout: float) -> bytes | None:
        try:
            data = self._ws.recv(timeout=timeout)
        except TimeoutError:
            return None
        return data if isinstance(data, bytes) else data.encode()

    def close(self) -> None:
        self._ws.close()


class MqttClient:
    """Subscribes to topics and yields the messages published on them."""

    def __init__(
        self,
        uri: str,
        *,
        source: Source | None = None,
        username: str | None = None,
        password: str | None = None,
        origin: str | None = None,
        keepalive: int = 30,
        connect_timeout: float = 15.0,
        transport: Callable[[], Transport] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.uri = uri
        self._username, self._password = username, password
        self._keepalive = keepalive
        if transport is None:
            if source is None:
                raise MqttError("a client needs the source whose hosts it may reach.")
            link = partial(WebSocketTransport, source, uri, origin, connect_timeout)
        self._make: Callable[[], Transport] = transport or link
        self._clock = clock
        self._link: Transport | None = None
        self._packet_id = 0
        self._last_sent = 0.0
        self._pending: list[tuple[str, bytes]] = []
        self._acks: dict[int, list[int]] = {}

    def connect(self) -> None:
        """Open the link and wait for the broker to accept it."""
        try:
            self._link = self._make()
        except Exception as exc:  # network and handshake errors differ per transport
            raise MqttError(f"cannot reach {self.uri}: {exc}") from exc
        client_id = f"vt-{random.randrange(10**9):09d}"  # noqa: S311 - an id, not a secret
        self._send(connect_packet(client_id, self._username, self._password, self._keepalive))
        deadline = self._clock() + 15
        while self._clock() < deadline:
            for kind, body in self._read(1.0):
                if kind == CONNACK:
                    code = body[1] if len(body) > 1 else 128
                    if code:
                        self.close()
                        reason = _REASONS.get(code, f"code {code}")
                        raise MqttError(
                            f"{self.uri} refused the connection ({reason}). The feed may need a "
                            "login that is not available."
                        )
                    return
        self.close()
        raise MqttError(f"{self.uri} did not answer the connection request.")

    def subscribe(self, topics: list[str], batch: int = 100) -> None:
        """Subscribe to ``topics`` (wildcards ``+`` and ``#`` work); a refused topic is an error."""
        for i in range(0, len(topics), batch):
            chunk = topics[i : i + batch]
            self._packet_id += 1
            pid = self._packet_id
            self._send(subscribe_packet(pid, chunk))
            deadline = self._clock() + 15
            while pid not in self._acks:
                if self._clock() > deadline:
                    raise MqttError("the broker did not confirm the subscription.")
                self._read(1.0)
            refused = [
                t for t, code in zip(chunk, self._acks.pop(pid), strict=False) if code >= 128
            ]
            if refused:
                raise MqttError(
                    f"the broker refused {len(refused)} topic(s), for example {refused[0]}."
                )

    def messages(self, tick: float = 1.0) -> Iterator[tuple[str, bytes] | None]:
        """Published messages as ``(topic, payload)``; ``None`` every ``tick`` seconds of silence
        so the caller can check a cancel token. Keeps the link alive with pings."""
        while True:
            if self._pending:
                yield self._pending.pop(0)
                continue
            if self._link is None:
                raise MqttError("the link is closed.")
            for kind, body in self._read(tick):
                if kind == PUBLISH:
                    self._pending.append(parse_publish(body))
                elif kind == DISCONNECT:
                    raise MqttError("the broker closed the connection.")
            if self._clock() - self._last_sent > self._keepalive / 2:
                self._send(bytes([PINGREQ << 4, 0]))
            if not self._pending:
                yield None

    def close(self) -> None:
        link, self._link = self._link, None
        if link is not None:
            try:
                link.send(bytes([DISCONNECT << 4, 0]))
                link.close()
            except Exception:  # noqa: S110 - closing a dead link
                pass

    # ---- internals ---------------------------------------------------------------------------

    def _send(self, data: bytes) -> None:
        if self._link is None:
            raise MqttError("the link is closed.")
        try:
            self._link.send(data)
        except Exception as exc:
            raise MqttError(f"the link to {self.uri} broke: {exc}") from exc
        self._last_sent = self._clock()

    def _read(self, timeout: float) -> list[tuple[int, bytes]]:
        if self._link is None:
            raise MqttError("the link is closed.")
        try:
            data = self._link.recv(timeout)
        except Exception as exc:
            raise MqttError(f"the link to {self.uri} broke: {exc}") from exc
        if data is None:
            return []
        out: list[tuple[int, bytes]] = []
        for first, body in split_packets(data):
            kind = first >> 4
            if kind == SUBACK:
                pid = struct.unpack(">H", body[:2])[0]
                skip, at = _read_varint(body, 2)
                self._acks[pid] = list(body[at + skip :])
            elif kind == PINGRESP:
                continue
            else:
                out.append((kind, body))
        return out
