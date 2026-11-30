"""The four acting tools of the export's MCP endpoint (Spec 38 section 7.4.4).

A key with an active act grant, on a local connection with no ``Origin``, may propose a buy
limit order or a cancel of its own sent order, withdraw its own pending proposal and list its
proposals. Every tool only writes to the act store: none calls ``ConnectorService`` or a venue,
and none confirms, sends, grants or widens anything. A person confirms each proposal in a
terminal (``vth export actions confirm``).

Every acting call writes exactly one ``calls`` row: :class:`ActStore` writes its own, and this
module writes one with :meth:`ActStore.record_call` for a refusal made before the store, and
for a ``list_proposals`` that the store answers without a row. No result carries a digest, a
nonce, a code, the key or another key's proposals. No web type is used here.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.services.export.act import STATES, ActRefused, ActStore, Proposal
from vector_trading.services.export.act_rules import (
    ACCOUNT_RE,
    DECIMAL_RE,
    PROPOSAL_ID_RE,
    SYMBOL_RE,
)
from vector_trading.services.export_keys import KEY_PREFIX, ExportKey

__all__ = [
    "ACT_INSTRUCTIONS",
    "ACT_TOOL_NAMES",
    "Caller",
    "InvalidArguments",
    "call",
    "definitions",
    "listed",
]

logger = logging.getLogger(__name__)

ACT_INSTRUCTIONS: Final = (
    "The propose tools only create proposals: a person confirms each one in a terminal on this "
    "computer, and nothing is sent before that."
)
PROPOSE_ORDER_DESCRIPTION: Final = (
    "Propose a buy limit order on a symbol your grant lists. A person confirms it in a terminal "
    "on this computer; nothing is sent before that. The order value is qty times limit_price."
)
NEXT: Final = "Ask the user to run, in a terminal on this computer: vth export actions confirm "
TIFS: Final = ("GTC", "IOC", "FOK", "DAY")
REQUEST_ID_PATTERN: Final = "^[A-Za-z0-9_-]{8,64}$"
#: The longest account a call may name; the store's own pattern bounds nothing.
MAX_ACCOUNT: Final = 128

_PROPOSING: Final = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}
_WITHDRAWING: Final = {**_PROPOSING, "openWorldHint": False}
_CANCELLING: Final = {**_PROPOSING, "destructiveHint": True}
_READ_ONLY: Final = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
#: The refusal detail keys a client may see (Spec 38 section 7.4.10).
_DETAIL_KEYS: Final = ("account", "allowed", "asked", "field", "limit", "max", "state", "used")
#: The argument names a ``calls`` row may name; any other unknown argument is ``fields``.
_NAMED: Final = frozenset({"side", "type", "reference_price", "reduce_only"})
#: The ``outcome`` keys a client may see: an error code, or the ack's fields.
_OUTCOME_KEYS: Final = ("code", "status", "duplicate", "venue_order_id")


@dataclass(frozen=True)
class Caller:
    """The connection of one MCP request: the peer address, whether the connection is local
    (not remote mode, peer and server loopback IP literals) and the raw ``Origin`` header."""

    peer: str
    local: bool
    origin: str | None


class InvalidArguments(Exception):
    """An input that breaks the tool's schema; answered as -32602 with this fixed text."""


@dataclass(frozen=True)
class _Str:
    pattern: str | None = None
    enum: tuple[str, ...] | None = None
    max_length: int | None = None
    required: bool = True

    def schema(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": "string"}
        if self.pattern is not None:
            out["pattern"] = self.pattern
        if self.enum is not None:
            out["enum"] = list(self.enum)
        if self.max_length is not None:
            out["maxLength"] = self.max_length
        return out

    def accepts(self, value: Any) -> bool:
        if not isinstance(value, str):
            return False
        if self.max_length is not None and len(value) > self.max_length:
            return False
        if self.enum is not None and value not in self.enum:
            return False
        return self.pattern is None or re.fullmatch(self.pattern, value) is not None


@dataclass(frozen=True)
class _Int:
    low: int
    high: int
    default: int
    required: bool = False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "integer",
            "minimum": self.low,
            "maximum": self.high,
            "default": self.default,
        }

    def accepts(self, value: Any) -> bool:
        if isinstance(value, bool) or not isinstance(value, int):
            return False
        return self.low <= value <= self.high


_Field = _Str | _Int

