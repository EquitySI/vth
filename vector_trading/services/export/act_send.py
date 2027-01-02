"""The terminal confirm of a proposal: the only way a proposal reaches a venue (Spec 38 7.4.3).

:func:`confirm` loads the proposal, checks the account and the stored body against the grant
again, runs a fresh dry run, shows the screen and reads the code on the terminal device, then
sends exactly that order (or cancel) once through ``ConnectorService.submit`` or ``cancel``.

Rules this module holds:

* no ``reference_price`` is ever passed; an order is rebuilt only as a buy limit;
* nothing is re-sent: a confirm is single use (``ActStore.begin``), and an outcome that is not
  proven is ``UNKNOWN``;
* ``FAILED`` ("nothing was sent") is recorded only when every order audit row this call added
  for the action and the id says ``sent: false`` and one carries the error, and, for an order,
  the send journal and every audit line read cleanly and the id is not held (decision on #300).
  Any doubt, a failed read included, is ``UNKNOWN``;
* every string on the screen shows each byte outside printable ASCII, and the backslash, as
  ``\\xNN``, so no value can repaint it; the code goes only to the terminal device.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, Final

from vector_trading.connectors import valuation
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import OrderRequest, OrderType, Side, TimeInForce
from vector_trading.connectors.send_journal import reservations
from vector_trading.errors import CancelledError
from vector_trading.services.export.act import LIVE_ACT_ALLOWED, ActRefused, ActStore, Grant
from vector_trading.services.export.act_model import Proposal, decimal_text, parse_time
from vector_trading.services.export.act_rules import DECIMAL_RE, PROPOSAL_ID_RE, SYMBOL_RE

if TYPE_CHECKING:
    from vector_trading.connectors.service import ConnectorService

__all__ = [
    "NEEDS_TERMINAL",
    "Confirmed",
    "Terminal",
    "confirm",
    "escape",
    "open_terminal",
    "order_request",
    "printable",
    "read_audit",
]

TOOL: Final = "export actions confirm"
PEER: Final = "terminal"
NEEDS_TERMINAL: Final = "confirm needs an interactive terminal on this computer"
_ORDER_KEYS: Final = frozenset(
    {
        "v", "action", "account", "symbol", "side", "type", "qty", "limit_price", "tif",
        "reduce_only", "client_order_id", "nonce",
    }
)  # fmt: skip
_CANCEL_KEYS: Final = frozenset({"v", "action", "account", "target", "client_order_id", "nonce"})
_MAX_CODE_BYTES: Final = 64
_POLL_SECONDS: Final = 0.2
_RECONCILE: Final = ("vth connectors orders {} --open", "vth connectors fills {}")
_UNKNOWN_MESSAGE: Final = (
    "the outcome is unknown: the order may be at the venue. It is never sent again; reconcile "
    "at the venue."
)


def escape(text: Any) -> str:
    """``text`` with every byte outside printable ASCII, and the backslash, as ``\\xNN``."""
    out: list[str] = []
    for byte in str(text).encode("utf-8", "surrogatepass"):
        if 0x20 <= byte <= 0x7E and byte != 0x5C:
            out.append(chr(byte))
        else:
            out.append(f"\\x{byte:02x}")
    return "".join(out)


def read_audit(path: Path) -> bytes:
    """The order audit's bytes; empty when the file does not exist yet."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def order_request(proposal_id: str, body: Mapping[str, Any]) -> OrderRequest:
    """The buy limit of a checked order body, with ``mcp-<id>`` and ``note = mcp:<id>``."""
    return OrderRequest(
        client_order_id=f"mcp-{proposal_id}",
        symbol=str(body["symbol"]),
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal(str(body["qty"])),
        limit_price=Decimal(str(body["limit_price"])),
        tif=TimeInForce(str(body["tif"])),
        reduce_only=False,
        note=f"mcp:{proposal_id}",
    )


