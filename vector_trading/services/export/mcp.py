"""The MCP endpoint of the export (Spec 38 section 7): JSON-RPC messages, seven read-only tools
and, for a key with an act grant on a local connection, the four acting tools of ``mcp_act``.

:func:`handle` takes one parsed JSON body, the MCP request headers and the caller's export key,
and returns the HTTP status and the JSON answer. It serves the modern era (2026-07-28, version
in ``_meta`` on every request) and the legacy ``initialize`` era without any session state.
The read-only tools read only through the feed and its sources; they write nothing. The acting
tools write only to the act store. No tool calls a venue or builds a path from its input. No web
type is used here.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.service import AccountRef
from vector_trading.services.export import mcp_act
from vector_trading.services.export.act import ActStore
from vector_trading.services.export.events import TOPICS, Change, ExportEvent
from vector_trading.services.export.feed import Feed, Source
from vector_trading.services.export.mcp_act import Caller
from vector_trading.services.export_keys import ExportKey

__all__ = [
    "INSTRUCTIONS",
    "MODERN",
    "SERVER_NAME",
    "SUPPORTED",
    "TOOL_NAMES",
    "Caller",
    "handle",
]

logger = logging.getLogger(__name__)

SUPPORTED: Final = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26")
MODERN: Final = ("2026-07-28",)
#: The version of a legacy request without ``MCP-Protocol-Version``.
NO_HEADER_VERSION: Final = "2025-03-26"
#: The answer of ``initialize`` to a version this server does not speak.
LEGACY_DEFAULT: Final = "2025-11-25"
SERVER_NAME: Final = "vector-trading"
INSTRUCTIONS: Final = "These tools read live trading data from this server and change nothing."

META_VERSION: Final = "io.modelcontextprotocol/protocolVersion"
META_SERVER: Final = "io.modelcontextprotocol/serverInfo"

PARSE_ERROR: Final = -32700
INVALID_REQUEST: Final = -32600
METHOD_NOT_FOUND: Final = -32601
INVALID_PARAMS: Final = -32602
HEADER_MISMATCH: Final = -32020
UNSUPPORTED_VERSION: Final = -32022

#: The longest string a tool input may carry.
MAX_TEXT: Final = 128
#: Execution rows read before a ``parent_id`` filter; the journal tail bounds it too.
_PARENT_SCAN: Final = 5000
_PAPER_FILLS: Final = 20
_ACCOUNT_LIMIT: Final = 1000
_BASE64_HEAD: Final = "=?base64?"
_BASE64_TAIL: Final = "?="

_READ_ONLY: Final = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


class _RpcError(Exception):
    def __init__(
        self, status: int, code: int, message: str, data: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.data = data


class _Denied(Exception):
    def __init__(self, topic: str) -> None:
        super().__init__(topic)
        self.topic = topic


def _invalid(message: str) -> _RpcError:
    return _RpcError(200, INVALID_PARAMS, message)


# ------------------------------------------------------------------------------- tool inputs


@dataclass(frozen=True)
class _Int:
    low: int
    high: int
    default: int


@dataclass(frozen=True)
class _Text:
    pass


_LIMIT_200: Final = _Int(1, 200, 50)
_LIMIT_100: Final = _Int(1, 100, 20)


def _schema(fields: Mapping[str, _Int | _Text]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for name, spec in fields.items():
        if isinstance(spec, _Int):
            properties[name] = {
                "type": "integer",
                "minimum": spec.low,
                "maximum": spec.high,
                "default": spec.default,
            }
        else:
            properties[name] = {"type": "string", "maxLength": MAX_TEXT}
    return {"type": "object", "properties": properties, "additionalProperties": False}


def _arguments(raw: Mapping[str, Any], fields: Mapping[str, _Int | _Text]) -> dict[str, Any]:
    """The checked arguments: no extra key, the right types, limits enforced."""
    for name in raw:
        if name not in fields:
            raise _invalid("unknown argument")
    values: dict[str, Any] = {}
    for name, spec in fields.items():
        value = raw.get(name)
        if isinstance(spec, _Int):
            if value is None:
                values[name] = spec.default
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                raise _invalid(f"{name} must be an integer")
            if not spec.low <= value <= spec.high:
                raise _invalid(f"{name} must be from {spec.low} to {spec.high}")
            values[name] = value
            continue
        if value is None:
            values[name] = None
            continue
        if not isinstance(value, str) or not value or len(value) > MAX_TEXT:
            raise _invalid(f"{name} must be a string of 1 to {MAX_TEXT} characters")
        values[name] = value
    return values


def _account(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return AccountRef.parse(value).key
    except ConnectorConfigError:
        raise _invalid("account must be written <connector>:<account>") from None


# ------------------------------------------------------------------------------------ tools


def _source(feed: Feed, topic: str) -> Source | None:
    for source in feed.sources:
        if source.topic == topic:
            return source
    return None


def _recent(feed: Feed, topic: str, limit: int, account: str | None) -> list[Change]:
    source = _source(feed, topic)
    return [] if source is None else source.recent(limit, account)


def _row(change: Change) -> dict[str, Any]:
    kind, at, data = change
    return {"kind": kind, "at": at, "data": dict(data)}


def _require(key: ExportKey, topic: str) -> None:
    if topic not in key.topics:
        raise _Denied(topic)


def _list_topics(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    topics = [
        {"name": spec.name, "kinds": list(spec.kinds), "fields": list(spec.fields)}
        for name, spec in TOPICS.items()
        if name in key.topics
    ]
    return {"topics": topics}


def _recent_events(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    topic = args["topic"]
    if topic is not None and topic not in TOPICS:
        raise _invalid("topic must be one of: " + ", ".join(TOPICS))
    if topic is not None:
        _require(key, topic)
    topics = [topic] if topic is not None else [name for name in TOPICS if name in key.topics]
    events: list[ExportEvent] = feed.recent(topics, args["limit"], args["after_id"])
    return {"boot": feed.boot, "events": [event.to_dict() for event in events]}


def _list_orders(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    _require(key, "orders")
    account = _account(args["account"])
    changes = _recent(feed, "orders", args["limit"], account)
    return {"orders": [_row(change) for change in changes]}


def _list_accounts(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    _require(key, "accounts")
    changes = _recent(feed, "accounts", _ACCOUNT_LIMIT, None)
    return {"accounts": [dict(data) for _kind, _at, data in changes]}


def _list_executions(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    _require(key, "executions")
    account = _account(args["account"])
    parent_id = args["parent_id"]
    limit = args["limit"]
    if parent_id is None:
        changes = _recent(feed, "executions", limit, account)
    else:
        scanned = _recent(feed, "executions", _PARENT_SCAN, account)
        changes = [change for change in scanned if change[2].get("parent_id") == parent_id]
        changes = changes[-limit:]
    return {"rows": [_row(change) for change in changes]}


def _paper_status(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    _require(key, "paper")
    latest: dict[str, dict[str, Any] | None] = {
        "paper.session": None,
        "paper.control": None,
        "paper.equity": None,
    }
    fills: list[dict[str, Any]] = []
    for kind, _at, data in _recent(feed, "paper", _PAPER_FILLS, None):
        if kind == "paper.fill":
            fills.append(dict(data))
        elif kind in latest:
            latest[kind] = dict(data)
    return {
        "session": latest["paper.session"],
        "control": latest["paper.control"],
        "equity": latest["paper.equity"],
        "fills": fills[-_PAPER_FILLS:],
    }


def _list_runs(key: ExportKey, feed: Feed, args: dict[str, Any]) -> dict[str, Any]:
    _require(key, "runs")
    changes = _recent(feed, "runs", args["limit"], args["alpha"])
    return {"runs": [dict(data) for _kind, _at, data in changes]}


@dataclass(frozen=True)
class _Tool:
    name: str
    topic: str | None
    description: str
    fields: Mapping[str, _Int | _Text]
    run: Callable[[ExportKey, Feed, dict[str, Any]], dict[str, Any]]

    def definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": _schema(self.fields),
            "annotations": dict(_READ_ONLY),
        }


_TOOLS: Final[tuple[_Tool, ...]] = (
    _Tool(
        "list_topics",
        None,
        "The topics this key may read, with their event kinds and fields.",
        {},
        _list_topics,
    ),
    _Tool(
        "recent_events",
        None,
        "Recent change events of one topic, or of all topics of this key, oldest first.",
        {"topic": _Text(), "limit": _LIMIT_200, "after_id": _Text()},
        _recent_events,
    ),
    _Tool(
        "list_orders",
        "orders",
        "Recent order submissions and cancels, of one account (connector:account) or all.",
        {"account": _Text(), "limit": _LIMIT_200},
        _list_orders,
    ),
    _Tool(
        "list_accounts",
        "accounts",
        "The connector accounts with their state and limits, without credentials.",
        {},
        _list_accounts,
    ),
    _Tool(
        "list_executions",
        "executions",
        "Recent execution journal rows, of one account or parent order when given.",
        {"account": _Text(), "parent_id": _Text(), "limit": _LIMIT_200},
        _list_executions,
    ),
    _Tool(
        "paper_status",
        "paper",
        "The paper trading session, control state, latest equity and last 20 fills.",
        {},
        _paper_status,
    ),
    _Tool(
        "list_runs",
        "runs",
        "Recent backtest and optimization runs, of one alpha when given.",
        {"alpha": _Text(), "limit": _LIMIT_100},
        _list_runs,
    ),
)
_BY_NAME: Final = {tool.name: tool for tool in _TOOLS}
TOOL_NAMES: Final = tuple(tool.name for tool in _TOOLS)


@dataclass(frozen=True)
class _Request:
    """The caller of one message: its key, the feed, and the act store and connection."""

    key: ExportKey
    feed: Feed
    act: ActStore | None
    caller: Caller | None

    def acting(self) -> bool:
        return mcp_act.listed(self.key, self.act, self.caller)


def _listed(req: _Request) -> list[dict[str, Any]]:
    topics = req.key.topics
    tools = [tool.definition() for tool in _TOOLS if tool.topic is None or tool.topic in topics]
    if req.acting():
        tools.extend(mcp_act.definitions())
    return tools


def _instructions(req: _Request) -> str:
    return f"{INSTRUCTIONS} {mcp_act.ACT_INSTRUCTIONS}" if req.acting() else INSTRUCTIONS


def _content(payload: dict[str, Any], is_error: bool) -> dict[str, Any]:
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": is_error,
    }


def _error_content(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _act_call(name: str, raw: Any, req: _Request) -> dict[str, Any]:
    try:
        return mcp_act.call(name, raw, req.key, req.act, req.caller)
    except mcp_act.InvalidArguments as error:
        raise _invalid(str(error)) from None
    except Exception as exc:
        logger.warning("export MCP tool %s failed: %s", name, type(exc).__name__)
        return _error_content("the tool could not complete; nothing was sent")


def _call(params: Mapping[str, Any], req: _Request) -> dict[str, Any]:
    key = req.key
    name = params.get("name")
    if not isinstance(name, str):
        raise _invalid("name must be a string")
    raw = params.get("arguments")
    if raw is None:
        raw = {}
    if name in mcp_act.ACT_TOOL_NAMES:
        return _act_call(name, raw, req)
    tool = _BY_NAME.get(name)
    if tool is None:
        raise _invalid("unknown tool")
    if not isinstance(raw, dict):
        raise _invalid("arguments must be an object")
    try:
        if tool.topic is not None:
            _require(key, tool.topic)
        args = _arguments(raw, tool.fields)
        payload = tool.run(key, req.feed, args)
    except _Denied as denied:
        return _error_content(f"this key does not allow topic {denied.topic}")
    except _RpcError:
        raise
    except Exception as exc:
        logger.warning("export MCP tool %s failed: %s", tool.name, type(exc).__name__)
        return _error_content("the tool could not read its data")
    return _content(payload, False)


# ---------------------------------------------------------------------------------- messages


def _server_info(server_version: str) -> dict[str, str]:
    return {"name": SERVER_NAME, "version": server_version}


def _capabilities() -> dict[str, Any]:
    return {"tools": {"listChanged": False}}


def _response(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error_response(request_id: Any, error: _RpcError) -> dict[str, Any]:
    body: dict[str, Any] = {"code": error.code, "message": error.message}
    if error.data is not None:
        body["data"] = error.data
    return {"jsonrpc": "2.0", "id": request_id, "error": body}


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def _decoded_name(value: str) -> str | None:
    """An ``Mcp-Name`` value, decoded from the Base64 sentinel form; ``None`` when malformed."""
    if not (value.startswith(_BASE64_HEAD) and value.endswith(_BASE64_TAIL)):
        return value
    inner = value[len(_BASE64_HEAD) : len(value) - len(_BASE64_TAIL)]
    try:
        return base64.b64decode(inner, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None


def _unsupported(requested: str) -> _RpcError:
    return _RpcError(
        400,
        UNSUPPORTED_VERSION,
        "unsupported protocol version",
        {"requested": requested, "supported": list(SUPPORTED)},
    )


def _mismatch(message: str) -> _RpcError:
    return _RpcError(400, HEADER_MISMATCH, f"Header mismatch: {message}")


def _modern(
    method: str,
    params: Mapping[str, Any],
    headers: Mapping[str, str],
    req: _Request,
    server_version: str,
) -> dict[str, Any]:
    header_version = headers.get("mcp-protocol-version")
    meta = params.get("_meta")
    meta_version = meta.get(META_VERSION) if isinstance(meta, dict) else None
    if header_version is None or header_version != meta_version:
        raise _mismatch("MCP-Protocol-Version does not match _meta")
    if header_version not in MODERN:
        raise _unsupported(header_version)
    if headers.get("mcp-method") != method:
        raise _mismatch("Mcp-Method does not match method")
    if method == "tools/call":
        sent = headers.get("mcp-name")
        if sent is None or _decoded_name(sent) != params.get("name"):
            raise _mismatch("Mcp-Name does not match params.name")
    meta_out = {META_SERVER: _server_info(server_version)}
    if method == "server/discover":
        return {
            "resultType": "complete",
            "supportedVersions": list(SUPPORTED),
            "capabilities": _capabilities(),
            "instructions": _instructions(req),
            "ttlMs": 0,
            "cacheScope": "private",
            "_meta": meta_out,
        }
    if method == "tools/list":
        return {
            "resultType": "complete",
            "tools": _listed(req),
            "ttlMs": 0,
            "cacheScope": "private",
            "_meta": meta_out,
        }
    if method == "tools/call":
        return {"resultType": "complete", **_call(params, req), "_meta": meta_out}
    raise _RpcError(404, METHOD_NOT_FOUND, "method not found")


def _legacy(
    method: str,
    params: Mapping[str, Any],
    headers: Mapping[str, str],
    req: _Request,
    server_version: str,
) -> dict[str, Any]:
    version = headers.get("mcp-protocol-version", NO_HEADER_VERSION)
    if version not in SUPPORTED:
        raise _unsupported(version)
    if method == "initialize":
        asked = params.get("protocolVersion")
        legacy = asked in SUPPORTED and asked not in MODERN
        return {
            "protocolVersion": asked if legacy else LEGACY_DEFAULT,
            "capabilities": _capabilities(),
            "serverInfo": _server_info(server_version),
            "instructions": _instructions(req),
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": _listed(req)}
    if method == "tools/call":
        return _call(params, req)
    raise _RpcError(200, METHOD_NOT_FOUND, "method not found")


def _is_modern(params: Mapping[str, Any], headers: Mapping[str, str]) -> bool:
    if headers.get("mcp-protocol-version") in MODERN:
        return True
    meta = params.get("_meta")
    return isinstance(meta, dict) and META_VERSION in meta


def handle(
    body: Any,
    headers: Mapping[str, str],
    key: ExportKey,
    feed: Feed,
    server_version: str,
    *,
    act: ActStore | None = None,
    caller: Caller | None = None,
) -> tuple[int, dict[str, Any] | None]:
    """The HTTP status and JSON answer of one parsed message; ``None`` means 202 with no body.

    ``headers`` maps the lower-case names ``mcp-protocol-version``, ``mcp-method`` and
    ``mcp-name`` to their values; any other entry is ignored, ``Mcp-Session-Id`` included.

    ``act`` and ``caller`` enable the acting tools (Spec 38 section 7.4.4): they are listed
    only with a store, a local caller without ``Origin`` and an active grant of the key. With
    the defaults the list is the seven read-only tools, and an acting call is refused.
    """
    if isinstance(body, list):
        error = _RpcError(400, INVALID_REQUEST, "batches are not supported")
        return error.status, _error_response(None, error)
    if not isinstance(body, dict):
        error = _RpcError(400, INVALID_REQUEST, "invalid request")
        return error.status, _error_response(None, error)
    request_id = body.get("id")
    params = body.get("params", {})
    method = body.get("method")
    if (
        body.get("jsonrpc") != "2.0"
        or not isinstance(method, str)
        or not isinstance(params, dict)
        or ("id" in body and not _valid_id(request_id))
    ):
        error = _RpcError(400, INVALID_REQUEST, "invalid request")
        return error.status, _error_response(request_id if _valid_id(request_id) else None, error)
    if "id" not in body:
        return 202, None
    serve = _modern if _is_modern(params, headers) else _legacy
    try:
        result = serve(method, params, headers, _Request(key, feed, act, caller), server_version)
    except _RpcError as error:
        return error.status, _error_response(request_id, error)
    return 200, _response(request_id, result)