_REQUEST_ID: Final = _Str(REQUEST_ID_PATTERN)
_PROPOSAL_ID: Final = _Str(PROPOSAL_ID_RE.pattern)
_DECIMAL: Final = _Str(DECIMAL_RE.pattern)
_ORDER: Final[Mapping[str, _Field]] = {
    "request_id": _REQUEST_ID,
    "account": _Str(ACCOUNT_RE.pattern, max_length=MAX_ACCOUNT),
    "symbol": _Str(SYMBOL_RE.pattern),
    "qty": _DECIMAL,
    "limit_price": _DECIMAL,
    "tif": _Str(enum=TIFS),
}
_CANCEL: Final[Mapping[str, _Field]] = {"request_id": _REQUEST_ID, "proposal_id": _PROPOSAL_ID}
_WITHDRAW: Final[Mapping[str, _Field]] = {"proposal_id": _PROPOSAL_ID}
_LIST: Final[Mapping[str, _Field]] = {
    "state": _Str(enum=STATES, required=False),
    "limit": _Int(1, 100, 20),
}


@dataclass(frozen=True)
class _ActTool:
    name: str
    description: str
    fields: Mapping[str, _Field]
    annotations: Mapping[str, bool]

    def definition(self) -> dict[str, Any]:
        required = [name for name, spec in self.fields.items() if spec.required]
        schema: dict[str, Any] = {
            "type": "object",
            "properties": {name: spec.schema() for name, spec in self.fields.items()},
            "additionalProperties": False,
        }
        if required:
            schema["required"] = required
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": schema,
            "annotations": dict(self.annotations),
        }


_TOOLS: Final[tuple[_ActTool, ...]] = (
    _ActTool("propose_order", PROPOSE_ORDER_DESCRIPTION, _ORDER, _PROPOSING),
    _ActTool(
        "propose_cancel",
        "Propose a cancel of an order that a proposal of this key sent. A person confirms it in "
        "a terminal on this computer; nothing is sent before that.",
        _CANCEL,
        _CANCELLING,
    ),
    _ActTool(
        "withdraw_proposal",
        "Withdraw a pending proposal of this key; it can then never be confirmed.",
        _WITHDRAW,
        _WITHDRAWING,
    ),
    _ActTool(
        "list_proposals",
        "The proposals of this key, newest first, of one state when given.",
        _LIST,
        _READ_ONLY,
    ),
)
_BY_NAME: Final = {tool.name: tool for tool in _TOOLS}
ACT_TOOL_NAMES: Final = tuple(tool.name for tool in _TOOLS)


def definitions() -> list[dict[str, Any]]:
    """The ``tools/list`` entries of the four acting tools."""
    return [tool.definition() for tool in _TOOLS]


def listed(key: ExportKey, act: ActStore | None, caller: Caller | None) -> bool:
    """Whether ``tools/list`` shows the acting tools: a store, a local caller without
    ``Origin`` and an active grant of the key. A store that cannot be read lists nothing,
    so the read-only tools stay as they are; only the exception type is logged."""
    if act is None or caller is None or not caller.local or caller.origin is not None:
        return False
    try:
        return bool(act.grants(key_id=key.id))
    except Exception as exc:
        logger.warning("export act store unreadable while listing: %s", type(exc).__name__)
        return False


# ---------------------------------------------------------------------------------- results


def _result(payload: dict[str, Any], is_error: bool) -> dict[str, Any]:
    text = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": is_error,
    }


def _details(details: Mapping[str, Any]) -> dict[str, Any]:
    kept: dict[str, Any] = {}
    for name in _DETAIL_KEYS:
        if name not in details:
            continue
        value = details[name]
        if KEY_PREFIX in json.dumps(value):
            continue
        kept[name] = value
    return kept