@dataclass(frozen=True)
class Confirmed:
    """A confirm's result: the proposal in its final state and what the venue answered."""

    proposal: Proposal
    dry_run: Mapping[str, Any] | None
    ack: Mapping[str, Any] | None
    error: Mapping[str, Any] | None

    @property
    def exit_code(self) -> int:
        return {"FAILED": 1, "UNKNOWN": 3}.get(self.proposal.state, 0)

    def reconcile(self) -> list[str]:
        p = self.proposal
        return [c.format(p.account) for c in _RECONCILE] if p.state == "UNKNOWN" else []

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal": self.proposal.to_dict(),
            "dry_run": None if self.dry_run is None else dict(self.dry_run),
            "ack": None if self.ack is None else dict(self.ack),
            "error": None if self.error is None else dict(self.error),
            "reconcile": self.reconcile(),
        }

    def text(self) -> str:
        p = self.proposal
        lines: list[str] = []
        if p.state == "UNKNOWN":
            lines.extend([_unknown_text(p.account), ""])
        elif p.state == "FAILED":
            lines.append("FAILED: nothing was sent.")
        elif p.state == "CHECKED":
            lines.append("CHECKED: the dry-run grant checked the order; nothing was sent.")
        else:
            lines.append("SENT: the venue acknowledged it.")
        rows: list[tuple[str, Any]] = [
            ("Proposal", p.id),
            ("Account", p.account),
            ("Action", _what(p)),
            ("State", p.state),
        ]
        if self.dry_run is not None:
            rows.append(("Dry run", "would submit" if self.dry_run["would_submit"] else "refused"))
        if self.ack is not None:
            rows.append(("Ack", f"{self.ack.get('status')} duplicate={self.ack.get('duplicate')}"))
            rows.append(("Venue order id", self.ack.get("venue_order_id") or "-"))
        if self.error is not None:
            rows.append(("Error", f"{self.error['code']}: {self.error['message']}"))
        width = max(len(name) for name, _ in rows)
        lines.extend(f"{name.ljust(width)}  {escape(value)}" for name, value in rows)
        return "\n".join(lines)


def _unknown_text(account: str) -> str:
    lines = ["UNKNOWN: the order may be at the venue. It is never sent again. Check it with:"]
    return "\n".join(lines + [f"  {escape(c.format(account))}" for c in _RECONCILE])


def printable(error: Exception) -> Exception:
    """``error`` itself, its message and ``details`` strings escaped if not printable ASCII."""
    if _printable(str(error)) != str(error):
        error.args = (escape(str(error)),)
    if isinstance(getattr(error, "details", None), dict):
        error.details = _printable(error.details)  # type: ignore[attr-defined]
    return error


def _printable(value: Any) -> Any:
    if isinstance(value, dict):
        return {_printable(str(key)): _printable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_printable(item) for item in value]
    raw = isinstance(value, str) and any(not " " <= c <= "~" for c in value)
    return escape(value) if raw else value


def _what(p: Proposal) -> str:
    if p.action == "cancel":
        return f"CANCEL order of proposal {p.target} (mcp-{p.target})"
    return f"BUY LIMIT {p.qty} {p.symbol} @ {p.limit_price} {p.tif}"


async def confirm(
    store: ActStore,
    service: ConnectorService,
    proposal_id: str,
    *,
    read_code: Callable[[str], str],
    show: Callable[[str], None],
    clock: Callable[[], datetime] | None = None,
    key_name: Callable[[str], str | None] | None = None,
    more_checks: Callable[[str], list[dict[str, Any]]] = lambda account: [],
) -> Confirmed:
    """Confirm one proposal in a terminal (Spec 38 section 7.4.3, steps 1 to 9)."""
    now = clock or (lambda: datetime.now(UTC))
    proposal, grant = _load(store, proposal_id, now())
    view = _check_account(store, service, proposal)
    body = _checked_body(store, proposal, grant)
    request = order_request(proposal.id, body) if proposal.action == "order" else None
    dry_run: dict[str, Any] | None = None
    if request is not None:
        try:
            result = await service.submit(proposal.account, request, dry_run=True)
        except ConnectorError as error:
            show(f"The dry run failed: {escape(error.code)}: {escape(error)}")
            raise
        dry_run = {
            "would_submit": bool(result["would_submit"]),
            "problems": list(result.get("problems") or []),
            "checks": [*result["risk"]["checks"], *more_checks(proposal.account)],
        }
    show(_screen(store, proposal, grant, view, dry_run, now(), key_name))
    verb = "send this order" if proposal.action == "order" else "send this cancel"
    if proposal.mode == "dry-run":
        verb = "check this order (a dry run: nothing is sent)"
    code = read_code(f"Type the code to {verb} (anything else cancels): ")
    _check_account(store, service, proposal)
    before: bytes | None = None
    with contextlib.suppress(Exception):
        before = read_audit(service.audit(proposal.account).path)
    started = store.begin(proposal.id, code, actor=PEER)
    del code
    if started.mode == "dry-run":
        outcome = {} if dry_run is None else {k: dry_run[k] for k in ("would_submit", "problems")}
        return Confirmed(store.finish(proposal.id, "CHECKED", outcome), dry_run, None, None)
    return await _send(store, service, started, request, before, dry_run, show)


async def _send(
    store: ActStore,
    service: ConnectorService,
    proposal: Proposal,
    request: OrderRequest | None,
    before: bytes | None,
    dry_run: Mapping[str, Any] | None,
    show: Callable[[str], None],
) -> Confirmed:
    """Step 9: one call to the service, then the outcome; every path records one."""
    action = "submit" if request is not None else "cancel"
    order_id = request.client_order_id if request is not None else f"mcp-{proposal.target}"
    try:
        if request is not None:
            result = await service.submit(proposal.account, request, dry_run=False)
            ack = {k: result["ack"].get(k) for k in ("status", "duplicate", "venue_order_id")}
        else:
            await service.cancel(proposal.account, order_id)
            ack = {"status": "CANCELED", "duplicate": False, "venue_order_id": None}
    except ConnectorError as error:
        try:
            unsent = _proven_unsent(service, proposal.account, action, order_id, before, error)
        except BaseException:
            _interrupted(store, proposal, show, error.code)
            raise
        if not unsent:
            done = _finish_unknown(store, proposal.id, error.code)
            # The service's text may say "Nothing was sent" of this call; it is not shown.
            return Confirmed(done, dry_run, None, {"code": error.code, "message": _UNKNOWN_MESSAGE})
        outcome = {"code": error.code, "message": str(error)}
        return Confirmed(store.finish(proposal.id, "FAILED", outcome), dry_run, None, outcome)
    except BaseException:
        _interrupted(store, proposal, show, "INTERRUPTED")
        raise
    return Confirmed(store.finish(proposal.id, "SENT", ack), dry_run, ack, None)


def _finish_unknown(store: ActStore, proposal_id: str, code: str) -> Proposal:
    """Record ``UNKNOWN``; when even that fails the stale recovery sets it within 120 s."""
    return store.finish(proposal_id, "UNKNOWN", {"code": code, "message": _UNKNOWN_MESSAGE})


def _interrupted(store: ActStore, p: Proposal, show: Callable[[str], None], code: str) -> None:
    """Interrupted after ``begin``: record ``UNKNOWN``, then show it even if that failed; a
    terminal that is gone or a second signal never replaces the caller's exception."""
    try:
        _finish_unknown(store, p.id, code)
    finally:
        with contextlib.suppress(BaseException):
            show(_unknown_text(p.account))


def _proven_unsent(
    service: ConnectorService,
    account: str,
    action: str,
    order_id: str,
    before: bytes | None,
    error: ConnectorError,
) -> bool:
    """Whether this id provably never reached a connector through this call (see the module
    docstring). Any read that fails, or anything unexpected, is ``False``: ``UNKNOWN``."""
    try:
        if before is None or (before and not before.endswith(b"\n")):
            return False
        after = read_audit(service.audit(account).path)
        if not after.startswith(before):
            return False
        rows = _strict_rows(after)
        added = _strict_rows(after[len(before) :])
        if rows is None or added is None:
            return False
        mine = [
            row
            for row in added
            if row.get("action") == action
            and row.get("client_order_id") == order_id
            and (action == "cancel" or row.get("dry_run") is False)
        ]
        if not mine or any(row.get("sent") is not False for row in mine):
            return False
        if not any((row.get("error") or {}).get("code") == error.code for row in mine):
            return False
        if action == "submit":
            held = reservations(service.send_journal(account).read(), rows)
            if order_id in held:
                return False
        return True
    except Exception:
        return False


def _strict_rows(data: bytes) -> list[dict[str, Any]] | None:
    """Every line as a JSON object, or ``None`` when one line is not (a cut-off line too)."""
    if data and not data.endswith(b"\n"):
        return None
    rows: list[dict[str, Any]] = []
    for raw in data.splitlines():
        try:
            row = json.loads(raw.decode("utf-8"))
        except ValueError:
            return None
        if not isinstance(row, dict):
            return None
        rows.append(row)
    return rows


# -- steps 1 and 2: load, the account, the stored body ----------------------------------------


def _refuse(
    store: ActStore, proposal: Proposal | None, code: str, message: str, **detail: Any
) -> ActRefused:
    """Write the refusal's ``calls`` row and return the refusal."""
    key_id = None if proposal is None else proposal.key_id
    proposal_id = None if proposal is None else proposal.id
    store.record_call(key_id, TOOL, code, PEER, proposal_id, detail)
    return ActRefused(code, message, detail)