def _refused(code: str, message: str, details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    if KEY_PREFIX in message:
        message = "the request was refused"
    error = {"code": code, "message": message, "details": _details(details or {})}
    return _result({"error": error}, True)


def _outcome(outcome: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if outcome is None:
        return None
    return {name: outcome[name] for name in _OUTCOME_KEYS if name in outcome}


def _view(proposal: Proposal) -> dict[str, Any]:
    """The client's view of a proposal: no digest, nonce, code, key or grant id."""
    out: dict[str, Any] = {
        "id": proposal.id,
        "state": proposal.state,
        "account": proposal.account,
        "action": proposal.action,
        "mode": proposal.mode,
    }
    if proposal.action == "order":
        out.update(
            symbol=proposal.symbol,
            side=proposal.side,
            type=proposal.type,
            qty=proposal.qty,
            limit_price=proposal.limit_price,
            tif=proposal.tif,
            reduce_only=proposal.reduce_only,
        )
    else:
        out["target"] = proposal.target
    out.update(
        order_value=proposal.order_value,
        quote=proposal.quote,
        created_at=proposal.created_at,
        expires_at=proposal.expires_at,
        outcome=_outcome(proposal.outcome),
    )
    return out


def _proposed(proposal: Proposal) -> dict[str, Any]:
    return _result({"proposal": _view(proposal), "next": NEXT + proposal.id}, False)


# ------------------------------------------------------------------------------------ calls


def _record(
    act: ActStore | None,
    key: ExportKey,
    tool: str,
    result: str,
    peer: str,
    detail: Mapping[str, Any] | None = None,
) -> None:
    if act is not None:
        act.record_call(key.id, tool, result, peer, None, detail)


def _checked(raw: Any, fields: Mapping[str, _Field]) -> tuple[dict[str, Any], str]:
    """The arguments after the schema, and ``""``; or ``{}`` and the field a refusal names."""
    if not isinstance(raw, Mapping):
        return {}, "arguments"
    for name in sorted(str(item) for item in raw):
        if name not in fields:
            return {}, name if name in _NAMED else "fields"
    values: dict[str, Any] = {}
    for name, spec in fields.items():
        if name not in raw:
            if spec.required:
                return {}, name
            values[name] = spec.default if isinstance(spec, _Int) else None
            continue
        if not spec.accepts(raw[name]):
            return {}, name
        values[name] = raw[name]
    return values, ""


def _granted(act: ActStore, key: ExportKey, account: Any, tool: str) -> bool:
    grants = act.grants(key_id=key.id)
    if tool != "propose_order":
        return bool(grants)
    return any(grant.account == account for grant in grants)


def call(
    name: str,
    raw: Any,
    key: ExportKey,
    act: ActStore | None,
    caller: Caller | None,
) -> dict[str, Any]:
    """The tool result of one acting call, in the check order of Spec 38 section 7.4.4.

    Raises :class:`InvalidArguments` for an input that breaks the schema, after its
    ``ACT_INVALID`` row.
    """
    tool = _BY_NAME[name]
    peer = caller.peer if caller is not None else ""
    account = raw.get("account") if isinstance(raw, Mapping) else None
    account_detail = (
        {"account": account}
        if isinstance(account, str)
        and ACCOUNT_RE.fullmatch(account)
        and len(account) <= MAX_ACCOUNT
        else {}
    )
    if caller is None or not caller.local:
        _record(act, key, name, "ACT_NOT_LOCAL", peer)
        return _refused(
            "ACT_NOT_LOCAL", "acting needs a loopback connection to a server not in remote mode"
        )
    if caller.origin is not None:
        _record(act, key, name, "ACT_FROM_WEB_PAGE", peer)
        return _refused("ACT_FROM_WEB_PAGE", "a request from a web page cannot act")
    if act is None or not _granted(act, key, account, name):
        _record(act, key, name, "ACT_NOT_GRANTED", peer, account_detail)
        named = "this account" if name == "propose_order" else "any account"
        return _refused("ACT_NOT_GRANTED", f"this key has no active act grant for {named}")
    args, field = _checked(raw, tool.fields)
    if field:
        act.record_call(key.id, name, "ACT_INVALID", peer, None, {"field": field})
        raise InvalidArguments(f"invalid arguments for {name}: {field}")
    try:
        return _run(name, args, key, act, peer)
    except ActRefused as refused:
        return _refused(refused.code, refused.message, refused.details)


def _run(
    name: str, args: dict[str, Any], key: ExportKey, act: ActStore, peer: str
) -> dict[str, Any]:
    if name == "propose_order":
        fields = {field: args[field] for field in ("symbol", "qty", "limit_price", "tif")}
        proposal = act.propose(key.id, args["account"], "order", args["request_id"], fields, peer)
        return _proposed(proposal)
    if name == "propose_cancel":
        target = {"target": args["proposal_id"]}
        proposal = act.propose(key.id, None, "cancel", args["request_id"], target, peer)
        return _proposed(proposal)
    if name == "withdraw_proposal":
        return _result({"proposal": _view(act.withdraw(key.id, args["proposal_id"], peer))}, False)
    found = act.proposals(key_id=key.id, state=args["state"], limit=args["limit"])
    act.record_call(key.id, name, "ok", peer, None, None)
    return _result({"proposals": [_view(proposal) for proposal in found]}, False)