def _load(store: ActStore, proposal_id: str, now: datetime) -> tuple[Proposal, Grant]:
    found = store.get(proposal_id) if PROPOSAL_ID_RE.fullmatch(proposal_id) else None
    if found is None:
        raise ActRefused("ACT_NOT_FOUND", "no such proposal")
    if found.state != "PENDING" or now >= parse_time(found.expires_at):
        store.record_call(found.key_id, TOOL, "ACT_STATE", PEER, found.id)
        current = store.get(found.id)
        state = found.state if current is None else current.state
        raise ActRefused("ACT_STATE", f"the proposal is {state}, not PENDING", {"state": state})
    grants = [g for g in store.grants(include_inactive=True) if g.id == found.grant_id]
    if not grants or grants[0].state != "active":
        raise _refuse(
            store, found, "ACT_NOT_GRANTED", "the key or its act grant is no longer active"
        )
    return found, grants[0]


def _check_account(
    store: ActStore, service: ConnectorService, proposal: Proposal
) -> Mapping[str, Any]:
    """The account view (no venue call); a LIVE account is refused while acting on LIVE is
    not allowed: the account may have been removed and added again as LIVE."""
    view = service.get_account(proposal.account)
    if view.get("environment") != "SANDBOX" and not LIVE_ACT_ALLOWED:
        raise _refuse(
            store,
            proposal,
            "ACT_LIVE_REFUSED",
            "acting on a LIVE account is not allowed in this version",
            account=proposal.account,
        )
    return view


def _checked_body(store: ActStore, proposal: Proposal, grant: Grant) -> dict[str, Any]:
    """The stored body, after the checks of step 2; ``ACT_INVALID`` with one ``calls`` row."""
    try:
        body = json.loads(store.body(proposal.id))
        problem = _body_problem(store, proposal, grant, body)
    except (ValueError, TypeError, KeyError, ArithmeticError):
        problem = "body"
    if problem is not None:
        raise _refuse(
            store,
            proposal,
            "ACT_INVALID",
            "the stored proposal does not match its grant; nothing was sent",
            field=problem,
        )
    return dict(body)


def _body_problem(store: ActStore, proposal: Proposal, grant: Grant, body: Any) -> str | None:
    """The first field of the body that fails the confirm re-check, or ``None``."""
    if not isinstance(body, dict) or body.get("v") != 1:
        return "body"
    if body.get("action") != proposal.action:
        return "action"
    if body.get("account") != grant.account or proposal.account != grant.account:
        return "account"
    if body.get("client_order_id") != f"mcp-{proposal.id}":
        return "client_order_id"
    if proposal.action == "cancel":
        if set(body) != _CANCEL_KEYS:
            return "fields"
        target = store.get(str(body["target"])) if isinstance(body["target"], str) else None
        if not grant.allow_cancel:
            return "allow_cancel"
        if (
            target is None
            or target.action != "order"
            or target.state != "SENT"
            or target.key_id != proposal.key_id
            or target.account != proposal.account
        ):
            return "target"
        return None
    if set(body) != _ORDER_KEYS:
        return "fields"
    if (body["side"], body["type"], body["reduce_only"]) != ("BUY", "LIMIT", False):
        return "side"
    symbol = body["symbol"]
    if not isinstance(symbol, str) or not SYMBOL_RE.fullmatch(symbol):
        return "symbol"
    if symbol not in grant.symbols:
        return "symbol"
    for name in ("qty", "limit_price"):
        if not isinstance(body[name], str) or not DECIMAL_RE.fullmatch(body[name]):
            return name
        if Decimal(body[name]) <= 0:
            return name
    qty, limit = Decimal(body["qty"]), Decimal(body["limit_price"])
    if qty > grant.symbols[symbol].max_qty:
        return "qty"
    if body["tif"] not in grant.tifs:
        return "tif"
    try:
        value = valuation.order_value(qty, limit)
        stored = Decimal(str(proposal.order_value))
    except (valuation.InexactValue, InvalidOperation):
        return "order_value"
    if proposal.order_value is None or value != stored:
        return "order_value"
    return None


# -- step 5: the screen ------------------------------------------------------------------------


def _screen(
    store: ActStore,
    proposal: Proposal,
    grant: Grant,
    view: Mapping[str, Any],
    dry_run: Mapping[str, Any] | None,
    now: datetime,
    key_name: Callable[[str], str | None] | None,
) -> str:
    """The confirm screen, every value escaped; the code is its last line."""
    age = int((now - parse_time(proposal.created_at)).total_seconds())
    left = int((parse_time(proposal.expires_at) - now).total_seconds())
    name = (key_name(proposal.key_id) if key_name is not None else None) or "-"
    usage = store.usage(grant.id)
    quote = grant.quote
    mode = "DRY RUN ONLY" if grant.mode == "dry-run" else "SEND"
    rows: list[tuple[str, Any]] = [
        ("Proposal", proposal.id),
        ("Key", f"{name} ({proposal.key_id})"),
        ("Age", f"{age} s, expires in {max(left, 0)} s"),
        ("Account", f"{proposal.account} ({view.get('environment')})"),
        ("Grant", f"{grant.id} mode {mode}"),
    ]
    if proposal.action == "order":
        resting = " (GTC rests until cancelled)" if proposal.tif == "GTC" else ""
        max_qty = decimal_text(grant.symbols[str(proposal.symbol)].max_qty)
        rows += [
            ("Action", _what(proposal) + resting),
            ("Order value", f"{proposal.order_value} {quote} (the most this order can pay)"),
            ("Limits", f"max_order_value {decimal_text(grant.max_order_value)} {quote}; "
             f"max_qty {max_qty}"),
            ("Today (UTC)", f"{usage.orders} of {grant.max_orders_per_day} orders; "
             f"{decimal_text(usage.notional)} of {decimal_text(grant.max_notional_per_day)} "
             f"{quote}"),
        ]  # fmt: skip
    else:
        rows.append(("Action", _what(proposal)))
    width = max(len(label) for label, _ in rows)
    lines = [f"{label.ljust(width)}  {escape(value)}" for label, value in rows]
    if dry_run is not None:
        verdict = "would submit" if dry_run["would_submit"] else "would be REFUSED"
        lines.append(f"{'Dry run'.ljust(width)}  {verdict}")
        for check in dry_run["checks"]:
            mark = "ok" if check.get("ok") else "FAILED"
            lines.append(f"  {mark}  {escape(check.get('name'))}: {escape(check.get('detail'))}")
    lines.append(f"{'Code'.ljust(width)}  {escape(store.code(proposal.id))}")
    return "\n".join(lines)


# -- step 6: the terminal device ---------------------------------------------------------------


class Terminal:
    """The terminal device: ``show`` writes to it and ``read_code`` reads one line from it,
    never from stdin, stdout or argv. ``cancelled`` is polled while it waits (Ctrl-C, SIGTERM).
    """

    def __init__(
        self,
        fd: int | None,
        reader: IO[str] | None,
        writer: IO[str] | None,
        cancelled: Callable[[], bool],
    ) -> None:
        self._fd = fd
        self._reader = reader
        self._writer = writer
        self._cancelled = cancelled

    def show(self, text: str) -> None:
        self._write(text + "\n")

    def _write(self, text: str) -> None:
        data = text.encode("ascii", "replace")
        if self._fd is not None:
            view = memoryview(data)
            while view:
                view = view[os.write(self._fd, view) :]
        elif self._writer is not None:
            self._writer.write(data.decode("ascii"))
            self._writer.flush()

    def read_code(self, prompt: str) -> str:
        """One line from the device, at most 64 bytes kept; EOF gives an empty line."""
        self._write(prompt)
        if self._fd is None:
            line = self._reader.readline() if self._reader is not None else ""
            return line[:_MAX_CODE_BYTES].strip()
        import select

        data = bytearray()
        while b"\n" not in data and len(data) < 4096:
            if self._cancelled():
                raise CancelledError("cancelled at the prompt; nothing was confirmed or sent")
            ready, _, _ = select.select([self._fd], [], [], _POLL_SECONDS)
            if not ready:
                continue
            chunk = os.read(self._fd, 256)
            if not chunk:
                break
            data += chunk
        typed = bytes(data).split(b"\n", 1)[0][:_MAX_CODE_BYTES]
        return typed.decode("ascii", "replace").strip()

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
        for stream in (self._reader, self._writer):
            if stream is not None:
                stream.close()


@contextlib.contextmanager
def open_terminal(cancelled: Callable[[], bool]) -> Iterator[Terminal]:
    """The terminal device (``/dev/tty``, or ``CONIN$`` and ``CONOUT$`` on Windows), or
    ``ACT_NEEDS_TERMINAL`` (exit code 2) when it cannot be opened."""
    try:
        if sys.platform == "win32":
            reader = open("CONIN$", encoding="ascii", errors="replace")  # noqa: SIM115
            writer = open("CONOUT$", "w", encoding="ascii")  # noqa: SIM115
            terminal = Terminal(None, reader, writer, cancelled)
        else:
            flags = os.O_RDWR | getattr(os, "O_NOCTTY", 0)
            terminal = Terminal(os.open("/dev/tty", flags), None, None, cancelled)
    except OSError:
        raise ActRefused("ACT_NEEDS_TERMINAL", NEEDS_TERMINAL) from None
    try:
        yield terminal
    finally:
        terminal.close()
